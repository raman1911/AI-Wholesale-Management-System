import time

import bcrypt
import mysql.connector
from .connection_db import connect_db
from .utils_db import DatabaseError, _fetch_one, _fetch_all, _execute_commit, actor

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