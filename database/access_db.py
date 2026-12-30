"""Employee access, edit history, own profile, password and company details."""
import json

import bcrypt

from .auth_db import hash_password
from .utils_db import _execute_commit, _fetch_all, _fetch_one, actor

PROFILE = ["phone", "alternate_number", "email", "address", "city", "state", "country",
           "emergency_name", "emergency_contact"]
COMPANY = ["company_name", "owner_name", "business_type", "gst_number", "phone", "email",
           "address", "city", "state", "pincode"]


def get_user(user_id):
    """Fresh details of a user, or None if the account was deleted."""
    row = _fetch_one("""SELECT user_id, company_id, username, role, phone, email, address, city, state,
                        country, emergency_contact, permissions, alternate_number,
                        emergency_name, is_active FROM users WHERE user_id=%s""", (user_id,))
    if row:
        row["permissions"] = json.loads(row["permissions"]) if row["permissions"] else None
    return row


def save_access(company_id, user_id, state, country, permissions):
    return _execute_commit("""UPDATE users SET state=%s, country=%s, permissions=%s, updated_by=%s
                              WHERE company_id=%s AND user_id=%s""",
                           (state, country, json.dumps(permissions), actor(), company_id, user_id))


def add_log(company_id, user_id, changed_by, details):
    return _execute_commit("INSERT INTO employee_logs(company_id, user_id, changed_by, details, created_by) VALUES(%s,%s,%s,%s,%s)",
                           (company_id, user_id, changed_by, details, actor()))


def get_log(company_id, user_id):
    return _fetch_all("""SELECT changed_at, changed_by, details FROM employee_logs
                         WHERE company_id=%s AND user_id=%s ORDER BY log_id DESC""", (company_id, user_id))


def update_profile(user_id, data):
    changes = ", ".join(f"{c}=%s" for c in PROFILE)
    return _execute_commit(f"UPDATE users SET {changes} WHERE user_id=%s", (*[data[c] for c in PROFILE], user_id))


def check_password(user_id, password):
    if len(password.encode()) > 72:
        return False

    row = _fetch_one("SELECT password FROM users WHERE user_id=%s", (user_id,))
    return bool(row and row["password"] and bcrypt.checkpw(password.encode(), row["password"].encode()))


def set_password(user_id, password):
    return _execute_commit("UPDATE users SET password=%s WHERE user_id=%s", (hash_password(password), user_id))


def update_company(company_id, data):
    changes = ", ".join(f"{c}=%s" for c in COMPANY)
    return _execute_commit(f"UPDATE companies SET {changes} WHERE company_id=%s",
                           (*[data[c] or None for c in COMPANY], company_id))


def update_company_fields(company_id, data):
    """Changes only the given columns of the user's own company."""
    data = {**{k: v or None for k, v in data.items()}, "updated_by": actor()}
    changes = ", ".join(f"{column}=%s" for column in data)
    return _execute_commit(f"UPDATE companies SET {changes} WHERE company_id=%s", (*data.values(), company_id))


def update_user_fields(company_id, user_id, data):
    data = {**{k: v or None for k, v in data.items()}, "updated_by": actor()}
    changes = ", ".join(f"{column}=%s" for column in data)
    return _execute_commit(f"UPDATE users SET {changes} WHERE company_id=%s AND user_id=%s",
                           (*data.values(), company_id, user_id))


def company_value_taken(company_id, column, value):
    if column not in ("company_name", "gst_number", "email", "login_email"):
        raise ValueError(column)
    return _fetch_one(f"SELECT 1 AS found FROM companies WHERE {column}=%s AND company_id<>%s",
                      (value, company_id)) is not None


def get_my_account(company_id, user_id):
    return _fetch_one("SELECT * FROM users WHERE user_id=%s AND company_id=%s", (user_id, company_id))


def user_login_email_taken(email, user_id):
    """Login emails must be unique across all companies, because they are used to sign in."""
    return _fetch_one("SELECT 1 AS found FROM users WHERE login_email=%s AND user_id<>%s",
                      (email, user_id)) is not None