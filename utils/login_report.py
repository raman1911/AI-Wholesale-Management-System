<<<<<<< HEAD
"""Login History page, for the Admin."""
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from database.security_db import full_history
from utils.dashboard_charts import header, kpi_cards
from utils.login_report import sessions, suspicious


def show(rows, name):
    if not rows:
        st.info("Nothing to show for these filters.")
        return
    frame = pd.DataFrame(rows)
    st.dataframe(frame, hide_index=True, width="stretch")
    st.download_button("Download CSV", frame.to_csv(index=False).encode("utf-8-sig"),
                       f"{name}.csv", "text/csv", key=f"csv_{name}")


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
=======
"""Builds sessions and suspicious sign-ins from the login history rows (oldest first)."""

FAILED_LIMIT = 3     # this many wrong passwords in a row, then a login, is flagged
ENDINGS = ("Logout", "Session expired")


def sessions(events):
    """One row for every login, with how and when it ended (if that was recorded)."""
    endings = {e["session_id"]: e for e in events if e["event"] in ENDINGS and e["session_id"]}
    rows = []
    for e in events:
        if e["event"] != "Login" or not e["created_at"]:
            continue
        end = endings.get(e["session_id"]) if e["session_id"] else None
        ended_at = end["created_at"] if end else None
        rows.append({"User": e["username"] or "", "Login": e["created_at"], "Logout": ended_at,
                     "Minutes": round((ended_at - e["created_at"]).total_seconds() / 60, 1) if ended_at else None,
                     "Ended by": end["event"] if end else "Not recorded",
                     "Device": e["device"] or "", "IP": e["ip"] or ""})
    return rows


def suspicious(events):
    """Lockouts, logins after repeated wrong passwords, and logins from a new device or IP."""
    failed, devices, addresses, rows = {}, {}, {}, []
    for e in events:
        user, event = e["user_id"], e["event"]
        reasons = []
        if event == "Wrong password":
            failed[user] = failed.get(user, 0) + 1
        elif event == "Account locked":
            failed[user] = failed.get(user, 0) + 1
            reasons.append("Account locked after wrong passwords")
        elif event == "Password reset":
            failed[user] = 0
        elif event == "Login":
            if failed.get(user, 0) >= FAILED_LIMIT:
                reasons.append(f"Login after {failed[user]} failed attempts")
            failed[user] = 0
            for key, seen, label in (("device", devices, "device"), ("ip", addresses, "IP address")):
                value = e[key]
                if not value:
                    continue
                known = seen.setdefault(user, set())
                if known and value not in known:     # the first one seen is not "new"
                    reasons.append(f"New {label}")
                known.add(value)
        if reasons and e["created_at"]:
            rows.append({"Time": e["created_at"], "User": e["username"] or "", "Reason": ", ".join(reasons),
                         "Device": e["device"] or "", "IP": e["ip"] or ""})
    return rows
>>>>>>> 0a018e5 (fix error)
