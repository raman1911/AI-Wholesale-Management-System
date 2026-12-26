"""Employee access, edit history, own profile, password and company details."""
import json

import bcrypt

from .auth_db import hash_password
from .utils_db import _execute_commit, _fetch_all, _fetch_one

PROFILE = ["phone", "email", "address", "city", "state", "country", "emergency_contact"]
COMPANY = ["company_name", "owner_name", "business_type", "gst_number", "phone", "email",
           "address", "city", "state", "pincode"]


def setup_access():
    have = {r["Field"] for r in _fetch_all("SHOW COLUMNS FROM users")}
    for name, kind in (("state", "VARCHAR(50)"), ("country", "VARCHAR(50)"), ("permissions", "TEXT")):
        if name not in have:
            _execute_commit(f"ALTER TABLE users ADD COLUMN {name} {kind}")
    _execute_commit("""CREATE TABLE IF NOT EXISTS employee_log(
        log_id INT AUTO_INCREMENT PRIMARY KEY, company_id INT NOT NULL, user_id INT NOT NULL,
        changed_by VARCHAR(100), details TEXT, changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")


def get_user(user_id):
    """Fresh details of a user, or None if the account was deleted."""
    row = _fetch_one("""SELECT user_id, company_id, username, role, phone, email, address, city, state,
                        country, emergency_contact, permissions FROM users WHERE user_id=%s""", (user_id,))
    if row:
        row["permissions"] = json.loads(row["permissions"]) if row["permissions"] else None
    return row


def save_access(company_id, user_id, state, country, permissions):
    return _execute_commit("""UPDATE users SET state=%s, country=%s, permissions=%s
                              WHERE company_id=%s AND user_id=%s""",
                           (state, country, json.dumps(permissions), company_id, user_id))


def add_log(company_id, user_id, changed_by, details):
    return _execute_commit("INSERT INTO employee_log(company_id, user_id, changed_by, details) VALUES(%s,%s,%s,%s)",
                           (company_id, user_id, changed_by, details))


def get_log(company_id, user_id):
    return _fetch_all("""SELECT changed_at, changed_by, details FROM employee_log
                         WHERE company_id=%s AND user_id=%s ORDER BY log_id DESC""", (company_id, user_id))


def update_profile(user_id, data):
    changes = ", ".join(f"{c}=%s" for c in PROFILE)
    return _execute_commit(f"UPDATE users SET {changes} WHERE user_id=%s", (*[data[c] for c in PROFILE], user_id))


def check_password(user_id, password):
    row = _fetch_one("SELECT password FROM users WHERE user_id=%s", (user_id,))
    return bool(row and row["password"] and bcrypt.checkpw(password.encode(), row["password"].encode()))


def set_password(user_id, password):
    return _execute_commit("UPDATE users SET password=%s WHERE user_id=%s", (hash_password(password), user_id))


def update_company(company_id, data):
    changes = ", ".join(f"{c}=%s" for c in COMPANY)
    return _execute_commit(f"UPDATE company SET {changes} WHERE company_id=%s",
                           (*[data[c] or None for c in COMPANY], company_id))