"""The loan-officer page's logic (ADR 0013, D144; scope in docs/30): everything the page does except drawing it, so it
can be tested without Streamlit. The page (app/officer.py) only calls these functions.

- It talks to a RUNNING service (the local container by default) through the same API as any client: /health,
  /version, /score, /review/{id}. It adds no endpoint and changes no decision.
- The API key comes from the environment (CREDIT_RISK_API_KEY) and is never shown, logged or put in a URL.
- Applicants come from the API check's fixed sample of validation applicants (built from data/interim exactly as
  `make serve-check` builds them) or from a JSON file in the API's request format. The test fold is never read.
"""
from __future__ import annotations

import glob
import json
import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_URL = "http://127.0.0.1:8000"
KEY_ENV = "CREDIT_RISK_API_KEY"
OUTCOMES = ("approve", "decline")

ROUTES = {   # how the frozen policy reached the decision (D53, D132), in the officer's words
    "below_cutoff": "PD below the approval cut-off: approved automatically",
    "above_cutoff": "PD above the decline line: declined automatically",
    "band": "PD in the review band: a reviewer decides",
    "missing_bureau_history": "No credit-bureau history: sent to a reviewer instead of declined (D53)",
}


class OfficerError(Exception):
    """A message the page can show as it is."""


@dataclass
class Service:
    """A running scoring service. `client` is anything with httpx's get/post (httpx2.Client, or FastAPI's TestClient
    in the tests)."""
    client: object

    @classmethod
    def connect(cls, url: str, key: str | None = None, timeout: float = 30) -> Service:
        import httpx2
        key = key if key is not None else os.environ.get(KEY_ENV)
        if not key:
            raise OfficerError(f"Set {KEY_ENV} in the terminal that starts the page; the page never asks for the key.")
        return cls(httpx2.Client(base_url=url.rstrip("/"), headers={"X-API-Key": key}, timeout=timeout))

    def _call(self, method: str, path: str, **kw) -> dict:
        try:
            r = getattr(self.client, method)(path, **kw)
        except Exception as e:  # noqa: BLE001 - shown to the officer, not raised
            raise OfficerError(f"The service does not answer ({type(e).__name__}). Is it running?") from e
        if r.status_code == 401:
            raise OfficerError("The service refused the key: the page's key differs from the service's.")
        if r.status_code != 200:
            try:
                detail = r.json().get("detail")
            except ValueError:
                detail = r.text[:300]
            raise OfficerError(f"The service answered {r.status_code}: {detail}")
        return r.json()

    def status(self) -> dict:
        health = self._call("get", "/health")
        return {**health, **self._call("get", "/version")}

    def score(self, applicant: dict, audit: dict | None = None) -> dict:
        obj = {k: v for k, v in applicant.items() if k != "audit"}
        if audit:
            obj["audit"] = audit
        body = self._call("post", "/score", json={"request_id": "officer-page", "applicants": [obj]})
        return {**body["decisions"][0], "model_version": body["model_version"], "server_ms": body.get("server_ms")}

    def review(self, decision_id: str, outcome: str, reviewer: str) -> dict:
        if outcome not in OUTCOMES:
            raise OfficerError("The outcome is approve or decline.")
        reviewer = reviewer.strip()
        if not 0 < len(reviewer) <= 64:
            raise OfficerError("Enter your reviewer id (1 to 64 characters; a pseudonym, not your name).")
        return self._call("post", f"/review/{decision_id}", json={"outcome": outcome, "reviewer": reviewer})


def view(d: dict) -> dict:
    """What the page shows for one decision: the decision, PD, how it was reached and the reasons under the right
    heading (D151: notice reasons on a decline, risk factors for the reviewer on a review, none on an approval)."""
    decision = d["decision"]
    heading, reasons = {
        "decline": ("Reasons for the applicant's notice", d.get("notice_reasons") or []),
        "review": ("Risk factors for the reviewer", d.get("risk_factors") or []),
    }.get(decision, ("", []))
    warnings = []
    if d.get("no_shown_reason"):
        warnings.append("No reason could be shown for this decision (D159): check it by hand.")
    if d.get("out_of_contract"):
        warnings.append("Some values are outside what the model was trained on; the decision stands, but check "
                        "the application.")
    return {"decision": decision.capitalize(), "pd": f"{100 * d['pd']:.1f}%",
            "route": ROUTES.get(d.get("route"), d.get("route", "")), "heading": heading, "reasons": list(reasons),
            "needs_review": decision == "review", "decision_id": d["decision_id"],
            "model_version": d.get("model_version", ""), "warnings": warnings}


def parse_upload(text: str | bytes) -> dict:
    """One applicant from a JSON file: the applicant object itself, or a /score request with exactly one."""
    try:
        obj = json.loads(text)
    except ValueError as e:
        raise OfficerError(f"Not valid JSON: {e}") from e
    if isinstance(obj, dict) and "applicants" in obj:
        apps = obj["applicants"]
        if not isinstance(apps, list) or len(apps) != 1:
            raise OfficerError("The page scores one applicant at a time: the file has "
                               f"{len(apps) if isinstance(apps, list) else 'no list of'} applicants.")
        obj = apps[0]
    if not isinstance(obj, dict) or not isinstance(obj.get("application"), dict):
        raise OfficerError("Expected an applicant object with an 'application' record (the API's request format).")
    return obj


# ---------------------------------------------------------------------------------------------- sample applicants
def sample_ids() -> list[int]:
    """The API check's fixed sample of 2,000 validation applicants (seed 135): the same ids on every machine."""
    from credit_risk.data.split import load_split
    from credit_risk.serve.api_check import sample_ids as ids
    return [int(i) for i in ids(load_split())]


def examples(cache_dir: Path = Path("data/models/phase8/api_check"), per: int = 3) -> dict[str, list[int]]:
    """A few sample applicants per decision, from the newest local API check (so the officer can try each case).
    Empty if no check has been run on this machine."""
    files = [f for f in glob.glob(str(cache_dir / "*.jsonl")) if not Path(f).name.startswith("aws")]
    if not files:
        return {}
    out: dict[str, list[int]] = {"approve": [], "decline": [], "review": []}
    for line in open(max(files, key=os.path.getmtime)):
        r = json.loads(line)
        lst = out.get(r.get("decision"))
        if r.get("kind") == "main" and lst is not None and len(lst) < per:
            lst.append(int(r["applicant_id"]))
    return out


def applicant_from_records(applicant_id: int, allowed: set[int], settings: Path = Path("configs/serving.yaml")) -> dict:
    """One sample applicant's raw records as an API request object, built as `make serve-check` builds them. Only ids
    in `allowed` (the validation sample) are read: data/interim also holds the test fold, which stays unread (D92)."""
    import yaml
    if int(applicant_id) not in allowed:
        raise OfficerError(f"Applicant {applicant_id} is not in the validation sample; the page reads only those.")

    from credit_risk.paths import INTERIM
    from credit_risk.serve.records import read_interim
    from credit_risk.serve.schema import from_tables
    cfg = yaml.safe_load(settings.read_text())
    schema = json.loads((Path(cfg["bundle"]) / "schema.json").read_text())   # the schema only: no model is loaded
    return from_tables(read_interim(INTERIM, [int(applicant_id)], schema), [int(applicant_id)])[0]
