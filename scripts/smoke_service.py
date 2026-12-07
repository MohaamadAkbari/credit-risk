"""Smoke test of a running scoring service (ADR 0013, step 5): what must hold before anything else is measured.

Standard library only, so it runs anywhere (CI, the Mac, a client outside AWS). The key comes from the variable
CREDIT_RISK_API_KEY. Exit 1 on any failure.

Usage: python scripts/smoke_service.py http://127.0.0.1:8000 [--wait 60]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

APPLICANT = {"application": {"SK_ID_CURR": 1, "AMT_CREDIT": 450000.0, "NAME_CONTRACT_TYPE": "Cash loans",
                             "AMT_ANNUITY": 24000.0, "AMT_INCOME_TOTAL": 180000.0, "EXT_SOURCE_2": 0.4},
             "audit": {"gender": "F", "age_band": "35-44"}}


def call(url: str, method: str = "GET", body: dict | None = None, key: str | None = None) -> tuple[int, dict | str]:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("content-type", "application/json")
    if key:
        req.add_header("X-API-Key", key)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode()
            return r.status, json.loads(raw) if raw else ""
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("url")
    ap.add_argument("--wait", default=0, type=float, help="seconds to wait for /health")
    a = ap.parse_args(argv)
    key = os.environ.get("CREDIT_RISK_API_KEY")
    if not key:
        raise SystemExit("set CREDIT_RISK_API_KEY to the service's key")
    base = a.url.rstrip("/")
    end = time.time() + a.wait
    while True:
        try:
            status, health = call(f"{base}/health")
            break
        except OSError as e:
            if time.time() > end:
                raise SystemExit(f"nothing answers at {base} after {a.wait:.0f} s ({e}). Is the service running? "
                                 "For the container: docker ps -a --filter name=crs, then docker logs crs") from None
            time.sleep(1)
    checks = []
    checks.append(("/health answers without a key", status == 200 and "model_version" in health))
    for path in ("/docs", "/redoc", "/openapi.json"):
        checks.append((f"{path} is off (D158)", call(f"{base}{path}")[0] == 404))
    checks.append(("/score refuses a missing key", call(f"{base}/score", "POST", {"applicants": [APPLICANT]})[0] == 401))
    checks.append(("/version answers with the key", call(f"{base}/version", key=key)[0] == 200))
    status, body = call(f"{base}/score", "POST", {"request_id": "smoke", "applicants": [APPLICANT]}, key)
    d = body["decisions"][0] if status == 200 else {}
    checks.append(("/score answers a minimal applicant", status == 200 and d.get("decision") in
                   ("approve", "review", "decline") and 0 < d.get("pd", -1) < 1 and "no_shown_reason" in d))
    bad = json.loads(json.dumps(APPLICANT))
    bad["application"]["NAME_CONTRACT_TYPE"] = 1.0
    checks.append(("/score refuses a wrong type (422, D148)",
                   call(f"{base}/score", "POST", {"applicants": [bad]}, key)[0] == 422))
    width = max(len(c) for c, _ in checks)
    for name, ok in checks:
        print(f"{name:<{width}}  {'pass' if ok else 'FAIL'}")
    print(f"served: {health.get('model_version') if isinstance(health, dict) else '?'}")
    sys.exit(0 if all(ok for _, ok in checks) else 1)


if __name__ == "__main__":
    main()
