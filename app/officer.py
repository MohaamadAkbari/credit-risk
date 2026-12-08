"""The loan-officer page (ADR 0013, D144; scope in docs/30_manager_review_step6.md).

    make officer                                 the page, against the service at http://127.0.0.1:8000
    CREDIT_RISK_URL=http://127.0.0.1:8080 make officer     another service (e.g. through the AWS tunnel)

The key comes from CREDIT_RISK_API_KEY in the terminal that starts the page; the page never asks for it or shows it.
All logic is in officer_core.py (tested); this file only draws.
"""
from __future__ import annotations

import os

import streamlit as st
from officer_core import (
    DEFAULT_URL,
    OUTCOMES,
    OfficerError,
    Service,
    applicant_from_records,
    examples,
    parse_upload,
    sample_ids,
    view,
)

AGE_BANDS = ["<25", "25-34", "35-44", "45-54", "55-64", "65+"]

st.set_page_config(page_title="Credit decision — loan officer", layout="centered")
st.title("Credit decision")
st.caption("Home Credit default-risk model, frozen Phase 7 policy. Demonstration on public Kaggle data; "
           "not a lending system.")


@st.cache_resource
def service(url: str) -> Service:
    return Service.connect(url)


@st.cache_data
def sample() -> list[int]:
    return sample_ids()


with st.sidebar:
    url = st.text_input("Service", os.environ.get("CREDIT_RISK_URL", DEFAULT_URL))
    try:
        svc = service(url)
        s = svc.status()
        st.success("Connected")
        st.caption(f"Model version: `{s['model_version']}`")
    except OfficerError as e:
        st.error(str(e))
        st.stop()

st.subheader("1. Applicant")
source = st.radio("From", ["Validation sample", "JSON file"], horizontal=True, label_visibility="collapsed")
applicant = None
try:
    if source == "Validation sample":
        ids = sample()
        ex = examples()
        if ex:
            st.caption("Examples from the last local API check — approved: "
                       + ", ".join(map(str, ex["approve"])) + "; declined: " + ", ".join(map(str, ex["decline"]))
                       + "; review: " + ", ".join(map(str, ex["review"])))
        chosen = st.selectbox("Applicant id (SK_ID_CURR)", ids, index=None, placeholder="Type or pick an id")
        if chosen is not None:
            applicant = applicant_from_records(int(chosen), set(ids))
    else:
        up = st.file_uploader("One applicant in the API's request format", type="json")
        if up is not None:
            applicant = parse_upload(up.getvalue())
except OfficerError as e:
    st.error(str(e))

if applicant is not None:
    app_row = applicant["application"]
    n = {k: len(v) for k, v in applicant.items() if isinstance(v, list)}
    st.caption(f"Applicant {app_row.get('SK_ID_CURR')}: credit {app_row.get('AMT_CREDIT')}, "
               f"annuity {app_row.get('AMT_ANNUITY')}; records: "
               + ", ".join(f"{k} {v}" for k, v in n.items()))
    with st.expander("Monitoring fields (optional)"):
        st.caption("Recorded for fairness monitoring only; never used in the decision (D137).")
        gender = st.selectbox("Gender", ["—", "F", "M"])
        band = st.selectbox("Age band", ["—", *AGE_BANDS])
    audit = {k: v for k, v in (("gender", gender), ("age_band", band)) if v != "—"}

    if st.button("Score", type="primary"):
        try:
            st.session_state["decision"] = view(svc.score(applicant, audit or None))
            st.session_state.pop("review_result", None)
        except OfficerError as e:
            st.error(str(e))

d = st.session_state.get("decision")
if d:
    st.subheader("2. Decision")
    c1, c2 = st.columns(2)
    c1.metric("Decision", d["decision"])
    c2.metric("Probability of default", d["pd"])
    st.write(d["route"])
    for w in d["warnings"]:
        st.warning(w)
    if d["reasons"]:
        st.markdown(f"**{d['heading']}**")
        st.markdown("\n".join(f"{i}. {r}" for i, r in enumerate(d["reasons"], 1)))
    st.caption(f"Decision id `{d['decision_id']}` · model `{d['model_version']}`")

    if d["needs_review"]:
        st.subheader("3. Review")
        done = st.session_state.get("review_result")
        if done:
            st.success(f"Recorded: {done['final_decision']}.")
            if done["notice_reasons"]:
                st.markdown("**Reasons for the applicant's notice**")
                st.markdown("\n".join(f"{i}. {r}" for i, r in enumerate(done["notice_reasons"], 1)))
        else:
            with st.form("review_form"):
                outcome = st.radio("Outcome", OUTCOMES, horizontal=True)
                reviewer = st.text_input("Reviewer id", help="A pseudonym, 1 to 64 characters; logged with the outcome.")
                if st.form_submit_button("Record the outcome"):
                    try:
                        st.session_state["review_result"] = svc.review(d["decision_id"], outcome, reviewer)
                        st.rerun()
                    except OfficerError as e:
                        st.error(str(e))
