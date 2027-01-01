"""Login History page, for the Admin: one table, ten entries a page, newest first."""
import streamlit as st

from database.users_db import full_history
from utils.dashboard_charts import header

PER_PAGE = 10
WIDTHS = [0.6, 1.2, 1, 1.3, 1.5, 2, 1.3]     # Device is the widest
PAGE_KEY = "login_page"


def turn(step):
    st.session_state[PAGE_KEY] += step


def login_history_page(company_id):
    if st.session_state["user"]["role"] != "Admin":
        st.error("Only the Admin can see this page.")
        return
    header(company_id, "Login History", "")
    events = full_history(company_id)[::-1]      # newest first
    last = max(len(events) - 1, 0) // PER_PAGE
    page = max(0, min(st.session_state.get(PAGE_KEY, 0), last))
    st.session_state[PAGE_KEY] = page

    titles = ["No", "Date", "Time", "User", "Status", "Device", "IP"]
    for cell, title in zip(st.columns(WIDTHS), titles):
        cell.markdown(f"**{title}**")
    start = page * PER_PAGE
    for number, e in enumerate(events[start:start + PER_PAGE], start):
        when = e["created_at"]
        values = [len(events) - number, f"{when:%Y-%m-%d}" if when else "-", f"{when:%H:%M:%S}" if when else "-",
                  e["username"] or "-", e["event"], e["device"] or "-", e["ip"] or "-"]
        for cell, value in zip(st.columns(WIDTHS, vertical_alignment="center"), values):
            cell.write(str(value))
    if not events:
        st.info("No login history yet.")

    previous, _, following = st.columns([1, 5, 1])
    previous.button("⬅ Previous", on_click=turn, args=(-1,), disabled=page == 0, width="stretch")
    following.button("Next ➡", on_click=turn, args=(1,), disabled=page == last, width="stretch")