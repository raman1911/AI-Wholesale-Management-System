"""Home dashboard, laid out like the other pages.

The owner sees the money figures. Employees see only their own work areas.
"""
import json
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import streamlit as st

from dashboard.pages.reports_page import table
from database import get_products
from database.billing_db import get_returns, opening_balances
from database.core_db import DatabaseError
from database.finance_db import add_due_recurring, add_due_salaries, get_expenses
from database.purchases_db import get_bills, get_orders
from database.reports_db import get_sale_lines, money_totals, recent_payments
from database.sales_db import get_sale_bills
from database.users_db import get_company_details, get_employees
from utils.dashboard_charts import RED, VIOLET, kpi_cards, short_money, top_bar, trend_chart
from utils.helpers import figures, show_quantity
from utils.rules import active, label
from utils.ui import can, section

log = logging.getLogger("dashboard")

RECENT_DAYS = 30       # for top selling and slow moving products
EXPIRY_DAYS = 30       # warn this many days before expiry
OVERDUE_DAYS = 30      # an unpaid customer bill older than this is overdue
IST = timezone(timedelta(hours=5, minutes=30))
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y")


def go(page):
    st.session_state["menu"] = page


def home_page(company_id):
    add = "➕ Add sale" if can("Sales", "New sale") else None
    top_bar(company_id, "Home", add, on_add=lambda: go("💰 Sales"))
    try:
        show_home(company_id)
    except DatabaseError as error:
        st.error(str(error))
    except Exception:      # the details go to the terminal, not to the user
        log.exception("Dashboard error")
        st.error("The dashboard could not be loaded. Please refresh the page. "
                 "If this continues, contact your administrator.")


def show_home(company_id):
    user = st.session_state["user"]
    owner = user["role"] == "Admin"
    now = datetime.now(IST)
    hello = "Good morning" if now.hour < 12 else "Good afternoon" if now.hour < 17 else "Good evening"
    company = (get_company_details(company_id) or {}).get("company_name") or "your business"
    st.caption(f"{hello}, {'Admin' if owner else user['username']}. "
               f"{company} on {now:%A, %d %B %Y}.")

    may = {"sales": owner or can("Sales"), "purchases": owner or can("Purchase"),
           "stock": owner or can("Products")}
    data = {
        "products": get_products(company_id) if may["stock"] or may["sales"] else [],
        "lines": get_sale_lines(company_id) if may["sales"] else [],
        "bills": get_sale_bills(company_id) if may["sales"] else [],
        "sale_returns": get_returns(company_id, "sale") if may["sales"] else [],
        "supplier_bills": get_bills(company_id) if may["purchases"] else [],
        "supplier_returns": get_returns(company_id, "purchase") if may["purchases"] else [],
    }
    titles = ["Overview", "Activity"] + (["Stock"] if may["stock"] else [])
    view = section(titles, "home")
    if view == "Overview":
        overview(company_id, owner, may, data)
    elif view == "Activity":
        activity(company_id, owner, may, data)
    else:
        stock_view(owner, may, data)


def overview(company_id, owner, may, data):
    today = date.today()
    start = today.replace(day=1)
    last_end = start - timedelta(1)
    last_start = last_end.replace(day=1)
    same_day = min(last_start + timedelta(today.day - 1), last_end)     # compare equal numbers of days
    bills, supplier_bills = data["bills"], data["supplier_bills"]
    cost = {p["product_id"]: float(p["purchase_price"] or 0) for p in data["products"]}

    def sold(a, b):
        return figures(a, b, data["lines"], bills, data["sale_returns"], cost)

    def bought(a, b):
        return sum(float(x["total"]) for x in supplier_bills if a <= x["bill_date"] <= b)

    def change(new, old):
        return f"{(new - old) / abs(old) * 100:+.1f}% from last month" if old else None

    st.subheader("Today", anchor=False)
    cards = []
    if may["sales"]:
        cards += [("Sales", short_money(sold(today, today)[0])),
                  ("Bills", sum(1 for b in bills if b["sale_date"] == today))]
    if may["purchases"]:
        cards += [("Purchases", short_money(bought(today, today))),
                  ("Orders waiting", sum(1 for o in get_orders(company_id) if o["status"] == "Waiting"))]
    if cards:
        kpi_cards(cards)

    expenses = load_expenses(company_id) if owner else []
    st.subheader("This month", anchor=False)
    month = []
    if may["sales"]:
        month.append(("Sales", sold(start, today)[0], change(sold(start, today)[0], sold(last_start, same_day)[0])))
    if may["purchases"]:
        month.append(("Purchases", bought(start, today),
                      change(bought(start, today), bought(last_start, same_day))))
    if owner:
        month += [("Gross profit (est.)", sold(start, today)[1], None),
                  ("Expenses", sum(e["amount"] for e in expenses if start <= e["expense_date"] <= today), None)]
    if month:
        for column, (title, value, delta) in zip(st.columns(len(month)), month):
            column.metric(title, short_money(value), delta, border=True)

    if owner:
        st.subheader("Money position", anchor=False)
        totals = money_totals(company_id, start, today)
        receive = sum(max(b["left"], 0) for b in bills)
        pay = sum(max(float(b["total"]) - float(b["paid"]), 0) for b in supplier_bills)
        pay += sum(r["left"] for r in opening_balances(company_id).values())
        cash = (float(totals["capital"]) + float(totals["received"])
                - float(totals["to_suppliers"]) - float(totals["expenses"]))
        kpi_cards([("To receive", short_money(receive)), ("To pay", short_money(pay)),
                   ("Cash in hand (est.)", short_money(cash)), ("Net balance", short_money(receive - pay))])

    chart, alerts = st.columns([2, 1])
    with chart:
        if may["sales"] or may["purchases"]:
            sales_vs_purchases(sold, bought, today)
    with alerts.container(border=True):
        st.markdown("**Needs attention**")
        notes = []
        if may["stock"]:
            in_use = active(data["products"])
            out = sum(1 for p in in_use if p["stock_quantity"] <= 0)
            low = sum(1 for p in in_use if 0 < p["stock_quantity"] <= (p["minimum_stock"] or 0))
            notes += [f"{out} product(s) out of stock"] if out else []
            notes += [f"{low} product(s) low on stock"] if low else []
        late = [b["left"] for b in bills if b["left"] > 0 and b["sale_date"] < today - timedelta(OVERDUE_DAYS)]
        if late:
            notes.append(f"{len(late)} customer bill(s) over {OVERDUE_DAYS} days: {short_money(sum(late))}")
        owed = [float(b["total"]) - float(b["paid"]) for b in supplier_bills if b["total"] > b["paid"]]
        if owed:
            notes.append(f"{len(owed)} supplier bill(s) to pay: {short_money(sum(owed))}")
        for note in notes:
            st.warning(note)
        if not notes:
            st.success("Nothing needs attention.")
    quick_actions()


def sales_vs_purchases(sold, bought, today):
    with st.container(border=True):
        title, choice = st.columns([3, 1.4], vertical_alignment="center")
        title.markdown("**Sales and purchases**")
        span = choice.selectbox("Period", ["Last 7 days", "Last 30 days", "Last 12 months"],
                                label_visibility="collapsed")
        if span == "Last 12 months":
            index = today.year * 12 + today.month - 12
            starts = [date((index + n) // 12, (index + n) % 12 + 1, 1) for n in range(12)]
            periods = [(d, date(d.year + d.month // 12, d.month % 12 + 1, 1) - timedelta(1)) for d in starts]
            names = [f"{d:%b %y}" for d in starts]
        else:
            days = 7 if span == "Last 7 days" else 30
            periods = [(today - timedelta(n), today - timedelta(n)) for n in range(days - 1, -1, -1)]
            names = [f"{d:%d %b}" for d, _ in periods]
        sales = [sold(a, b)[0] for a, b in periods]
        purchases = [bought(a, b) for a, b in periods]
        if any(sales) or any(purchases):
            st.pyplot(trend_chart(names, {"Sales": (sales, VIOLET), "Purchases": (purchases, RED)}))
        else:
            st.caption("No sales or purchases in this period.")


def quick_actions():
    actions = [a for a in (
        ("New sale", "💰 Sales", can("Sales", "New sale")),
        ("Add product", "📦 Products", can("Products", "Add")),
        ("Add supplier", "🤝 Suppliers", can("Suppliers", "Add")),
        ("Purchases", "🛒 Purchase", can("Purchase")),
        ("Expenses", "💸 Expenses", can("Capital & Expenses", "Add")),
        ("Reports", "📊 Reports", can("Reports"))) if a[2]]
    if actions:
        st.subheader("Quick actions", anchor=False)
        for column, (text, page, _) in zip(st.columns(len(actions)), actions):
            column.button(text, on_click=go, args=(page,), width="stretch", key=f"quick_{text}")


def load_expenses(company_id):
    # adds this month's salaries and repeating expenses, as the Expenses page does
    add_due_recurring(company_id)
    add_due_salaries(company_id, get_employees(company_id))
    return [e for e in get_expenses(company_id) if not e["cancelled"]]


def block(title, rows, money=("Amount",)):
    """A heading and its list. Nothing is drawn when there are no rows."""
    if rows:
        st.subheader(title, anchor=False)
        table(rows, money)
    return bool(rows)


def activity(company_id, owner, may, data):
    newest = sorted(data["bills"], key=lambda b: b["sale_date"], reverse=True)[:5]
    shown = block("Recent sales", [{"Date": b["sale_date"], "Bill": b["bill_number"],
                                    "Customer": b["customer_name"] or "-", "Amount": float(b["total"])}
                                   for b in newest])
    newest = sorted(data["supplier_bills"], key=lambda b: b["bill_date"], reverse=True)[:5]
    shown |= block("Recent purchases", [{"Date": b["bill_date"], "Bill": b["bill_number"],
                                         "Supplier": b["company_name"], "Amount": float(b["total"])}
                                        for b in newest])
    if owner:
        shown |= block("Recent payments", [{"Date": p["paid_date"], "Type": p["kind"], "Name": p["party"] or "-",
                                            "Mode": p["mode"], "Amount": float(p["amount"])}
                                           for p in recent_payments(company_id)])
    back = ([("From customer", r) for r in data["sale_returns"][:5]]
            + [("To supplier", r) for r in data["supplier_returns"][:5]])
    back.sort(key=lambda x: (x[1]["return_date"], x[1]["return_id"]), reverse=True)
    shown |= block("Recent returns", [{"Date": r["return_date"], "Type": kind, "Bill": r["bill_number"],
                                       "Product": r["product_name"] or "-", "Quantity": r["quantity"],
                                       "Amount": float(r["amount"])} for kind, r in back[:5]])
    if not shown:
        st.info("No entries yet. Sales, purchases and payments will appear here.")


def expiry_date(product):
    """Read from a product specification called Expiry or Expiry Date."""
    try:
        specs = json.loads(product.get("specifications") or "{}")
    except ValueError:
        return None
    for name, value in specs.items():
        if " ".join(name.lower().split()) in ("expiry", "expiry date"):
            for pattern in DATE_FORMATS:
                try:
                    return datetime.strptime(str(value).strip(), pattern).date()
                except ValueError:
                    pass
    return None


def stock_view(owner, may, data):
    today = date.today()
    products, in_use = data["products"], active(data["products"])
    out = [{"Product": label(p), "Stock": p["stock_quantity"]} for p in in_use if p["stock_quantity"] <= 0]
    low = [{"Product": label(p), "Stock": p["stock_quantity"], "Minimum": p["minimum_stock"]}
           for p in in_use if 0 < p["stock_quantity"] <= (p["minimum_stock"] or 0)]
    cards = [("Products", len(in_use)), ("Low stock", len(low)), ("Out of stock", len(out))]
    if owner:
        value = sum(float(p["purchase_price"] or 0) * max(p["stock_quantity"], 0) for p in products)
        cards.append(("Stock value", short_money(value)))
    kpi_cards(cards)

    block("Low stock", low)
    block("Out of stock", out)
    expiring = []
    for p in products:
        day = expiry_date(p)
        if day and p["stock_quantity"] > 0 and day <= today + timedelta(EXPIRY_DAYS):
            left = (day - today).days
            expiring.append({"Product": label(p), "Stock": p["stock_quantity"], "Expiry date": day,
                             "Status": "Expired" if left < 0 else f"{left} days left"})
    block("Expiring products", sorted(expiring, key=lambda r: r["Expiry date"]))

    if not may["sales"]:
        return
    since = today - timedelta(RECENT_DAYS - 1)
    names = {p["product_id"]: label(p) for p in products}
    sold, last_sale = defaultdict(float), {}
    for x in data["lines"]:
        key = x["product_id"]
        last_sale[key] = max(x["sale_date"], last_sale.get(key, x["sale_date"]))
        if since <= x["sale_date"] <= today:
            sold[key] += float(x["quantity"])
    block(f"Top selling ({RECENT_DAYS} days)",
          [{"Product": names[k], "Quantity sold": show_quantity(v)}
           for k, v in sorted(sold.items(), key=lambda x: -x[1]) if k in names][:5])
    still = []
    for p in in_use:      # in stock, not new, and no sale in the period
        key, added = p["product_id"], p.get("created_at")
        if p["stock_quantity"] > 0 and key not in sold and not (added and added.date() > since):
            still.append({"Product": names[key], "Stock": p["stock_quantity"], "Last sale": last_sale.get(key)})
    still.sort(key=lambda r: r["Last sale"] or date.min)
    for row in still:
        row["Last sale"] = str(row["Last sale"] or "Never sold")
    block(f"Slow moving (no sale in {RECENT_DAYS} days)", still[:10])