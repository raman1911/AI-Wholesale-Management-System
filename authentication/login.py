"""Login."""
import os
import time
import uuid
import streamlit as st
import re
from database.users_db import (
    add_history,
    session_state_of,
    change_unverified_email,
    email_code,
    find_contact,
    get_contact,
    mark_verified,
    reset_password,
    use_code,
    CompanyInactive,
    login_user,
    set_company_active)
from database.core_db import DatabaseError
from utils.helpers import email_ready, EMAIL, password_problem


# ========== session ==========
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


# ========== recovery ==========
SENT = "If an account matches, a code has been sent to its email. Check your spam folder too."


def go_to_login(message=None):
    for key in ("reset_name", "pending_user"):
        st.session_state.pop(key, None)
    st.session_state.page = "login"
    if message:
        st.session_state.registered_message = message
    st.rerun()


def forgot_password_page():
    _, middle, _ = st.columns([1, 2, 1])
    with middle:
        st.subheader("🔑 Reset Password")
        try:
            if not email_ready():
                st.info("Password reset by email is not available yet. Please contact your company owner "
                        "or the administrator.")
            elif "reset_name" not in st.session_state:
                ask_for_code()
            else:
                enter_new_password()
        except DatabaseError as error:
            st.error(str(error))
        if st.button("Back to Login"):
            go_to_login()


def ask_for_code():
    with st.form("forgot_form"):
        name = st.text_input("Username or login email").strip()
        submitted = st.form_submit_button("Send code", type="primary", use_container_width=True)
    if not submitted:
        return
    if not name:
        st.warning("Please enter your username or login email.")
        return
    user = find_contact(name)
    if user and user["email"]:
        email_code(user, "reset", background=True)
    st.session_state.reset_name = name
    st.rerun()


def enter_new_password():
    st.info(SENT)
    with st.form("reset_form"):
        code = st.text_input("6-digit code", max_chars=6).strip()
        password = st.text_input("New password", type="password",
                                 help="6 or more characters, with a letter and a number")
        again = st.text_input("Confirm new password", type="password")
        submitted = st.form_submit_button("Change password", type="primary", use_container_width=True)
    if st.button("Send a new code"):
        user = find_contact(st.session_state.reset_name)
        if user and user["email"]:
            email_code(user, "reset", background=True)
        st.info("If it has been a minute since the last code, a new one is on the way.")
    if not submitted:
        return
    problem = password_problem(password)
    if problem:
        st.error(problem)
    elif password != again:
        st.error("Passwords do not match.")
    else:
        user = find_contact(st.session_state.reset_name)
        if not user or not use_code(user["user_id"], "reset", code):
            st.error("The code is wrong or has expired. Check it, or ask for a new code.")
            return
        reset_password(user, password)
        go_to_login("Password changed. Log in with your new password.")


def verify_email_page():
    _, middle, _ = st.columns([1, 2, 1])
    with middle:
        st.subheader("📧 Verify your email")
        try:
            pending = st.session_state.get("pending_user")
            user = get_contact(pending["user_id"]) if pending else None
            if not user:
                go_to_login()
            verify_form(user, pending)
        except DatabaseError as error:
            st.error(str(error))
        if st.button("Back to Login"):
            go_to_login()


def send_verification(user):
    sent = email_code(user, "verify")
    if sent:
        st.success(f"A code has been sent to {user['email']}.")
    elif sent is None:
        st.info("A code was sent recently. Check your inbox, or wait a little before asking again.")
    else:
        st.error("We could not send the email. Check the address and your internet connection, then try again.")


def verify_form(user, pending):
    st.write(f"Your email: **{user['email'] or 'not set'}**")
    if st.button("Send code", disabled=not user["email"]):
        send_verification(user)
    with st.form("verify_form"):
        code = st.text_input("6-digit code", max_chars=6).strip()
        submitted = st.form_submit_button("Verify", type="primary", use_container_width=True)
    if submitted:
        if use_code(user["user_id"], "verify", code):
            mark_verified(user["user_id"])
            st.session_state.pop("pending_user")
            st.session_state.page = "login"
            start_session(pending)
        st.error("The code is wrong or has expired. Check it, or send a new code.")
    with st.expander("Wrong email address?"):
        email = st.text_input("Correct email", max_chars=100).strip()
        if st.button("Change email"):
            if not re.fullmatch(EMAIL, email):
                st.error("Enter a valid email address.")
            elif not change_unverified_email(user, email):
                st.error("This email is already used by another account.")
            else:
                st.rerun()


# ========== login ==========
def wait_text(seconds):
    return f"{seconds} seconds" if seconds <= 60 else f"{(seconds + 59) // 60} minutes"


def login_page():
    left, middle, right = st.columns([1, 2, 1])
    with middle:
        st.subheader("🔐 Login")

        if "session_message" in st.session_state:
            st.warning(st.session_state.pop("session_message"))
        if "registered_message" in st.session_state:
            st.success(st.session_state.pop("registered_message"))

        with st.form("login_form"):
            username = st.text_input("Username or login email", max_chars=100).strip()
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Login", type="primary", use_container_width=True)

        if submitted:
            st.session_state.pop("reactivate", None)
            if not username:
                st.warning("Please enter your username or login email.")
            elif not password:
                st.warning("Please enter your password.")
            else:
                check_login(username, password)

        if "reactivate" in st.session_state:
            reactivate_box()

        if st.button("Forgot password?"):
            st.session_state.page = "forgot"
            st.rerun()


def check_login(username, password):
    try:
        with st.spinner("Signing in..."):
            user, attempts_left, wait = login_user(username, password)
    except CompanyInactive as error:
        if error.owner:
            st.session_state.reactivate = error.owner
        else:
            st.error(str(error))
        return
    except PermissionError as error:
        st.error(str(error))
        return
    except ConnectionError:
        st.error("Cannot reach the database right now. Please try again later.")
        return

    if user:
        sign_in(user)
    elif wait > 0:
        st.error(f"Too many attempts. Try again in {wait_text(wait)}.")
    else:
        word = "attempt" if attempts_left == 1 else "attempts"
        st.error(f"Invalid username or password. {attempts_left} {word} left.")


def sign_in(user):
    """New accounts verify their email first, when email sending is set up."""
    if user.pop("email_verified", None) == 0 and email_ready():
        st.session_state.pending_user = user
        st.session_state.page = "verify"
        st.rerun()
    start_session(user)


def reactivate_box():
    user = st.session_state.reactivate
    st.warning("This company account is deactivated.")
    if st.button("Reactivate and log in", type="primary"):
        try:
            set_company_active(user["company_id"], True)
        except DatabaseError as error:
            st.error(str(error))
            return
        add_history(user["company_id"], user["user_id"], user["username"], "Company reactivated")
        st.session_state.pop("reactivate")
        sign_in(user)