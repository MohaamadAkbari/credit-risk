"""Clients for the scoring service, shared by `make monitor-reference` and `make monitor-replay` (ADR 0014, D179, D185).

    inprocess  FastAPI's test client around `credit_risk.serve.api.create_app`, writing the decision log in both forms:
               the SQLite file, and (CREDIT_RISK_JSON_LOG=1, D165) the JSON lines the service writes to standard
               output, sent to a file while the client is open
    http       a running service (`--url`): the service writes its own log; the key comes from CREDIT_RISK_API_KEY

Both return an object with `.post(path, json=...)` and `.app` (in-process only). Nothing here changes the service.
"""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path

SETTINGS = Path("configs/serving.yaml")


@contextmanager
def inprocess(sqlite: Path, jsonl: Path, settings: dict | Path = SETTINGS, **app_kwargs):
    """The service in this process, its SQLite log at `sqlite` and its JSON lines appended to `jsonl`."""
    from fastapi.testclient import TestClient

    from credit_risk.serve.api import create_app
    sqlite, jsonl = Path(sqlite), Path(jsonl)
    sqlite.parent.mkdir(parents=True, exist_ok=True)
    old = os.environ.get("CREDIT_RISK_JSON_LOG")
    os.environ["CREDIT_RISK_JSON_LOG"] = "1"                 # read by create_app: the service emits JSON lines
    try:
        client = TestClient(create_app(settings, auth=False, log_path=sqlite, **app_kwargs))
    finally:
        if old is None:
            os.environ.pop("CREDIT_RISK_JSON_LOG", None)
        else:
            os.environ["CREDIT_RISK_JSON_LOG"] = old
    sys.stdout.flush()
    fh = open(jsonl, "ab")
    saved = os.dup(1)
    os.dup2(fh.fileno(), 1)                                  # the service's standard output -> the JSON-lines file
    try:
        yield client
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)
        fh.close()


@contextmanager
def http(url: str, timeout: float = 60):
    """A running service. The key is read from CREDIT_RISK_API_KEY; without it only a service on this machine is
    accepted (started with --no-auth, which D158 allows on 127.0.0.1 only)."""
    import httpx2
    key = os.environ.get("CREDIT_RISK_API_KEY")
    if not key and not any(h in url for h in ("127.0.0.1", "localhost", "[::1]")):
        raise SystemExit("set CREDIT_RISK_API_KEY to the service's key")
    c = httpx2.Client(base_url=url, headers={"X-API-Key": key} if key else {}, timeout=timeout)
    try:
        yield c
    finally:
        c.close()
