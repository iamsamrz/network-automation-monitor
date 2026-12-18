import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

import monitor


REPOSITORY = "https://example.invalid/repo"
AMD64 = "https://example.invalid/amd64.zip"
ARM64 = "https://example.invalid/arm64.zip"


class Response(io.BytesIO):
    status = 200

    def __init__(self, url, payload=b""):
        super().__init__(payload)
        self.url = url


def report_zip(walkthrough="PROCEED → HOLD → ROLL BACK"):
    decisions = [{"decision": name} for name in ("proceed", "hold", "roll_back")]
    evidence = [{"status": "verified", "differences": []} for _ in decisions]
    timeline = {"steps": [{"decision": decision, "verification": record}
                          for decision, record in zip(decisions, evidence)]}
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("walkthrough.md", walkthrough)
        for name, payload in (("decisions", decisions), ("evidence", evidence), ("timeline", timeline)):
            archive.writestr(f"rollback-to-closeout/{name}.json", json.dumps(payload))
    return buffer.getvalue()


class TriageTests(unittest.TestCase):
    def run_case(self, *, missing_url=None, arm64=None):
        healthy_zip = report_zip()
        payloads = {REPOSITORY: b"", AMD64: healthy_zip, ARM64: healthy_zip if arm64 is None else arm64}

        def respond(url, timeout):
            if url == missing_url:
                raise HTTPError(url, 404, "Not Found", None, None)
            return Response(url, payloads[url])

        with TemporaryDirectory() as temp:
            config = Path(temp) / "config.json"
            config.write_text(json.dumps({
                "endpoints": {"sample-repo": REPOSITORY},
                "report_pair": {"amd64": AMD64, "arm64": ARM64},
            }))
            report = Path(temp) / "replay.json"
            with patch.object(monitor, "request", side_effect=respond):
                status = monitor.main(["--config", str(config), "--triage", "--output", str(report)])
            return status, json.loads(report.read_text()), report.with_suffix(".md").read_text()

    def test_unreachable_repository(self):
        status, report, markdown = self.run_case(missing_url=REPOSITORY)
        self.assertEqual(status, 1)
        self.assertEqual(report["findings"][0]["kind"], "endpoint_unreachable")
        self.assertEqual(report["findings"][0]["url"], REPOSITORY)
        self.assertIn("Endpoint unreachable: sample-repo", markdown)

    def test_broken_download(self):
        status, report, markdown = self.run_case(missing_url=ARM64)
        self.assertEqual(status, 1)
        self.assertEqual(report["findings"][0]["kind"], "download_failed")
        self.assertEqual(report["findings"][0]["url"], ARM64)
        self.assertIn("Report download failed: ARM64", markdown)
        self.assertIn("HTTP Error 404", markdown)

    def test_mismatched_reports(self):
        status, report, markdown = self.run_case(arm64=report_zip("PROCEED → HOLD → ROLL BACK\nChanged"))
        self.assertEqual(status, 1)
        self.assertEqual(report["findings"][0]["kind"], "report_mismatch")
        self.assertEqual(report["findings"][0]["changed_files"], ["walkthrough.md"])
        self.assertIn("AMD64 and ARM64 reports differ", markdown)
        self.assertIn("walkthrough.md", markdown)

    def test_healthy_run(self):
        status, report, markdown = self.run_case()
        self.assertEqual(status, 0)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["findings"], [])
        self.assertIn("4 files", markdown)
        self.assertIn("3 verified evidence records", markdown)
        self.assertIn("No issues found.", markdown)
