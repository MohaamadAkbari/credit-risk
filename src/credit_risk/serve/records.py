"""An applicant's raw records -> the 158 stage C features, with the functions `make features` uses (ADR 0013, D134).

A request holds, per source table, the rows the lender has for one or more applicants at the moment of decision:

    application_train      the application form, one row per applicant (SK_ID_CURR)
    bureau                 credits at other lenders (SK_ID_CURR, SK_ID_BUREAU)
    bureau_balance         monthly status of those credits (SK_ID_BUREAU)
    previous_application   earlier applications to the lender (SK_ID_CURR)
    installments_payments  instalments of earlier loans (SK_ID_CURR)
    POS_CASH_balance       monthly snapshots of earlier POS / cash loans (SK_ID_CURR)
    credit_card_balance    monthly snapshots of earlier cards (SK_ID_CURR)

Every feature is an aggregate over one applicant's own rows, so building them for a single applicant gives exactly the
values of the full-table build (checked by `make serve-parity`, D135). Types follow the interim tables the training
features were built from (credit_risk.data.interim): IDs int32, numbers float32, text as categories (credit_risk.data.io).

    TABLES               table -> (key column, columns the features read)
    schema_from_contract the input schema (types and levels) from configs/data_contract.json, stored in the bundle
    normalise            one table's rows -> the training types, whatever the source (JSON, CSV, Parquet)
    check_keys           the key structure the feature functions rely on (refuses a request that breaks it)
    build_features       tables -> features, one row per applicant, in the manifest's order
    read_interim         the rows of some applicants from data/interim (batch scoring and the parity check)
    select               the rows of some applicants from tables already read (one request per applicant)
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from credit_risk.features import application, bureau, installments, monthly, previous
from credit_risk.features.build import STAGES, _tidy

IDS = ("SK_ID_CURR", "SK_ID_PREV", "SK_ID_BUREAU")
ID_MAX = 2**31 - 1                                 # int32, as in training (D157)
FLOAT32_MAX = float(np.finfo(np.float32).max)
APPLICATION = "application_train"


# The application-form columns of the stage A and stage B blocks, read ONCE from configs/feature_availability.csv (the
# leakage table) when this module is imported, never per request. `bundle.load` checks that they equal the columns of
# the bundle's schema.json, so a changed leakage table cannot change the served features silently.
APP_A = application.sources()[APPLICATION]
APP_B = application.bureau_sources()[APPLICATION]

TABLES: dict[str, tuple[str, list[str]]] = {
    APPLICATION: ("SK_ID_CURR", list(dict.fromkeys(APP_A + APP_B))),
    "bureau": ("SK_ID_CURR", bureau.SOURCES["bureau"]),
    "bureau_balance": ("SK_ID_BUREAU", bureau.SOURCES["bureau_balance"]),
    "previous_application": ("SK_ID_CURR", previous.SOURCES["previous_application"]),
    "installments_payments": ("SK_ID_CURR", installments.SOURCES["installments_payments"]),
    "POS_CASH_balance": ("SK_ID_CURR", monthly.POS_SOURCES["POS_CASH_balance"]),
    "credit_card_balance": ("SK_ID_CURR", monthly.CC_SOURCES["credit_card_balance"]),
}


def schema_from_contract(contract: dict) -> dict:
    """{table: {"key": ..., "columns": {column: {"type": "int"|"float"|"string", "levels": [...]?, "min", "max"}}}}
    for the columns the features read, from the recorded data release (configs/data_contract.json)."""
    out = {}
    for table, (key, cols) in TABLES.items():
        have = contract["tables"][table]["columns"]
        out[table] = {"key": key, "columns": {}}
        for c in cols:
            d = have[c]
            spec = {"type": d["type"]}
            if d["type"] == "string":
                spec["levels"] = list(d.get("levels", []))
            else:
                spec.update(min=d.get("min"), max=d.get("max"))
            out[table]["columns"][c] = spec
    return out


def normalise(table: str, rows: pd.DataFrame | list[dict] | None, schema: dict) -> pd.DataFrame:
    """The declared columns of one table in the training types: IDs int32, numbers float32, text categories.
    A missing column or an empty table becomes all-missing / zero rows (no rows = no records, D134)."""
    spec = schema[table]["columns"]
    df = rows if isinstance(rows, pd.DataFrame) else pd.DataFrame(list(rows or []))
    out = {}
    for c, s in spec.items():
        v = df[c] if c in df.columns else pd.Series([None] * len(df), index=df.index, dtype=object)
        if c in IDS:
            x = pd.to_numeric(v, errors="raise").to_numpy(dtype="float64", na_value=np.nan)
            with np.errstate(invalid="ignore"):
                if len(x) and (~np.isfinite(x) | (x < 1) | (x > ID_MAX) | (x != np.floor(x))).any():
                    raise ValueError(f"{table}.{c}: IDs must be integers from 1 to {ID_MAX} (D157)")
            out[c] = x.astype("int32")
        elif s["type"] in ("int", "float"):
            x = pd.to_numeric(v, errors="raise").to_numpy(dtype="float64", na_value=np.nan)
            with np.errstate(invalid="ignore"):
                if len(x) and (np.abs(x) > FLOAT32_MAX).any():         # infinity included; missing is allowed
                    raise ValueError(f"{table}.{c}: a number outside float32's range (D157)")
            out[c] = x.astype("float32")
        else:
            out[c] = v.astype(object).where(v.notna(), None).astype("string").astype("category")
    return pd.DataFrame(out, index=pd.RangeIndex(len(df)))


def out_of_contract(table: str, df: pd.DataFrame, schema: dict) -> pd.DataFrame:
    """Per applicant (SK_ID_CURR), the number of values outside what the recorded release held: an unseen category
    level, or a number below its minimum or above its maximum. Reported, never refused (D134)."""
    spec = schema[table]["columns"]
    bad = np.zeros(len(df), dtype=int)
    for c, s in spec.items():
        if c in IDS or c not in df:
            continue
        v = df[c]
        if s["type"] == "string":
            bad += (v.notna() & ~v.astype(object).isin(s["levels"])).to_numpy()
        else:
            x = v.to_numpy(dtype="float64")
            lo = -np.inf if s.get("min") is None else s["min"]
            hi = np.inf if s.get("max") is None else s["max"]
            with np.errstate(invalid="ignore"):
                bad += ((x < lo - 1e-6 * abs(lo)) | (x > hi + 1e-6 * abs(hi))).astype(int)
    return pd.DataFrame({"SK_ID_CURR": df["SK_ID_CURR"].to_numpy(), "out_of_contract": bad}) if "SK_ID_CURR" in df else \
        pd.DataFrame({"SK_ID_CURR": [], "out_of_contract": []})


MONTHLY = ("POS_CASH_balance", "credit_card_balance")


def check_keys(tables: dict[str, pd.DataFrame]) -> None:
    """The structure of the Kaggle tables that the feature functions take for granted, checked on every request
    (it holds in all of training: no loan or bureau credit belongs to two applicants, no loan has two rows for one
    month). Broken, a feature could depend on another applicant's rows or on row order (`monthly._latest`), so the
    request is refused rather than scored (ValueError)."""
    app = tables[APPLICATION]
    if app["SK_ID_CURR"].duplicated().any():
        raise ValueError("an applicant appears more than once in the application rows")
    if tables["bureau"]["SK_ID_BUREAU"].duplicated().any():
        raise ValueError("bureau: a bureau credit is listed twice (D157)")
    for table, key in [("bureau", "SK_ID_BUREAU"),
                       ("installments_payments", "SK_ID_PREV"), *[(t, "SK_ID_PREV") for t in MONTHLY]]:
        df = tables[table]
        if len(df) and (df.groupby(key, observed=True)["SK_ID_CURR"].nunique() > 1).any():
            raise ValueError(f"{table}: a {key} belongs to more than one applicant")
    for table in MONTHLY:
        if tables[table].duplicated(["SK_ID_PREV", "MONTHS_BALANCE"]).any():
            raise ValueError(f"{table}: a loan has two rows for the same month")


def build_features(tables: dict[str, pd.DataFrame], ids=None) -> pd.DataFrame:
    """The stage C features of the applicants in `ids` (default: every application row), from tables already in the
    training types (see `normalise`). Same functions, same order and same tidying as credit_risk.features.build."""
    check_keys(tables)
    app = tables[APPLICATION]
    idx = pd.Index(app["SK_ID_CURR"].to_numpy() if ids is None else np.asarray(ids), name="SK_ID_CURR")
    bu = tables["bureau"]
    keys = bureau.clean_bureau(bu)[["SK_ID_CURR", "SK_ID_BUREAU"]]
    raw = {
        "application": application.features(app[APP_A]),
        "application_bureau": application.bureau_features(app[APP_B]),
        "bureau": bureau.bureau_features(bu).join(bureau.balance_features(tables["bureau_balance"], keys), how="left"),
        "previous": previous.features(tables["previous_application"]),
        "installments": installments.features(tables["installments_payments"]),
        "pos": monthly.pos_features(tables["POS_CASH_balance"]),
        "credit_card": monthly.cc_features(tables["credit_card_balance"]),
    }
    blocks = {name: _tidy(raw[name], idx, name) for name in STAGES["C"]}
    blocks["bureau"] = bureau.add_no_record_flag(blocks["bureau"])
    return pd.concat([blocks[n] for n in STAGES["C"]], axis=1)


def read_table(folder: Path, name: str, cols: list[str], key: str, ids: list[int]) -> pd.DataFrame:
    """One table's rows whose `key` is in `ids`, from `name`.parquet, or else `name`.csv (read in chunks)."""
    folder = Path(folder)
    if (folder / f"{name}.parquet").exists():
        import pyarrow.parquet as pq
        return pq.read_table(folder / f"{name}.parquet", columns=cols, filters=[(key, "in", ids)]).to_pandas()
    if (folder / f"{name}.csv").exists():
        want = set(ids)
        parts = [c[c[key].isin(want)] for c in pd.read_csv(folder / f"{name}.csv", usecols=cols, chunksize=1_000_000,
                                                            low_memory=False)]
        return pd.concat(parts, ignore_index=True)[cols] if parts else pd.DataFrame(columns=cols)
    raise FileNotFoundError(f"neither {name}.parquet nor {name}.csv in {folder}")


def read_interim(interim: Path, ids, schema: dict, application_table: str = APPLICATION) -> dict[str, pd.DataFrame]:
    """The rows of the applicants `ids` in every source table of a folder in the Kaggle schema, normalised: data/interim
    (Parquet) or the raw Kaggle CSVs, which give the same values (interim only narrowed the types, as `normalise`
    does). `application_table="application_test"` reads Kaggle's unlabelled applications instead (D140)."""
    ids = [int(i) for i in ids]
    out = {}
    for table, (key, cols) in TABLES.items():
        if table == "bureau_balance":
            continue
        src = application_table if table == APPLICATION else table
        out[table] = normalise(table, read_table(interim, src, cols, key, ids), schema)
    bkeys = [int(k) for k in out["bureau"]["SK_ID_BUREAU"].unique()]
    bb = read_table(interim, "bureau_balance", TABLES["bureau_balance"][1], "SK_ID_BUREAU", bkeys) if bkeys else None
    out["bureau_balance"] = normalise("bureau_balance", bb, schema)
    return out


def select(tables: dict[str, pd.DataFrame], ids) -> dict[str, pd.DataFrame]:
    """The rows of the applicants `ids` only, as a request for them would carry them."""
    ids = set(int(i) for i in np.atleast_1d(ids))
    out = {}
    for table in TABLES:
        if table != "bureau_balance":
            df = tables[table]
            out[table] = df[df["SK_ID_CURR"].isin(ids)].reset_index(drop=True)
    bb = tables["bureau_balance"]
    out["bureau_balance"] = bb[bb["SK_ID_BUREAU"].isin(set(out["bureau"]["SK_ID_BUREAU"]))].reset_index(drop=True)
    return out


def contract_counts(tables: dict[str, pd.DataFrame], schema: dict) -> pd.Series:
    """Per applicant (SK_ID_CURR), the number of values outside the recorded release over all source tables (D134);
    bureau_balance rows count for the applicant of their bureau credit."""
    parts = []
    for table in TABLES:
        df = tables[table]
        if table == "bureau_balance":
            owners = tables["bureau"][["SK_ID_BUREAU", "SK_ID_CURR"]].drop_duplicates("SK_ID_BUREAU")
            df = df.merge(owners, on="SK_ID_BUREAU", how="inner")
        if len(df):
            parts.append(out_of_contract(table, df, schema))
    ids = tables[APPLICATION]["SK_ID_CURR"]
    if not parts:
        return pd.Series(0, index=ids, dtype=int)
    allp = pd.concat(parts)
    return allp.groupby("SK_ID_CURR")["out_of_contract"].sum().reindex(ids, fill_value=0).astype(int)


def out_of_contract_columns(tables: dict[str, pd.DataFrame], schema: dict) -> dict[str, int]:
    """How many values of each column fall outside the recorded release ("table.column" -> count; non-zero only)."""
    out = {}
    for table, df in tables.items():
        for c, spec in schema[table]["columns"].items():
            if c in IDS or c not in df or not len(df):
                continue
            v = df[c]
            if spec["type"] == "string":
                n = int((v.notna() & ~v.astype(object).isin(spec["levels"])).sum())
            else:
                x = v.to_numpy(dtype="float64")
                lo = -np.inf if spec.get("min") is None else spec["min"]
                hi = np.inf if spec.get("max") is None else spec["max"]
                with np.errstate(invalid="ignore"):
                    n = int(((x < lo - 1e-6 * abs(lo)) | (x > hi + 1e-6 * abs(hi))).sum())
            if n:
                out[f"{table}.{c}"] = n
    return out
