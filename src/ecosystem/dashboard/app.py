"""Dashboard entry point. Run with: uv run streamlit run src/ecosystem/dashboard/app.py"""

from __future__ import annotations

import streamlit as st

from ecosystem.dashboard import finance_pages as fin
from ecosystem.dashboard import system_pages as system
from ecosystem.dashboard.client import ApiError

st.set_page_config(page_title="Personal AI Ecosystem", layout="wide")

navigation = st.navigation({
    "Financial Research Lab": [
        st.Page(fin.health_page, title="Financial health", url_path="health", default=True),
        st.Page(fin.profile_page, title="Profile and budget", url_path="profile"),
        st.Page(fin.risk_page, title="Risk profile", url_path="risk"),
        st.Page(fin.instruments_page, title="Instruments", url_path="instruments"),
        st.Page(fin.funds_page, title="Mutual funds", url_path="funds"),
        st.Page(fin.stocks_page, title="Stocks", url_path="stocks"),
        st.Page(fin.decisions_page, title="Investment decisions", url_path="decisions"),
        st.Page(fin.learn_page, title="Learn", url_path="learn"),
    ],
    "System": [
        st.Page(system.tasks_page, title="Task history", url_path="tasks"),
        st.Page(system.approvals_page, title="Pending approvals", url_path="approvals"),
        st.Page(system.settings_page, title="Settings and API usage", url_path="settings"),
    ],
})

try:
    navigation.run()
except ApiError as e:
    st.error(str(e))
