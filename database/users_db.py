"""users_db: auth_db, access_db, security_db, history_db in one file."""
import bcrypt
import hashlib
import json
import mysql.connector
import secrets
import threading
import time
from database.core_db import (
    DatabaseError,
    _execute_commit,
    _fetch_all,
    _fetch_one,
    actor,
    connect_db,
    transaction)
from utils.helpers import send_email


# ========== auth_db ==========

MAX_ATTEMPTS = 5
LOCK_SECONDS = 60
MAX_LOCK_SECONDS = 3600

_unknown = {}     # attempts on names that have no account: {name: (failed, locked_until, lockouts)}


class CompanyInactive(PermissionError):
    """The password was right, but the company is deactivated. owner is set only for the owner."""

    def __init__(self, owner=None):
        super().__init__("This company account is deactivated. Please contact the owner.")
        self.owner = owner


def next_failure(failed, lockouts):
    """(failed, locked_until, lockouts, attempts_left, wait). Each new lock lasts 5 times longer."""
    failed += 1
    if failed < MAX_ATTEMPTS:
        return failed, 0, lockouts, MAX_ATTEMPTS - failed, 0
    wait = min(LOCK_SECONDS * 5 ** min(lockouts, 3), MAX_LOCK_SECONDS)
    return 0, time.time() + wait, lockouts + 1, 0, wait


def unknown_attempt(name):
    """Unknown names are locked like real ones, so nobody can tell which names exist."""
    if len(_unknown) > 10000:
        _unknown.clear()
    failed, locked_until, lockouts = _unknown.get(name.lower(), (0, 0, 0))
    wait = int(locked_until - time.time())
    if wait > 0:
        return None, 0, wait
    failed, locked_until, lockouts, attempts_left, wait = next_failure(failed, lockouts)
    _unknown[name.lower()] = (failed, locked_until, lockouts)
    return None, attempts_left, wait

def get_company_details(company_id):
    query = """SELECT * FROM companies WHERE company_id=%s"""
    return _fetch_one(query, (company_id,))

def hash_password(password):
    hashed_bytes = bcrypt.hashpw(password.encode(), bcrypt.gensalt())
    return hashed_bytes.decode()

def register_company(company_name, owner_name, business_type, gst_number, phone, email, address,
                     city, state, pincode, username, password, industry=None, gst_status=None,
                     pan_number=None, country="India", owner_mobile=None, designation=None,
                     owner_email=None, login_email=None):
    company_name = " ".join(company_name.split())
    checks = [("companies", "company_name", company_name, "This company name is already registered."),
              ("users", "username", username, "This username is already taken."),
              ("companies", "email", email, "This business email is already registered."),
              ("companies", "login_email", login_email, "This login email is already registered."),
              ("users", "login_email", login_email, "This login email is already registered."),
              ("companies", "gst_number", gst_number, "This GSTIN is already registered.")]
    pan = pan_number or (gst_number or "")[2:12]

    company = {
        "company_name": company_name, "owner_name": owner_name, "business_type": business_type,
        "industry": industry, "gst_status": gst_status, "gst_number": gst_number or None,
        "pan_number": pan_number or None, "email": email or None, "phone": phone,
        "address": address, "city": city, "state": state, "pincode": pincode, "country": country,
        "owner_mobile": owner_mobile, "designation": designation, "owner_email": owner_email,
        "login_email": login_email,
    }

    conn = connect_db()
    if conn is None:
        return False, "Cannot reach the database right now. Please try again later."

    cursor = conn.cursor(buffered=True)
    try:
        # one registration at a time, so two people cannot register the same company together
        cursor.execute("SELECT GET_LOCK('swm_register', 10)")
        if cursor.fetchone()[0] != 1:
            return False, "The system is busy. Please try again."
        for table, column, value, message in checks:
            if value:
                cursor.execute(f"SELECT 1 FROM {table} WHERE {column}=%s LIMIT 1", (value,))
                if cursor.fetchone():
                    return False, message
        if pan:
            cursor.execute("""SELECT 1 FROM companies WHERE pan_number=%s OR SUBSTRING(gst_number, 3, 10)=%s
                              LIMIT 1""", (pan, pan))
            if cursor.fetchone():
                return False, "A company with this PAN is already registered."

        columns = ", ".join(company)
        places = ", ".join(["%s"] * len(company))
        cursor.execute(f"INSERT INTO companies({columns}) VALUES ({places})", tuple(company.values()))

        cursor.execute("""INSERT INTO users(company_id, username, password, role, name, phone, email,
                          designation, email_verified) VALUES (%s,%s,%s,'Admin',%s,%s,%s,%s,0)""",
                       (cursor.lastrowid, username, hash_password(password), owner_name, owner_mobile,
                        owner_email, designation))

        conn.commit()
        return True, "Company registered successfully"

    except mysql.connector.Error as error:
        conn.rollback()
        print("Registration Error:", error)
        return False, "Registration failed. Please check your details and try again."

    finally:
        try:
            cursor.execute("SELECT RELEASE_LOCK('swm_register')")
            cursor.fetchall()
        finally:
            cursor.close()
            conn.close()

def find_user(cursor, username):
    columns = ("user_id, company_id, username, password, role, failed_logins, locked_until, is_active, "
               "lockouts, session_version, email_verified")

    cursor.execute(f"SELECT {columns} FROM users WHERE username=%s", (username,))
    user = cursor.fetchone()
    if user:
        return user

    # not a username, so check the employee's login email
    cursor.execute(f"SELECT {columns} FROM users WHERE login_email=%s", (username,))
    users = cursor.fetchall()
    if len(users) == 1:
        return users[0]

    # check if it is the admin's login email
    cursor.execute(f"""SELECT {columns} FROM users WHERE role='Admin' AND company_id IN
                       (SELECT company_id FROM companies WHERE login_email=%s)""", (username,))
    users = cursor.fetchall()
    if len(users) == 1:
        return users[0]
    return None


def login_user(username, password):
    """Returns (user, attempts_left, wait_seconds)."""
    conn = connect_db()
    if conn is None:
        raise ConnectionError("Database connection failed")

    cursor = conn.cursor(dictionary=True, buffered=True)

    try:
        user = find_user(cursor, username)
        if user is None:
            return unknown_attempt(username)

        # lock the row, so guesses sent at the same moment are all counted
        conn.commit()
        cursor.execute("""SELECT failed_logins, locked_until, lockouts FROM users
                          WHERE user_id=%s FOR UPDATE""", (user["user_id"],))
        user.update(cursor.fetchone())

        wait = int((user["locked_until"] or 0) - time.time())
        if wait > 0:
            return None, 0, wait

        # bcrypt cannot check more than 72 bytes
        correct = False
        if user["password"] and len(password.encode()) <= 72:
            try:
                correct = bcrypt.checkpw(password.encode(), user["password"].encode())
            except ValueError:      # the saved value is not a valid password hash
                print("Login Error: invalid password hash for user", user["user_id"])

        if correct and user["is_active"] == 0:
            raise PermissionError("This account is inactive. Please contact the owner.")

        history = """INSERT INTO login_history(company_id, user_id, username, event) VALUES(%s,%s,%s,%s)"""
        who = (user["company_id"], user["user_id"], user["username"])

        if correct:
            cursor.execute("UPDATE users SET failed_logins=0, locked_until=0, lockouts=0 WHERE user_id=%s",
                           (user["user_id"],))
            cursor.execute("SELECT is_active FROM companies WHERE company_id=%s", (user["company_id"],))
            company = cursor.fetchone()
            conn.commit()
            logged_user = {"user_id": user["user_id"], "company_id": user["company_id"],
                           "username": user["username"], "role": user["role"],
                           "session_version": user["session_version"] or 0,
                           "email_verified": user["email_verified"]}
            if company and company["is_active"] == 0:
                raise CompanyInactive(logged_user if user["role"] == "Admin" else None)
            return logged_user, None, 0

        failed, locked_until, lockouts, attempts_left, wait = next_failure(user["failed_logins"] or 0,
                                                                          user["lockouts"] or 0)
        cursor.execute("UPDATE users SET failed_logins=%s, locked_until=%s, lockouts=%s WHERE user_id=%s",
                       (failed, locked_until, lockouts, user["user_id"]))
        cursor.execute(history, (*who, "Account locked" if wait else "Wrong password"))
        conn.commit()
        return None, attempts_left, wait

    except mysql.connector.Error as error:
        print("Login Error:", error)
        raise ConnectionError("Database error")

    finally:
        cursor.close()
        conn.close()

FIELDS = ["name", "first_name", "last_name", "phone", "alternate_number", "email", "gender",
          "date_of_birth", "address", "city", "emergency_name", "emergency_contact", "joining_date",
          "department", "designation", "employment_type", "reporting_manager", "salary",
          "payment_frequency", "payment_method", "login_email", "notes", "is_active", "role", "username"]


def username_taken(username, user_id=0):
    query = "SELECT user_id FROM users WHERE username=%s AND user_id<>%s"
    return _fetch_one(query, (username, user_id)) is not None


def display_name(user_id):
    """The person's full name, or None if it was never entered."""
    row = _fetch_one("SELECT name FROM users WHERE user_id=%s", (user_id,))
    return ((row or {}).get("name") or "").strip() or None


def login_email_taken(email, user_id=0):
    query = """SELECT user_id FROM users WHERE login_email=%s AND user_id<>%s
               UNION SELECT company_id FROM companies WHERE login_email=%s"""
    return _fetch_all(query, (email, user_id, email)) != []


def get_employees(company_id):
    query = f"""SELECT user_id, {", ".join(FIELDS)} FROM users
                WHERE company_id=%s AND role <> 'Admin'"""
    return _fetch_all(query, (company_id,))


def add_employee(company_id, data, password):
    """Returns the new employee's user_id, or None if it could not be saved."""
    if data["username"] and username_taken(data["username"]):
        return None

    values = dict(data, company_id=company_id, created_by=actor(),
                  password=hash_password(password) if data["username"] else None)
    columns = FIELDS + ["company_id", "password", "created_by"]
    places = ", ".join(f"%({c})s" for c in columns)
    query = f"INSERT INTO users({', '.join(columns)}) VALUES ({places})"
    return _execute_commit(query, values, fetch_lastrow=True)


def update_employee(company_id, user_id, data, password):
    if data["username"] and username_taken(data["username"], user_id):
        return False

    values = dict(data, company_id=company_id, user_id=user_id, updated_by=actor(),
                  password=hash_password(password) if password else None)
    changes = ", ".join(f"{c}=%({c})s" for c in FIELDS)
    query = f"""UPDATE users SET {changes},
                password=COALESCE(%(password)s, password), updated_by=%(updated_by)s
                WHERE user_id=%(user_id)s AND company_id=%(company_id)s AND role <> 'Admin'"""
    return _execute_commit(query, values)

def set_employee_status(company_id, user_id, active):
    return _execute_commit("""UPDATE users SET is_active=%s, updated_by=%s
                              WHERE user_id=%s AND company_id=%s AND role <> 'Admin'""",
                           (int(active), actor(), user_id, company_id))

def delete_employee(company_id, user_id):
    query = "DELETE FROM users WHERE user_id=%s AND company_id=%s AND role <> 'Admin'"
    return _execute_commit(query, (user_id, company_id))

def get_photo(company_id, user_id):
    row = _fetch_one("SELECT photo FROM users WHERE user_id=%s AND company_id=%s", (user_id, company_id))
    return bytes(row["photo"]) if row and row["photo"] else None


def save_photo(company_id, user_id, photo):
    query = "UPDATE users SET photo=%s WHERE user_id=%s AND company_id=%s"
    return _execute_commit(query, (photo, user_id, company_id))


# ========== access_db ==========
# Employee access, edit history, own profile, password and company details.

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
    try:
        return bool(row and row["password"] and bcrypt.checkpw(password.encode(), row["password"].encode()))
    except ValueError:      # the saved value is not a valid password hash
        return False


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


# ========== security_db ==========
# Login history, email codes, account status and session checks.

CODE_SECONDS = 600
CODE_TRIES = 5
RESEND_SECONDS = 60
CODES_PER_HOUR = 5


def add_history(company_id, user_id, username, event, session_id=None, device=None, ip=None):
    """Never stops the user: a failed write is only logged."""
    _execute_commit("INSERT INTO login_history(company_id, user_id, username, event, session_id, device, ip) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s)", (company_id, user_id, username, event, session_id, device, ip))


def get_history(company_id, user_id=None):
    """The latest 100 events of the company, or of one user."""
    query = "SELECT created_at, username, event FROM login_history WHERE company_id=%s"
    params = [company_id]
    if user_id:
        query += " AND user_id=%s"
        params.append(user_id)
    return _fetch_all(query + " ORDER BY log_id DESC LIMIT 100", tuple(params))


def full_history(company_id):
    """The latest 2000 events, oldest first."""
    rows = _fetch_all("""SELECT log_id, user_id, username, event, created_at, session_id, device, ip
                         FROM login_history WHERE company_id=%s ORDER BY log_id DESC LIMIT 2000""", (company_id,))
    return rows[::-1]


def session_state_of(user_id):
    """What decides whether a logged in session is still valid."""
    return _fetch_one("""SELECT u.is_active, u.session_version, c.is_active AS company_active
                         FROM users u JOIN companies c ON c.company_id=u.company_id
                         WHERE u.user_id=%s""", (user_id,))


def get_contact(user_id):
    """The user with the email address that codes are sent to."""
    return _fetch_one("""SELECT u.user_id, u.company_id, u.username, u.role, u.email_verified, u.session_version,
                         CASE WHEN u.role='Admin' THEN COALESCE(NULLIF(c.login_email,''), c.owner_email)
                              ELSE COALESCE(NULLIF(u.login_email,''), u.email) END AS email
                         FROM users u JOIN companies c ON c.company_id=u.company_id
                         WHERE u.user_id=%s AND u.username IS NOT NULL AND u.password IS NOT NULL""", (user_id,))


def find_contact(username):
    with transaction(dictionary=True) as cursor:
        user = find_user(cursor, username)
    return get_contact(user["user_id"]) if user else None


def new_code(user, purpose):
    """A new 6 digit code, or None if one was requested too often."""
    now = time.time()
    with transaction(dictionary=True) as cursor:
        cursor.execute("SELECT user_id FROM users WHERE user_id=%s FOR UPDATE", (user["user_id"],))
        cursor.fetchall()
        cursor.execute("""SELECT expires_at FROM auth_codes WHERE user_id=%s AND purpose=%s
                          AND expires_at>%s""", (user["user_id"], purpose, now - 3600 + CODE_SECONDS))
        sent = [row["expires_at"] - CODE_SECONDS for row in cursor.fetchall()]
        if len(sent) >= CODES_PER_HOUR or any(now - at < RESEND_SECONDS for at in sent):
            return None
        code = f"{secrets.randbelow(10**6):06d}"
        cursor.execute("UPDATE auth_codes SET used=1 WHERE user_id=%s AND purpose=%s", (user["user_id"], purpose))
        cursor.execute("""INSERT INTO auth_codes(company_id, user_id, purpose, code_hash, expires_at)
                          VALUES(%s,%s,%s,%s,%s)""",
                       (user["company_id"], user["user_id"], purpose,
                        hashlib.sha256(code.encode()).hexdigest(), now + CODE_SECONDS))
    return code


def email_code(user, purpose, background=False):
    """True if a code was sent, False if sending failed, None if asked again too soon."""
    code = new_code(user, purpose)
    if code is None:
        return None
    what = "reset your password" if purpose == "reset" else "verify your email"
    args = (user["email"], "Smart Wholesale Manager code",
            f"Your code to {what} is {code}. It works for 10 minutes.\n\n"
            "If you did not ask for this, ignore this email.")
    if background:     # the page answers equally fast whether or not the account exists
        threading.Thread(target=send_email, args=args, daemon=True).start()
        return True
    if send_email(*args):
        return True
    _execute_commit("DELETE FROM auth_codes WHERE user_id=%s AND purpose=%s AND used=0",
                    (user["user_id"], purpose))     # lets the user try again at once
    return False


def use_code(user_id, purpose, code):
    """True only once for the right, unexpired code. Five wrong tries end it."""
    with transaction(dictionary=True) as cursor:
        cursor.execute("""SELECT code_id, code_hash, attempts FROM auth_codes WHERE user_id=%s AND purpose=%s
                          AND used=0 AND expires_at>%s ORDER BY code_id DESC LIMIT 1 FOR UPDATE""",
                       (user_id, purpose, time.time()))
        row = cursor.fetchone()
        if not row or row["attempts"] >= CODE_TRIES:
            return False
        correct = secrets.compare_digest(row["code_hash"], hashlib.sha256(code.encode()).hexdigest())
        cursor.execute("UPDATE auth_codes SET attempts=attempts+1, used=%s WHERE code_id=%s",
                       (int(correct), row["code_id"]))
        return correct


def reset_password(user, password):
    """Also unlocks the account and ends every session that is still open."""
    with transaction() as cursor:
        cursor.execute("""UPDATE users SET password=%s, failed_logins=0, locked_until=0, lockouts=0,
                          email_verified=1, session_version=COALESCE(session_version,0)+1
                          WHERE user_id=%s""", (hash_password(password), user["user_id"]))
    add_history(user["company_id"], user["user_id"], user["username"], "Password reset")


def mark_verified(user_id):
    with transaction() as cursor:
        cursor.execute("UPDATE users SET email_verified=1 WHERE user_id=%s", (user_id,))


def change_unverified_email(user, email):
    """Lets a user who mistyped the email fix it. False if another account uses it."""
    with transaction(dictionary=True) as cursor:
        cursor.execute("""SELECT user_id FROM users WHERE login_email=%s AND user_id<>%s
                          UNION SELECT company_id FROM companies WHERE login_email=%s AND company_id<>%s""",
                       (email, user["user_id"], email, user["company_id"] if user["role"] == "Admin" else 0))
        if cursor.fetchall():
            return False
        if user["role"] == "Admin":
            cursor.execute("UPDATE companies SET login_email=%s WHERE company_id=%s", (email, user["company_id"]))
        else:
            cursor.execute("UPDATE users SET login_email=%s WHERE user_id=%s", (email, user["user_id"]))
        cursor.execute("DELETE FROM auth_codes WHERE user_id=%s AND used=0", (user["user_id"],))
    return True


def set_company_active(company_id, active):
    """Deactivating also ends every open session of the company."""
    with transaction() as cursor:
        cursor.execute("UPDATE companies SET is_active=%s WHERE company_id=%s", (int(active), company_id))
        if not active:
            cursor.execute("""UPDATE users SET session_version=COALESCE(session_version,0)+1
                              WHERE company_id=%s""", (company_id,))


def end_other_sessions(user_id):
    """Signs out every session of this user. Returns the new version for the session that stays."""
    with transaction() as cursor:
        cursor.execute("UPDATE users SET session_version=COALESCE(session_version,0)+1 WHERE user_id=%s",
                       (user_id,))
        cursor.execute("SELECT session_version FROM users WHERE user_id=%s", (user_id,))
        return cursor.fetchone()[0]


def owner_id(company_id):
    row = _fetch_one("SELECT user_id FROM users WHERE company_id=%s AND role='Admin' LIMIT 1", (company_id,))
    return row["user_id"] if row else 0


# ========== history_db ==========
# Edit history and Active / Inactive status for products and suppliers.

ID_COLUMN = {"customers": "customer_id", "products": "product_id", "suppliers": "supplier_id"}


def add_record_log(company_id, kind, item_id, changed_by, details):
    return _execute_commit("""INSERT INTO record_logs(company_id, kind, item_id, changed_by, details, created_by)
                              VALUES(%s,%s,%s,%s,%s,%s)""", (company_id, kind, item_id, changed_by, details, actor()))


def get_record_log(company_id, kind, item_id):
    return _fetch_all("""SELECT changed_at, changed_by, details FROM record_logs
                         WHERE company_id=%s AND kind=%s AND item_id=%s ORDER BY log_id DESC""",
                      (company_id, kind, item_id))


def set_status(company_id, table, item_id, active):
    saved = _execute_commit(f"UPDATE {table} SET is_active=%s, updated_by=%s WHERE {ID_COLUMN[table]}=%s AND company_id=%s",
                            (int(active), actor(), item_id, company_id))
    if saved and table == "products":
        if not active:
            _execute_commit("DELETE FROM product_racks WHERE product_id=%s AND company_id=%s", (item_id, company_id))
            _execute_commit("UPDATE products SET rack=NULL WHERE product_id=%s AND company_id=%s",
                            (item_id, company_id))
        else:     # made inactive before this change: drop a rack that another product now holds
            _execute_commit("""UPDATE products p JOIN products o ON o.company_id=p.company_id
                               AND o.product_id<>p.product_id AND o.warehouse=p.warehouse AND o.rack=p.rack
                               AND COALESCE(o.is_active,1)=1
                               SET p.rack=NULL WHERE p.product_id=%s AND p.company_id=%s""", (item_id, company_id))
            _execute_commit("""UPDATE products p JOIN warehouses w ON w.company_id=p.company_id
                               AND LOWER(w.name)=LOWER(TRIM(p.warehouse))
                               JOIN product_racks r ON r.company_id=p.company_id AND r.warehouse_id=w.warehouse_id
                               AND r.rack=p.rack AND r.product_id<>p.product_id
                               SET p.rack=NULL WHERE p.product_id=%s AND p.company_id=%s""", (item_id, company_id))
    return saved


def get_kind_log(company_id, kind):
    """Every change to every record of one kind, newest first."""
    return _fetch_all("""SELECT item_id, changed_at, changed_by, details FROM record_logs
                         WHERE company_id=%s AND kind=%s ORDER BY log_id DESC""", (company_id, kind))