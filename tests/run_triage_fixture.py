"""Run one fictional triage scenario and save its reports for GitHub Actions."""

import argparse
import json
from pathlib import Path

from test_triage import ARM64, REPOSITORY, TriageTests, report_zip


SCENARIOS = {
    "unreachable-repo": (
        {"missing_url": REPOSITORY}, "endpoint_unreachable",
        "Endpoint unreachable: sample-repo", "Check that the endpoint still exists",
    ),
    "broken-download": (
        {"missing_url": ARM64}, "download_failed",
        "Report download failed: ARM64", "Check the portfolio deployment",
    ),
    "mismatched-reports": (
        {"arm64": report_zip("PROCEED → HOLD → ROLL BACK\nChanged")}, "report_mismatch",
        "AMD64 and ARM64 reports differ", "Compare the named files",
    ),
    "healthy": ({}, None, "No issues found.", None),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=SCENARIOS)
    args = parser.parse_args()
    options, kind, headline, next_step = SCENARIOS[args.scenario]
    code, report, markdown = TriageTests().run_case(**options)
    assert code == (1 if kind else 0)
    assert report["status"] == ("failed" if kind else "passed")
    assert headline in markdown
    if kind:
        assert [finding["kind"] for finding in report["findings"]] == [kind]
        assert report["findings"][0]["next_step"].startswith(next_step)
        assert next_step in markdown
    else:
        assert report["findings"] == []
        assert "Next step:" not in markdown
    Path("monitor-report.md").write_text(markdown, encoding="utf-8")
    Path("monitor-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
