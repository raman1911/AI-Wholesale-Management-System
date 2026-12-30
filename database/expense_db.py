"""Expenses and their payments."""
from calendar import monthrange
from datetime import date, timedelta

from utils.numbers import money

from .utils_db import DatabaseError, _execute_commit, _fetch_all, actor, transaction

# values saved in expenses.recurring; 1 stays monthly, so older entries work as before
NO_REPEAT, MONTHLY, WEEKLY, YEARLY = 0, 1, 2, 3


def period_key(day, repeat):
    """The week or month an entry belongs to. A series can have only one entry in each."""
    return f"{day:%G}W{day:%V}" if repeat == WEEKLY else f"{day:%Y-%m}"


def next_date(day, repeat, anchor_day):
    if repeat == WEEKLY:
        return day + timedelta(days=7)
    if repeat == YEARLY:
        year, month = day.year + 1, day.month
    else:
        year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return date(year, month, min(anchor_day, monthrange(year, month)[1]))


def set_repeat(company_id, series_id, repeat):
    """Changes or stops the repeat for the whole series, whichever entry was opened."""
    return _execute_commit("UPDATE expenses SET recurring=%s WHERE company_id=%s AND series_id=%s",
                           (repeat, company_id, series_id))

def insert(table, data):
    data = {**data, "created_by": actor()}
    columns, places = ", ".join(data), ", ".join(["%s"] * len(data))
    return _execute_commit(f"INSERT INTO {table}({columns}) VALUES({places})", tuple(data.values()), fetch_lastrow=True)


def update_expense(company_id, expense_id, data):
    data = {**data, "updated_by": actor()}
    changes = ", ".join(f"{column}=%s" for column in data)
    return _execute_commit(f"UPDATE expenses SET {changes} WHERE company_id=%s AND expense_id=%s",
                           (*data.values(), company_id, expense_id))


def _pay(cursor, company_id, expense_id, amount, mode, day):
    """Never pays more than what is due, even from two screens at once."""
    cursor.execute("""SELECT amount FROM expenses WHERE company_id=%s AND expense_id=%s AND cancelled=0
                      FOR UPDATE""", (company_id, expense_id))
    row = cursor.fetchone()
    cursor.execute("SELECT SUM(amount) FROM expense_payments WHERE company_id=%s AND expense_id=%s",
                   (company_id, expense_id))
    paid = money(cursor.fetchone()[0])
    amount = money(amount)
    if not row or not 0 < amount <= money(row[0]) - paid:
        raise ValueError("The payment is more than what is due.")
    cursor.execute("""INSERT INTO expense_payments(company_id, expense_id, amount, mode, paid_date, created_by)
                      VALUES(%s,%s,%s,%s,%s,%s)""", (company_id, expense_id, amount, mode, day, actor()))


def add_expense(company_id, data, paid=0, mode=None, paid_date=None):
    """The expense and its first payment are saved together. Returns its id or None."""
    data = {"company_id": company_id, **data, "month_key": period_key(data["expense_date"], data["recurring"]),
            "anchor_day": data["expense_date"].day, "created_by": actor()}
    try:
        with transaction() as cursor:
            cursor.execute(f"INSERT INTO expenses({', '.join(data)}) VALUES({', '.join(['%s'] * len(data))})",
                           tuple(data.values()))
            expense_id = cursor.lastrowid
            if data["recurring"]:
                cursor.execute("UPDATE expenses SET series_id=%s WHERE company_id=%s AND expense_id=%s",
                               (expense_id, company_id, expense_id))
            if paid:
                _pay(cursor, company_id, expense_id, paid, mode, paid_date)
        return expense_id
    except (ValueError, DatabaseError):
        return None


def add_due_recurring(company_id):
    """Creates the unpaid weekly, monthly and yearly entries that have fallen due. The unique key stops duplicates."""
    latest = {}
    for row in _fetch_all("""SELECT * FROM expenses WHERE company_id=%s AND series_id IS NOT NULL
                             ORDER BY expense_date, expense_id""", (company_id,)):
        latest[row["series_id"]] = row
    keep = ("company_id", "category", "sub_type", "payee", "amount", "note", "recurring", "series_id", "anchor_day")
    for row in latest.values():
        repeat, day = row["recurring"], row["expense_date"]
        if not repeat:
            continue
        while True:
            day = next_date(day, repeat, row["anchor_day"])
            if day > date.today() or not insert("expenses", {**{k: row[k] for k in keep}, "expense_date": day,
                                                             "month_key": period_key(day, repeat)}):
                break


def get_expenses(company_id):
    rows = _fetch_all("""SELECT e.*, COALESCE(p.paid,0) AS paid FROM expenses e
        LEFT JOIN (SELECT expense_id, SUM(amount) AS paid FROM expense_payments WHERE company_id=%s
                   GROUP BY expense_id) p ON p.expense_id=e.expense_id
        WHERE e.company_id=%s ORDER BY e.expense_date DESC, e.expense_id DESC""", (company_id, company_id))
    for r in rows:
        r["amount"], r["paid"] = float(r["amount"]), float(r["paid"])
        r["due"] = 0.0 if r["cancelled"] else round(r["amount"] - r["paid"], 2)
        r["status"] = ("Cancelled" if r["cancelled"] else "Paid" if r["due"] <= 0
                       else "Part paid" if r["paid"] else "Unpaid")
    return rows


def get_expense_payments(company_id, expense_id):
    return _fetch_all("SELECT amount, mode, paid_date FROM expense_payments WHERE company_id=%s AND expense_id=%s",
                      (company_id, expense_id))


def pay_expense(company_id, expense_id, amount, mode, day):
    try:
        with transaction() as cursor:
            _pay(cursor, company_id, expense_id, amount, mode, day)
        return True
    except (ValueError, DatabaseError):
        return False


def add_due_salaries(company_id, employees):
    """One unpaid salary per active employee, dated the 1st of each month."""
    this_month = date.today().replace(day=1)
    existing = _fetch_all("""SELECT payee, month_key, series_id FROM expenses
                             WHERE company_id=%s AND sub_type='Salary'""", (company_id,))
    for person in employees:
        salary, user_id = float(person.get("salary") or 0), person["user_id"]
        if salary <= 0 or person.get("is_active") == 0:
            continue
        tag = f"(#{user_id})"
        have = {r["month_key"] for r in existing if (r["payee"] or "").endswith(tag)}
        made = sorted(r["month_key"] for r in existing if r["series_id"] == -user_id)
        day = this_month
        if made:     # also fill months when nobody opened the page
            year, month = map(int, made[-1].split("-"))
            day = date(year + month // 12, month % 12 + 1, 1)
        joined = person.get("joining_date")
        while day <= this_month:
            key = f"{day:%Y-%m}"
            if key not in have and not (joined and joined > day):
                insert("expenses", {"company_id": company_id, "category": "Employee expense", "sub_type": "Salary",
                                    "payee": f"{person.get('name') or person.get('username')} {tag}",
                                    "amount": salary, "expense_date": day, "note": f"Salary due {day:%d %b %Y}",
                                    "series_id": -user_id, "month_key": key, "anchor_day": 1})
            day = date(day.year + day.month // 12, day.month % 12 + 1, 1)