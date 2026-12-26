from utils.access import can
from database.purchases_db import get_bills
from dashboard.pages.purchases_page import bill_popup
from database.suppliers_db import get_owed
import streamlit as st
from database.suppliers_db import (add_supplier, delete_supplier, get_suppliers, update_supplier, supplier_has_purchases)
from utils.notifications import set_timed_success, show_timed_success


def suppliers_page(company_id):
    can_edit = can("Suppliers", "Edit") or can("Suppliers", "Delete")

    left, right = st.columns([4, 1])
    left.title("🤝 Suppliers")
    if can("Suppliers", "Add") and right.button("➕ Add Supplier", type="primary"):
        add_popup(company_id)

    show_timed_success(st, "supplier")
    suppliers = get_suppliers(company_id)
    categories = sorted({d["category"] for d in suppliers if d["category"]})
    cities = sorted({d["city"] for d in suppliers if d["city"]})

    message = st.session_state.pop("purchase_message", None)
    if message:
        st.toast(message, icon="✅")

    # money we owe, only companies with a pending bill
    owed = get_owed(company_id)
    pending = [{"Supplier company": d["company_name"], "You owe (₹)": round(owed[d["supplier_id"]], 2)}
               for d in suppliers if owed.get(d["supplier_id"], 0) > 0.004]
    st.metric("Total you owe", f"₹{sum(r['You owe (₹)'] for r in pending):,.2f}")
    with st.expander(f"Pending companies: {len(pending)}"):
        bills = [b for b in get_bills(company_id)]
        for b in bills:
            b["paid"] = float(b["paid"])
            b["left"] = round(b["total"] - b["paid"], 2)
        for row in pending:
            st.write(f"**{row['Supplier company']}** - you owe ₹{row['You owe (₹)']:,.2f}")
            for b in bills:
                if b["company_name"] == row["Supplier company"] and b["left"] > 0:
                    col1, col2 = st.columns([4, 1])
                    col1.write(f"Bill {b['bill_number']} ({b['bill_date']}): ₹{b['left']:,.2f} pending")
                    if can("Purchase", "Payments") and col2.button("💳 Pay Now", key=f"paynow_{b['supplier_id']}_{b['bill_number']}"):
                        bill_popup(company_id, b)

    # search and filter
    col1, col2, col3 = st.columns([3, 1, 1])
    search = col1.text_input("🔍 Search company, supplier, brand, phone or product").strip().lower()
    category = col2.selectbox("Category", ["All"] + categories)
    city = col3.selectbox("City", ["All"] + cities)

    fields = ["company_name", "supplier_name", "brand_name", "phone", "product_names"]
    shown = [d for d in suppliers
             if search in " ".join(d.get(f) or "" for f in fields).lower()
             and category in ("All", d["category"]) and city in ("All", d["city"])]

    if not shown:
        st.info("No suppliers found.")
        return

    widths = [3, 2, 2, 2, 1, 1, 1]
    titles = ["Company Name", "Supplier Name", "Category", "Phone", "View", "Edit", "Delete"]
    if not can_edit:
        widths, titles = widths[:5], titles[:5]

    for column, title in zip(st.columns(widths), titles):
        column.markdown(f"**{title}**")

    for d in shown:
        row = st.columns(widths)
        row[0].write(d["company_name"])
        row[1].write(d["supplier_name"] or "-")
        row[2].write(d["category"] or "-")
        row[3].write(d["phone"] or "-")

        key = d["supplier_id"]
        if row[4].button("👁️", key=f"view_{key}"):
            view_popup(d)
        if can_edit:
            if can("Suppliers", "Edit") and row[5].button("✏️", key=f"edit_{key}"):
                edit_popup(company_id, d)
            if can("Suppliers", "Delete") and row[6].button("🗑️", key=f"delete_{key}"):
                delete_popup(company_id, d)


@st.dialog("Add Supplier", width="large")
def add_popup(company_id):
    supplier_form(company_id, {})


@st.dialog("Edit Supplier", width="large")
def edit_popup(company_id, d):
    supplier_form(company_id, d)


def supplier_form(company_id, d):
    key = d.get("supplier_id", "new")     # "new" when adding
    old = lambda field: d.get(field) or ""

    # when editing, only phone, email, address, city, state and product_names can change
    fixed = bool(d)

    def box(column, label, field, locked=False, **options):
        return column.text_input(label, old(field), key=f"{field}_{key}", disabled=locked, **options).strip()

    st.caption("Fields marked * are required.")
    st.markdown("##### Supplier details")
    c1, c2 = st.columns(2)
    company_name = box(c1, "Company Name *", "company_name", fixed)
    supplier_name = box(c2, "Supplier Name *", "supplier_name", fixed)
    brand = box(c1, "Brand Name * (use commas for more than one)", "brand_name", False)
    gst = box(c2, "GST No *", "gst_number", bool(old("gst_number")), max_chars=15)
    phone = box(c1, "Phone No *", "phone", max_chars=10)
    email = box(c2, "Email *", "email")
    st.markdown("##### Address")
    city = box(c1, "City", "city").title()
    state = box(c2, "State", "state").title()
    address = st.text_area("Address *", old("address"), key=f"address_{key}").strip()
    st.markdown("##### What they sell")
    category = box(st, "Category they sell *", "category", fixed, max_chars=50).title()
    product_names = st.text_area("Product Names * (separate with commas)", old("product_names"), max_chars=500, key=f"items_{key}").strip()

    if st.button("Save Supplier", type="primary", use_container_width=True, key=f"save_{key}"):
        if not all((company_name, supplier_name, brand, gst or old("gst_number"), email, address, category, product_names)):
            st.warning("Please fill all fields marked *.")
        elif not (phone.isdigit() and len(phone) == 10):
            st.warning("Phone must be 10 digits.")
        elif ("@" not in email or "." not in email.split("@")[-1]):
            st.warning("Enter a valid email.")
        else:
            if d:      # keep the locked values exactly as saved
                company_name, supplier_name = d["company_name"], d["supplier_name"]
                category, gst = d["category"], d["gst_number"] or gst
            values = (company_name, supplier_name, phone, email, gst, address,
                      city, state, category, product_names, brand)

            if d:
                saved = update_supplier(key, company_id, *values)
            else:
                saved = add_supplier(company_id, *values)

            if saved:
                set_timed_success(st, "supplier", "Supplier saved.")
            else:
                st.error("Could not save. This company may already exist.")


@st.dialog("Supplier Details")
def view_popup(d):
    order = ["company_name", "supplier_name", "brand_name", "phone", "email", "gst_number",
             "address", "city", "state", "category", "product_names"]
    for field, value in ((f, d.get(f)) for f in order):
        if field not in ("supplier_id", "created_date"):
            st.write(f"**{field.replace('_', ' ').title()}:** {value or '-'}")


@st.dialog("Delete Supplier")
def delete_popup(company_id, d):
    st.write(f"Delete **{d['company_name']}**? This cannot be undone.")

    if st.button("Yes, delete", type="primary"):
        if supplier_has_purchases(company_id, d["company_name"]):
            st.error("You have purchases from this supplier, so it can't be deleted.")
        elif delete_supplier(d["supplier_id"], company_id):
            set_timed_success(st, "supplier", "Supplier deleted.")
        else:
            st.error("Could not delete.")