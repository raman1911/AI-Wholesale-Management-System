"""Login history, email codes, account status and session checks."""
import hashlib
import secrets
import threading
import time

from utils.mailer import send_email

from .auth_db import find_user, hash_password
from .utils_db import DatabaseError, _execute_commit, _fetch_all, _fetch_one, transaction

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