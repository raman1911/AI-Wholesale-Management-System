"""finance_db: cash_bank_db, capital_db, expense_db, payment_methods_db, gst_db in one file."""
from database.core_db import DatabaseError, _execute_commit, _fetch_all, _fetch_one, actor, transaction, product_label
from datetime import date, timedelta
from calendar import monthrange
from utils.helpers import money, split_gst


# ========== cash_bank_db ==========
# Cash and bank accounts, transactions and reconciliation.

def create_tables(cursor):
    cursor.execute("""CREATE TABLE IF NOT EXISTS cash_accounts(
        account_id int AUTO_INCREMENT PRIMARY KEY, company_id int NOT NULL, name varchar(80) NOT NULL,
        kind varchar(4) NOT NULL, opening_balance decimal(14,2) NOT NULL DEFAULT 0, opening_date date NOT NULL,
        created_by int, UNIQUE(company_id, name))""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS cash_transactions(
        txn_id int AUTO_INCREMENT PRIMARY KEY, company_id int NOT NULL, account_id int NOT NULL,
        to_account_id int, txn_date date NOT NULL, kind varchar(10) NOT NULL, category varchar(60),
        reference varchar(60), amount decimal(14,2) NOT NULL, created_by int, INDEX(company_id, txn_date))""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS bank_reconciliations(
        id int AUTO_INCREMENT PRIMARY KEY, company_id int NOT NULL, account_id int NOT NULL,
        statement_date date NOT NULL, statement_balance decimal(14,2) NOT NULL,
        book_balance decimal(14,2) NOT NULL, created_by int)""")


def get_accounts(company_id):
    return _fetch_all("SELECT * FROM cash_accounts WHERE company_id=%s ORDER BY account_id", (company_id,))


def add_account(company_id, name, kind, opening, day):
    return _execute_commit("""INSERT INTO cash_accounts(company_id, name, kind, opening_balance, opening_date,
        created_by) VALUES(%s,%s,%s,%s,%s,%s)""", (company_id, name, kind, opening, day, actor()))


def add_transaction(company_id, account_id, to_id, day, kind, category, reference, amount):
    return _execute_commit("""INSERT INTO cash_transactions(company_id, account_id, to_account_id, txn_date, kind,
        category, reference, amount, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (company_id, account_id, to_id, day, kind, category, reference, amount, actor()))


def manual_entries(company_id):
    return _fetch_all("SELECT * FROM cash_transactions WHERE company_id=%s", (company_id,))


def payments(company_id):
    """Sales, purchase, expense and capital money, signed."""
    return _fetch_all("""
        SELECT CONCAT('sale:', payment_id) AS entry_key, paid_date AS day, mode, 'Sale payment' AS category,
               bill_number AS reference, amount FROM sale_payments WHERE company_id=%s
        UNION ALL SELECT CONCAT('purchase:', payment_id), paid_date, mode, 'Purchase payment', bill_number, -amount
        FROM purchase_payments WHERE company_id=%s
        UNION ALL SELECT CONCAT('expense:', payment_id), paid_date, mode, 'Expense', '', -amount
        FROM expense_payments WHERE company_id=%s
        UNION ALL SELECT CONCAT('capital:', entry_id), entry_date, mode, kind, '',
               IF(kind='Owner withdrawal', -amount, amount)
        FROM capital_entries WHERE company_id=%s""", (company_id,) * 4)


def add_reconciliation(company_id, account_id, day, statement, book):
    return _execute_commit("""INSERT INTO bank_reconciliations(company_id, account_id, statement_date,
        statement_balance, book_balance, created_by) VALUES(%s,%s,%s,%s,%s,%s)""",
        (company_id, account_id, day, statement, book, actor()))


def reconciliations(company_id, account_id):
    return _fetch_all("""SELECT statement_date, statement_balance, book_balance,
        statement_balance-book_balance AS difference FROM bank_reconciliations
        WHERE company_id=%s AND account_id=%s ORDER BY statement_date DESC""", (company_id, account_id))


def cleared_keys(company_id, account_id):
    return {r["entry_key"] for r in _fetch_all(
        "SELECT entry_key FROM bank_cleared WHERE company_id=%s AND account_id=%s", (company_id, account_id))}


def set_cleared(company_id, account_id, key, day, cleared=True):
    if cleared:
        return _execute_commit("""INSERT IGNORE INTO bank_cleared(company_id, account_id, entry_key, cleared_date,
            created_by) VALUES(%s,%s,%s,%s,%s)""", (company_id, account_id, key, day, actor()))
    return _execute_commit("DELETE FROM bank_cleared WHERE company_id=%s AND account_id=%s AND entry_key=%s",
                           (company_id, account_id, key))


# ========== capital_db ==========
# Capital entries: contributions, withdrawals, adjustments and reversals.

REVERSAL = "Reversal of #"     # a reversal is a new entry with the opposite amount; nothing is deleted


def add_capital(data):
    data = {**data, "created_by": actor()}
    columns, places = ", ".join(data), ", ".join(["%s"] * len(data))
    return _execute_commit(f"INSERT INTO capital_entries({columns}) VALUES({places})", tuple(data.values()),
                           fetch_lastrow=True)


def add_capital_split(data, parts):
    """One entry for each payment mode, saved together. parts is {mode: amount}."""
    try:
        with transaction() as cursor:
            for mode, amount in parts.items():
                row = {**data, "mode": mode, "amount": amount, "created_by": actor()}
                cursor.execute(f"INSERT INTO capital_entries({', '.join(row)}) VALUES({', '.join(['%s'] * len(row))})",
                               tuple(row.values()))
        return True
    except DatabaseError:
        return False


def get_capital(company_id):
    return _fetch_all("""SELECT c.*, u.username AS entered_by FROM capital_entries c
                         LEFT JOIN users u ON u.user_id=c.created_by AND u.company_id=c.company_id
                         WHERE c.company_id=%s ORDER BY c.entry_date DESC, c.entry_id DESC""", (company_id,))


def reverse_capital(company_id, entry_id, reason):
    """Cancels an entry once. Returns (saved, message)."""
    try:
        with transaction(dictionary=True) as cursor:
            cursor.execute("""SELECT * FROM capital_entries WHERE company_id=%s AND entry_id=%s FOR UPDATE""",
                           (company_id, entry_id))
            row = cursor.fetchone()
            if not row or (row["note"] or "").startswith(REVERSAL):
                return False, "This entry cannot be reversed."
            cursor.execute("SELECT COUNT(*) AS n FROM capital_entries WHERE company_id=%s AND note LIKE %s",
                           (company_id, f"{REVERSAL}{entry_id}:%"))
            if cursor.fetchone()["n"]:
                return False, "This entry is already reversed."
            cursor.execute("""INSERT INTO capital_entries(company_id, kind, person, amount, mode, note, entry_date,
                              created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                           (company_id, row["kind"], row["person"], -row["amount"], row["mode"],
                            f"{REVERSAL}{entry_id}: {reason}"[:300], date.today(), actor()))
        return True, "Entry reversed."
    except DatabaseError as error:
        return False, str(error)


# ========== expense_db ==========
# Expenses and their payments.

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


def add_expense(company_id, data, paid=0, mode=None, paid_date=None, parts=None):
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
            # parts is {mode: amount} when one expense is paid in several modes
            for way, amount in (parts or ({mode: paid} if paid else {})).items():
                _pay(cursor, company_id, expense_id, amount, way, paid_date)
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


# ========== payment_methods_db ==========
# Payment methods added by the company, on top of the built-in ones.

def get_methods(company_id):
    return _fetch_all("SELECT method_id, name, account, is_active FROM payment_methods WHERE company_id=%s ORDER BY name",
                      (company_id,))


def add_method(company_id, name, account):
    """account is 'Cash' or 'Bank', for the Cash & Bank page. None if the name already exists."""
    return _execute_commit("""INSERT INTO payment_methods(company_id, name, account, is_active, created_by)
                              VALUES(%s,%s,%s,1,%s)""", (company_id, name, account, actor()))


def set_method_active(company_id, method_id, active):
    return _execute_commit("UPDATE payment_methods SET is_active=%s, updated_by=%s WHERE company_id=%s AND method_id=%s",
                           (int(active), actor(), company_id, method_id))


# ========== gst_db ==========
# GST settings, HSN/SAC codes and the bill lines behind the GST reports.

def company_gst(company_id):
    return _fetch_one("SELECT gst_status, gst_number, pan_number, state FROM companies WHERE company_id=%s",
                      (company_id,)) or {}


def save_company_gst(company_id, status, gstin, pan, state):
    """(saved, message)"""
    if gstin and _fetch_one("SELECT company_id FROM companies WHERE gst_number=%s AND company_id<>%s",
                            (gstin, company_id)):
        return False, "This GSTIN is already registered."
    saved = _execute_commit("UPDATE companies SET gst_status=%s, gst_number=%s, pan_number=%s, state=%s "
                            "WHERE company_id=%s", (status, gstin or None, pan or None, state, company_id))
    return bool(saved), "GST details saved." if saved else "Could not save. Please try again."


def hsn_codes(company_id):
    return _fetch_all("SELECT code, description, gst_rate, category FROM hsn_codes "
                      "WHERE company_id=%s ORDER BY code", (company_id,))


def save_hsn(company_id, code, description, rate, category):
    return _execute_commit("""INSERT INTO hsn_codes(company_id, code, description, gst_rate, category)
        VALUES(%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE description=VALUES(description),
        gst_rate=VALUES(gst_rate), category=VALUES(category)""", (company_id, code, description, rate, category))


def delete_hsn(company_id, code):
    return _execute_commit("DELETE FROM hsn_codes WHERE company_id=%s AND code=%s", (company_id, code))


def apply_to_products(company_id, code, rate, pricing):
    return _execute_commit("UPDATE products SET tax_rate=%s, tax_pricing=%s WHERE company_id=%s AND hsn_code=%s",
                           (rate, pricing, company_id, code))


def products_for_check(company_id):
    return _fetch_all(f"SELECT {product_label('products')} AS product_name, hsn_code, tax_rate FROM products WHERE company_id=%s", (company_id,))


def supplier_gstins(company_id):
    return _fetch_all("SELECT company_name, gst_number FROM suppliers WHERE company_id=%s", (company_id,))


SALES = """SELECT s.sale_date AS day, s.bill_number, s.customer_name AS party, b.gstin, 0 AS party_id,
    s.hsn_code AS hsn, s.quantity, s.gst_rate AS rate, s.taxable_amount AS taxable, s.gst_amount AS gst,
    s.total_amount AS amount, c.gst AS bill_gst, c.discount
    FROM sales s
    LEFT JOIN sale_bills b ON b.company_id=s.company_id AND b.bill_number=s.bill_number
    LEFT JOIN bill_charges c ON c.company_id=s.company_id AND c.kind='sale' AND c.bill_number=s.bill_number
    WHERE s.company_id=%s AND s.sale_date BETWEEN %s AND %s"""

PURCHASES = """SELECT p.purchase_date AS day, p.bill_number, d.company_name AS party, d.gst_number AS gstin,
    p.supplier_id AS party_id, pr.hsn_code AS hsn, p.quantity, NULL AS rate, NULL AS taxable, NULL AS gst,
    p.total_amount AS amount, c.gst AS bill_gst, c.discount
    FROM purchases p
    LEFT JOIN suppliers d ON d.supplier_id=p.supplier_id
    LEFT JOIN products pr ON pr.product_id=p.product_id
    LEFT JOIN bill_charges c ON c.company_id=p.company_id AND c.kind='purchase'
        AND c.party_id=p.supplier_id AND c.bill_number=p.bill_number
    WHERE p.company_id=%s AND p.purchase_date BETWEEN %s AND %s"""


def gst_lines(company_id, kind, start, end, own_gstin):
    """One row per bill line with taxable value and CGST, SGST, IGST."""
    rows = _fetch_all(SALES if kind == "sale" else PURCHASES, (company_id, start, end))
    totals = {}
    for r in rows:
        key = (r["party_id"], r["bill_number"])
        totals[key] = totals.get(key, 0) + money(r["amount"])
    result = []
    for r in rows:
        if r["rate"] is not None:       # taxed line by line when it was saved
            rate, taxable, gst = money(r["rate"]), money(r["taxable"]), money(r["gst"])
        else:                           # share the bill's GST and discount by line value
            total = totals[(r["party_id"], r["bill_number"])]
            share = money(r["amount"]) / total if total else 0
            taxable = money(money(r["amount"]) - money(r["discount"] or 0) * share)
            gst = money(money(r["bill_gst"] or 0) * share)
            rate = money(gst * 100 / taxable) if taxable else money(0)
        cgst, sgst, igst = split_gst(gst, own_gstin, r["gstin"])
        result.append({"Date": r["day"], "Bill": r["bill_number"], "Party": r["party"] or "",
                       "GSTIN": r["gstin"] or "", "HSN/SAC": r["hsn"] or "", "Qty": float(r["quantity"]),
                       "Rate %": float(rate), "Taxable": float(taxable), "CGST": float(cgst),
                       "SGST": float(sgst), "IGST": float(igst), "GST": float(gst),
                       "Total": float(taxable + gst)})
    return result