"""Login History page, for the Admin."""
from datetime import date, timedelta

import pandas as pd
import streamlit as st
from utils.lists import list_controls

from database.security_db import full_history
from utils.dashboard_charts import header, kpi_cards
from utils.login_report import sessions, suspicious


def show(rows, name):
    if not rows:
        st.info("Nothing to show for these filters.")
        return
    frame = pd.DataFrame(rows)
    order, _, _ = list_controls(frame, f"login_{name}", name, f"Login history: {name}", search=True)
    if order:
        st.dataframe(frame.iloc[order], hide_index=True, width="stretch")


def login_history_page(company_id):
    if st.session_state["user"]["role"] != "Admin":
        st.error("Only the Admin can see this page.")
        return
    header(company_id, "Login History", "Sign-ins, sessions, failed attempts and lockouts.")
    events = full_history(company_id)
    a, b = st.columns(2)
    who = a.selectbox("User", ["All", *sorted({e["username"] or "" for e in events})])
    period = b.date_input("Between", (date.today() - timedelta(days=30), date.today()))
    if len(period) != 2:
        return

    def keep(day, name):
        return period[0] <= day.date() <= period[1] and who in ("All", name)

    shown = [e for e in events if e["created_at"] and keep(e["created_at"], e["username"])]
    alerts = [r for r in suspicious(events) if keep(r["Time"], r["User"])]
    failed = [e for e in shown if e["event"] in ("Wrong password", "Account locked")]
    locks = [e for e in shown if e["event"] == "Account locked"]
    kpi_cards([("Logins", sum(e["event"] == "Login" for e in shown)), ("Failed attempts", len(failed)),
               ("Lockouts", len(locks)), ("Suspicious", len(alerts))])

    def activity(rows):
        return [{"Time": e["created_at"], "User": e["username"], "Status": e["event"],
                 "Device": e["device"] or "", "IP": e["ip"] or ""} for e in reversed(rows)]

    tabs = st.tabs(["Sessions", "Activity", "Failed attempts", "Lockouts", "Suspicious"])
    with tabs[0]:
        show([s for s in reversed(sessions(events)) if keep(s["Login"], s["User"])], "sessions")
    for tab, rows, name in ((tabs[1], shown, "activity"), (tabs[2], failed, "failed"), (tabs[3], locks, "lockouts")):
        with tab:
            show(activity(rows), name)
    with tabs[4]:
        show(alerts[::-1], "suspicious_logins")