"""Attendance, leave and payroll. Every query is limited to one company."""
from calendar import monthrange
from datetime import date, timedelta

from utils.helpers import money

from .finance_db import _pay
from .core_db import DatabaseError, _execute_commit, _fetch_all, actor, transaction

STATUSES = ["Present", "Absent", "Half day", "Leave", "Week off"]
LEAVE_LIMITS = {"Casual": 12, "Sick": 12, "Earned": 15, "Unpaid": None}     # days in a year


def staff(company_id, active_only=True):
    query = """SELECT user_id, username, COALESCE(NULLIF(name,''), username) AS name, role, department, salary,
               joining_date, is_active FROM users WHERE company_id=%s AND role<>'Admin'"""
    if active_only:
        query += " AND COALESCE(is_active,1)=1"
    return _fetch_all(query + " ORDER BY name", (company_id,))


# ---------- attendance ----------

def attendance(company_id, start, end, user_id=None):
    query = """SELECT user_id, work_date, status, check_in, check_out, note FROM attendance
               WHERE company_id=%s AND work_date BETWEEN %s AND %s"""
    params = [company_id, start, end]
    if user_id:
        query += " AND user_id=%s"
        params.append(user_id)
    return _fetch_all(query + " ORDER BY work_date", tuple(params))


def _mark(cursor, company_id, user_id, day, status, check_in, check_out, note):
    cursor.execute("""INSERT INTO attendance(company_id, user_id, work_date, status, check_in, check_out, note,
        created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE status=VALUES(status),
        check_in=VALUES(check_in), check_out=VALUES(check_out), note=VALUES(note), updated_by=VALUES(created_by)""",
                   (company_id, user_id, day, status, check_in, check_out, note, actor()))


def save_attendance(company_id, day, rows):
    """rows: (user_id, status, check_in, check_out, note). Saved all together."""
    with transaction() as cursor:
        for user_id, status, check_in, check_out, note in rows:
            _mark(cursor, company_id, user_id, day, status, check_in, check_out, note)


def check_in(company_id, user_id, day, clock):
    return _execute_commit("""INSERT IGNORE INTO attendance(company_id, user_id, work_date, status, check_in,
        created_by) VALUES(%s,%s,%s,'Present',%s,%s)""", (company_id, user_id, day, clock, actor()))


def check_out(company_id, user_id, day, clock):
    return _execute_commit("""UPDATE attendance SET check_out=%s, updated_by=%s
        WHERE company_id=%s AND user_id=%s AND work_date=%s AND check_out IS NULL""",
                           (clock, actor(), company_id, user_id, day))


# ---------- holidays ----------

def holidays(company_id):
    return _fetch_all("SELECT holiday_id, holiday_date, name FROM holidays WHERE company_id=%s "
                      "ORDER BY holiday_date DESC", (company_id,))


def add_holiday(company_id, day, name):
    """False when that date is already a holiday."""
    if any(h["holiday_date"] == day for h in holidays(company_id)):
        return False
    return bool(_execute_commit("INSERT IGNORE INTO holidays(company_id, holiday_date, name, created_by) "
                                "VALUES(%s,%s,%s,%s)", (company_id, day, name, actor())))


def remove_holiday(company_id, holiday_id):
    return _execute_commit("DELETE FROM holidays WHERE company_id=%s AND holiday_id=%s", (company_id, holiday_id))


def working_days(start, end, holiday_dates):
    """Every date from start to end, without Sundays and holidays."""
    days = (start + timedelta(days=n) for n in range((end - start).days + 1))
    return [d for d in days if d.weekday() != 6 and d not in holiday_dates]


# ---------- leave ----------

def leaves(company_id, user_id=None):
    query = """SELECT l.*, COALESCE(NULLIF(u.name,''), u.username) AS name FROM leave_requests l
               JOIN users u ON u.user_id=l.user_id WHERE l.company_id=%s"""
    params = [company_id]
    if user_id:
        query += " AND l.user_id=%s"
        params.append(user_id)
    return _fetch_all(query + " ORDER BY l.leave_id DESC", tuple(params))


def leave_news(company_id, user_id):
    """Approved or rejected requests of the last 30 days that the employee has not marked as read."""
    rows = _fetch_all("""SELECT l.leave_id, l.leave_type, l.from_date, l.to_date, l.status, l.decision_note
        FROM leave_requests l WHERE l.company_id=%s AND l.user_id=%s AND l.status IN ('Approved','Rejected')
        AND l.updated_at>=%s AND NOT EXISTS (SELECT 1 FROM notification_reads n WHERE n.company_id=l.company_id
        AND n.user_id=l.user_id AND n.alert_key=CONCAT('myleave:', l.leave_id)) ORDER BY l.updated_at DESC""",
                      (company_id, user_id, date.today() - timedelta(days=30)))
    for r in rows:
        r["key"] = f"myleave:{r['leave_id']}"
        r["message"] = (f"Your {r['leave_type'].lower()} leave from {r['from_date']:%d-%b-%Y} to "
                        f"{r['to_date']:%d-%b-%Y} was {r['status'].lower()}."
                        + (f" Note: {r['decision_note']}" if r["decision_note"] else ""))
    return rows


def used_days(company_id, user_id, leave_type, year):
    return int(sum(r["days"] for r in leaves(company_id, user_id) if r["leave_type"] == leave_type
                   and r["status"] == "Approved" and r["from_date"].year == year))


def apply_leave(company_id, user_id, leave_type, start, end, reason):
    """(saved, message). One request stays inside one year and cannot overlap another."""
    if end < start:
        return False, "The end date is before the start date."
    if start.year != end.year:
        return False, "Apply separately for each year."
    days, limit = (end - start).days + 1, LEAVE_LIMITS[leave_type]
    left = None if limit is None else limit - used_days(company_id, user_id, leave_type, start.year)
    if left is not None and days > left:
        return False, f"Only {left} day(s) of {leave_type.lower()} leave are left this year."
    if any(r["status"] in ("Pending", "Approved") and r["from_date"] <= end and start <= r["to_date"]
           for r in leaves(company_id, user_id)):
        return False, "These dates overlap another leave request."
    saved = _execute_commit("""INSERT INTO leave_requests(company_id, user_id, leave_type, from_date, to_date, days,
        reason, status, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,'Pending',%s)""",
                            (company_id, user_id, leave_type, start, end, days, reason, actor()))
    return bool(saved), "Leave request sent." if saved else "Could not save the request."


def decide_leave(company_id, leave_id, approve, note):
    """Approved days are also marked as Leave in attendance."""
    try:
        with transaction() as cursor:
            cursor.execute("""SELECT user_id, from_date, to_date, leave_type FROM leave_requests
                WHERE company_id=%s AND leave_id=%s AND status='Pending' FOR UPDATE""", (company_id, leave_id))
            row = cursor.fetchone()
            if not row:
                return False
            user_id, day, end, leave_type = row
            cursor.execute("""UPDATE leave_requests SET status=%s, decision_note=%s, updated_by=%s
                WHERE company_id=%s AND leave_id=%s""",
                           ("Approved" if approve else "Rejected", note, actor(), company_id, leave_id))
            while approve and day <= end:
                _mark(cursor, company_id, user_id, day, "Leave", None, None, f"{leave_type} leave")
                day += timedelta(days=1)
        return True
    except DatabaseError:
        return False


def withdraw_leave(company_id, user_id, leave_id):
    return _execute_commit("""UPDATE leave_requests SET status='Withdrawn', updated_by=%s
        WHERE company_id=%s AND user_id=%s AND leave_id=%s AND status='Pending'""",
                           (actor(), company_id, user_id, leave_id))


# ---------- payroll ----------

def month_range(month_key):
    year, month = map(int, month_key.split("-"))
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])


def unpaid_days(company_id, user_id, month_key):
    """Absent = 1, half day = 0.5, approved unpaid leave = 1."""
    start, end = month_range(month_key)
    days = {r["work_date"]: {"Absent": 1, "Half day": 0.5}.get(r["status"], 0)
            for r in attendance(company_id, start, end, user_id)}
    for r in leaves(company_id, user_id):
        if r["status"] == "Approved" and r["leave_type"] == "Unpaid":
            day = max(r["from_date"], start)
            while day <= min(r["to_date"], end):
                days[day] = 1
                day += timedelta(days=1)
    return sum(days.values())


def payroll(company_id, month_key=None, user_id=None):
    query = """SELECT p.*, COALESCE(NULLIF(u.name,''), u.username) AS name, u.role FROM payroll p
               JOIN users u ON u.user_id=p.user_id WHERE p.company_id=%s"""
    params = [company_id]
    if month_key:
        query += " AND p.month_key=%s"
        params.append(month_key)
    if user_id:
        query += " AND p.user_id=%s"
        params.append(user_id)
    return _fetch_all(query + " ORDER BY p.month_key DESC, name", tuple(params))


def net_pay(basic, days_in_month, unpaid, allowance, deduction):
    lost = money(float(basic) / days_in_month * float(unpaid))
    return max(money(basic) - lost + money(allowance) - money(deduction), money(0))


def save_slip(company_id, user_id, month_key, basic, unpaid, allowance=0, deduction=0):
    """Creates or recalculates a draft. A paid slip is never changed."""
    days = month_range(month_key)[1].day
    net = net_pay(basic, days, unpaid, allowance, deduction)
    return _execute_commit("""INSERT INTO payroll(company_id, user_id, month_key, basic, unpaid_days, allowance,
        deduction, net, status, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'Draft',%s) ON DUPLICATE KEY UPDATE
        basic=IF(status='Paid', basic, VALUES(basic)), unpaid_days=IF(status='Paid', unpaid_days, VALUES(unpaid_days)),
        allowance=IF(status='Paid', allowance, VALUES(allowance)),
        deduction=IF(status='Paid', deduction, VALUES(deduction)), net=IF(status='Paid', net, VALUES(net))""",
                           (company_id, user_id, month_key, money(basic), unpaid, money(allowance), money(deduction),
                            net, actor()))


def pay_slip(company_id, payroll_id, mode, day):
    """Pays through the salary expense of that month, so cash, expenses and reports stay correct."""
    try:
        with transaction() as cursor:
            cursor.execute("""SELECT p.user_id, p.month_key, p.net, COALESCE(NULLIF(u.name,''), u.username)
                FROM payroll p JOIN users u ON u.user_id=p.user_id
                WHERE p.company_id=%s AND p.payroll_id=%s AND p.status='Draft' FOR UPDATE""",
                           (company_id, payroll_id))
            row = cursor.fetchone()
            if not row:
                return False, "This salary is already paid."
            user_id, month_key, net, name = row
            cursor.execute("""SELECT expense_id, cancelled FROM expenses WHERE company_id=%s AND sub_type='Salary'
                AND month_key=%s AND (series_id=%s OR payee LIKE %s) FOR UPDATE""",
                           (company_id, month_key, -user_id, f"%(#{user_id})"))
            expense = cursor.fetchone()
            if expense and expense[1]:
                return False, "The salary expense for this month was cancelled on the Expenses page."
            paid = money(0)
            if expense:
                expense_id = expense[0]
                cursor.execute("SELECT SUM(amount) FROM expense_payments WHERE company_id=%s AND expense_id=%s",
                               (company_id, expense_id))
                paid = money(cursor.fetchone()[0])
                if paid > net:
                    return False, f"₹{paid:,.2f} is already paid, which is more than the net salary."
                cursor.execute("UPDATE expenses SET amount=%s, updated_by=%s WHERE company_id=%s AND expense_id=%s",
                               (net, actor(), company_id, expense_id))
            else:
                start = month_range(month_key)[0]
                cursor.execute("""INSERT INTO expenses(company_id, category, sub_type, payee, amount, expense_date,
                    note, series_id, month_key, anchor_day, created_by)
                    VALUES(%s,'Employee expense','Salary',%s,%s,%s,%s,%s,%s,1,%s)""",
                               (company_id, f"{name} (#{user_id})", net, start, f"Salary {month_key}", -user_id,
                                month_key, actor()))
                expense_id = cursor.lastrowid
            if net - paid > 0:
                _pay(cursor, company_id, expense_id, net - paid, mode, day)
            cursor.execute("""UPDATE payroll SET status='Paid', paid_date=%s, mode=%s, updated_by=%s
                WHERE company_id=%s AND payroll_id=%s""", (day, mode, actor(), company_id, payroll_id))
        return True, "Salary paid."
    except (ValueError, DatabaseError) as error:
        return False, str(error)