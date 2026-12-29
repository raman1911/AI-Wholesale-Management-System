"""Keeps logged in sessions safe: idle timeout and account checks."""
import os
import time
import uuid

import streamlit as st

from database.security_db import add_history, session_state_of
from database.utils_db import DatabaseError

SESSION_MINUTES = int(os.getenv("SESSION_MINUTES") or 30)


def start_session(user):
    st.session_state.logged_in = True
    st.session_state.user = user
    st.session_state.last_seen = time.time()
    user["session_id"] = uuid.uuid4().hex
    context = getattr(st, "context", None)
    headers = getattr(context, "headers", None) or {}
    add_history(user["company_id"], user["user_id"], user["username"], "Login", user["session_id"],
                (headers.get("User-Agent") or "")[:200], getattr(context, "ip_address", None))
    st.rerun()


def end_session(message):
    st.session_state.clear()     # also empties any unsaved bill
    st.session_state.update(logged_in=False, user=None, page="login", session_message=message)
    st.rerun()


def check_session():
    """Runs before every page. Logs out sessions that are no longer allowed."""
    user = st.session_state.user
    if time.time() - st.session_state.get("last_seen", 0) > SESSION_MINUTES * 60:
        add_history(user["company_id"], user["user_id"], user["username"], "Session expired",
                    user.get("session_id"))
        end_session("Your session expired. Please log in again.")
    try:
        now = session_state_of(user["user_id"])
    except DatabaseError as error:
        st.error(str(error))
        st.stop()
    if (not now or now["is_active"] == 0 or now["company_active"] == 0
            or (now["session_version"] or 0) != (user.get("session_version") or 0)):
        end_session("You have been logged out. Please log in again.")
    st.session_state.last_seen = time.time()