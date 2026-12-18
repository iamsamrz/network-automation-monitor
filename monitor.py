"""Check public network automation resources and compare released replay reports."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from time import monotonic
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

from triage import findings_for, render_markdown


MAX_ZIP_BYTES = 8 * 1024 * 1024
ARCHITECTURES = ("amd64", "arm64")


def request(url, timeout):
    return urlopen(Request(url, headers={"User-Agent": "NetworkAutomationMonitor/1.0"}), timeout=timeout)


def valid_url(value):
    return isinstance(value, str) and urlsplit(value).scheme == "https" and bool(urlsplit(value).hostname)


def load_config(path):
    config = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError("configuration must be a JSON object")
    endpoints = config.get("endpoints")
    reports = config.get("report_pair")
    if not isinstance(endpoints, dict) or not endpoints or not all(endpoints) or not all(map(valid_url, endpoints.values())):
        raise ValueError("endpoints must map names to HTTPS URLs")
    if not isinstance(reports, dict) or set(reports) != set(ARCHITECTURES) or not all(map(valid_url, reports.values())):
        raise ValueError("report_pair must provide HTTPS URLs for amd64 and arm64")
    return endpoints, reports


def check_endpoint(name, url, timeout):
    started = monotonic()
    result = {"name": name, "url": url}
    try:
        with request(url, timeout) as response:
            if response.status != 200 or response.url.rstrip("/") != url.rstrip("/"):
                raise ValueError(f"unexpected HTTP {response.status} destination: {response.url}")
        result.update(status="passed", http_status=200)
    except (OSError, ValueError) as error:
        result.update(status="failed", error=str(error))
    result["elapsed_ms"] = round((monotonic() - started) * 1000)
    return result


class ReportDownloadError(ValueError):
    """A report URL could not be downloaded as advertised."""


def read_reports(url, timeout):
    try:
        with request(url, timeout) as response:
            if response.status != 200 or response.url != url:
                raise ReportDownloadError(f"unexpected archive response: HTTP {response.status} {response.url}")
            data = response.read(MAX_ZIP_BYTES + 1)
    except OSError as error:
        raise ReportDownloadError(str(error)) from error
    if len(data) > MAX_ZIP_BYTES:
        raise ValueError(f"archive is too large: {url}")
    with ZipFile(BytesIO(data)) as archive:
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        if sum(entry.file_size for entry in entries) > MAX_ZIP_BYTES:
            raise ValueError(f"expanded archive is too large: {url}")
        files = {entry.filename: archive.read(entry) for entry in entries}
        if not files or len(entries) != len(files):
            raise ValueError(f"archive is empty or repeats file paths: {url}")
    return files


def check_report_pair(urls, timeout):
    result = {"urls": urls}
    reports = {}
    errors = []
    for url in dict.fromkeys(urls.values()):
        try:
            reports[url] = read_reports(url, timeout)
        except (OSError, ValueError, RuntimeError, BadZipFile) as error:
            errors.append({
                "kind": "download_failed" if isinstance(error, (ReportDownloadError, OSError)) else "invalid_archive",
                "url": url,
                "architectures": [arch for arch in ARCHITECTURES if urls[arch] == url],
                "error": str(error),
            })
    if errors:
        result.update(status="failed", error=errors[0]["error"], archive_errors=errors)
        return result
    try:
        amd64, arm64 = (reports[urls[arch]] for arch in ARCHITECTURES)
        changes = sorted(path for path in amd64.keys() | arm64.keys() if amd64.get(path) != arm64.get(path))
        if changes:
            result.update(status="failed", changed_files=changes)
            return result
        decisions = json.loads(amd64["rollback-to-closeout/decisions.json"])
        evidence = json.loads(amd64["rollback-to-closeout/evidence.json"])
        timeline = json.loads(amd64["rollback-to-closeout/timeline.json"])["steps"]
        if "PROCEED → HOLD → ROLL BACK" not in amd64["walkthrough.md"].decode():
            raise ValueError("walkthrough is missing the decision sequence")
        if [entry["decision"] for entry in decisions] != ["proceed", "hold", "roll_back"]:
            raise ValueError("unexpected decision sequence")
        if len(evidence) != 3 or any(row["status"] != "verified" or row["differences"] for row in evidence):
            raise ValueError("expected three verified evidence records")
        if [step["decision"] for step in timeline] != decisions or [step["verification"] for step in timeline] != evidence:
            raise ValueError("decision or evidence records do not match the timeline")
        result.update(status="passed", matching_files=len(amd64), verified_evidence=len(evidence),
                      file_hashes={name: sha256(data).hexdigest() for name, data in sorted(amd64.items())})
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, BadZipFile) as error:
        result.update(status="failed", error=str(error))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("portfolio.json"))
    parser.add_argument("--output", type=Path, help="write the report here instead of standard output")
    parser.add_argument("--triage", action="store_true", help="write JSON and a companion Markdown triage report")
    parser.add_argument("--timeout", type=int, default=15, help="request timeout in seconds")
    args = parser.parse_args(argv)
    if args.timeout < 1:
        parser.error("--timeout must be positive")

    output = args.output
    if args.triage:
        output = output or Path("monitor-report.json")
        markdown = output.with_suffix(".md")
        if output.resolve() == markdown.resolve():
            parser.error("--triage requires a JSON output path distinct from its .md companion")

    try:
        endpoints, report_pair = load_config(args.config)
        with ThreadPoolExecutor(max_workers=4) as pool:
            checks = [pool.submit(check_endpoint, name, url, args.timeout)
                      for name, url in endpoints.items()]
            reports = pool.submit(check_report_pair, report_pair, args.timeout)
            results = [check.result() for check in checks]
            replay = reports.result()
        passed = all(check["status"] == "passed" for check in results) and replay["status"] == "passed"
        report = {"checked_at": datetime.now(timezone.utc).isoformat(), "status": "passed" if passed else "failed",
                  "endpoints": results, "report_pair": replay}
        if args.triage:
            report["findings"] = findings_for(results, replay)
            markdown.write_text(render_markdown(report), encoding="utf-8")
        rendered = json.dumps(report, indent=2) + "\n"
        if output:
            output.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
    except (OSError, ValueError) as error:
        print(f"Monitor configuration or output error: {error}", file=sys.stderr)
        return 2
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
