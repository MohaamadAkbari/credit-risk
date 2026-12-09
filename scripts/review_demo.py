"""One review cycle against a running service (ADR 0013, D138, D151, D165): take a decision that went to review in a
finished API check (`make serve-check --label <label>`), record a reviewer's decline, and print what the applicant's
notice would cite. On AWS the review then appears as a JSON line in CloudWatch Logs.

Standard library only; the key comes from CREDIT_RISK_API_KEY.
Usage: python scripts/review_demo.py http://127.0.0.1:8080 aws-graviton
"""
from __future__ import annotations

import glob
import json
import os
import sys
import urllib.error
import urllib.request


def main(url: str, label: str) -> None:
    key = os.environ.get("CREDIT_RISK_API_KEY") or sys.exit("set CREDIT_RISK_API_KEY")
    files = sorted(glob.glob(f"data/models/phase8/api_check/{label}_*.jsonl"), key=os.path.getmtime)  # newest last
    if not files:
        sys.exit(f"no API check answers for '{label}': run make serve-check with --label {label} first")
    rows = [json.loads(line) for line in open(files[-1])]
    # Newest first: a check resumed across sessions holds decisions of earlier, torn-down servers, which the running
    # service does not know (404); skip those.
    reviews = [r for r in reversed(rows) if r.get("decision") == "review" and r.get("kind") == "main"]
    if not reviews:
        sys.exit("no reviewed decision in that check")
    for pick in reviews[:50]:
        req = urllib.request.Request(f"{url.rstrip('/')}/review/{pick['decision_id']}", method="POST",
                                     data=json.dumps({"outcome": "decline", "reviewer": "owner-demo"}).encode(),
                                     headers={"content-type": "application/json", "X-API-Key": key})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                body = json.loads(r.read())
            break
        except urllib.error.HTTPError as e:
            if e.code != 404:
                sys.exit(f"HTTP {e.code}: {e.read().decode()}")
    else:
        sys.exit("none of the newest reviewed decisions is known to this service: run make serve-check against it first")
    print(f"decision {pick['decision_id']} (applicant {pick['applicant_id']}, PD {pick['pd']:.3f}, route {pick['route']})")
    print(f"risk factors at scoring: {pick['risk_factors']}")
    print(f"reviewer declined; notice reasons: {body['notice_reasons']}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "aws-graviton")
