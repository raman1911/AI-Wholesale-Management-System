"""Customers: directory, profile, balances, history, ledger, statement and reminders."""
import re
from datetime import date

import pandas as pd
import streamlit as st
from utils.lists import list_controls

from database import customers_db as db
from database.billing_db import entries
from utils.access import can
from utils.dashboard_charts import attachments, header, kpi_cards, ledger, short_money
from utils.inventory_ui import bar, card, top
from utils.mailer import email_ready, send_email
from utils.notifications import set_timed_success, show_timed_success
from utils.records import find_changes, save_history, show_history, status_form
from utils.validators import EMAIL, GSTIN, MOBILE, PAN

TYPES = ["Wholesaler", "Shopkeeper", "Direct customer"]
PRICES = ["Selling price", "Retail price", "Direct price", "MRP", "Special price"]
LABELS = {"name": "Customer Name", "phone": "Mobile Number", "email": "Email", "customer_type": "Customer Type",
          "shop_name": "Business / Shop Name", "gstin": "GSTIN", "pan_number": "PAN",
          "billing_address": "Billing Address", "delivery_address": "Delivery Address",
          "price_category": "Price Category", "credit_limit": "Credit Limit (₹)"}


@st.dialog("Customer", width="large")
def customer_popup(company_id, old):
    key = old["customer_id"] if old else "new"
    value = lambda field: str((old or {}).get(field) or "")

    def box(column, field, limit, required=False):
        return column.text_input(LABELS[field] + (" *" if required else ""), value(field), max_chars=limit,
                                 key=f"c_{field}_{key}").strip()

    def choose(column, field, choices):
        now = value(field)
        return column.selectbox(LABELS[field], choices, index=choices.index(now) if now in choices else 0,
                                key=f"c_{field}_{key}")

    left, right = st.columns(2)
    data = {"name": box(left, "name", 100, True), "phone": box(right, "phone", 10, True),
            "email": box(left, "email", 100), "customer_type": choose(right, "customer_type", TYPES),
            "shop_name": box(left, "shop_name", 150), "price_category": choose(right, "price_category", PRICES),
            "gstin": box(left, "gstin", 15).upper(), "pan_number": box(right, "pan_number", 10).upper(),
            "billing_address": box(st, "billing_address", 300),
            "delivery_address": box(st, "delivery_address", 300),
            "credit_limit": st.number_input(LABELS["credit_limit"], min_value=0.0,
                                            value=float((old or {}).get("credit_limit") or 0), key=f"c_limit_{key}")}
    if not st.button("Save customer", type="primary", width="stretch"):
        return
    errors = []
    if not data["name"]:
        errors.append("Enter the customer name.")
    if not re.fullmatch(MOBILE, data["phone"]):
        errors.append("Enter a valid 10-digit mobile number.")
    for field, pattern, message in (("email", EMAIL, "Enter a valid email."), ("gstin", GSTIN, "Enter a valid GSTIN."),
                                    ("pan_number", PAN, "Enter a valid PAN, like ABCDE1234F.")):
        if data[field] and not re.fullmatch(pattern, data[field]):
            errors.append(message)
    for error in errors:
        st.error(error)
    if errors:
        return
    if not db.save_customer(company_id, data, old):
        st.error("A customer with this name and mobile number already exists.")
        return
    if old:
        save_history(company_id, "customers", old["customer_id"], find_changes(old, data, LABELS))
    set_timed_success(st, "customer", "Customer saved.")


@st.dialog("Customer Details", width="large")
def view_popup(company_id, c):
    for field, label in LABELS.items():
        st.write(f"**{label}:** {c.get(field) or '-'}")
    show_history(company_id, "customers", c["customer_id"])


@st.dialog("Change Customer Status")
def status_popup(company_id, c):
    new = status_form(company_id, "customers", c["customer_id"], c["name"], c["is_active"] != 0,
                      ["Stopped buying", "Payment dispute", "Business closed"],
                      ["Buying again", "Marked inactive by mistake"])
    if new:
        set_timed_success(st, "customer", f"{c['name']} is now {new}.")


def money_of(c, sales, rows):
    """Totals of one customer. rows are the billing entries of all sales."""
    mine = sales[(sales.customer_name.str.lower() == c["name"].lower()) & (sales.customer_phone == c["phone"])]
    ledger_rows = rows[rows.bill.isin(set(mine.bill_number))]
    return mine, ledger_rows, {
        "sales": float(mine.total_amount.sum()),
        "paid": float(-ledger_rows[ledger_rows.type == "Payment"].amount.sum()),
        "due": round(float(ledger_rows.amount.sum()), 2)}


def table_or_note(frame, note):
    if frame.empty:
        st.info(note)
    else:
        st.dataframe(frame, hide_index=True, width="stretch")


def customers_page(company_id):
    header(company_id, "Customers", "Customer directory, balances and history.")
    show_timed_success(st, "customer")
    db.import_from_sales(company_id)
    customers = db.get_customers(company_id)
    sales = pd.DataFrame(db.customer_sales(company_id), columns=[
        "customer_name", "customer_phone", "bill_number", "sale_date", "product_name", "quantity",
        "selling_price", "total_amount"])
    sales["total_amount"] = sales.total_amount.astype(float)
    rows = entries(company_id, "sale")
    money = {c["customer_id"]: money_of(c, sales, rows) for c in customers}
    totals = {i: m[2] for i, m in money.items()}
    owing = [c for c in customers if totals[c["customer_id"]]["due"] > 0]
    over = [c for c in owing if c["credit_limit"] and totals[c["customer_id"]]["due"] > float(c["credit_limit"])]
    kpi_cards([("Customers", len(customers)),
               ("Receivables", short_money(sum(totals[c["customer_id"]]["due"] for c in owing))),
               ("Credit customers", len(owing)), ("Over credit limit", len(over))])

    if can("Customers", "Add") and st.button("➕ Add Customer", type="primary"):
        customer_popup(company_id, None)
    if not customers:
        st.info("No customer added yet.")
        return

    by_type = {}
    for c in customers:
        kind = c["customer_type"] or "Direct customer"
        by_type[kind] = by_type.get(kind, 0) + totals[c["customer_id"]]["sales"]
    left, right = st.columns([2, 1])
    bar(left.container(border=True), "Top outstanding balances (₹)",
        top({f"{c['name']} {c['phone'][-4:]}": totals[c["customer_id"]]["due"] for c in owing}))
    bar(right.container(border=True), "Sales by customer type (₹)", by_type)

    a, b, d = st.columns([3, 1, 1])
    search = a.text_input("🔍 Search name, shop or mobile").strip().lower()
    kind = b.selectbox("Type", ["All"] + TYPES)
    status = d.selectbox("Status", ["All", "Active", "Inactive"])
    shown = [c for c in customers
             if search in f"{c['name']} {c['shop_name'] or ''} {c['phone']}".lower()
             and kind in ("All", c["customer_type"])
             and status in ("All", "Active" if c["is_active"] else "Inactive")]

    listing, panel = st.columns([3, 1])
    with listing:
        order, _, token = list_controls(pd.DataFrame([{"Name": c["name"], "Shop": c["shop_name"] or "-", "Mobile": c["phone"],
                               "Type": c["customer_type"] or "-", "Total sales": totals[c["customer_id"]]["sales"],
                               "Outstanding": totals[c["customer_id"]]["due"],
                               "Status": "Active" if c["is_active"] else "Inactive"} for c in shown]),
                                        "customers", "customers", "Customers")
        shown = [shown[i] for i in order]
        event = st.dataframe([{"Name": c["name"], "Shop": c["shop_name"] or "-", "Mobile": c["phone"],
                               "Type": c["customer_type"] or "-", "Total sales": totals[c["customer_id"]]["sales"],
                               "Outstanding": totals[c["customer_id"]]["due"],
                               "Status": "Active" if c["is_active"] else "Inactive"} for c in shown],
                             hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                             key=f"customer_table_{token}")
    picked = [i for i in event.selection.rows if i < len(shown)]
    chosen = shown[picked[0]] if picked else None
    with panel, card("Customer profile"):
        if chosen:
            profile(company_id, chosen, totals[chosen["customer_id"]])
        else:
            st.caption("Select a customer in the table.")
    if chosen:
        history(company_id, chosen, *money[chosen["customer_id"]][:2])
    reminders(company_id, owing, money)


def profile(company_id, c, total):
    st.subheader(c["name"], anchor=False)
    st.write(f"{c['shop_name'] or ''} · {c['phone']}")
    st.metric("Total sales", short_money(total["sales"]))
    st.metric("Payments received", short_money(total["paid"]))
    st.metric("Outstanding", short_money(total["due"]))
    limit = float(c["credit_limit"] or 0)
    if limit:
        st.write(f"Credit limit ₹{limit:,.0f}")
        st.progress(min(max(total["due"] / limit, 0.0), 1.0))
        if total["due"] > limit:
            st.warning("Credit limit crossed.")
    if st.button("👁️ View", width="stretch"):
        view_popup(company_id, c)
    if can("Customers", "Edit") and st.button("✏️ Edit", width="stretch"):
        customer_popup(company_id, c)
    if can("Customers", "Delete") and st.button("🔄 Change status", width="stretch"):
        status_popup(company_id, c)


def history(company_id, c, sales, rows):
    bills = set(sales.bill_number)
    sold, paid, back, book = st.tabs(["Sales history", "Payment history", "Returns", "Ledger & statement"])
    with sold:
        table_or_note(sales.drop(columns=["customer_name", "customer_phone"]), "No sales yet.")
    with paid:
        table_or_note(pd.DataFrame([r for r in db.sale_payment_rows(company_id) if r["bill_number"] in bills]),
                      "No payments yet.")
    with back:
        table_or_note(pd.DataFrame([r for r in db.sale_return_rows(company_id) if r["bill_number"] in bills]),
                      "No returns yet.")
    with book:
        st.caption("Bills saved without a payment record are not counted in the balance.")
        ledger(f"{c['name']} ({c['phone']})", rows, f"customer_{c['customer_id']}")
        attachments(company_id, "customers", c["customer_id"], can("Customers", "Edit"))


def reminders(company_id, owing, money):
    with st.expander(f"Outstanding payment reminders ({len(owing)})"):
        if not owing:
            st.info("Nothing is due.")
            return
        due = []
        for c in owing:
            rows = money[c["customer_id"]][1]
            left = rows.groupby("bill").amount.sum()
            oldest = rows[rows.bill.isin(left[left > 0.004].index) & (rows.type == "Bill")].day.min()
            due.append({"id": c["customer_id"], "Customer": c["name"], "Mobile": c["phone"],
                        "Due (₹)": money[c["customer_id"]][2]["due"],
                        "Oldest bill (days)": (date.today() - oldest).days if pd.notna(oldest) else 0})
        due.sort(key=lambda r: -r["Oldest bill (days)"])
        st.dataframe([{k: v for k, v in r.items() if k != "id"} for r in due], hide_index=True, width="stretch")
        who = {c["customer_id"]: c for c in owing}
        c = who[st.selectbox("Remind", list(who), format_func=lambda i: who[i]["name"])]
        text = st.text_area("Message", f"Dear {c['name']}, ₹{money[c['customer_id']][2]['due']:,.2f} is pending "
                            "on your account. Please pay at the earliest. Thank you.",
                            key=f"remind_{c['customer_id']}")
        if not (c["email"] and email_ready()):
            st.caption("To send by email, add the customer's email and the SMTP settings. "
                       "You can also copy the message.")
        elif st.button("📧 Send email reminder"):
            if send_email(c["email"], "Payment reminder", text):
                st.success("Reminder sent.")
            else:
                st.error("The email could not be sent.")