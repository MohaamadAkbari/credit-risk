"""Request checking for the API (ADR 0013, D134, D137; amended by D148). Pure functions; no web framework.

A request is JSON:

    {"request_id": "optional client reference",
     "applicants": [
        {"application": {...},                      one row of the application form; SK_ID_CURR and AMT_CREDIT required
         "bureau": [{...}], "bureau_balance": [{...}],              the credit-bureau report
         "previous_application": [...], "installments_payments": [...],
         "POS_CASH_balance": [...], "credit_card_balance": [...],   the applicant's history with the lender
         "audit": {"gender": "F", "age_band": "25-34"},            optional; logged only, never scored (D137)
         "bureau_status": "ok"}                                     optional (ADR 0015, D283): "ok", "no_record" or
                                                                    "unavailable"; logged, never scored
     ]}

`bureau_status` says what the caller knows about the credit-bureau report: "ok" (the report is attached, or the bureau
answered with no record and the caller did not say so), "no_record" (the bureau answered: no record; no bureau rows may
be sent with it), "unavailable" (the bureau could not be reached). The API answers a request holding an "unavailable"
applicant with 503 and decides nobody in it (`unavailable_applicants`, O5, D298).

Column names and their kinds come from the bundle's schema.json (the recorded data release, D134).

    check_request  every problem, each with its location; an empty list means the request may be scored
                   - a WRONG TYPE is a problem (D148): a number or boolean where text belongs, text or a boolean where a
                     number belongs, a non-integer ID, a number that is not finite, a field the schema does not have
                   - a RIGHT TYPE with an unseen category or an out-of-range number is NOT a problem: it is scored and
                     counted (credit_risk.serve.records.out_of_contract)
                   - size limits per table and applicant (configs/serving_limits.json) and per request
                   - keys: SK_ID_CURR and AMT_CREDIT > 0 required; child rows belong to their applicant; every
                     bureau_balance row belongs to one of the applicant's bureau credits, each listed once
                   - IDs from 1 to 2**31 - 1 and numbers within float32's range: the types training used (D157)
    to_tables      the checked applicants -> one row list per source table, ready for records.normalise
    from_tables    the other direction: normalised tables -> applicant objects (clients, checks, the batch CLI)
    canonical_hash SHA-256 of an applicant object in canonical JSON (the decision log keeps it, D138)
"""
from __future__ import annotations

import hashlib
import json
import math

import numpy as np
import pandas as pd

from credit_risk.serve.records import APPLICATION, FLOAT32_MAX, ID_MAX, IDS, TABLES  # D157: int32 IDs, float32 numbers

APPLICATION_KEY = "application"
CHILD_TABLES = [t for t in TABLES if t != APPLICATION]
KEYS = {APPLICATION_KEY, "audit", "bureau_status", *CHILD_TABLES}
BUREAU_STATUS = ("ok", "no_record", "unavailable")
ROW_KEY = {"bureau": "SK_ID_BUREAU", "bureau_balance": "SK_ID_BUREAU", "installments_payments": "SK_ID_PREV",
           "POS_CASH_balance": "SK_ID_PREV", "credit_card_balance": "SK_ID_PREV"}
PROTECTED = {"CODE_GENDER", "DAYS_BIRTH"}


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and abs(v) <= FLOAT32_MAX


def _is_id(v) -> bool:
    return _is_int(v) and 1 <= v <= ID_MAX


def _check_row(row, table: str, spec: dict, where: str, errors: list) -> None:
    if not isinstance(row, dict):
        errors.append({"loc": where, "msg": "must be an object"})
        return
    for col, v in row.items():
        loc = f"{where}.{col}"
        if col not in spec:
            hint = " (age and gender go in the audit block, D137)" if col in PROTECTED else ""
            errors.append({"loc": loc, "msg": f"unknown field for {table}{hint}"})
        elif v is None:
            if col in IDS:
                errors.append({"loc": loc, "msg": "an ID cannot be null"})
        elif col in IDS:
            if not _is_id(v):
                errors.append({"loc": loc, "msg": f"must be an integer from 1 to {ID_MAX} (D157)"})
        elif spec[col]["type"] == "string":
            if not isinstance(v, str):
                errors.append({"loc": loc, "msg": "must be text or null"})
        elif not _is_number(v):
            errors.append({"loc": loc, "msg": "must be a finite number within float32's range, or null (D157)"})


def check_applicant(obj, i: int, schema: dict, limits: dict, audit_cfg: dict) -> list[dict]:
    where = f"applicants[{i}]"
    if not isinstance(obj, dict):
        return [{"loc": where, "msg": "must be an object"}]
    errors = [{"loc": f"{where}.{k}", "msg": "unknown key"} for k in obj if k not in KEYS]
    app = obj.get(APPLICATION_KEY)
    if not isinstance(app, dict):
        return errors + [{"loc": f"{where}.{APPLICATION_KEY}", "msg": "required object"}]
    _check_row(app, APPLICATION, schema[APPLICATION]["columns"], f"{where}.{APPLICATION_KEY}", errors)
    applicant = app.get("SK_ID_CURR")
    if not _is_id(applicant):
        errors.append({"loc": f"{where}.{APPLICATION_KEY}.SK_ID_CURR", "msg": f"required integer from 1 to {ID_MAX}"})
    amount = app.get("AMT_CREDIT")
    if not (_is_number(amount) and amount > 0):
        errors.append({"loc": f"{where}.{APPLICATION_KEY}.AMT_CREDIT", "msg": "required positive number (D134)"})
    bureau_ids = set()
    for table in CHILD_TABLES:
        rows = obj.get(table, [])
        loc = f"{where}.{table}"
        if not isinstance(rows, list):
            errors.append({"loc": loc, "msg": "must be a list"})
            continue
        if len(rows) > limits[table]:
            errors.append({"loc": loc, "msg": f"{len(rows)} rows; at most {limits[table]} (D148)"})
            continue
        spec = schema[table]["columns"]
        for j, row in enumerate(rows):
            n_before = len(errors)
            _check_row(row, table, spec, f"{loc}[{j}]", errors)
            if len(errors) > n_before or not isinstance(row, dict):
                continue
            if "SK_ID_CURR" in spec and row.get("SK_ID_CURR", applicant) != applicant:
                errors.append({"loc": f"{loc}[{j}].SK_ID_CURR", "msg": "differs from the application's SK_ID_CURR"})
            key = ROW_KEY.get(table)
            if key and not _is_id(row.get(key)):
                errors.append({"loc": f"{loc}[{j}].{key}", "msg": f"required integer from 1 to {ID_MAX}"})
            elif table == "bureau":
                if row[key] in bureau_ids:
                    errors.append({"loc": f"{loc}[{j}].{key}", "msg": "this bureau credit is listed twice (D157)"})
                bureau_ids.add(row[key])
            elif table == "bureau_balance" and row[key] not in bureau_ids:
                errors.append({"loc": f"{loc}[{j}].{key}", "msg": "not one of this applicant's bureau credits"})
    status = obj.get("bureau_status")
    if status is not None and status not in BUREAU_STATUS:
        errors.append({"loc": f"{where}.bureau_status", "msg": f"one of {list(BUREAU_STATUS)}, or absent (D283)"})
    elif status == "no_record" and (obj.get("bureau") or obj.get("bureau_balance")):
        errors.append({"loc": f"{where}.bureau_status", "msg": "'no_record' with bureau rows attached (D283)"})
    audit = obj.get("audit", {})
    if audit is None:
        audit = {}
    if not isinstance(audit, dict):
        errors.append({"loc": f"{where}.audit", "msg": "must be an object"})
    else:
        allowed = {"gender": audit_cfg["genders"], "age_band": audit_cfg["age_bands"]}
        for k, v in audit.items():
            if k not in allowed:
                errors.append({"loc": f"{where}.audit.{k}", "msg": "unknown key (gender, age_band)"})
            elif v is not None and v not in allowed[k]:
                errors.append({"loc": f"{where}.audit.{k}", "msg": f"one of {allowed[k]} or null"})
    return errors


def check_request(payload, schema: dict, limits: dict, audit_cfg: dict, max_applicants: int) -> list[dict]:
    if not isinstance(payload, dict):
        return [{"loc": "body", "msg": "must be an object"}]
    errors = [{"loc": k, "msg": "unknown key"} for k in payload if k not in ("request_id", "applicants")]
    rid = payload.get("request_id")
    if rid is not None and not (isinstance(rid, str) and 0 < len(rid) <= 128):
        errors.append({"loc": "request_id", "msg": "text of 1-128 characters, or absent"})
    apps = payload.get("applicants")
    if not isinstance(apps, list) or not apps:
        return errors + [{"loc": "applicants", "msg": "required non-empty list"}]
    if len(apps) > max_applicants:
        return errors + [{"loc": "applicants", "msg": f"{len(apps)} applicants; at most {max_applicants} (D148)"}]
    for i, obj in enumerate(apps):
        errors += check_applicant(obj, i, schema, limits, audit_cfg)
    ids = [a[APPLICATION_KEY].get("SK_ID_CURR") for a in apps if isinstance(a, dict)
           and isinstance(a.get(APPLICATION_KEY), dict)]
    if len(ids) != len(set(ids)):
        errors.append({"loc": "applicants", "msg": "an applicant (SK_ID_CURR) appears twice"})
    return errors


def unavailable_applicants(applicants: list[dict]) -> list[int]:
    """SK_ID_CURR of the checked applicants whose bureau report the caller could not get (D283)."""
    return [a[APPLICATION_KEY]["SK_ID_CURR"] for a in applicants if a.get("bureau_status") == "unavailable"]


def to_tables(applicants: list[dict]) -> dict[str, list[dict]]:
    """Checked applicant objects -> one list of rows per source table (SK_ID_CURR filled in on child rows)."""
    out = {t: [] for t in TABLES}
    for a in applicants:
        sid = a[APPLICATION_KEY]["SK_ID_CURR"]
        out[APPLICATION].append(a[APPLICATION_KEY])
        for t in CHILD_TABLES:
            rows = a.get(t, [])
            out[t] += [r if t == "bureau_balance" else {**r, "SK_ID_CURR": sid} for r in rows]
    return out


def _jsonable(v):
    if v is None or v is pd.NA or (isinstance(v, (float, np.floating)) and math.isnan(v)):
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        return float(v)
    return v if isinstance(v, (str, int)) else str(v)


def rows_of(df: pd.DataFrame) -> list[dict]:
    """A table's rows as JSON-ready dicts: missing -> null, categories -> text, numbers -> Python numbers (a float32
    value becomes the same number as a float64)."""
    return [{k: _jsonable(v) for k, v in r.items()} for r in df.to_dict(orient="records")]


def from_tables(tables: dict[str, pd.DataFrame], ids=None) -> list[dict]:
    """Normalised tables (records.read_interim) -> applicant objects, in the order of `ids` (default: application
    rows). Missing values become null; float32 values become the exact same number in JSON."""
    app = tables[APPLICATION]
    ids = app["SK_ID_CURR"].tolist() if ids is None else [int(i) for i in ids]
    by_id = {t: dict(tuple(df.groupby("SK_ID_CURR", sort=False))) for t, df in tables.items()
             if t not in (APPLICATION, "bureau_balance") and len(df)}
    bb = tables["bureau_balance"]
    bb_by = dict(tuple(bb.groupby("SK_ID_BUREAU", sort=False))) if len(bb) else {}
    app_rows = dict(zip(app["SK_ID_CURR"].tolist(), rows_of(app), strict=True))
    out = []
    for i in ids:
        obj = {APPLICATION_KEY: app_rows[i]}
        for t in CHILD_TABLES:
            if t == "bureau_balance":
                bu = by_id.get("bureau", {}).get(i)
                parts = [bb_by[k] for k in ([] if bu is None else bu["SK_ID_BUREAU"].tolist()) if k in bb_by]
                obj[t] = rows_of(pd.concat(parts)) if parts else []
            else:
                df = by_id.get(t, {}).get(i)
                obj[t] = [] if df is None else rows_of(df)
        out.append(obj)
    return out


def no_duplicate_keys(pairs: list) -> dict:
    """`object_pairs_hook` for json.loads: a repeated key in any object is an error (D157), not "the last one wins"."""
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        dup = sorted({k for k in keys if keys.count(k) > 1})
        raise ValueError(f"repeated key(s) {dup}")
    return dict(pairs)


def canonical_hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
