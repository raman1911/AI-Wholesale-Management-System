"""reports: report, more_reports in one file."""
import pandas as pd
import seaborn as sns
from collections import defaultdict
from datetime import date, timedelta
from io import BytesIO
from xml.sax.saxutils import escape
from matplotlib.figure import Figure
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from database import get_products, hr_db as hr
from database.billing_db import get_returns, opening_balances
from database.purchases_db import get_bills
from database.reports_db import get_money_received, get_sale_lines, get_sales_by_person
from database.sales_db import get_sale_bills
from utils.documents import BLUE, header
from utils.rules import active, label
from database.finance_db import get_expenses
from utils.helpers import figures


# ========== report ==========
# Numbers, advice and the PDF for daily, monthly and annual reports.

def period(kind, day):
    """(start, end, previous start, previous end, title)"""
    if kind == "Daily":
        return day, day, day - timedelta(1), day - timedelta(1), day.strftime("%d %B %Y")
    if kind == "Monthly":
        start = day.replace(day=1)
        end = (start + timedelta(32)).replace(day=1) - timedelta(1)
        last = start - timedelta(1)
        return start, end, last.replace(day=1), last, start.strftime("%B %Y")
    return (date(day.year, 1, 1), date(day.year, 12, 31),
            date(day.year - 1, 1, 1), date(day.year - 1, 12, 31), str(day.year))


def between(rows, field, start, end):
    return [r for r in rows if str(start) <= str(r[field])[:10] <= str(end)]


def ranked(rows, key, value, limit=8):
    totals = defaultdict(float)
    for r in rows:
        totals[r[key] or "Other"] += float(r[value])
    return sorted(totals.items(), key=lambda x: -x[1])[:limit]


def build_report(company_id, kind, day):
    start, end, p_start, p_end, title = period(kind, day)
    products = get_products(company_id) or []
    lines, bills, purchases = get_sale_lines(company_id), get_sale_bills(company_id), get_bills(company_id)
    for line in lines:
        line["item"] = label(line) if line["product_name"] else "Deleted product"
        line["cost"] = float(line["purchase_price"] or 0) * line["quantity"]

    def figures(a, b):
        sold, made = between(lines, "sale_date", a, b), between(bills, "sale_date", a, b)
        sales = sum(float(x["total_amount"]) for x in sold)
        discount = sum(x["discount"] for x in made)
        return {"Sales": sales - discount, "Gross profit": sales - discount - sum(x["cost"] for x in sold),
                "Purchases": sum(float(x["total"]) for x in between(purchases, "bill_date", a, b)),
                "Bills": len(made)}

    now, before = figures(start, end), figures(p_start, p_end)
    sold = between(lines, "sale_date", start, end)
    made = between(bills, "sale_date", start, end)
    # one bar for each month in an annual report, otherwise for each day
    size = 7 if kind == "Annual" else 10
    trend_rows = between(lines, "sale_date", end - timedelta(6) if kind == "Daily" else start, end)
    trend = defaultdict(float)
    for x in trend_rows:
        trend[str(x["sale_date"])[:size]] += float(x["total_amount"])

    sold_ids = {x["product_id"] for x in sold}
    low = [p for p in active(products) if p["stock_quantity"] <= p["minimum_stock"]]
    unsold = [p for p in products if p["stock_quantity"] > 0 and p["product_id"] not in sold_ids]
    to_collect = sum(b["left"] for b in bills)
    to_pay = sum(max(float(b["total"]) - float(b["paid"]), 0) for b in purchases)
    to_pay += sum(r["left"] for r in opening_balances(company_id).values())
    data = {"kind": kind, "title": f"{kind} Business Report - {title}", "now": now, "before": before,
            "trend": sorted(trend.items()), "products": ranked(sold, "item", "total_amount"),
            "categories": ranked(sold, "category", "total_amount"),
            "customers": ranked(made, "customer_name", "total", 5),
            "suppliers": ranked(between(purchases, "bill_date", start, end), "company_name", "total", 5),
            "modes": sorted((r["mode"], float(r["amount"])) for r in get_money_received(company_id, start, end)),
            "stock_value": sum(float(p["purchase_price"] or 0) * p["stock_quantity"] for p in products),
            "to_collect": to_collect, "to_pay": to_pay, "low": low}

    notes = []
    if not sold:
        notes.append("No sales were recorded in this period.")
    else:
        if before["Sales"]:
            change = (now["Sales"] - before["Sales"]) / before["Sales"] * 100
            notes.append(f"Sales {'rose' if change >= 0 else 'fell'} {abs(change):.1f}% against the previous period.")
        margin = now["Gross profit"] / now["Sales"] * 100 if now["Sales"] else 0
        notes.append(f"Estimated gross margin is {margin:.1f}%.")
        notes.append(f"{data['products'][0][0]} earned the most. Keep it well stocked.")
    if low:
        notes.append(f"Reorder soon: {len(low)} product(s) are at or below minimum stock.")
    if unsold and sold:
        notes.append(f"{len(unsold)} stocked product(s) had no sale. Consider offers or smaller orders.")
    if to_collect > 0:
        notes.append(f"Follow up Rs. {to_collect:,.2f} pending from customers.")
    if to_pay > 0:
        notes.append(f"Plan payment of Rs. {to_pay:,.2f} owed to suppliers.")
    data["notes"] = notes
    return data


def summary_rows(data):
    rows = [(n, data["now"][n], data["before"][n]) for n in data["now"]]
    return [{"Measure": n, "This period": round(a, 2), "Previous period": round(b, 2)} for n, a, b in rows]


def trend_image(trend):
    figure = Figure(figsize=(7, 2.6), layout="constrained")
    ax = figure.subplots()
    sns.barplot(x=[k[5:] for k, _ in trend], y=[v for _, v in trend], color="#6C4CF1", ax=ax)
    ax.tick_params(axis="x", rotation=45, labelsize=7)
    ax.tick_params(axis="y", labelsize=8)
    ax.set_ylabel("Rs.", fontsize=8)
    sns.despine(ax=ax)
    picture = BytesIO()
    figure.savefig(picture, format="png", dpi=180)
    picture.seek(0)
    return Image(picture, width=175 * mm, height=65 * mm)


def report_pdf(company, data):
    styles = getSampleStyleSheet()
    text = lambda v, style="Normal": Paragraph(escape(str(v)), styles[style])
    story = header(company) + [text(data["title"], "Heading1"), text("Summary", "Heading2")]

    def table(head, rows):
        t = Table([head] + rows, hAlign="LEFT", colWidths=[176 * mm / len(head)] * len(head))
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), BLUE), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey)]))
        return t

    story.append(table(["Measure (Rs. / count)", "This period", "Previous period"],
                       [[r["Measure"]] + [f"{r[k]:,.0f}" if r["Measure"] == "Bills" else f"{r[k]:,.2f}" for k in ("This period", "Previous period")]
                        for r in summary_rows(data)]))
    story += [text(f"Stock value: Rs. {data['stock_value']:,.2f}   To collect: Rs. {data['to_collect']:,.2f}   "
                   f"To pay: Rs. {data['to_pay']:,.2f}"),
              text("Findings and recommendations", "Heading2")]
    story += [text(f"{n}. {note}") for n, note in enumerate(data["notes"], start=1)]

    if data["trend"]:
        story += [text("Sales trend", "Heading2"), trend_image(data["trend"])]

    for title, key in (("Top products", "products"), ("Sales by category", "categories"),
                       ("Top customers", "customers"), ("Money received by mode", "modes"),
                       ("Purchases by supplier", "suppliers")):
        if data[key]:
            story += [Spacer(1, 6), KeepTogether([text(title, "Heading2"),
                      table(["Sr No", "Name", "Amount (Rs.)"],
                            [[n, text(k), f"{v:,.2f}"] for n, (k, v) in enumerate(data[key], start=1)])])]

    story += [Spacer(1, 10), text("Profit is an estimate based on current purchase prices.", "Italic")]
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=17 * mm, rightMargin=17 * mm).build(story)
    return buffer.getvalue()


# ========== more_reports ==========
# Profit and loss, returns and employee figures for the Reports page.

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