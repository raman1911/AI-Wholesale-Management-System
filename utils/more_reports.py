"""Profit and loss, returns and employee figures for the Reports page."""
import pandas as pd

from database import hr_db as hr
from database.expense_db import get_expenses
from database.report_db import get_sale_lines, get_sales_by_person
from database.returns_db import get_returns
from database.sale_bills_db import get_sale_bills
from database import get_products
from utils.profit import figures


def profit_and_loss(company_id, start, end):
    """(statement, expenses by category). An estimate that uses current purchase prices."""
    cost = {p["product_id"]: float(p["purchase_price"] or 0) for p in get_products(company_id) or []}
    lines, bills = get_sale_lines(company_id), get_sale_bills(company_id)
    returns = get_returns(company_id, "sale")
    inside = lambda day: start <= day <= end
    gross_sales = sum(float(x["total_amount"]) for x in lines if inside(x["sale_date"]))
    discounts = sum(b["discount"] for b in bills if inside(b["sale_date"]))
    returned = sum(float(r["amount"]) for r in returns if inside(r["return_date"]))
    delivery = sum(b["delivery"] for b in bills if inside(b["sale_date"]))
    net, gross_profit = figures(start, end, lines, bills, returns, cost)
    by_category = {}
    for e in get_expenses(company_id):
        if not e["cancelled"] and inside(e["expense_date"]):
            by_category[e["category"]] = by_category.get(e["category"], 0) + e["amount"]
    spent = sum(by_category.values())
    rows = [("Gross sales", gross_sales), ("Less: discounts", -discounts), ("Less: sales returns", -returned),
            ("Net sales", net), ("Less: cost of goods sold", -(net - gross_profit)), ("Gross profit", gross_profit),
            ("Add: delivery charges received", delivery)]
    rows += [(f"Less: {name}", -amount) for name, amount in sorted(by_category.items())]
    rows += [("Total expenses", -spent), ("Net profit / loss", gross_profit + delivery - spent)]
    statement = pd.DataFrame([(n, round(v, 2) + 0.0) for n, v in rows], columns=["Particulars", "Amount (Rs.)"])
    expenses = pd.DataFrame(sorted(by_category.items(), key=lambda x: -x[1]), columns=["Category", "Amount"])
    return statement, expenses


def returns_table(company_id, start, end):
    rows = []
    for kind, label in (("sale", "Sales return"), ("purchase", "Purchase return")):
        for r in get_returns(company_id, kind):
            if start <= r["return_date"] <= end:
                rows.append({"Date": r["return_date"], "Type": label, "Bill": r["bill_number"],
                             "Product": r["product_name"] or "Deleted product",
                             "Supplier": (r["company_name"] or "-") if kind == "purchase" else "-",
                             "Quantity": float(r["quantity"]), "Amount": float(r["amount"]),
                             "Reason": r["reason"] or "-"})
    columns = ["Date", "Type", "Bill", "Product", "Supplier", "Quantity", "Amount", "Reason"]
    return pd.DataFrame(rows, columns=columns).sort_values("Date", ascending=False)


def employee_table(company_id, start, end):
    """One row for each employee: attendance, leave, salary paid and sales billed."""
    people = hr.staff(company_id, active_only=False)
    days = hr.attendance(company_id, start, end)
    leave = [r for r in hr.leaves(company_id) if r["status"] == "Approved" and start <= r["from_date"] <= end]
    slips = [s for s in hr.payroll(company_id) if s["status"] == "Paid" and start <= s["paid_date"] <= end]
    sold = {r["user_id"]: r for r in get_sales_by_person(company_id, start, end)}
    rows = []
    for p in people:
        mine = [d["status"] for d in days if d["user_id"] == p["user_id"]]
        sale = sold.get(p["user_id"], {})
        rows.append({"Employee": p["name"], "Designation": p["role"] or "-",
                     "Status": "Inactive" if p["is_active"] == 0 else "Active",
                     "Present": mine.count("Present"), "Half days": mine.count("Half day"),
                     "Absent": mine.count("Absent"),
                     "Leave days": sum(r["days"] for r in leave if r["user_id"] == p["user_id"]),
                     "Salary paid": sum(float(s["net"]) for s in slips if s["user_id"] == p["user_id"]),
                     "Bills": int(sale.get("bills", 0)), "Sales": float(sale.get("sales") or 0)})
    return pd.DataFrame(rows)