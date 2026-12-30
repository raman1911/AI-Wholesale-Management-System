from utils.access import can
from database.purchases_db import get_bills
from dashboard.pages.purchases_page import bill_popup
from database.inventory_db import get_products
import re

from database import suppliers_db as db
from database.suppliers_db import get_suppliers, save_supplier
from utils.inventory_ui import bar, card, top
import streamlit as st
from utils.lists import list_controls
from utils.records import find_changes, save_history, show_history, status_form
from utils.notifications import set_timed_success, show_timed_success
from utils.dashboard_charts import header
from utils.dashboard_charts import kpi_cards
from utils.dashboard_charts import short_money
from utils.dashboard_charts import ledger
from utils.dashboard_charts import attachments, statement_pdf
from database.billing_db import entries, opening_balances
from services.purchase_service import add_payments
from utils.payments import split_payment
import pandas as pd
from utils.setup_check import setup_alert
from datetime import date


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


def suppliers_page(company_id):
    header(company_id, "Suppliers", "Supplier directory, balances and purchase relationship.")
    show_timed_success(st, "supplier")
    message = st.session_state.pop("purchase_message", None)
    if message:
        st.toast(message, icon="✅")
    setup_alert(company_id)
    suppliers = get_suppliers(company_id)
    rows, totals = balances(company_id, suppliers)
    owed = {d["company_name"]: totals[d["supplier_id"]]["due"] for d in suppliers
            if totals[d["supplier_id"]]["due"] > 0}
    kpi_cards([("Total suppliers", len(suppliers)), ("Outstanding payable", short_money(sum(owed.values()))),
               ("Active suppliers", sum(d.get("is_active") != 0 for d in suppliers)),
               ("Suppliers to pay", len(owed))])

    if can("Suppliers", "Add") and st.button("➕ Add Supplier", type="primary"):
        add_popup(company_id)
    if not suppliers:
        st.info("No supplier added yet.")
        return

    left, right = st.columns(2)
    bar(left.container(border=True), "Outstanding payable (₹)", top(owed))
    bar(right.container(border=True), "Total purchases (₹)",
        top({d["company_name"]: totals[d["supplier_id"]]["purchases"] for d in suppliers}))

    one, two, three, four = st.columns([3, 1, 1, 1])
    search = one.text_input("🔍 Search company, supplier, brand, phone or product").strip().lower()
    category = two.selectbox("Category", ["All"] + sorted({c for d in suppliers for c in split(d["category"])}))
    city = three.selectbox("City", ["All"] + sorted({d["city"] for d in suppliers if d["city"]}))
    status = four.selectbox("Status", ["All", "Active", "Inactive"])
    names = ["company_name", "supplier_name", "brand_name", "phone", "product_names"]
    shown = [d for d in suppliers
             if search in " ".join(d.get(f) or "" for f in names).lower()
             and (category == "All" or category in split(d["category"])) and city in ("All", d["city"])
             and status in ("All", "Inactive" if d.get("is_active") == 0 else "Active")]

    listing, panel = st.columns([3, 1])
    with listing:
        order, _, token = list_controls(pd.DataFrame([{"Company": d["company_name"], "Contact": d["supplier_name"] or "-",
                               "Phone": d["phone"] or "-", "City": d["city"] or "-", "Products": d["product_names"] or "-",
                               "Outstanding": totals[d["supplier_id"]]["due"],
                               "Status": "Inactive" if d.get("is_active") == 0 else "Active"} for d in shown]),
                                        "suppliers", "suppliers", "Suppliers")
        shown = [shown[i] for i in order]
        event = st.dataframe([{"Company": d["company_name"], "Contact": d["supplier_name"] or "-",
                               "Phone": d["phone"] or "-", "Products": d["product_names"] or "-",
                               "Outstanding": totals[d["supplier_id"]]["due"],
                               "Status": "Inactive" if d.get("is_active") == 0 else "Active"} for d in shown],
                             hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                             key=f"supplier_table_{token}")
    picked = [i for i in event.selection.rows if i < len(shown)]
    chosen = shown[picked[0]] if picked else None
    with panel, card("Supplier profile"):
        if chosen:
            profile(company_id, chosen, totals[chosen["supplier_id"]])
        else:
            st.caption("Select a supplier in the table.")
    if chosen:
        history(company_id, chosen, rows[rows.party == chosen["supplier_id"]])
    bills_due(company_id)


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
                               f"{number}.pdf", "application/pdf")
    with book:
        ledger(d["company_name"], rows, f"supplier_{key}")
        attachments(company_id, "suppliers", key, can("Suppliers", "Edit"))
    with prices:
        table_or_note(db.supplier_price_history(company_id, key), "No prices recorded yet.")


def bills_due(company_id):
    with st.expander("Unpaid bills and payment reminders (oldest first)"):
        due = []
        for b in get_bills(company_id):
            left = round(float(b["total"]) - float(b["paid"]), 2)
            if left > 0:
                due.append({**b, "paid": float(b["paid"]), "left": left})
        openings = opening_balances(company_id).values()
        if not due and not openings:
            st.info("No bill is pending.")
        for o in openings:
            text, button = st.columns([4, 1])
            text.write(f"**{o['company_name']}** · opening balance · ₹{o['left']:,.2f} pending")
            if can("Purchase", "Payments") and button.button("💳 Pay Now", key=f"payopening_{o['supplier_id']}"):
                opening_popup(company_id, o)
        for b in sorted(due, key=lambda x: x["bill_date"]):
            text, button = st.columns([4, 1])
            text.write(f"**{b['company_name']}** · bill {b['bill_number']} · {(date.today() - b['bill_date']).days} "
                       f"days old · ₹{b['left']:,.2f} pending")
            if can("Purchase", "Payments") and button.button("💳 Pay Now",
                                                             key=f"paynow_{b['supplier_id']}_{b['bill_number']}"):
                bill_popup(company_id, b)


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


def pick_many(label, choices, value, key):
    """Choose several from the list, or type new ones."""
    chosen = split(value)
    options = sorted(set(choices) | set(chosen), key=str.lower)
    return st.multiselect(label, options, default=chosen, placeholder="Select or type",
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

    st.caption("Fields marked * are required.")
    if d:
        st.caption("Greyed out details are added only once. Empty ones can be filled now.")
    data = {}

    st.markdown("#### Section 1 — Basic Information")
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

    st.markdown("#### Section 2 — Contact Information")
    c1, c2 = st.columns(2)
    data["phone"] = box(c1, "Mobile Number *", "phone", "10-digit number", max_chars=10)
    data["alternate_number"] = box(c2, "Alternate Number", "alternate_number", "Optional", max_chars=10)
    data["email"] = box(c1, "Email Address", "email", "supplier@email.com", max_chars=100)
    data["whatsapp"] = box(c2, "WhatsApp Number", "whatsapp", "Optional", max_chars=10)
    st.divider()

    st.markdown("#### Section 3 — Business & Tax Information")
    c1, c2 = st.columns(2)
    data["gst_status"] = choose(c1, "GST Registration", "gst_status", ["Registered", "Unregistered", "Composition"], once=True)
    data["gst_number"] = box(c2, "GSTIN", "gst_number", "15-character GSTIN", once=True, max_chars=15).upper()
    data["pan_number"] = box(c1, "PAN Number", "pan_number", "PAN number", once=True, max_chars=10).upper()
    data["business_type"] = choose(c2, "Business Type", "business_type",
                                   ["Proprietorship", "Partnership", "Private Limited", "LLP"], once=True)
    st.divider()

    st.markdown("#### Section 4 — Address Information")
    data["address"] = box(st, "Address Line 1 *", "address", "Shop / Building / Street", max_chars=255)
    data["address2"] = box(st, "Address Line 2", "address2", "Area / Landmark", max_chars=255)
    c1, c2 = st.columns(2)
    data["city"] = box(c1, "City *", "city", "City", max_chars=50).title()
    data["state"] = box(c2, "State *", "state", "State", max_chars=50).title()
    data["pincode"] = box(c1, "PIN Code *", "pincode", "6-digit PIN", max_chars=6)
    data["country"] = c2.text_input("Country", old("country") or "India", max_chars=50, key=f"country_{key}").strip()
    st.divider()

    st.markdown("#### Section 5 — Payment Information")
    c1, c2 = st.columns(2)
    data["payment_terms"] = choose(c1, "Payment Terms", "payment_terms",
                                   ["Cash", "7 days", "15 days", "30 days", "45 days"])
    data["credit_limit"] = money(c2, "Credit Limit (₹)", "credit_limit")
    data["bank_name"] = box(c1, "Bank Name", "bank_name", "Bank name", max_chars=100)
    data["account_holder"] = box(c2, "Account Holder", "account_holder", "Account holder name", max_chars=100)
    data["account_number"] = box(c1, "Account Number", "account_number", "Bank account number", max_chars=30)
    data["ifsc"] = box(c2, "IFSC Code", "ifsc", "IFSC", max_chars=11).upper()
    st.divider()

    st.markdown("#### Section 6 — Products & Categories")
    names = pick_many("Product Names *", [x["product_name"] for x in products], d.get("product_names"),
                      f"items_{key}")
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

    st.markdown("#### Section 7 — Additional Information")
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


    # locked values are kept exactly as they were saved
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
    """Shows only the details that are filled."""
    st.write(f"**Supplier Code:** SUP{d['supplier_id']:04d}")
    for label, field in DETAILS:
        if d.get(field):
            st.write(f"**{label}:** {d[field]}")
    st.write(f"**Status:** {'Inactive' if d.get('is_active') == 0 else 'Active'}")
    show_history(company_id, "suppliers", d["supplier_id"])