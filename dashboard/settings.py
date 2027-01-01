import json
import logging
import streamlit as st
import re
from authentication.login import end_session
from database.users_db import ( add_log, check_password, set_employee_status, add_history, get_history, set_company_active, company_value_taken, get_my_account, set_password, update_company_fields, update_user_fields, user_login_email_taken, get_company_details, login_email_taken, username_taken, email_code, end_other_sessions, get_contact, owner_id, reset_password, use_code)
from database.core_db import DatabaseError
from utils.ui import can, card, set_timed_success
from utils.helpers import email_ready, EMAIL, MOBILE, password_problem, tax_id_problems
from services import company_backup as cb

log = logging.getLogger("backup")

@st.dialog("Login History", width="large")
def history_popup(user):
    try:
        rows = get_history(user["company_id"], None if user["role"] == "Admin" else user["user_id"])
    except DatabaseError as error:
        st.error(str(error))
        return
    if not rows:
        st.info("No login history yet.")
        return
    st.dataframe([{"Date and time": f"{r['created_at']:%d %b %Y, %H:%M}" if hasattr(r["created_at"], "strftime") else str(r["created_at"]), "Username": r["username"], "Event": r["event"]}
                  for r in rows], hide_index=True, use_container_width=True)

@st.dialog("Create Backup")
def backup_popup(user):
    if user["role"] != "Admin":
        st.error("Only the owner can create a backup.")
        return
    company_id = user["company_id"]
    st.write("Saves your company's data and attached files in one .zip file.")
    if st.button("Create backup now", type="primary", width="stretch"):
        try:
            path = cb.create(company_id)
            cb.prune(company_id, cb.settings(company_id)["keep_count"])
            st.session_state["backup_file"] = path
        except Exception:
            log.exception("Backup failed")
            st.error("The backup could not be created. See the terminal for details.")
    path = st.session_state.get("backup_file")
    if path and path.exists():
        st.success("Backup created. Download it and keep it somewhere safe.")
        st.download_button("⬇️ Download backup", path.read_bytes(), path.name, "application/zip",
                           on_click="ignore", width="stretch")
        st.caption("The file holds business data and password hashes. Do not share it or put it on GitHub.")

@st.dialog("Import Backup")
def import_popup(user):
    if user["role"] != "Admin":
        st.error("Only the owner can import a backup.")
        return
    company_id = user["company_id"]
    st.warning("Importing replaces your company's records with the backup. Anything added after that backup "
               "is removed. Create and download a backup of today's data first.")
    upload = st.file_uploader("Company backup (.zip)", ["zip"], key="import_file")
    if upload is None:
        return
    data = upload.getvalue()
    try:
        tables, attached = cb.read(data, company_id)
    except ValueError as error:
        st.error(str(error))
        return
    st.write(f"This backup has **{sum(len(t['rows']) for t in tables)}** records and "
             f"**{len(attached)}** attached file(s).")
    password = st.text_input("Owner password", type="password", key="import_password")
    word = st.text_input("Type RESTORE to confirm", key="import_word")
    if not st.button("Import backup", type="primary", width="stretch"):
        return
    if not password or word != "RESTORE":
        st.error("Enter the owner password and type RESTORE.")
        return
    try:
        if not password_ok(user["user_id"], password):
            st.error("Password is wrong. Nothing was changed.")
            return
        with st.spinner("Importing..."):
            cb.create(company_id)     # safety copy of today's data
            cb.restore(company_id, data)
    except (ValueError, DatabaseError) as error:
        st.error(str(error))
        return
    except Exception:
        log.exception("Import failed")
        st.error("The import failed. See the terminal for details.")
        return
    add_history(company_id, user["user_id"], user["username"], "Backup restored")
    end_session("Your data was restored. Please log in again.")

@st.dialog("Deactivate Account")
def deactivate_popup(user):
    if not can("Deactivate Account"):
        st.error("You are not allowed to deactivate an account.")
        return
    owner = user["role"] == "Admin"     # only the owner can deactivate the company
    if owner:
        st.warning("This deactivates the whole company. You and all employees are logged out. "
                   "No company or financial records are deleted. Only you can reactivate it, by logging in again.")
    else:
        st.warning("This disables only your own account and logs you out. No records are deleted. "
                   "Only the owner can enable it again.")
    reason = st.text_input("Reason", max_chars=200, key="deactivate_reason").strip()
    password = st.text_input("Your password", type="password", key="deactivate_password")
    agreed = st.checkbox("I understand what will happen", key="deactivate_agreed")
    label = "Deactivate company" if owner else "Deactivate my account"
    if not st.button(label, type="primary", width="stretch", disabled=not (agreed and reason and password)):
        return
    try:
        if not check_password(user["user_id"], password):
            st.error("Password is wrong.")
            return
        if owner:
            set_company_active(user["company_id"], False)
        elif not set_employee_status(user["company_id"], user["user_id"], False):
            st.error("Could not deactivate the account.")
            return
    except DatabaseError as error:
        st.error(str(error))
        return
    event = "Company deactivated" if owner else "Account deactivated"
    add_history(user["company_id"], user["user_id"], user["username"], event)
    add_log(user["company_id"], user["user_id"], user["username"],
            json.dumps([[event, "Active", f"Inactive: {reason}"]]))
    end_session("The company account is now deactivated." if owner else "Your account is now deactivated.")

PASSWORD_TRIES = 5

COMPANY_INFO = {"company_name": "Company / Business Name", "business_type": "Business Type", "industry": "Industry", "gst_status": "GST Registration Status", "gst_number": "GSTIN", "pan_number": "PAN Number", "email": "Business Email", "phone": "Business Phone"}
ADDRESS = {"address": "Address", "city": "City", "state": "State", "pincode": "PIN Code", "country": "Country"}
ADMIN = {"owner_name": "Owner Full Name", "owner_mobile": "Mobile Number", "designation": "Designation", "owner_email": "Personal Email"}

def fields(values, labels, editable, prefix):
    """Draws the boxes in two columns and returns only the editable values."""
    columns = st.columns(2)
    data = {}
    for n, (name, label) in enumerate(labels.items()):
        value = columns[n % 2].text_input(label, str(values.get(name) or ""), key=f"{prefix}_{name}",
                                          disabled=name not in editable).strip()
        if name in editable:
            data[name] = value
    return data

ADD_ONCE = {"business_type": ("Business Type", 100), "industry": ("Industry", 50), "gst_status": ("GST Registration Status", 20), "gst_number": ("GSTIN", 15), "pan_number": ("PAN Number", 10), "owner_name": ("Owner Full Name", 100), "designation": ("Designation", 50)}

def empty_fields(company, labels):
    return tuple(name for name in labels if name in ADD_ONCE and not str(company.get(name) or "").strip())

def added_problems(company, added):
    errors = [f"{ADD_ONCE[n][0]} can have up to {ADD_ONCE[n][1]} characters."
              for n, value in added.items() if len(value) > ADD_ONCE[n][1]]
    if {"gst_status", "gst_number", "pan_number"} & set(added):
        ids = {n: added.get(n) or company.get(n) or "" for n in ("gst_status", "gst_number", "pan_number")}
        errors += tax_id_problems(ids["gst_status"], ids["gst_number"], ids["pan_number"])
    return errors

def show_errors(errors):
    for error in errors:
        st.error(error)
    return not errors

def saved(message):
    set_timed_success(st, "settings", message)

def password_ok(user_id, password):
    if check_password(user_id, password):
        st.session_state.pop("password_fails", None)
        return True
    fails = st.session_state.get("password_fails", 0) + 1
    st.session_state.password_fails = fails
    if fails >= PASSWORD_TRIES:
        end_session("Too many wrong passwords. Please log in again.")
    return False

@st.dialog("Company Settings", width="large")
def company_popup(user):
    if not can("Company Settings"):
        st.error("You are not allowed to change company settings.")
        return
    try:
        company_settings(user)
    except DatabaseError as error:
        st.error(str(error))

def company_settings(user):
    company = get_company_details(user["company_id"]) or {}
    if not company:
        st.error("Could not load the company details.")
        return
    owner = user["role"] == "Admin"
    missing = empty_fields(company, {**COMPANY_INFO, **(ADMIN if owner else {})})
    if missing:
        st.info("Empty details can be added once. They are locked after you save them.")
    with card("🏢 Company information"):
        data = fields(company, COMPANY_INFO, ("company_name", "email", "phone", *missing), "company")
    with card("📍 Business address"):
        data.update(fields(company, ADDRESS, ADDRESS, "address"))
    admin = {}
    if owner:     # administrator details are the owner's personal information
        with card("👤 Administration"):
            admin = fields(company, ADMIN, ("owner_mobile", "owner_email", *missing), "admin")
    with card("🔒 Confirm changes"):
        secret = st.text_input("Owner password", type="password", key="company_secret",
                               help="Changes are saved only after the owner's password is confirmed.")
        clicked = st.button("Save changes", type="primary", width="stretch")
    if not clicked:
        return

    changes = {**data, **admin}
    for name in ("gst_number", "pan_number"):
        if name in changes:
            changes[name] = changes[name].upper()
    added = {name: changes[name] for name in missing if changes.get(name)}
    for name in missing:       # still empty: leave the column as it is
        if not changes.get(name):
            changes.pop(name, None)

    errors = added_problems(company, added)
    if added.get("gst_number") and company_value_taken(user["company_id"], "gst_number", added["gst_number"]):
        errors.append("This GSTIN is already registered.")
    if not all(data[name] for name in ("company_name", "address", "city", "state")):
        errors.append("Company name, address, city and state are required.")
    if not re.fullmatch(EMAIL, data["email"]):
        errors.append("Enter a valid business email.")
    if not re.fullmatch(MOBILE, data["phone"]):
        errors.append("Enter a valid 10-digit business phone.")
    if not re.fullmatch(r"\d{6}", data["pincode"]):
        errors.append("PIN Code must be 6 digits.")
    if any(len(data[name]) > 100 for name in ("company_name", "email")):
        errors.append("Company name and email can have up to 100 characters.")
    if any(len(data[name]) > 50 for name in ("city", "state", "country")):
        errors.append("City, state and country can have up to 50 characters.")
    if owner and not re.fullmatch(MOBILE, admin["owner_mobile"]):
        errors.append("Enter a valid 10-digit owner mobile number.")
    if owner and not re.fullmatch(EMAIL, admin["owner_email"]):
        errors.append("Enter a valid personal email.")
    for column in ("company_name", "email"):
        if company_value_taken(user["company_id"], column, data[column]):
            errors.append(f"This {COMPANY_INFO[column].lower()} is already registered.")
    if not secret:
        errors.append("Enter the owner password to save your changes.")
    if not show_errors(errors):
        return
    if not password_ok(owner_id(user["company_id"]), secret):
        st.error("The owner password is not correct. Nothing was saved.")
    elif update_company_fields(user["company_id"], changes):
        add_history(user["company_id"], user["user_id"], user["username"], "Company settings changed")
        saved("Company settings saved.")
    else:
        st.error("Could not save. Please try again.")

@st.dialog("Login Settings")
def login_popup(user):
    try:
        login_settings(user)
    except DatabaseError as error:
        st.error(str(error))

def login_settings(user):
    owner = user["role"] == "Admin"
    record = (get_company_details(user["company_id"]) if owner
              else get_my_account(user["company_id"], user["user_id"]))
    if not record:
        st.error("Could not load your login details.")
        return
    old_email = record.get("login_email") or ""
    with card("👤 Login details"):
        with st.form("login_details", border=False):
            username = st.text_input("Username", user["username"], max_chars=50, key="login_username").strip()
            email = st.text_input("Email", old_email, max_chars=100, key="login_email").strip()
            secret = st.text_input("Current password (to confirm a change)", type="password", key="login_secret")
            clicked = st.form_submit_button("Save changes", type="primary", width="stretch")
        if clicked:
            if username == user["username"] and email == old_email:
                st.info("Nothing has changed.")
            elif not secret:
                st.error("Enter your current password to save the change.")
            else:
                save_login(user, username, email, secret, old_email)
    with card("🔒 Security"):
        if st.button("🔑 Change password", width="stretch"):
            # one popup cannot open inside another, so the dashboard opens it on the next run
            st.session_state.open_password = True
            st.session_state.pw_view = "change"
            st.rerun()
        if st.button("Sign out other devices", width="stretch"):
            user["session_version"] = end_other_sessions(user["user_id"])
            add_history(user["company_id"], user["user_id"], user["username"], "Signed out other devices")
            st.success("Other devices have been signed out.")

def save_login(user, username, email, secret, old_email):
    owner = user["role"] == "Admin"
    errors = []
    if username != user["username"]:
        if not re.fullmatch(r"\w{3,50}", username):
            errors.append("Username needs 3 or more letters, digits or _, with no spaces.")
        elif username_taken(username, user["user_id"]):
            errors.append("This username is already taken. Please choose another.")
    if email == old_email:
        pass
    elif not re.fullmatch(EMAIL, email):
        errors.append("Enter a valid email address.")
    elif (company_value_taken(user["company_id"], "login_email", email)
          or user_login_email_taken(email, user["user_id"])) if owner else login_email_taken(email, user["user_id"]):
        errors.append("This email is already used by another account.")
    if not show_errors(errors):
        return
    if not password_ok(user["user_id"], secret):
        st.error("The current password is not correct. Nothing was saved.")
        return
    data = {"username": username} if owner else {"username": username, "login_email": email}
    done = update_user_fields(user["company_id"], user["user_id"], data)
    if done and owner:
        done = update_company_fields(user["company_id"], {"login_email": email})
    if not done:
        st.error("Could not save. Please try again.")
        return
    add_history(user["company_id"], user["user_id"], username, "Login details changed")
    saved("Login details saved.")

def show_view(view):
    st.session_state.pw_view = view

@st.dialog("Change Password")
def password_popup(user):
    try:
        if st.session_state.get("pw_view") == "forgot":
            forgot_password(user)
        else:
            change_form(user)
    except DatabaseError as error:
        st.error(str(error))

def change_form(user):
    old = st.text_input("Old password", type="password", key="pw_old")
    new = st.text_input("New password", type="password", key="pw_new",
                        help="6 or more characters, with a letter and a number")
    again = st.text_input("Confirm new password", type="password", key="pw_again")
    if st.button("Change password", type="primary", width="stretch"):
        change_password(user, old, new, again)
    st.button("Forgot password?", type="tertiary", on_click=show_view, args=("forgot",))

def new_password_problem(new, again):
    if not new or not again:
        return "Please enter the new password in both boxes."
    if password_problem(new):
        return password_problem(new)
    if new != again:
        return "The new password and confirm password do not match. Please type them again."
    return None

def change_password(user, old, new, again):
    if not old:
        st.error("Please enter your old password.")
    elif not password_ok(user["user_id"], old):
        st.error("Your old password is not correct, so the password was not changed. "
                 "Try again, or use 'Forgot password?'.")
    elif new_password_problem(new, again):
        st.error(new_password_problem(new, again))
    elif new == old:
        st.error("The new password must be different from the old one.")
    elif not set_password(user["user_id"], new):
        st.error("Could not change the password. Please try again.")
    else:
        if user["role"] != "Admin":
            add_log(user["company_id"], user["user_id"], user["username"],
                    json.dumps([["Password", "-", "Changed"]]))
        add_history(user["company_id"], user["user_id"], user["username"], "Password changed")
        saved("Password changed.")

def forgot_password(user):
    st.button("← Back", type="tertiary", on_click=show_view, args=("change",))
    contact = get_contact(user["user_id"])
    if not email_ready() or not contact or not contact["email"]:
        st.info("Password reset by email is not available yet. Please contact your company owner "
                "or the administrator.")
        return
    name, _, domain = contact["email"].partition("@")
    st.write(f"We will email a 6-digit code to **{name[:2]}•••@{domain}**.")
    if st.button("Send code", width="stretch"):
        sent = email_code(contact, "reset")
        if sent:
            st.success("Code sent. Check your inbox and spam folder.")
        elif sent is None:
            st.info("A code was sent recently. Please wait a minute before asking again.")
        else:
            st.error("We could not send the email. Check your internet connection and try again.")
    code = st.text_input("6-digit code", max_chars=6, key="pw_code").strip()
    new = st.text_input("New password", type="password", key="pw_reset_new",
                        help="6 or more characters, with a letter and a number")
    again = st.text_input("Confirm new password", type="password", key="pw_reset_again")
    if not st.button("Reset password", type="primary", width="stretch"):
        return
    if new_password_problem(new, again):
        st.error(new_password_problem(new, again))
    elif not use_code(user["user_id"], "reset", code):
        st.error("That code is wrong or has expired. Check it, or send a new code.")
    else:
        reset_password(contact, new)
        end_session("Password changed. Log in with your new password.")