"""Turn monitor failures into findings and a readable summary."""

from html import escape


def findings_for(endpoints, replay):
    findings = []
    for check in endpoints:
        if check["status"] == "failed":
            findings.append({
                "kind": "endpoint_unreachable",
                "title": f"Endpoint unreachable: {check['name']}",
                "url": check["url"],
                "detail": check["error"],
                "next_step": "Check that the endpoint still exists and is publicly reachable. Update the configured URL if it moved.",
            })

    if replay["status"] == "passed":
        return findings
    if "archive_errors" in replay:
        for error in replay["archive_errors"]:
            kind = error["kind"]
            problem = "Report download failed" if kind == "download_failed" else "Report ZIP is invalid"
            if kind == "download_failed":
                next_step = "Check the portfolio deployment and verify the ZIP is served from the expected public URL."
            else:
                next_step = "Open the downloaded ZIP locally and republish the affected archive from the verified replay run if it cannot be read."
            findings.append({
                "kind": kind,
                "title": f"{problem}: {', '.join(error['architectures']).upper()}",
                "url": error["url"],
                "detail": error["error"],
                "next_step": next_step,
            })
    elif "changed_files" in replay:
        findings.append({
            "kind": "report_mismatch",
            "title": "AMD64 and ARM64 reports differ",
            "changed_files": replay["changed_files"],
            "next_step": "Compare the named files and verify both ZIPs came from the same replay before publishing replacements.",
        })
    else:
        findings.append({
            "kind": "invalid_evidence",
            "title": "Replay evidence did not validate",
            "detail": replay["error"],
            "next_step": "Check the decisions and evidence in the source Actions run against its timeline.",
        })
    return findings


def render_markdown(report):
    endpoints = report["endpoints"]
    passed = sum(check["status"] == "passed" for check in endpoints)
    replay = report["report_pair"]
    lines = [
        "# Network Automation Monitor triage",
        "",
        f"**{report['status'].upper()}** · {passed}/{len(endpoints)} endpoints reachable",
        "",
    ]
    if replay["status"] == "passed":
        lines.extend([
            f"AMD64 and ARM64 match across **{replay['matching_files']} files** with "
            f"**{replay['verified_evidence']} verified evidence records**.",
            "",
        ])
    if not report["findings"]:
        lines.append("No issues found.")
    for finding in report["findings"]:
        lines.extend([f"## {escape(finding['title'])}", ""])
        if "url" in finding:
            lines.append(f"URL: <code>{escape(finding['url'])}</code>")
        if "detail" in finding:
            lines.append(f"Details: <code>{escape(finding['detail'])}</code>")
        if "changed_files" in finding:
            lines.extend(f"- <code>{escape(path)}</code>" for path in finding["changed_files"])
        lines.extend(["", f"Next step: {finding['next_step']}", ""])
    return "\n".join(lines).rstrip() + "\n"
