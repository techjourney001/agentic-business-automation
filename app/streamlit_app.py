"""Streamlit demo.  Run:  streamlit run app/streamlit_app.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from src import config  # noqa: E402
from src.agents import make_context  # noqa: E402
from src.graph import build_graph, outcome, run_task  # noqa: E402

st.set_page_config(page_title="Agentic Business Automation", layout="wide")


@st.cache_resource
def load():
    ctx = make_context()
    return ctx, build_graph(ctx)


ctx, graph = load()
st.title("Agentic Business Automation")
st.caption(f"LLM provider: **{config.provider()}** · model: **{config.model_name()}** · "
           "every external action needs human approval")

tab_run, tab_approve, tab_audit = st.tabs(["Run a task", "Approvals", "Audit log"])

with tab_run:
    samples = sorted((ROOT / "data" / "inputs").glob("*/*.txt"))
    choice = st.selectbox("Load a sample", ["(type your own)"] + [str(p.relative_to(ROOT)) for p in samples])
    default = "" if choice == "(type your own)" else (ROOT / choice).read_text(encoding="utf-8")
    text = st.text_area("Document or message", default, height=260)
    if st.button("Run agents", type="primary", disabled=not text.strip()):
        with st.spinner("Agents working..."):
            st.session_state["last"] = run_task(graph, ctx, text)
    state = st.session_state.get("last")
    if state:
        label = outcome(state)
        colour = {"awaiting_approval": "blue", "flagged": "orange", "rejected": "red",
                  "escalated": "violet", "error": "red"}.get(state["status"], "gray")
        st.markdown(f"### Outcome: :{colour}[{label}]")
        st.write("**Steps:** " + " → ".join(state["steps"]))
        left, right = st.columns(2)
        with left:
            if state.get("extracted"):
                st.subheader("Extracted data")
                st.json(state["extracted"])
            if state.get("triage"):
                st.subheader("Triage")
                st.json(state["triage"])
        with right:
            if state.get("checks"):
                st.subheader("Checks")
                st.dataframe(pd.DataFrame(state["checks"]), hide_index=True, width="stretch")
            if state.get("retrieved"):
                st.subheader("Retrieved policy sections")
                st.dataframe(pd.DataFrame(state["retrieved"])[["source", "score"]], hide_index=True)
            if state.get("draft"):
                st.subheader("Draft reply")
                st.info(state["draft"]["reply"])
                st.caption("Sources: " + ", ".join(state["draft"]["sources"]))
        if state.get("approval_id"):
            st.warning(f"Waiting for human approval ({state['approval_id']}): {state['action']['summary']}. "
                       "Open the Approvals tab.")

with tab_approve:
    pending = ctx.approvals.list()
    if not pending:
        st.write("No pending approvals.")
    for a in pending:
        with st.container(border=True):
            st.write(f"**{a['action_type']}** · {a['summary']}")
            st.json(a["payload"], expanded=False)
            c1, c2, _ = st.columns([1, 1, 6])
            if c1.button("Approve", key=f"ok_{a['approval_id']}"):
                ctx.approvals.decide(a["approval_id"], True, "streamlit-user", ctx.systems, ctx.audit)
                st.rerun()
            if c2.button("Reject", key=f"no_{a['approval_id']}"):
                ctx.approvals.decide(a["approval_id"], False, "streamlit-user", ctx.systems, ctx.audit)
                st.rerun()
    st.subheader("Executed external actions")
    st.json(ctx.systems.executed_actions())

with tab_audit:
    rows = ctx.audit.read()
    if rows:
        df = pd.DataFrame(rows)
        df["detail"] = df["detail"].astype(str).str[:160]
        st.dataframe(df.iloc[::-1], hide_index=True, width="stretch")
    else:
        st.write("No runs yet.")
