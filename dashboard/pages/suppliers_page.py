from utils.rules import label, clean
from utils.ui import can
from database.purchases_db import get_bills, get_payments
from dashboard.pages.purchases_page import bill_popup
from database.products_db import get_products
import re
from database import purchases_db as db
from database.purchases_db import get_suppliers, save_supplier
from utils.ui import bar, card, top
import streamlit as st
from dashboard.pages.warehouse_page import export_row
from utils.ui import find_changes, save_history, show_history, status_form
from utils.ui import set_timed_success, show_timed_success
from utils.dashboard_charts import top_bar
from utils.dashboard_charts import kpi_cards
from utils.dashboard_charts import short_money
from utils.dashboard_charts import ledger
from utils.dashboard_charts import attachments, statement_pdf
from database.billing_db import entries, opening_balances
from services.purchase_service import add_payments
from utils.ui import split_payment
import pandas as pd
from utils.ui import setup_alert
from datetime import date, timedelta
from utils.dashboard_charts import trend_chart, VIOLET, RED


INACTIVE_REASONS = ["Stopped supplying", "Poor quality", "Price too high", "Payment dispute", "Business closed"]
ACTIVE_REASONS = ["Supplying again", "Issue resolved", "Marked inactive by mistake"]

# (label, column) in the order of the form
DETAILS = [("Supplier Type", "supplier_type"), ("Company Name", "company_name"),
           ("Contact Person", "supplier_name"), ("Business Category", "business_category"), ("Website", "website"),
           ("Mobile Number", "phone"), ("Alternate Number", "alternate_number"), ("Email", "email"),
           ("WhatsApp Number", "whatsapp"), ("GST Registration", "gst_status"), ("GSTIN", "gst_number"),
           ("PAN Number", "pan_number"), ("Business Type", "business_type"), ("Address Line 1", "address"),
           ("Address Line 2", "address2"), ("City", "city"), ("State", "state"), ("PIN Code", "pincode"),
           ("Country", "country"), ("Payment Terms", "payment_terms"), ("Credit Limit (₹)", "credit_limit"),
           ("Bank Name", "bank_name"), ("Account Holder", "account_holder"), ("Account Number", "account_number"),
           ("IFSC Code", "ifsc"), ("Product Names", "product_names"), ("Product Categories", "category"),
           ("Brand Names", "brand_name"), ("Opening Balance (₹)", "opening_balance"), ("Notes", "notes")]


def balances(company_id, suppliers):
    """Billing entries plus each opening balance, so every total on the page agrees."""
    rows = entries(company_id, "purchase")
    totals = {}
    for d in suppliers:
        mine = rows[rows.party == d["supplier_id"]]
        kind = lambda *names: float(mine[mine.type.isin(names)].amount.sum())
        totals[d["supplier_id"]] = {"purchases": kind("Bill", "Charges"), "paid": -kind("Payment"),
                                    "returns": -kind("Return"), "due": round(float(mine.amount.sum()), 2)}
    return rows, totals


def status_of(d):
    return "Inactive" if d.get("is_active") == 0 else "Active"


def pending_bills(company_id, suppliers):
    """Every bill with what is left and its due date (bill date + the supplier's payment terms)."""
    terms = {d["supplier_id"]: re.search(r"\d+", d.get("payment_terms") or "") for d in suppliers}
    bills = []
    for b in get_bills(company_id):
        days = terms.get(b["supplier_id"])
        left = round(float(b["total"]) - float(b["paid"]), 2)
        bills.append({**b, "paid": float(b["paid"]), "left": left,
                      "due_date": b["bill_date"] + timedelta(days=int(days.group()) if days else 0)})
    return bills


def monthly_chart(rows):
    """Purchases and payments for the last 12 months that have entries."""
    data = rows[rows.type.isin(["Bill", "Charges", "Payment"])]
    if data.empty:
        st.info("No purchases yet.")
        return
    months = pd.to_datetime(data.day).dt.to_period("M")
    bought = data.amount.where(data.type != "Payment", 0).groupby(months).sum()
    paid = -data.amount.where(data.type == "Payment", 0).groupby(months).sum()
    shown = bought.index[-12:]
    st.pyplot(trend_chart([m.strftime("%b %y") for m in shown],
                          {"Purchases": (bought[shown].tolist(), VIOLET), "Payments": (paid[shown].tolist(), RED)}))


def suppliers_page(company_id):
    label = "➕ Add Supplier" if can("Suppliers", "Add") else None
    if top_bar(company_id, "Suppliers", label):
        add_popup(company_id)
    show_timed_success(st, "supplier")
    message = st.session_state.pop("purchase_message", None)
    if message:
        st.toast(message, icon="✅")
    setup_alert(company_id)
    suppliers = get_suppliers(company_id)
    if not suppliers:
        st.info("No supplier added yet.")
        return
    rows, totals = balances(company_id, suppliers)
    bills = pending_bills(company_id, suppliers)
    tabs = st.tabs(["Overview", "All Suppliers", "Payables", "Insights"])
    for tab, show in zip(tabs, (overview, all_suppliers, payables, insights)):
        with tab:
            show(company_id, suppliers, rows, totals, bills)


def overview(company_id, suppliers, rows, totals, bills):
    active = sum(status_of(d) == "Active" for d in suppliers)
    kpi_cards([("Total suppliers", len(suppliers)), ("Active suppliers", active),
               ("Inactive suppliers", len(suppliers) - active)])
    owed = {d["company_name"]: totals[d["supplier_id"]]["due"] for d in suppliers
            if totals[d["supplier_id"]]["due"] > 0}
    kpi_cards([("Outstanding payable", short_money(sum(owed.values()))), ("Suppliers to pay", len(owed)),
               ("Total purchases", short_money(sum(t["purchases"] for t in totals.values()))),
               ("Total payments", short_money(sum(t["paid"] for t in totals.values())))])
    left, right = st.columns(2)
    with left.container(border=True):
        st.markdown("**Purchase trend**")
        monthly_chart(rows)
    bar(right.container(border=True), "Outstanding payable (₹)", top(owed))
    left, right = st.columns(2)
    with left:
        st.markdown("**Recent supplier activity**")
        names = {d["supplier_id"]: d["company_name"] for d in suppliers}
        recent = rows[rows.type != "Opening balance"].sort_values("day", ascending=False).head(8)
        table_or_note([{"Date": str(r.day), "Supplier": names.get(r.party, "-"), "Type": r.type,
                        "Amount": abs(r.amount)} for r in recent.itertuples()], "No activity yet.")
    with right:
        st.markdown("**Upcoming and overdue payments**")
        due = sorted((b for b in bills if b["left"] > 0), key=lambda b: b["due_date"])
        table_or_note([{"Due date": str(b["due_date"]), "Supplier": b["company_name"], "Bill": b["bill_number"],
                        "Pending": b["left"], "State": "Overdue" if b["due_date"] < date.today() else "Upcoming"}
                       for b in due], "No bill is pending.")


def all_suppliers(company_id, suppliers, rows, totals, bills):
    left, right = st.columns([4, 1], vertical_alignment="bottom")
    search = left.text_input("🔍 Search by name, phone, city, brand or product").strip().lower()
    with right.popover("Filters", width="stretch"):
        kind = st.selectbox("Supplier type", ["All"] + sorted({d["supplier_type"] for d in suppliers
                                                                if d.get("supplier_type")}))
        category = st.selectbox("Category", ["All"] + sorted({c for d in suppliers for c in split(d["category"])}))
        city = st.selectbox("City", ["All"] + sorted({d["city"] for d in suppliers if d["city"]}))
        state = st.selectbox("State", ["All"] + sorted({d["state"] for d in suppliers if d.get("state")}))
        status = st.selectbox("Status", ["All", "Active", "Inactive"])
        column = st.selectbox("Sort by", ["Supplier ID", "Supplier", "Contact", "Phone", "Category", "City",
                                          "State", "Outstanding", "Status"])
        direction = st.selectbox("Order", ["Ascending", "Descending"])
    fields = ["company_name", "supplier_name", "brand_name", "phone", "product_names", "city"]
    shown = [d for d in suppliers
             if search in " ".join(d.get(f) or "" for f in fields).lower()
             and kind in ("All", d.get("supplier_type"))
             and (category == "All" or category in split(d["category"]))
             and city in ("All", d["city"]) and state in ("All", d.get("state"))
             and status in ("All", status_of(d))]
    if not shown:
        st.info("No suppliers match your search or filters.")
        return

    def sort_value(d):
        if column == "Supplier ID":
            return d["supplier_id"]
        if column == "Outstanding":
            return totals[d["supplier_id"]]["due"]
        if column == "Status":
            return status_of(d)
        key = {"Supplier": "company_name", "Contact": "supplier_name"}.get(column, column.lower())
        return (d.get(key) or "").casefold()

    shown.sort(key=sort_value, reverse=direction == "Descending")
    widths = [1.1, 1.8, 1.4, 1.3, 1.2, 1, 1.2, 0.9, 3.2]
    for column, label in zip(st.columns(widths), ["Supplier ID", "Supplier", "Contact", "Phone", "Category",
                                                  "City", "Outstanding", "Status", "Action"]):
        column.markdown(f"**{label}**")
    for d in shown:
        key = d["supplier_id"]
        cells = st.columns(widths, vertical_alignment="center")
        cells[0].write(f"SUP{key:04d}")
        if cells[1].button(d["company_name"], key=f"open_{key}", type="tertiary"):
            st.session_state["supplier_pick"] = key
        for cell, value in zip(cells[2:8], [d["supplier_name"] or "-", d["phone"] or "-", d["category"] or "-",
                                            d["city"] or "-", f"₹{totals[key]['due']:,.2f}", status_of(d)]):
            cell.write(value)
        view, edit, change = cells[8].columns([1, 1, 1.5])
        if view.button("View", key=f"view_{key}"):
            view_popup(company_id, d)
        if can("Suppliers", "Edit") and edit.button("Edit", key=f"edit_{key}"):
            edit_popup(company_id, d)
        if can("Suppliers", "Delete") and change.button("Deactivate" if status_of(d) == "Active" else "Activate", key=f"status_{key}"):
            status_popup(company_id, d)
    export_row([{"Supplier ID": f"SUP{d['supplier_id']:04d}", "Supplier": d["company_name"],
                 "Contact": d["supplier_name"] or "-", "Phone": d["phone"] or "-",
                 "Category": d["category"] or "-", "City": d["city"] or "-", "State": d.get("state") or "-",
                 "Outstanding": f"₹{totals[d['supplier_id']]['due']:,.2f}", "Status": status_of(d)}
                for d in shown], "suppliers", "Suppliers")
    chosen = next((d for d in shown if d["supplier_id"] == st.session_state.get("supplier_pick")), None)
    if not chosen:
        return
    with card("Supplier profile"):
        profile(company_id, chosen, totals[chosen["supplier_id"]])
    history(company_id, chosen, rows[rows.party == chosen["supplier_id"]])


def profile(company_id, d, total):
    st.subheader(d["company_name"], anchor=False)
    st.write(f"{d['supplier_name'] or '-'} · {d['phone'] or '-'}")
    st.metric("Total purchases", short_money(total["purchases"]))
    st.metric("Payments made", short_money(total["paid"]))
    st.metric("Outstanding payable", short_money(total["due"]))
    st.write(f"Terms: {d.get('payment_terms') or '-'}")
    limit = float(d.get("credit_limit") or 0)
    if limit:
        st.write(f"Credit limit ₹{limit:,.0f}")
        st.progress(min(max(total["due"] / limit, 0.0), 1.0))
        if total["due"] > limit:
            st.warning("Credit limit crossed.")
    opening = opening_balances(company_id).get(d["supplier_id"])
    if opening:
        st.write(f"Opening balance to pay: ₹{opening['left']:,.2f}")
        if can("Purchase", "Payments") and st.button("💳 Pay opening balance", width="stretch"):
            opening_popup(company_id, opening)
    if st.button("👁️ View", width="stretch"):
        view_popup(company_id, d)
    if can("Suppliers", "Edit") and st.button("✏️ Edit", width="stretch"):
        edit_popup(company_id, d)
    if can("Suppliers", "Delete") and st.button("🔄 Change status", width="stretch"):
        status_popup(company_id, d)


def table_or_note(data, note):
    if data:
        st.dataframe(data, hide_index=True, width="stretch")
    else:
        st.info(note)


def history(company_id, d, rows):
    key = d["supplier_id"]
    st.subheader(f"History of {d['company_name']}", anchor=False)
    bought, paid, back, book, prices = st.tabs(["Purchase history", "Payment history", "Returns & credit notes",
                                                "Ledger & statement", "Price history"])
    with bought:
        table_or_note(db.supplier_purchases(company_id, key), "No purchases yet.")
    with paid:
        table_or_note(db.supplier_payments(company_id, key), "No payments yet.")
    with back:
        returns = db.supplier_returns(company_id, key)
        notes = [{"Credit note": f"CN-{r['return_id']:05d}", "Date": str(r["return_date"]), "Bill": r["bill_number"],
                  "Item": r["product_name"], "Quantity": float(r["quantity"]), "Value": float(r["amount"]),
                  "Reason": r["reason"]} for r in returns]
        table_or_note(notes, "No returns yet.")
        if notes:
            number = st.selectbox("Credit note", [n["Credit note"] for n in notes])
            one = pd.DataFrame([n for n in notes if n["Credit note"] == number]).T.reset_index()
            one.columns = ["Detail", "Value"]
            st.download_button("⬇️ Credit note PDF", statement_pdf(f"{d['company_name']} {number}", one),
                               f"{number}.pdf", "application/pdf", on_click="ignore")
    with book:
        ledger(d["company_name"], rows, f"supplier_{key}")
        attachments(company_id, "suppliers", key, can("Suppliers", "Edit"))
    with prices:
        table_or_note(db.supplier_price_history(company_id, key), "No prices recorded yet.")


def payables(company_id, suppliers, rows, totals, bills):
    today = date.today()
    openings = opening_balances(company_id)
    due = [b for b in bills if b["left"] > 0]
    kpi_cards([
        ("Total outstanding", short_money(sum(t["due"] for t in totals.values() if t["due"] > 0))),
        ("Overdue", short_money(sum(b["left"] for b in due if b["due_date"] < today))),
        ("Due this week", short_money(sum(b["left"] for b in due
                                          if today <= b["due_date"] <= today + timedelta(days=7)))),
        ("Paid amount", short_money(sum(t["paid"] for t in totals.values())))])

    one, two, three, four = st.columns(4)
    names = {d["supplier_id"]: d["company_name"] for d in suppliers}
    who = one.selectbox("Supplier", [None, *names], format_func=lambda i: names.get(i, "All"), key="pay_who")
    span = two.date_input("Bill date range", [], key="pay_span")
    state = three.selectbox("Payment status", ["Pending", "Unpaid", "Partly paid", "Paid", "All"])
    when = four.selectbox("Due date", ["All", "Overdue", "Due this week", "Later"])

    def fits(b):
        paid_state = "Paid" if b["left"] <= 0 else "Partly paid" if b["paid"] > 0 else "Unpaid"
        due_state = ("Overdue" if b["due_date"] < today
                     else "Due this week" if b["due_date"] <= today + timedelta(days=7) else "Later")
        return ((who is None or b["supplier_id"] == who)
                and (len(span) != 2 or span[0] <= b["bill_date"] <= span[1])
                and (state == "All" or state == paid_state or (state == "Pending" and b["left"] > 0))
                and (when == "All" or (b["left"] > 0 and when == due_state)))

    st.markdown("**Purchase bills and payment reminders (earliest due first)**")
    shown = sorted(filter(fits, bills), key=lambda b: b["due_date"])
    if not shown:
        st.info("No bill matches these filters.")
    for b in shown:
        key = f"{b['supplier_id']}_{b['bill_number']}"
        text, pay, view, details = st.columns([5, 1, 1, 1.4], vertical_alignment="center")
        late = (today - b["due_date"]).days
        note = f" · overdue by {late} days" if b["left"] > 0 and late > 0 else ""
        text.write(f"**{b['company_name']}** · bill {b['bill_number']} · due {b['due_date']}{note} · "
                   f"₹{b['left']:,.2f} pending")
        if b["left"] > 0 and can("Purchase", "Payments") and pay.button("💳 Pay Now", key=f"paynow_{key}"):
            bill_popup(company_id, b)
        if view.button("View Bill", key=f"bill_{key}"):
            bill_popup(company_id, b)
        if details.button("Payment Details", key=f"details_{key}"):
            payment_popup(company_id, b)

    st.markdown("**Opening balances**")
    mine = [o for o in openings.values() if who in (None, o["supplier_id"])]
    if not mine:
        st.info("No opening balance is pending.")
    for o in mine:
        text, button = st.columns([5, 1])
        text.write(f"**{o['company_name']}** · ₹{o['left']:,.2f} pending")
        if can("Purchase", "Payments") and button.button("💳 Pay Now", key=f"payopening_{o['supplier_id']}"):
            opening_popup(company_id, o)

    st.markdown("**Payment history**")
    paid = rows[rows.type == "Payment"]
    if who is not None:
        paid = paid[paid.party == who]
    if len(span) == 2:
        paid = paid[(paid.day >= span[0]) & (paid.day <= span[1])]
    table_or_note([{"Date": str(r.day), "Supplier": names.get(r.party, "-"), "Bill": str(r.bill),
                    "Amount": -r.amount} for r in paid.sort_values("day", ascending=False).itertuples()],
                  "No payments yet.")
    if who is None:
        st.caption("Choose a supplier to download a statement.")
    else:
        ledger(names[who], rows[rows.party == who], f"payables_{who}")


@st.dialog("Payment Details", width="large")
def payment_popup(company_id, b):
    st.write(f"**{b['company_name']}** · bill {b['bill_number']}")
    table_or_note([{"Date": str(p["paid_date"]), "Mode": p["mode"] or "-", "Amount": float(p["amount"])}
                   for p in get_payments(company_id, b["supplier_id"], b["bill_number"])], "No payments yet.")


def insights(company_id, suppliers, rows, totals, bills):
    def by(field):
        return top({d["company_name"]: totals[d["supplier_id"]][field] for d in suppliers})

    left, right = st.columns(2)
    bar(left.container(border=True), "Top suppliers by purchase value (₹)", by("purchases"))
    bar(right.container(border=True), "Highest outstanding balance (₹)", by("due"))
    st.markdown("**Purchase trends**")
    monthly_chart(rows)

    categories = {label(p): p["category"] or "Other" for p in get_products(company_id)}
    counts, prices, activity = {}, [], []
    for d in suppliers:
        key = d["supplier_id"]
        bought = db.supplier_purchases(company_id, key)
        for r in bought:
            name = categories.get(r["product_name"], "Other")
            counts[name] = counts.get(name, 0) + 1
        prices += [{**r, "Supplier": d["company_name"]} for r in db.supplier_price_history(company_id, key)]
        activity.append({"Supplier": d["company_name"], "Status": status_of(d), "Purchase lines": len(bought),
                         "Last purchase": str(max((r["purchase_date"] for r in bought), default="-"))})
    bar(st.container(border=True), "Most frequently purchased categories (purchase lines)", top(counts))
    st.markdown("**Supplier price comparison (latest price, ₹)**")
    if prices:
        latest = pd.DataFrame(prices).sort_values("day", kind="stable").astype({"purchase_price": float})
        st.dataframe(latest.pivot_table(index="product_name", columns="Supplier", values="purchase_price",
                                        aggfunc="last").rename_axis("Product"), width="stretch")
    else:
        st.info("No prices recorded yet.")
    st.markdown("**Supplier activity and inactive suppliers**")
    table_or_note(sorted(activity, key=lambda a: a["Status"] != "Inactive"), "No suppliers.")


@st.dialog("Pay Opening Balance", width="large")
def opening_popup(company_id, row):
    st.write(f"**{row['company_name']}**")
    st.write(f"Opening balance ₹{row['total']:,.2f}  |  Paid ₹{row['paid']:,.2f}  |  To pay ₹{row['left']:,.2f}")
    parts, amount = split_payment(st, f"opening_{row['supplier_id']}_{row['paid']}")
    if st.button("Add Payment", type="primary", key=f"opening_add_{row['supplier_id']}"):
        if not 0 < amount <= row["left"]:
            st.warning(f"Enter an amount up to ₹{row['left']:,.2f}.")
        elif add_payments(company_id, row["supplier_id"], row["bill_number"], parts, date.today()):
            set_timed_success(st, "supplier", "Payment added.")
        else:
            st.error("Could not add the payment.")


@st.dialog("Change Supplier Status")
def status_popup(company_id, d):
    new = status_form(company_id, "suppliers", d["supplier_id"], d["company_name"], d.get("is_active") != 0,
                      INACTIVE_REASONS, ACTIVE_REASONS)
    if new:
        set_timed_success(st, "supplier", f"{d['company_name']} is now {new}.")


@st.dialog("Add Supplier", width="large")
def add_popup(company_id):
    supplier_form(company_id, {})


@st.dialog("Edit Supplier", width="large")
def edit_popup(company_id, d):
    supplier_form(company_id, d)


def split(text):
    """'Noodle, TV' -> ['Noodle', 'TV']"""
    return [part.strip() for part in (text or "").split(",") if part.strip()]


def pick(column, label, choices, value, key, disabled=False):
    """Drop-down where the user can also type a new value."""
    if value and value not in choices:
        choices = choices + [value]
    chosen = column.selectbox(label, choices, index=choices.index(value) if value else None,
                              placeholder="Select or type", accept_new_options=True, key=key,
                              disabled=disabled)
    return (chosen or "").strip() or None


def pick_many(title, choices, value, key, show=str):
    """Choose several from the list, or type new ones."""
    chosen = split(value)
    options = sorted(set(choices) | set(chosen), key=str.lower)
    return st.multiselect(title, options, default=chosen, placeholder="Select or type", format_func=show,
                          accept_new_options=True, key=key)


def supplier_form(company_id, d):
    key = d.get("supplier_id", "new")
    old = lambda field: str(d.get(field) or "")
    products = get_products(company_id)
    suppliers = get_suppliers(company_id)

    def box(column, label, field, hint="", once=False, **options):
        """once=True: a saved value cannot change, an empty one can be filled later."""
        return column.text_input(label, old(field), placeholder=hint, key=f"{field}_{key}",
                                 disabled=once and bool(d.get(field)), **options).strip()

    def money(column, label, field, once=False):
        return column.number_input(label, min_value=0.0, max_value=9999999999.0,
                                   value=float(d.get(field) or 0), key=f"{field}_{key}",
                                   disabled=once and float(d.get(field) or 0) > 0)

    def saved_values(field, start):
        """The usual choices plus any value typed earlier."""
        return start + sorted({x[field] for x in suppliers if x.get(field)} - set(start))

    def choose(column, label, field, start, once=False):
        return pick(column, label, saved_values(field, start), d.get(field), f"{field}_{key}",
                    once and bool(d.get(field)))

    if d:
        data = {}

    st.markdown("#### Basic Information")
    c1, c2 = st.columns(2)
    data["supplier_type"] = choose(c1, "Supplier Type *", "supplier_type",
                                   ["Manufacturer", "Distributor", "Wholesaler", "Retailer"], once=True)
    c2.text_input("Supplier Code *", f"SUP{key:04d}" if d else "", placeholder="Auto-generated",
                  disabled=True, key=f"code_{key}")
    data["company_name"] = box(st, "Supplier / Business Name *", "company_name",
                               "Enter supplier or company name", once=True, max_chars=100)
    data["supplier_name"] = box(st, "Contact Person Name", "supplier_name", "Enter contact person name",
                                max_chars=100)
    c1, c2 = st.columns(2)
    data["business_category"] = choose(c1, "Business Category", "business_category",
                                       ["Grocery", "Electronics", "Medical", "Hardware", "General"],
                                       once=True)
    data["website"] = box(c2, "Business Website", "website", "https://...", max_chars=150)
    st.divider()

    st.markdown("#### Contact Information")
    c1, c2 = st.columns(2)
    data["phone"] = box(c1, "Mobile Number *", "phone", "10-digit number", max_chars=10)
    data["alternate_number"] = box(c2, "Alternate Number", "alternate_number", "Optional", max_chars=10)
    data["email"] = box(c1, "Email Address", "email", "supplier@email.com", max_chars=100)
    data["whatsapp"] = box(c2, "WhatsApp Number", "whatsapp", "Optional", max_chars=10)
    st.divider()

    st.markdown("#### Business & Tax Information")
    c1, c2 = st.columns(2)
    data["gst_status"] = choose(c1, "GST Registration", "gst_status", ["Registered", "Unregistered", "Composition"], once=True)
    data["gst_number"] = box(c2, "GSTIN", "gst_number", "15-character GSTIN", once=True, max_chars=15).upper()
    data["pan_number"] = box(c1, "PAN Number", "pan_number", "PAN number", once=True, max_chars=10).upper()
    data["business_type"] = choose(c2, "Business Type", "business_type",
                                   ["Proprietorship", "Partnership", "Private Limited", "LLP"], once=True)
    st.divider()

    st.markdown("#### Address Information")
    data["address"] = box(st, "Address Line 1 *", "address", "Shop / Building / Street", max_chars=255)
    data["address2"] = box(st, "Address Line 2", "address2", "Area / Landmark", max_chars=255)
    c1, c2 = st.columns(2)
    data["city"] = box(c1, "City *", "city", "City", max_chars=50).title()
    data["state"] = box(c2, "State *", "state", "State", max_chars=50).title()
    data["pincode"] = box(c1, "PIN Code *", "pincode", "6-digit PIN", max_chars=6)
    data["country"] = c2.text_input("Country", old("country") or "India", max_chars=50, key=f"country_{key}").strip()
    st.divider()

    st.markdown("#### Payment Information")
    c1, c2 = st.columns(2)
    data["payment_terms"] = choose(c1, "Payment Terms", "payment_terms",
                                   ["Cash", "7 days", "15 days", "30 days", "45 days"])
    data["credit_limit"] = money(c2, "Credit Limit (₹)", "credit_limit")
    data["bank_name"] = box(c1, "Bank Name", "bank_name", "Bank name", max_chars=100)
    data["account_holder"] = box(c2, "Account Holder", "account_holder", "Account holder name", max_chars=100)
    data["account_number"] = box(c1, "Account Number", "account_number", "Bank account number", max_chars=30)
    data["ifsc"] = box(c2, "IFSC Code", "ifsc", "IFSC", max_chars=11).upper()
    st.divider()

    st.markdown("#### Products & Categories")
    names = pick_many("Product Names *", list({clean(x["product_name"]): x["product_name"] for x in products}.values()),
                      d.get("product_names"), f"items_{key}")
    categories = pick_many("Product Categories *",
                           [x["category"] for x in products if x["category"]]
                           + [c for x in suppliers for c in split(x.get("category"))],
                           d.get("category"), f"categories_{key}")
    brands = pick_many("Brand Names",
                       [x["brand"] for x in products if x["brand"]]
                       + [b for x in suppliers for b in split(x.get("brand_name"))],
                       d.get("brand_name"), f"brands_{key}")
    data["brand_name"] = ", ".join(brands)
    data["product_names"], data["category"] = ", ".join(names), ", ".join(categories)
    st.divider()

    st.markdown("#### Additional Information")
    data["opening_balance"] = money(st, "Opening Balance (₹)", "opening_balance", once=True)
    data["notes"] = st.text_area("Notes", old("notes"), max_chars=1000, key=f"notes_{key}",
                                 placeholder="Additional supplier information...").strip()

    c1, c2 = st.columns(2)
    if c1.button("Cancel", width="stretch", key=f"cancel_{key}"):
        st.rerun()
    if not c2.button("Save Supplier", type="primary", width="stretch", key=f"save_{key}"):
        return

    errors = []
    if not all(data[f] for f in ("supplier_type", "company_name", "address", "city", "state")):
        errors.append("Please fill all fields marked *.")
    if not (names and categories):
        errors.append("Add at least one product name and one category.")
    if not re.fullmatch(r"[6-9][0-9]{9}", data["phone"]):
        errors.append("Enter a valid 10-digit mobile number.")
    for field in ("alternate_number", "whatsapp"):
        if data[field] and not re.fullmatch(r"[6-9][0-9]{9}", data[field]):
            errors.append(f"Enter a valid {field.replace('_', ' ')}.")
    if data["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", data["email"]):
        errors.append("Enter a valid email.")
    if not re.fullmatch(r"\d{6}", data["pincode"]):
        errors.append("PIN Code must be 6 digits.")
    if data["gst_number"] and not d.get("gst_number") and not re.fullmatch(r"[0-9A-Z]{15}", data["gst_number"]):
        errors.append("GSTIN must be 15 letters and digits.")
    if data["pan_number"] and not d.get("pan_number") and not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", data["pan_number"]):
        errors.append("Enter a valid PAN, like ABCDE1234F.")
    if len(data["product_names"]) > 1000 or len(data["category"]) > 1000:
        errors.append("The product or category list is too long.")
    if len(data["brand_name"]) > 255:
        errors.append("The brand list is too long.")
    if any(len(data[f] or "") > 50 for f in ("supplier_type", "business_category", "gst_status",
                                             "business_type", "payment_terms")):
        errors.append("Typed drop-down values can have up to 50 characters.")
    if errors:
        for error in errors:
            st.error(error)
        return

    for field in ("supplier_type", "company_name", "business_category", "gst_status", "gst_number",
                  "pan_number", "business_type"):
        if d.get(field):
            data[field] = d[field]
    if float(d.get("opening_balance") or 0) > 0:
        data["opening_balance"] = d["opening_balance"]

    if save_supplier(company_id, data, d.get("supplier_id")):
        if d:
            save_history(company_id, "suppliers", d["supplier_id"],
                         find_changes(d, data, {column: label for label, column in DETAILS}))
        set_timed_success(st, "supplier", "Supplier saved.")
    else:
        st.error("Could not save. This company may already exist.")


@st.dialog("Supplier Details", width="large")
def view_popup(company_id, d):
    st.write(f"**Supplier Code:** SUP{d['supplier_id']:04d}")
    for title, field in DETAILS:
        if d.get(field):
            value = d[field]
            st.write(f"**{title}:** {value}")
    st.write(f"**Status:** {'Inactive' if d.get('is_active') == 0 else 'Active'}")
    show_history(company_id, "suppliers", d["supplier_id"])