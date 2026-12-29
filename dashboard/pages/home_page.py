"""Home dashboard. The owner sees the money figures. Employees see only their own work areas.

Nothing is shown when it has no value or no entries.
"""
import json
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import streamlit as st

from database import get_products
from database.billing_db import opening_balances
from database.auth_db import get_company_details, get_employees
from database.expense_db import add_due_recurring, add_due_salaries, get_expenses
from database.dashboard_db import money_totals, recent_payments
from database.purchase_orders_db import get_orders
from database.purchases_db import get_bills
from database.report_db import get_sale_lines
from database.returns_db import get_returns
from database.sale_bills_db import get_sale_bills
from database.suppliers_db import get_suppliers
from database.utils_db import DatabaseError
from utils.access import can
from utils.dashboard_charts import RED, VIOLET, bar_chart, short, trend_chart
from utils.numbers import show_quantity
from utils.suppliers import active, label
from utils.dashboard_charts import header
from utils.dashboard_charts import kpi_cards
from utils.dashboard_charts import short_money
from database.billing_db import query_value
from database.billing_db import period_total
from database.billing_db import dues
from database.inventory_db import stock_counts
import pandas as pd
import seaborn as sns
import matplotlib.pyplot as plt
from database.utils_db import _fetch_all

log = logging.getLogger("dashboard")

RECENT_DAYS = 30       # for top selling and slow moving products
EXPIRY_DAYS = 30       # warn this many days before expiry
OVERDUE_DAYS = 30      # an unpaid customer bill older than this is overdue
IST = timezone(timedelta(hours=5, minutes=30))
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y")


def go(page):
    st.session_state["menu"] = page


def rupees(value):
    return f"-₹{-value:,.2f}" if value < 0 else f"₹{value:,.2f}"


def brief(value):
    return f"-₹{short(-value)}" if value < 0 else f"₹{short(value)}"


def home_page_content(company_id):
    try:
        show_dashboard(company_id)
    except DatabaseError as error:
        st.error(str(error))
    except Exception:      # the details go to the terminal, not to the user
        log.exception("Dashboard error")
        st.error("The dashboard could not be loaded. Please refresh the page. "
                 "If this continues, contact your administrator.")


def show_dashboard(company_id):
    user = st.session_state.user
    owner = user["role"] == "Admin"
    today = date.today()
    sales = owner or can("Sales")
    purchases = owner or can("Purchase")
    stock = owner or can("Products")

    products = get_products(company_id) if stock or sales else []
    lines = get_sale_lines(company_id) if sales else []
    bills = get_sale_bills(company_id) if sales else []
    sale_returns = get_returns(company_id, "sale") if sales else []
    supplier_bills = get_bills(company_id) if purchases else []
    supplier_returns = get_returns(company_id, "purchase") if purchases else []
    expenses = load_expenses(company_id) if owner else []

    top_bar(company_id, user, products if stock else [], bills, supplier_bills)
    greeting(company_id, user, today)

    cost = {p["product_id"]: float(p["purchase_price"] or 0) for p in products}
    shown = 0
    if owner:
        totals = money_totals(company_id, today.replace(day=1), today)
        owed = sum(r["left"] for r in opening_balances(company_id).values()) if purchases else 0
        shown += balance_cards(bills, supplier_bills, totals, owed)
        main, side = st.columns([2, 1])
        with main:
            shown += sales_vs_purchases(lines, bills, sale_returns, supplier_bills, cost, today)
            quick_actions()
        with side:
            shown += recent_activity(bills, supplier_bills)
        shown += month_cards(lines, bills, sale_returns, supplier_bills, cost, totals, today)
    else:
        quick_actions()
        shown += recent_activity(bills, supplier_bills)

    shown += cards(company_id, owner, sales, purchases, stock, products, lines, bills,
                   sale_returns, supplier_bills, expenses)
    if owner:
        shown += charts(lines, bills, sale_returns, expenses)
    if stock:
        shown += stock_alerts(products, today)
    if stock or sales:
        shown += product_movement(products, lines, today, slow=stock)
    shown += recent(company_id, owner, bills, supplier_bills, sale_returns, supplier_returns)
    if not shown:
        st.info("Nothing to show yet. Figures will appear here as you add entries.")


def top_bar(company_id, user, products, bills, supplier_bills):
    search_box, add, bell, me = st.columns([6, 2, 1, 2], vertical_alignment="center")
    query = search_box.text_input("Search", placeholder="Search products, suppliers, bills...",
                                  icon=":material/search:", label_visibility="collapsed").strip().lower()
    if can("Sales", "New sale"):
        add.button("Add Sale", icon=":material/add:", type="primary", width="stretch",
                   on_click=go, args=("💰 Sales",), key="top_sale")

    in_use = active(products)
    late = date.today() - timedelta(OVERDUE_DAYS)
    notes = [(count, text) for count, text in (
        (sum(1 for p in in_use if p["stock_quantity"] <= 0), "product(s) out of stock"),
        (sum(1 for p in in_use if 0 < p["stock_quantity"] <= (p["minimum_stock"] or 0)), "product(s) low on stock"),
        (sum(1 for b in bills if b["left"] > 0 and b["sale_date"] < late),
         f"customer bill(s) unpaid for over {OVERDUE_DAYS} days")) if count]
    if notes:
        with bell.popover(str(len(notes)), icon=":material/notifications:"):
            for count, text in notes:
                st.write(f"**{count}** {text}")
    with me.popover(user["username"], icon=":material/account_circle:", width="stretch"):
        st.write(f"**{'Owner' if user['role'] == 'Admin' else user['role']}**")

    if query:
        search(company_id, query, products, bills, supplier_bills)


def search(company_id, query, products, bills, supplier_bills):
    def match(*values):
        return query in " ".join(str(v or "") for v in values).lower()

    found = table("Products", [{"Product": label(p), "Brand": p["brand"], "Stock": p["stock_quantity"]}
                               for p in products if match(p["product_name"], p["brand"])])
    if can("Suppliers"):
        found += table("Suppliers", [{"Supplier": s["company_name"], "Phone": s["phone"]}
                                     for s in get_suppliers(company_id)
                                     if match(s["company_name"], s["supplier_name"], s["phone"])])
    found += table("Sale bills", [{"Bill": b["bill_number"], "Customer": b["customer_name"],
                                   "Amount (₹)": round(b["total"], 2)} for b in bills
                                  if match(b["bill_number"], b["customer_name"], b["customer_phone"])])
    found += table("Purchase bills", [{"Bill": b["bill_number"], "Supplier": b["company_name"],
                                       "Amount (₹)": round(b["total"], 2)} for b in supplier_bills
                                      if match(b["bill_number"], b["company_name"])])
    if not found:
        st.info("Nothing matches your search.")
    st.divider()


def greeting(company_id, user, today):
    hour = datetime.now(IST).hour
    hello = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    name = "Admin" if user["role"] == "Admin" else user["username"]
    company = get_company_details(company_id) or {}
    left, day, refresh = st.columns([7, 2, 1], vertical_alignment="bottom")
    left.header(f"{hello}, :violet[{name}] 👋")
    left.caption(f"Here's what's happening with {company.get('company_name') or 'your business'} today.")
    day.button(f"{today:%a, %d %b %Y}", icon=":material/calendar_today:", width="stretch", disabled=True)
    refresh.button("", icon=":material/refresh:", help="Refresh", width="stretch")


def balance_cards(bills, supplier_bills, totals, opening_due=0):
    due_in = [max(b["left"], 0) for b in bills]
    due_out = [max(b["total"] - float(b["paid"]), 0) for b in supplier_bills]
    receive, pay = round(sum(due_in), 2), round(sum(due_out) + opening_due, 2)
    cash = round(float(totals["capital"]) + float(totals["received"])
                 - float(totals["to_suppliers"]) - float(totals["expenses"]), 2)
    net = round(receive - pay, 2)

    found = []
    if receive:
        found.append(("green", "TO RECEIVE", ":material/south_west:", receive,
                      f"{sum(1 for v in due_in if v)} unpaid bill(s)", None))
    if pay:
        found.append(("red", "TO PAY", ":material/north_east:", pay,
                      f"{sum(1 for v in due_out if v)} unpaid bill(s)", None))
    if cash:
        found.append(("blue", "CASH IN HAND", ":material/account_balance_wallet:", cash, "Estimated balance",
                      "Capital + money received from customers − supplier payments − expense payments"))
    if net:
        found.append(("violet", "NET BALANCE", ":material/trending_up:", net,
                      "Positive" if net > 0 else "Negative", "To receive − to pay"))
    if found:
        for column, (colour, title, icon, value, note, tip) in zip(st.columns(4), found):
            with column.container(border=True):
                st.markdown(f":{colour}[**{title}**]  :{colour}-background[{icon}]", help=tip)
                st.subheader(brief(value), anchor=False)
                badge = "red" if colour == "violet" and value < 0 else colour
                st.markdown(f":{badge}-badge[{note}]")
    return len(found)


def sales_vs_purchases(lines, bills, returns, supplier_bills, cost, today):
    if not lines and not supplier_bills:
        return 0
    with st.container(border=True):
        title, choice = st.columns([3, 1], vertical_alignment="center")
        title.markdown("**Sales vs Purchases**")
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
        sold = [figures(a, b, lines, bills, returns, cost)[0] for a, b in periods]
        bought = [sum(x["total"] for x in supplier_bills if a <= x["bill_date"] <= b) for a, b in periods]
        if any(sold) or any(bought):
            st.pyplot(trend_chart(names, {"Sales": (sold, VIOLET), "Purchases": (bought, RED)}))
        else:
            st.caption("No sales or purchases in this period.")
    return 1


def recent_activity(bills, supplier_bills):
    rows = [(b["sale_date"], "SALE", b["customer_name"] or "Customer", b["bill_number"], b["total"]) for b in bills]
    rows += [(b["bill_date"], "PURCHASE", b["company_name"], b["bill_number"], b["total"]) for b in supplier_bills]
    rows.sort(key=lambda r: r[0], reverse=True)
    if not rows:
        return 0
    with st.container(border=True):
        st.markdown("**Recent Activity**")
        for day, kind, name, number, total in rows[:5]:
            colour, icon = ("green", "south_west") if kind == "SALE" else ("red", "north_east")
            mark, text, amount = st.columns([1, 5, 3], vertical_alignment="center")
            mark.markdown(f":{colour}-background[:material/{icon}:]")
            text.markdown(f"**{name}**")
            text.caption(f"{number} • {day:%d %b}")
            amount.markdown(f"**{brief(total)}**")
            amount.markdown(f":{colour}-badge[{kind}]")
        if bills and can("Sales"):
            st.button("View all sales", type="tertiary", on_click=go, args=("💰 Sales",), width="stretch")
        if supplier_bills and can("Purchase"):
            st.button("View all purchases", type="tertiary", on_click=go, args=("🛒 Purchase",), width="stretch")
    return 1


def quick_actions():
    actions = [a for a in (
        ("New Sale", "shopping_cart", "Create a sale bill", "💰 Sales", can("Sales", "New sale")),
        ("Add Item", "package_2", "Add a new product", "📦 Products", can("Products", "Add")),
        ("Add Supplier", "group_add", "Add a new supplier", "🤝 Suppliers", can("Suppliers", "Add")),
        ("Purchase", "receipt_long", "Order or pay bills", "🛒 Purchase", can("Purchase")),
        ("Expenses", "payments", "Add an expense", "💸 Expenses", can("Capital & Expenses", "Add")),
        ("Reports", "bar_chart", "View reports", "📊 Reports", can("Reports"))) if a[4]]
    if not actions:
        return
    with st.container(border=True):
        st.markdown("**Quick Actions**")
        st.caption("Jump to common tasks")
        for start in range(0, len(actions), 3):
            for column, (text, icon, note, page, _) in zip(st.columns(3), actions[start:start + 3]):
                column.button(text, icon=f":material/{icon}:", help=note, on_click=go, args=(page,),
                              width="stretch", key=f"quick_{text}")


def month_cards(lines, bills, returns, supplier_bills, cost, totals, today):
    start = today.replace(day=1)
    last_end = start - timedelta(1)
    last_start = last_end.replace(day=1)
    same_day = min(last_start + timedelta(today.day - 1), last_end)     # compare equal numbers of days

    def sold(a, b):
        return figures(a, b, lines, bills, returns, cost)[0]

    def bought(a, b):
        return sum(x["total"] for x in supplier_bills if a <= x["bill_date"] <= b)

    def invoices(a, b):
        return sum(1 for x in bills if a <= x["sale_date"] <= b)

    first_bill = {}
    for b in bills:
        who = b["customer_phone"] or (b["customer_name"] or "").lower()
        if who:
            first_bill[who] = min(b["sale_date"], first_bill.get(who, b["sale_date"]))

    def new_customers(a, b):
        return sum(1 for day in first_bill.values() if a <= day <= b)

    found = []
    for title, measure, money in (("Total sales (month)", sold, True), ("Total purchases (month)", bought, True),
                                  ("Total invoices (month)", invoices, False),
                                  ("New customers (month)", new_customers, False)):
        now, before = measure(start, today), measure(last_start, same_day)
        if now:
            change = f"{(now - before) / abs(before) * 100:+.1f}% from last month" if before else None
            found.append((title, brief(now) if money else now, change, rupees(now) if money else None))
    overdue = [b["left"] for b in bills if b["left"] > 0 and b["sale_date"] < today - timedelta(OVERDUE_DAYS)]
    if overdue:
        found.append(("Overdue invoices", len(overdue), None,
                      f"{rupees(sum(overdue))} unpaid for over {OVERDUE_DAYS} days"))
    received = float(totals["received_month"])
    if received:
        found.append(("Payments received (month)", brief(received), None, rupees(received)))
    for first in range(0, len(found), 3):
        for column, (title, value, change, tip) in zip(st.columns(3), found[first:first + 3]):
            column.metric(title, value, change, help=tip, border=True)
    return len(found)


def load_expenses(company_id):
    # adds this month's salaries and repeating expenses, as the Expenses page does
    add_due_recurring(company_id)
    add_due_salaries(company_id, get_employees(company_id))
    return [e for e in get_expenses(company_id) if not e["cancelled"]]


def figures(start, end, lines, bills, returns, cost):
    """Net sales and gross profit between two dates.

    Net sales     = item amounts - bill discounts - customer returns
    Cost of goods = (quantity sold - quantity returned) x current purchase price
    Gross profit  = net sales - cost of goods
    """
    sold = [x for x in lines if start <= x["sale_date"] <= end]
    back = [x for x in returns if start <= x["return_date"] <= end]
    net = (sum(float(x["total_amount"]) for x in sold)
           - sum(x["discount"] for x in bills if start <= x["sale_date"] <= end)
           - sum(float(x["amount"]) for x in back))
    goods = (sum(x["quantity"] * cost.get(x["product_id"], 0) for x in sold)
             - sum(x["quantity"] * cost.get(x["product_id"], 0) for x in back))
    return round(net, 2), round(net - goods, 2)


def cards(company_id, owner, sales, purchases, stock, products, lines, bills, sale_returns,
          supplier_bills, expenses):
    today = date.today()
    month = today.replace(day=1)
    cost = {p["product_id"]: float(p["purchase_price"] or 0) for p in products}
    day_sales, day_profit = figures(today, today, lines, bills, sale_returns, cost)
    _, month_profit = figures(month, today, lines, bills, sale_returns, cost)

    def bought(start):
        return sum(b["total"] for b in supplier_bills if start <= b["bill_date"] <= today)

    money, counts = [], []
    if sales:
        money.append(("Today's sales", day_sales))
        counts.append(("Bills today", sum(1 for b in bills if b["sale_date"] == today)))
    if purchases:
        money.append(("Today's purchases", bought(today)))
        counts.append(("Orders waiting", sum(1 for o in get_orders(company_id) if o["status"] == "Waiting")))
    if owner:
        money += [("Gross profit today (est.)", day_profit),
                  ("Gross profit this month (est.)", month_profit),
                  ("Expenses this month", sum(e["amount"] for e in expenses if month <= e["expense_date"] <= today)),
                  ("Total expenses", sum(e["amount"] for e in expenses)),
                  ("Stock value", sum(cost[p["product_id"]] * max(p["stock_quantity"], 0) for p in products))]
    if stock:
        in_use = active(products)
        counts += [("Low stock", sum(1 for p in in_use if 0 < p["stock_quantity"] <= (p["minimum_stock"] or 0))),
                   ("Out of stock", sum(1 for p in in_use if p["stock_quantity"] <= 0))]

    found = [(title, rupees(value)) for title, value in money if round(value, 2)]
    found += [(title, value) for title, value in counts if value]
    for start in range(0, len(found), 4):
        for column, (title, value) in zip(st.columns(4), found[start:start + 4]):
            with column.container(border=True):
                st.metric(title, value)

    if owner and (month_profit or day_profit):
        with st.expander("How is gross profit calculated?"):
            st.markdown("**Gross profit = Net sales − Cost of goods sold**\n\n"
                        "- **Net sales:** item amounts, minus bill discounts, minus customer returns. "
                        "GST and delivery charges are not counted.\n"
                        "- **Cost of goods sold:** quantity sold, minus quantity returned, "
                        "multiplied by the product's current purchase price.\n"
                        "- Expenses and salaries are not subtracted.")
            sold_now = {x["product_id"] for x in lines if month <= x["sale_date"] <= today}
            if any(not cost.get(i) for i in sold_now):
                st.warning("Some sold products have no purchase price, so the profit looks higher than it is.")
    return len(found)


def charts(lines, bills, returns, expenses):
    today = date.today()
    index = today.year * 12 + today.month - 12           # the last 12 months, including this one
    first = date(index // 12, index % 12 + 1, 1)

    monthly = defaultdict(float)
    for rows, day, value, sign in ((lines, "sale_date", "total_amount", 1), (bills, "sale_date", "discount", -1),
                                   (returns, "return_date", "amount", -1)):
        for x in rows:
            if first <= x[day] <= today:
                monthly[x[day].strftime("%Y-%m")] += sign * float(x[value])
    by_category = defaultdict(float)
    for e in expenses:
        if first <= e["expense_date"] <= today:
            by_category[e["category"]] += e["amount"]

    drawn = []
    if any(monthly.values()):
        months = sorted(monthly.items())
        drawn.append(("Monthly sales", [k for k, _ in months], [v for _, v in months], VIOLET))
    if any(by_category.values()):
        rows = sorted(by_category.items(), key=lambda x: -x[1])
        drawn.append(("Expenses by category (12 months)", [k for k, _ in rows], [v for _, v in rows], RED))
    if drawn:
        for column, (title, names, values, colour) in zip(st.columns(len(drawn)), drawn):
            with column.container(border=True):
                st.markdown(f"**{title}**")
                st.pyplot(bar_chart(names, values, colour))
    return len(drawn)


def table(title, rows, place=st):
    """Draws nothing when there are no rows, and leaves out empty columns."""
    if not rows:
        return 0
    used = [k for k in rows[0] if any(r[k] not in (None, "") for r in rows)]
    place.subheader(title)
    place.dataframe([{k: r[k] for k in used} for r in rows], hide_index=True, use_container_width=True)
    return 1


def side_by_side(*sections):
    """Tables next to each other, using only the ones that have rows."""
    filled = [(title, rows) for title, rows in sections if rows]
    if filled:
        for column, (title, rows) in zip(st.columns(len(filled)), filled):
            table(title, rows, column)
    return len(filled)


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


def stock_alerts(products, today):
    in_use = active(products)
    out = [{"Product": label(p)} for p in in_use if p["stock_quantity"] <= 0]
    low = [{"Product": label(p), "Stock": p["stock_quantity"], "Minimum": p["minimum_stock"]}
           for p in in_use if 0 < p["stock_quantity"] <= (p["minimum_stock"] or 0)]
    expiring = []
    for p in products:
        day = expiry_date(p)
        if day and p["stock_quantity"] > 0 and day <= today + timedelta(EXPIRY_DAYS):
            left = (day - today).days
            expiring.append({"Product": label(p), "Stock": p["stock_quantity"], "Expiry date": day,
                             "Status": "Expired" if left < 0 else f"{left} days left"})
    return (side_by_side(("🟡 Low stock", low), ("🔴 Out of stock", out))
            + table("⏳ Expiring products", sorted(expiring, key=lambda r: r["Expiry date"])))


def product_movement(products, lines, today, slow):
    since = today - timedelta(RECENT_DAYS - 1)
    names = {p["product_id"]: label(p) for p in products}
    sold, last_sale = defaultdict(float), {}
    for x in lines:
        key = x["product_id"]
        last_sale[key] = max(x["sale_date"], last_sale.get(key, x["sale_date"]))
        if since <= x["sale_date"] <= today:
            sold[key] += float(x["quantity"])
    top = [{"Product": names[k], "Quantity sold": show_quantity(v)}
           for k, v in sorted(sold.items(), key=lambda x: -x[1]) if k in names][:5]

    still = []
    if slow:      # in stock, not new, and no sale in the period
        for p in active(products):
            key, added = p["product_id"], p.get("created_at")
            if p["stock_quantity"] > 0 and key not in sold and not (added and added.date() > since):
                still.append({"Product": names[key], "Stock": p["stock_quantity"], "Last sale": last_sale.get(key)})
        still.sort(key=lambda r: r["Last sale"] or date.min)
        for row in still:
            row["Last sale"] = str(row["Last sale"] or "Never sold")
    return side_by_side((f"🏆 Top selling ({RECENT_DAYS} days)", top),
                        (f"🐢 Slow moving (no sale in {RECENT_DAYS} days)", still[:10]))


def recent(company_id, owner, bills, supplier_bills, sale_returns, supplier_returns):
    newest_sales = sorted(bills, key=lambda b: b["sale_date"], reverse=True)[:5]
    shown = side_by_side(
        ("Recent sales", [{"Date": b["sale_date"], "Bill": b["bill_number"], "Customer": b["customer_name"],
                           "Amount (₹)": round(b["total"], 2)} for b in newest_sales]),
        ("Recent purchases", [{"Date": b["bill_date"], "Bill": b["bill_number"], "Supplier": b["company_name"],
                               "Amount (₹)": round(b["total"], 2)} for b in supplier_bills[:5]]))
    if owner:
        shown += table("Recent payments", [
            {"Date": p["paid_date"], "Type": p["kind"], "Name": p["party"], "Mode": p["mode"],
             "Amount (₹)": float(p["amount"])} for p in recent_payments(company_id)])
    back = [("From customer", r) for r in sale_returns[:5]] + [("To supplier", r) for r in supplier_returns[:5]]
    back.sort(key=lambda x: (x[1]["return_date"], x[1]["return_id"]), reverse=True)
    shown += table("Recent returns", [
        {"Date": r["return_date"], "Type": kind, "Bill": r["bill_number"], "Product": r["product_name"],
         "Quantity": r["quantity"], "Amount (₹)": float(r["amount"])} for kind, r in back[:5]])
    return shown


PERIODS = {"Today": 1, "Last 7 days": 7, "Last 30 days": 30, "Last 365 days": 365}


def overview(company_id, owner):
    choice = st.selectbox("Period", list(PERIODS), index=1, key="home_period")
    end = date.today()
    start = end - timedelta(days=PERIODS[choice] - 1)
    items = []
    if can("Sales"):
        items.append(("Total sales", short_money(period_total("sales", "total_amount", "sale_date", company_id, start, end))))
        items.append(("Collections", short_money(period_total("sale_payments", "amount", "paid_date", company_id, start, end))))
    if can("Purchase"):
        items.append(("Purchase value", short_money(period_total("purchases", "total_amount", "purchase_date",
                                                    company_id, start, end))))
    if owner:
        profit = query_value("""SELECT SUM(s.total_amount - s.quantity*p.purchase_price) AS n FROM sales s
                        JOIN products p ON p.product_id=s.product_id
                        WHERE s.company_id=%s AND s.sale_date BETWEEN %s AND %s""", company_id, start, end)
        items += [("Supplier payables", short_money(dues(company_id, "purchase")[0])),
                  ("Est. gross profit", short_money(profit)),
                  ("Stock value", short_money(float(stock_counts(company_id)["value"] or 0)))]
    for first in range(0, len(items), 3):
        kpi_cards(items[first:first + 3])

    trend, alerts = st.columns([2, 1])
    if can("Sales"):
        with trend.container(border=True):
            st.subheader("Sales trend", anchor=False)
            days = max(PERIODS[choice], 7)
            first = end - timedelta(days=days - 1)
            rows = _fetch_all("""SELECT DATE(sale_date) AS day, SUM(total_amount) AS amount FROM sales
                                 WHERE company_id=%s AND sale_date BETWEEN %s AND %s GROUP BY DATE(sale_date)""",
                              (company_id, first, end))
            series = pd.Series({pd.Timestamp(r["day"]): float(r["amount"]) for r in rows}, dtype=float)
            series = series.reindex(pd.date_range(first, end), fill_value=0)
            with sns.axes_style("whitegrid"):
                figure, axis = plt.subplots(figsize=(8, 3.2))
                sns.lineplot(x=series.index, y=series.values, ax=axis, color="#2F6FED",
                             marker="o" if days <= 31 else None)
                axis.fill_between(series.index, series.values, color="#2F6FED", alpha=0.08)
                axis.set_ylabel("₹")
                figure.autofmt_xdate()
                sns.despine(figure)
                st.pyplot(figure)
                plt.close(figure)
    with alerts.container(border=True):
        st.subheader("Alerts", anchor=False)
        if can("Products"):
            counts = stock_counts(company_id)
            st.warning(f"{int(counts['low'] or 0)} low stock · {int(counts['empty'] or 0)} out of stock")
        for page, kind, label in (("Purchase", "purchase", "to pay"), ("Sales", "sale", "to collect")):
            if can(page):
                amount, count = dues(company_id, kind)
                st.info(f"{count} bills {label}: {short_money(amount)}")


def home_page(company_id):
    header(company_id, "Home Dashboard", "Business overview, performance, sales trend and alerts.")
    overview(company_id, st.session_state["user"]["role"] == "Admin")
    home_page_content(company_id)