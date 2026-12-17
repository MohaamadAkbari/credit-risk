"""The scoring service (ADR 0013, step 2): FastAPI over the release bundle (D132-D138, amended by D147-D151).

    GET  /health                 no key needed; the service is up and its bundle passed its checks; "paused" while
                                 the pause flag is set (ADR 0015, D283)
    GET  /version                model version, bundle id, policy fingerprint, input schema hash, limits
    POST /score                  up to 100 applicants (credit_risk.serve.schema): PD, decision, route, notice reasons on
                                 a decline, risk factors on a review (D151), out-of-contract count; one decision-log
                                 row per applicant (D138, D147)
    POST /review/{decision_id}   the reviewer's outcome for a file that went to review: approve or decline; a decline
                                 returns the reason groups logged at scoring time as notice reasons, never recomputed

Phase 10 (ADR 0015, D283), each logged in the decision log's `rejected` table with every other refused /score request
(400, 413, 422, 503; D179's gap 1):

    pause        while the flag file exists (CREDIT_RISK_PAUSE_FILE, default `PAUSED` beside the decision log), /score
                 answers 503 with Retry-After and decides nobody; its text, if any, is the reason given. Reviews go on
    unavailable  a request with an applicant whose `bureau_status` is "unavailable" is answered 503 with Retry-After
                 and the applicants named; nobody in it is decided (O5, D298). A request without the field, or with
                 "ok" or "no_record", is scored exactly as before; the field is logged, never scored

Every endpoint but /health needs the header X-API-Key, equal to the variable named in configs/serving.yaml; the
service will not start without it unless started with --no-auth (local tests only). A wrong type in a request is
refused with HTTP 422 and the field named (D148); a right type with an unseen value is scored and counted.
The bundle is loaded and verified once, when the app is created: a bundle that fails its checks stops the service
(D132). CatBoost runs on one thread per worker process; concurrency comes from processes (D149).

Usage: python -m credit_risk.serve.api [--host 0.0.0.0] [--port 8000] [--workers 2] [--no-auth]   (or: make serve)
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import os
import time
import uuid
from pathlib import Path

import yaml
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from credit_risk import __version__
from credit_risk.serve import bundle as bd
from credit_risk.serve.decision_log import DecisionLog, ReviewError, emit, json_line, now_utc
from credit_risk.serve.records import TABLES, contract_counts, normalise
from credit_risk.serve.schema import (
    APPLICATION_KEY,
    canonical_hash,
    check_request,
    no_duplicate_keys,
    rows_of,
    to_tables,
    unavailable_applicants,
)
from credit_risk.serve.scorer import Scorer

SETTINGS = Path("configs/serving.yaml")
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
RETRY_PAUSED, RETRY_UNAVAILABLE = 60, 300           # seconds, in Retry-After (D283)
log_ = logging.getLogger("credit_risk.serve")


def _reject_constant(name: str):
    raise ValueError(f"{name} is not a finite number")


class Refused(HTTPException):
    """An HTTPException with the short reason the `rejected` table keeps (D283)."""

    def __init__(self, status: int, reason: str, detail, retry_after: int | None = None):
        super().__init__(status_code=status, detail=detail,
                         headers={"Retry-After": str(retry_after)} if retry_after else None)
        self.reason = reason


def rejection_reason(err: HTTPException) -> str:
    """A short reason for the log: the Refused reason, or the first problem of a 4xx, at most 200 characters."""
    if isinstance(err, Refused):
        return err.reason
    d = err.detail
    if isinstance(d, list) and d and isinstance(d[0], dict):
        d = f"{d[0].get('loc')}: {d[0].get('msg')}" + (f" (+{len(err.detail) - 1} more)" if len(err.detail) > 1 else "")
    return str(d)[:200]


def create_app(settings: dict | Path = SETTINGS, api_key: str | None = None, auth: bool = True,
               bundle_dir: Path | None = None, log_path: Path | None = None,
               expect_policy: str | None = bd.FROZEN_POLICY) -> FastAPI:
    """The app. `api_key` defaults to the environment variable the settings name; `expect_policy=None` is for tests
    with a synthetic bundle only."""
    cfg = yaml.safe_load(Path(settings).read_text()) if isinstance(settings, Path) else dict(settings)
    if auth:
        api_key = api_key or os.environ.get(cfg["api_key_env"])
        if not api_key:
            raise SystemExit(f"no API key: set {cfg['api_key_env']} (or start with --no-auth for local tests)")
    bundle = bd.load(Path(bundle_dir or cfg["bundle"]), expect=expect_policy)
    scorer = Scorer(bundle, threads=int(cfg["threads_per_worker"]))
    limits = json.loads(Path(cfg["limits"]).read_text())["max_rows_per_applicant"]
    log = DecisionLog(Path(log_path or cfg["decision_log"]))
    schema = bundle.schema
    schema_sha = canonical_hash(schema)
    max_apps, max_bytes = int(cfg["max_applicants_per_request"]), int(cfg["max_body_bytes"])
    json_log = os.environ.get("CREDIT_RISK_JSON_LOG") == "1"        # D165: on in the image, off locally
    pause_file = Path(os.environ.get("CREDIT_RISK_PAUSE_FILE") or Path(log.path).with_name("PAUSED"))   # D283

    def paused() -> str | None:
        """The pause reason while the flag file exists ("" if it is empty), None otherwise. Read on every request."""
        try:
            return pause_file.read_text(errors="replace").strip()[:200]
        except FileNotFoundError:
            return None
        except OSError:
            return "unreadable pause flag"                   # a flag that exists but cannot be read still pauses

    # D158: no public documentation endpoints; the schema is documented in the repository (docs/deployment.md)
    app = FastAPI(title="Credit risk decision service", version=__version__, docs_url=None, redoc_url=None,
                  openapi_url=None,
                  description="Phase 8 of P01 (ADR 0013): the frozen Phase 7 decision system, served unchanged.")
    app.state.scorer, app.state.log = scorer, log

    def require_key(x_api_key: str | None = Header(default=None)) -> None:
        if auth and not (x_api_key and hmac.compare_digest(x_api_key.encode(), api_key.encode())):
            raise HTTPException(status_code=401, detail="missing or wrong X-API-Key")

    @app.get("/health")
    def health() -> dict:
        why = paused()
        if why is None:
            return {"status": "ok", "model_version": scorer.version}
        return {"status": "paused", "reason": why, "model_version": scorer.version}

    reg = bundle.path / "registry.json"                     # D141: the registry entry the image was built from
    registry = json.loads(reg.read_text()) if reg.exists() else None

    @app.get("/version", dependencies=[Depends(require_key)])
    def version() -> dict:
        return {"model_version": scorer.version, "bundle_id": bundle.bundle_id, "registry": registry,
                "policy_fingerprint": scorer.policy["fingerprint"], "schema_sha256": schema_sha,
                "service_version": __version__, "max_applicants_per_request": max_apps,
                "max_rows_per_applicant": limits}

    def log_rejection(err: HTTPException, seen: dict, t0: float) -> None:
        payload = seen.get("payload")
        rid = payload.get("request_id") if isinstance(payload, dict) else None
        apps = payload.get("applicants") if isinstance(payload, dict) else None
        row = {"rejection_id": str(uuid.uuid4()), "created_utc": now_utc(), "status": int(err.status_code),
               "reason": rejection_reason(err), "request_id": rid if isinstance(rid, str) else None,
               "applicants": len(apps) if isinstance(apps, list) else None,
               "body_sha256": hashlib.sha256(seen["body"]).hexdigest(), "body_bytes": len(seen["body"]),
               "server_ms": 1e3 * (time.perf_counter() - t0)}
        try:                                                # D310: logging a refusal never changes the answer
            log.record_rejected(row)
        except Exception as exc:  # noqa: BLE001 - any failure to log (locked, full or broken store) is only warned
            log_.warning("could not log a refused request (%s %s): %s", row["status"], row["reason"], exc)
        if json_log:
            try:
                emit([json_line("rejected", row)])
            except Exception as exc:  # noqa: BLE001
                log_.warning("could not write a refused request to standard output: %s", exc)

    @app.post("/score", dependencies=[Depends(require_key)])
    async def score(request: Request) -> JSONResponse:
        t0 = time.perf_counter()
        seen = {"body": b"", "payload": None}
        try:
            return await _receive(request, t0, seen)
        except HTTPException as err:                       # every refusal is logged (D283), then answered as before
            log_rejection(err, seen, t0)
            raise

    async def _receive(request: Request, t0: float, seen: dict) -> JSONResponse:
        why = paused()
        if why is not None:
            raise Refused(503, "paused", f"scoring is paused{': ' + why if why else ''} (D283)", RETRY_PAUSED)
        size = request.headers.get("content-length")
        if size is not None:
            if not size.strip().isdigit():
                raise HTTPException(status_code=400, detail="malformed Content-Length (D158)")
            if int(size) > max_bytes:
                raise HTTPException(status_code=413, detail=f"request larger than {max_bytes} bytes (D148)")
        chunks, n = [], 0
        async for chunk in request.stream():               # D158: cut off while reading, with or without a length
            n += len(chunk)
            if n > max_bytes:
                raise HTTPException(status_code=413, detail=f"request larger than {max_bytes} bytes (D148)")
            chunks.append(chunk)
            seen["body"] = b"".join(chunks)
        try:
            payload = json.loads(b"".join(chunks), parse_constant=_reject_constant, object_pairs_hook=no_duplicate_keys)
            seen["payload"] = payload
        except ValueError as err:
            raise HTTPException(status_code=422, detail=[{"loc": "body", "msg": f"not valid JSON: {err}"}]) from err
        errors = check_request(payload, schema, limits, cfg["audit"], max_apps)
        if errors:
            raise HTTPException(status_code=422, detail=errors[:50])
        missing = unavailable_applicants(payload["applicants"])
        if missing:                                         # O5, D298: nobody is decided on a report known missing
            raise Refused(503, "bureau_unavailable",
                          {"msg": "the credit-bureau report is unavailable for these applicants; nobody in this request "
                                  "was decided: retry when the report is available (D283)", "applicants": missing},
                          RETRY_UNAVAILABLE)
        from starlette.concurrency import run_in_threadpool
        return JSONResponse(await run_in_threadpool(_score, payload, t0))

    def _score(payload: dict, t0: float) -> dict:
        apps = payload["applicants"]
        rows = to_tables(apps)
        tables = {t: normalise(t, rows[t], schema) for t in TABLES}
        try:
            out, F, G = scorer.score_full(tables)
        except ValueError as err:                                  # key structure (records.check_keys)
            raise HTTPException(status_code=422, detail=[{"loc": "applicants", "msg": str(err)}]) from err
        flags = contract_counts(tables, schema)
        feats = dict(zip(F.index.tolist(), rows_of(F), strict=True))
        contrib = {i: {g: float(v) for g, v in row.items()} for i, row in G.to_dict(orient="index").items()}
        server_ms = 1e3 * (time.perf_counter() - t0)
        created, rid = now_utc(), payload.get("request_id")
        decisions, log_rows = [], []
        for a in apps:
            sid = a[APPLICATION_KEY]["SK_ID_CURR"]
            r = out.loc[sid]
            did = str(uuid.uuid4())
            groups = list(r["reason_groups"])
            texts = [scorer.text.get(g, g) for g in groups]
            audit = a.get("audit") or {}
            reasonless = bool(r["no_shown_reason"])
            if reasonless:                                      # D159: returned, logged and warned; never silent
                log_.warning("no shown reason for a %s (decision %s, applicant %s)", r["decision"], did, sid)
            decisions.append({"decision_id": did, "applicant_id": sid, "pd": float(r["pd"]),
                              "decision": r["decision"], "route": r["route"],
                              "notice_reasons": texts if r["decision"] == "decline" else [],
                              "risk_factors": texts if r["decision"] == "review" else [],
                              "no_shown_reason": reasonless, "out_of_contract": int(flags.loc[sid])})
            log_rows.append({"decision_id": did, "request_id": rid, "created_utc": created,
                             "model_version": scorer.version, "applicant_id": sid,
                             "request_sha256": canonical_hash(a), "pd": float(r["pd"]), "decision": r["decision"],
                             "route": r["route"], "reason_groups": groups, "amount": float(r["amount"]),
                             "gender": audit.get("gender"), "age_band": audit.get("age_band"),
                             "out_of_contract": int(flags.loc[sid]), "no_shown_reason": int(reasonless),
                             "features": feats[sid],
                             "group_contributions": contrib[sid], "server_ms": server_ms,
                             "bureau_status": a.get("bureau_status")})
        log.record(log_rows)
        if json_log:
            emit([json_line("decision", r) for r in log_rows])
        return {"request_id": rid, "model_version": scorer.version, "server_ms": server_ms, "decisions": decisions}

    @app.post("/review/{decision_id}", dependencies=[Depends(require_key)])
    def review(decision_id: str, body: dict) -> dict:
        outcome, reviewer = body.get("outcome"), body.get("reviewer")
        errors = [{"loc": k, "msg": m} for k, m, bad in [
            ("outcome", "'approve' or 'decline'", outcome not in ("approve", "decline")),
            ("reviewer", "a pseudonymous reviewer id, 1-64 characters",
             not (isinstance(reviewer, str) and 0 < len(reviewer) <= 64))] if bad]
        errors += [{"loc": k, "msg": "unknown key"} for k in body if k not in ("outcome", "reviewer")]
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        try:
            d = log.review(decision_id, outcome, reviewer)
            if json_log:
                emit([json_line("review", {"decision_id": decision_id, **d["review"],
                                           "model_version": d["model_version"]})])
        except ReviewError as err:
            raise HTTPException(status_code=err.status, detail=str(err)) from err
        return {"decision_id": decision_id, "final_decision": outcome, "model_version": d["model_version"],
                "notice_reasons": [scorer.text.get(g, g) for g in d["reason_groups"]] if outcome == "decline" else []}

    return app


def check_no_auth(host: str | None) -> None:
    """D158: a service without a key may only listen on this machine."""
    if host not in LOCAL_HOSTS:
        raise SystemExit(f"--no-auth is allowed only on 127.0.0.1, not on {host!r} (D158)")


def app_from_env() -> FastAPI:
    """For `uvicorn --factory` with several workers: settings and auth from the environment. Without a key the service
    starts only if it was told it listens on this machine (CREDIT_RISK_HOST, set by `main`)."""
    no_auth = os.environ.get("CREDIT_RISK_NO_AUTH") == "1"
    if no_auth:
        check_no_auth(os.environ.get("CREDIT_RISK_HOST"))
    return create_app(Path(os.environ.get("CREDIT_RISK_SETTINGS", SETTINGS)), auth=not no_auth)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Run the scoring service (ADR 0013, step 2).")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", default=8000, type=int)
    ap.add_argument("--workers", default=int(os.environ.get("CREDIT_RISK_WORKERS", 1)), type=int,
                    help="worker processes (D149; default: CREDIT_RISK_WORKERS or 1)")
    ap.add_argument("--settings", default=SETTINGS, type=Path)
    ap.add_argument("--no-auth", action="store_true", help="no API key: local tests only")
    a = ap.parse_args(argv)
    import uvicorn
    os.environ["CREDIT_RISK_SETTINGS"] = str(a.settings)
    os.environ["CREDIT_RISK_HOST"] = a.host
    if a.no_auth:
        check_no_auth(a.host)
        os.environ["CREDIT_RISK_NO_AUTH"] = "1"
    app_from_env()                       # fail here, before forking workers, if the bundle or the key is wrong
    uvicorn.run("credit_risk.serve.api:app_from_env", factory=True, host=a.host, port=a.port, workers=a.workers)


if __name__ == "__main__":
    main()
