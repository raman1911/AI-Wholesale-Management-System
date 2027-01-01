"""reports_db: report_db, dashboard_db, notifications_db in one file."""
from database.core_db import _execute_commit, _fetch_all, _fetch_one, actor, product_label
from datetime import date, datetime, timedelta
from utils.rules import suspicious
from database.billing_db import entries
from database.users_db import full_history


# ========== report_db ==========
# Data for reports, and reports saved inside the app.

def get_sale_lines(company_id):
    return _fetch_all("""SELECT s.sale_date, s.product_id, s.quantity, s.total_amount, s.bill_number, p.product_name,
                         p.category, COALESCE(s.cost_price, p.purchase_price) AS purchase_price, p.unit_quantity, p.packaging_type, p.unit_measure
                         FROM sales s LEFT JOIN products p ON p.product_id = s.product_id
                         WHERE s.company_id=%s""", (company_id,))


def get_money_received(company_id, start, end):
    return _fetch_all("""SELECT mode, SUM(amount) AS amount FROM sale_payments
                         WHERE company_id=%s AND paid_date BETWEEN %s AND %s GROUP BY mode""",
                      (company_id, start, end))


def save_report(company_id, title, saved_by, pdf):
    return _execute_commit("INSERT INTO saved_reports(company_id, title, saved_by, pdf, created_by) VALUES(%s,%s,%s,%s,%s)",
                           (company_id, title, saved_by, pdf, actor()))


def list_reports(company_id):
    return _fetch_all("""SELECT report_id, title, saved_by, saved_at FROM saved_reports
                         WHERE company_id=%s ORDER BY report_id DESC LIMIT 50""", (company_id,))


def get_report_pdf(company_id, report_id):
    row = _fetch_one("SELECT pdf FROM saved_reports WHERE company_id=%s AND report_id=%s", (company_id, report_id))
    return bytes(row["pdf"]) if row else b""


def get_sales_by_person(company_id, start, end):
    return _fetch_all("""SELECT created_by AS user_id, COUNT(DISTINCT bill_number) AS bills,
                         SUM(total_amount) AS sales FROM sales
                         WHERE company_id=%s AND sale_date BETWEEN %s AND %s GROUP BY created_by""",
                      (company_id, start, end))


# ========== dashboard_db ==========
# Latest payments for the dashboard. Every query is limited to one company.

def recent_payments(company_id, limit=8):
    """Money received from customers and money paid to suppliers and for expenses, newest first."""
    query = """
        SELECT * FROM (
            SELECT p.paid_date, 'Received' AS kind, p.mode, p.amount, p.created_at,
                   (SELECT MAX(s.customer_name) FROM sales s
                    WHERE s.company_id=p.company_id AND s.bill_number=p.bill_number) AS party
            FROM sale_payments p WHERE p.company_id=%s
            UNION ALL
            SELECT p.paid_date, 'Paid to supplier', p.mode, p.amount, p.created_at, s.company_name
            FROM purchase_payments p LEFT JOIN suppliers s ON s.supplier_id=p.supplier_id
            WHERE p.company_id=%s
            UNION ALL
            SELECT p.paid_date, 'Expense', p.mode, p.amount, p.created_at, COALESCE(NULLIF(e.payee,''), e.category)
            FROM expense_payments p JOIN expenses e ON e.expense_id=p.expense_id AND e.company_id=p.company_id
            WHERE p.company_id=%s
        ) AS all_payments
        ORDER BY paid_date DESC, created_at DESC LIMIT %s"""
    return _fetch_all(query, (company_id, company_id, company_id, limit))


def money_totals(company_id, month_start, day):
    """All money in and out till now, and what customers paid this month."""
    query = """
        SELECT
          (SELECT COALESCE(SUM(amount),0) FROM sale_payments WHERE company_id=%s) AS received,
          (SELECT COALESCE(SUM(amount),0) FROM purchase_payments WHERE company_id=%s) AS to_suppliers,
          (SELECT COALESCE(SUM(amount),0) FROM expense_payments WHERE company_id=%s) AS expenses,
          (SELECT COALESCE(SUM(CASE WHEN kind='Owner withdrawal' THEN -amount ELSE amount END),0)
             FROM capital_entries WHERE company_id=%s) AS capital,
          (SELECT COALESCE(SUM(amount),0) FROM sale_payments
             WHERE company_id=%s AND paid_date BETWEEN %s AND %s) AS received_month"""
    return _fetch_all(query, (company_id,) * 5 + (month_start, day))[0]


# ========== notifications_db ==========
# Alerts built from saved records, with read marks and preferences for each user.

CATEGORIES = ["Low stock", "Out of stock", "Customer payment", "Supplier payment", "Purchase order",
              "Goods receiving", "Sales return", "Purchase return", "Expiry", "Payment success"]
ADMIN_CATEGORIES = ["Employee", "Security"]


def _alert(key, category, priority, message, day=None):
    return {"key": key, "Category": category, "Priority": priority, "Message": message,
            "Date": str(day or date.today())[:10]}


def alerts(company_id, admin):
    c = (company_id,)
    today, week = date.today(), date.today() - timedelta(days=7)
    since = (company_id, week)
    out = []
    for p in _fetch_all(f"""SELECT product_id, {product_label('products')} AS product_name, stock_quantity FROM products WHERE company_id=%s
                           AND is_active=1 AND (stock_quantity<=0 OR stock_quantity<=minimum_stock)""", c):
        empty = p["stock_quantity"] <= 0
        out.append(_alert(f"{'out' if empty else 'low'}:{p['product_id']}",
                          "Out of stock" if empty else "Low stock", "Critical" if empty else "Warning",
                          f"{p['product_name']}: {p['stock_quantity']} left"))

    suppliers = {r["supplier_id"]: r["company_name"] for r in
                 _fetch_all("SELECT supplier_id, company_name FROM suppliers WHERE company_id=%s", c)}
    customers = {r["bill_number"]: r["customer_name"] for r in
                 _fetch_all("SELECT bill_number, customer_name FROM sales WHERE company_id=%s", c)}
    for kind, category, verb in (("sale", "Customer payment", "Collect"), ("purchase", "Supplier payment", "Pay")):
        for (party, bill), left in entries(company_id, kind).groupby(["party", "bill"]).amount.sum().round(2).items():
            if left > 0:
                name = customers.get(bill) if kind == "sale" else suppliers.get(party)
                out.append(_alert(f"due:{kind}:{party}:{bill}", category, "Warning",
                                  f"{verb} ₹{left:,.2f}: {name or 'Unknown'}, bill {bill}"))

    for o in _fetch_all("""SELECT order_id, status, order_date FROM purchase_orders WHERE company_id=%s
                           AND (status='Waiting' OR order_date>=%s)""", since):
        out.append(_alert(f"order:{o['order_id']}:{o['status']}", "Purchase order", "Info",
                          f"Order {o['order_id']} is {o['status'].lower()}", o["order_date"]))
    for r in _fetch_all("""SELECT supplier_id, bill_number, MAX(created_at) AS at FROM purchases
                           WHERE company_id=%s AND created_at>=%s GROUP BY supplier_id, bill_number""", since):
        out.append(_alert(f"goods:{r['supplier_id']}:{r['bill_number']}", "Goods receiving", "Info",
                          f"Goods received from {suppliers.get(r['supplier_id'], 'supplier')}, "
                          f"bill {r['bill_number']}", r["at"]))
    for r in _fetch_all("""SELECT return_id, kind, bill_number, amount, return_date FROM returns
                           WHERE company_id=%s AND return_date>=%s""", since):
        out.append(_alert(f"return:{r['return_id']}", "Sales return" if r["kind"] == "sale" else "Purchase return",
                          "Info", f"₹{r['amount']:,.2f} returned on bill {r['bill_number']}", r["return_date"]))

    for b in _fetch_all("""SELECT batch_id, batch_no, expiry_date, bill_number FROM product_batches b
            WHERE company_id=%s AND expiry_date<=%s AND quantity > COALESCE((SELECT SUM(u.quantity)
            FROM batch_uses u WHERE u.company_id=b.company_id AND u.batch_id=b.batch_id), 0)""",
                        (company_id, today + timedelta(days=30))):
        gone = b["expiry_date"] < today
        out.append(_alert(f"expiry:{b['batch_id']}:{int(gone)}", "Expiry", "Critical" if gone else "Warning",
                          f"Batch {b['batch_no'] or '-'} (bill {b['bill_number']}) "
                          f"{'expired' if gone else 'expires'} on {b['expiry_date']}", b["expiry_date"]))

    for table, label in (("sale_payments", "received"), ("purchase_payments", "made")):
        for r in _fetch_all(f"""SELECT payment_id, bill_number, amount, paid_date FROM {table}
                                WHERE company_id=%s AND paid_date>=%s AND amount>0""", since):
            out.append(_alert(f"paid:{table}:{r['payment_id']}", "Payment success", "Info",
                              f"Payment of ₹{r['amount']:,.2f} {label}, bill {r['bill_number']}", r["paid_date"]))
    if admin:
        for r in _fetch_all("""SELECT l.leave_id, l.from_date, l.days, u.username, u.name FROM leave_requests l
                JOIN users u ON u.user_id=l.user_id WHERE l.company_id=%s AND l.status='Pending'""", c):
            out.append(_alert(f"leave:{r['leave_id']}", "Employee", "Warning",
                              f"{r['name'] or r['username']} asked for {r['days']} day(s) of leave", r["from_date"]))
        last_month = f"{today.replace(day=1) - timedelta(1):%Y-%m}"
        unpaid = _fetch_all("""SELECT COUNT(*) AS n FROM payroll WHERE company_id=%s AND status='Draft'
                               AND month_key<=%s""", (company_id, last_month))[0]["n"]
        if unpaid:
            out.append(_alert(f"payroll:{last_month}:{unpaid}", "Employee", "Warning",
                              f"{unpaid} salary record(s) up to {last_month} are not paid"))
        for number, r in enumerate(suspicious(full_history(company_id))):
            if r["Time"].date() >= week and not r["Reason"].startswith("Account locked"):
                out.append(_alert(f"sus:{r['User']}:{r['Time']:%Y%m%d%H%M%S}", "Security", "Critical",
                                  f"Suspicious sign-in by {r['User']}: {r['Reason']}", r["Time"]))
        for r in _fetch_all("""SELECT l.log_id, l.changed_by, l.changed_at, u.username FROM employee_logs l
                LEFT JOIN users u ON u.user_id=l.user_id WHERE l.company_id=%s AND l.changed_at>=%s""", since):
            out.append(_alert(f"staff:{r['log_id']}", "Employee", "Info",
                              f"Account of {r['username'] or 'a user'} changed by {r['changed_by']}", r["changed_at"]))
        for r in _fetch_all("""SELECT log_id, username, created_at FROM login_history
                WHERE company_id=%s AND event='Account locked' AND created_at>=%s""", since):
            out.append(_alert(f"lock:{r['log_id']}", "Security", "Critical",
                              f"Account locked: {r['username']}", r["created_at"]))
    return out


def activity(company_id, me):
    """What other users entered in the last 7 days, newest first."""
    since = (company_id, date.today() - timedelta(days=7), me)
    names = {r["user_id"]: r["name"] or r["username"] for r in
             _fetch_all("SELECT user_id, username, name FROM users WHERE company_id=%s", (company_id,))}
    out = []

    def add(table, columns, make, group=""):
        for r in _fetch_all(f"""SELECT {columns}, created_by, MAX(created_at) AS at FROM {table}
                WHERE company_id=%s AND created_at>=%s AND created_by<>%s
                GROUP BY {group or columns}, created_by""", since):
            key, category, message = make(r)
            out.append({"key": f"act:{key}", "Category": category, "Priority": "Info", "Message": message,
                        "By": names.get(r["created_by"], "Another user"), "Date": str(r["at"])[:16]})

    add("sales", "bill_number, SUM(total_amount) AS amount", lambda r: (
        f"sale:{r['bill_number']}", "Sale", f"Bill {r['bill_number']} made for ₹{r['amount']:,.2f}"), "bill_number")
    add("purchases", "supplier_id, bill_number, SUM(total_amount) AS amount", lambda r: (
        f"buy:{r['supplier_id']}:{r['bill_number']}", "Purchase",
        f"Supplier bill {r['bill_number']} entered for ₹{r['amount']:,.2f}"), "supplier_id, bill_number")
    add("purchase_orders", "order_id", lambda r: (
        f"order:{r['order_id']}", "Purchase order", f"Order slip {r['order_id']} made"))
    add("returns", "return_id, kind, bill_number, amount", lambda r: (
        f"return:{r['return_id']}", "Sales return" if r["kind"] == "sale" else "Purchase return",
        f"₹{r['amount']:,.2f} returned on bill {r['bill_number']}"))
    for table, key, text in (("sale_payments", "in", "received"), ("purchase_payments", "out", "paid to supplier")):
        add(table, "payment_id, bill_number, amount", lambda r: (
            f"{key}:{r['payment_id']}", "Payment", f"₹{r['amount']:,.2f} {text}, bill {r['bill_number']}"))
    add("expenses", "expense_id, category, amount", lambda r: (
        f"expense:{r['expense_id']}", "Expense", f"{r['category']}: ₹{r['amount']:,.2f}"))
    add("products", "product_id, product_name", lambda r: (
        f"product:{r['product_id']}", "Product", f"Product added: {r['product_name']}"))
    add("suppliers", "supplier_id, company_name", lambda r: (
        f"supplier:{r['supplier_id']}", "Supplier", f"Supplier added: {r['company_name']}"))
    return sorted(out, key=lambda x: x["Date"], reverse=True)


def read_keys(company_id, user_id):
    return {r["alert_key"] for r in _fetch_all(
        "SELECT alert_key FROM notification_reads WHERE company_id=%s AND user_id=%s", (company_id, user_id))}


def mark(company_id, user_id, keys, read=True):
    query = ("INSERT IGNORE INTO notification_reads(company_id, user_id, alert_key) VALUES(%s,%s,%s)" if read else
             "DELETE FROM notification_reads WHERE company_id=%s AND user_id=%s AND alert_key=%s")
    return all([_execute_commit(query, (company_id, user_id, key)) for key in keys])


def hidden_categories(company_id, user_id):
    return {r["category"] for r in _fetch_all(
        "SELECT category FROM notification_hidden WHERE company_id=%s AND user_id=%s", (company_id, user_id))}


def save_hidden(company_id, user_id, categories):
    _execute_commit("DELETE FROM notification_hidden WHERE company_id=%s AND user_id=%s", (company_id, user_id))
    for name in categories:
        _execute_commit("INSERT INTO notification_hidden(company_id, user_id, category) VALUES(%s,%s,%s)",
                        (company_id, user_id, name))