"""Forgot password, password reset and email verification."""
import re

import streamlit as st

from authentication.session import start_session
from database.security_db import (change_unverified_email, email_code, find_contact, get_contact,
                                  mark_verified, reset_password, use_code)
from database.utils_db import DatabaseError
from utils.mailer import email_ready
from utils.validators import EMAIL, password_problem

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