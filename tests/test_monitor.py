import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import monitor


class MonitorTests(unittest.TestCase):
    def test_configuration_rejects_non_https_endpoint(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "bad.json"
            path.write_text(json.dumps({"endpoints": {"local": "file:///example"}}))
            with self.assertRaisesRegex(ValueError, "HTTPS"):
                monitor.load_config(path)

    def test_archive_mismatch_reports_changed_and_missing_paths(self):
        with patch.object(monitor, "read_reports", side_effect=[
            {"changed": b"a", "removed": b"x"}, {"changed": b"b", "added": b"y"}
        ]):
            result = monitor.check_report_pair({"amd64": "a", "arm64": "b"}, 10)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["changed_files"], ["added", "changed", "removed"])

    def test_matching_archives_still_reject_invalid_evidence(self):
        files = {
            "walkthrough.md": "PROCEED → HOLD → ROLL BACK".encode(),
            "rollback-to-closeout/decisions.json": json.dumps([
                {"decision": decision} for decision in ("proceed", "hold", "roll_back")
            ]).encode(),
            "rollback-to-closeout/evidence.json": b"[]",
            "rollback-to-closeout/timeline.json": b'{"steps":[]}',
        }
        with patch.object(monitor, "read_reports", return_value=files):
            result = monitor.check_report_pair({"amd64": "a", "arm64": "b"}, 10)
        self.assertEqual(result["status"], "failed")
        self.assertIn("three verified evidence records", result["error"])

    def test_network_failure_is_reported(self):
        with patch.object(monitor, "request", side_effect=OSError("timeout")):
            result = monitor.check_endpoint("portfolio", "https://example.invalid", 1)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error"], "timeout")
