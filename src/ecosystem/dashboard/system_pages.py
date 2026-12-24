"""Pages shared by every agent: task history, approvals, settings and usage."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from ecosystem.dashboard import client as api


def tasks_page() -> None:
    st.title("Task history")
    found = api.get("/tasks")
    if not found:
        st.write("No tasks yet. Decision reports and lessons appear here.")
        return
    st.dataframe(pd.DataFrame([{
        "ID": t["id"], "Agent": t["agent"], "Type": t["kind"], "Title": t["title"], "Status": t["status"],
        "Created (UTC)": t["created_at"], "Finished (UTC)": t["finished_at"]} for t in found]), hide_index=True)
    task = st.selectbox("Inspect", found, index=None, format_func=lambda t: f"#{t['id']} {t['title']} ({t['status']})")
    if task:
        if task["error"]:
            st.error(task["error"])
        st.write("**Input**")
        st.json(task["input"], expanded=False)
        if task["result"] is not None:
            st.write("**Result**")
            st.json(task["result"], expanded=1)


def approvals_page() -> None:
    st.title("Pending approvals")
    st.caption("Agents may research and write on their own. Anything that spends money, deletes data or cannot "
               "be undone waits here for your decision.")
    if message := st.session_state.pop("flash", None):
        st.success(message)
    pending = api.get("/approvals", status="pending")
    if not pending:
        st.write("Nothing is waiting for approval.")
    for item in pending:
        with st.container(border=True):
            st.write(f"**{item['title']}**")
            st.caption(f"Requested {item['created_at']} UTC. Type: {item['kind']}.")
            st.json(item["details"], expanded=False)
            a, b, _ = st.columns([1, 1, 4])
            if a.button("Approve", key=f"approve_{item['id']}", type="primary"):
                api.post(f"/approvals/{item['id']}", {"approve": True})
                st.session_state["flash"] = f"Approved: {item['title']}"
                st.rerun()
            if b.button("Reject", key=f"reject_{item['id']}"):
                api.post(f"/approvals/{item['id']}", {"approve": False})
                st.session_state["flash"] = f"Rejected: {item['title']}"
                st.rerun()
    history = [a for a in api.get("/approvals") if a["status"] != "pending"]
    if history:
        st.subheader("History")
        st.dataframe(pd.DataFrame([{"Request": h["title"], "Decision": h["status"], "Decided (UTC)": h["decided_at"]}
                                   for h in history]), hide_index=True)


def settings_page() -> None:
    st.title("Settings and API usage")
    if message := st.session_state.pop("flash", None):
        st.success(message)
    status = api.get("/system/status")
    usage = api.get("/system/usage")
    budget = usage["budget"]

    st.subheader("Model access")
    by_login = status["backend"] == "claude_code"
    if status["model_problem"]:
        st.warning(status["model_problem"] + " Everything except reports and lessons works without it.")
    elif by_login:
        st.success(f"Reports and lessons run through Claude Code, signed in on a "
                   f"{status['claude_code_plan'] or 'unknown'} plan. They are not billed per call and count "
                   "against that plan's usage limits.")
    else:
        st.success("Reports and lessons run through the Anthropic API with your API key, billed per call.")
    st.caption('Switch between "claude_code" and "api" with the backend setting in config/models.toml, '
               "then restart the API.")
    st.dataframe(pd.DataFrame([{"Task": name, "Model": r["model"], "Effort": r["effort"]}
                               for name, r in status["routes"].items()]), hide_index=True)
    st.caption("Change models per task in config/models.toml.")

    st.subheader(f"API spending in {budget['month']}")
    if by_login:
        st.caption("The cap below applies only when the backend is set to the API. Calls through Claude Code "
                   "are logged with their token counts and a cost of $0.")
    a, b, c = st.columns(3)
    a.metric("Spent", f"${budget['spent_usd']:.2f}")
    b.metric("Cap", f"${budget['cap_usd']:.2f}")
    c.metric("Remaining", f"${budget['remaining_usd']:.2f}")
    if budget["cap_usd"]:
        st.progress(min(budget["spent_usd"] / budget["cap_usd"], 1.0))
    if budget["extra_approved_usd"]:
        st.caption(f"Includes a one-off ${budget['extra_approved_usd']:.2f} you approved for this month.")
    with st.form("budget"):
        cap = st.number_input("Standing monthly cap (USD)", 0.0, 1000.0, float(budget["base_cap_usd"]), step=1.0)
        if st.form_submit_button("Save cap"):
            api.put("/system/budget", {"monthly_budget_usd": cap})
            st.session_state["flash"] = f"Monthly cap set to ${cap:.2f}."
            st.rerun()
    st.caption("When a task would exceed the cap it is not sent; a top-up request appears under Pending approvals.")

    if usage["by_task"]:
        st.write("**This month by task**")
        st.dataframe(pd.DataFrame(usage["by_task"]), hide_index=True)
    if usage["recent"]:
        st.write("**Recent calls**")
        st.dataframe(pd.DataFrame(usage["recent"])[
            ["ts", "task", "backend", "model_served", "input_tokens", "output_tokens", "cost_usd", "duration_s", "stop_reason", "error"]
        ], hide_index=True)

    st.subheader("Storage")
    storage = status["storage"]
    a, b = st.columns(2)
    a.metric("Data stored", f"{storage['data_mb']} MB")
    b.metric("Free on this drive", f"{storage['disk_free_gb']} GB")
    st.caption(f"Database, logs and cached NAV history are in {storage['data_dir']}.")
