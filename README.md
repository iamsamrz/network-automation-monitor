# Network Automation Monitor

A Python monitor for the public network automation portfolio. It checks repository availability, the GitHub Project, the portfolio, and the container package. It also downloads the public AMD64 and ARM64 cutover replay archives and checks that their files and evidence agree.

## Run locally

Use Python 3.9 or later on Linux or macOS. No Python packages or GitHub credentials are required.

```sh
python3 monitor.py --output monitor-report.json
```

The JSON report records endpoint status and response time, any changed report paths, and SHA-256 hashes of matching report files. The replay check confirms the Markdown walkthrough, **PROCEED → HOLD → ROLL BACK** decisions, and three evidence records against the exported timeline.

| Exit code | Meaning |
| --- | --- |
| 0 | All endpoint and replay checks passed |
| 1 | At least one endpoint or replay check failed |
| 2 | The command, configuration, or output path was invalid |

Edit [portfolio.json](portfolio.json) or pass `--config path/to/portfolio.json` to monitor another set of public HTTPS endpoints and a compatible replay pair. The endpoint checks measure public availability. The [Network Cutover Lab link check](https://github.com/iamsamrz/network-cutover-lab/actions/workflows/report-links.yml) separately verifies that report links are present across the README, GitHub Project, and portfolio.

## GitHub Actions

The monitor runs daily at **13:41 UTC** and on demand. Each run uploads its JSON report, including when a monitored check fails. Run local tests with `python3 -m unittest discover -s tests -v`.
