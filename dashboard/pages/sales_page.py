from datetime import date

import streamlit as st

from database import get_products
from database.auth_db import get_company_details
from database.sales_db import add_sales_order
from database.sale_bills_db import (create_sale_tables, get_sale_bills, get_sale_items,
                                    get_sale_payments, add_sale_payment)
from utils.sales_invoice import sales_invoice_pdf

CUSTOMER_TYPES = ["Shopkeeper", "Local customer", "Wholesaler", "Other"]
MODES = ["Cash", "UPI", "Card", "Bank transfer", "Cheque"]


def sales_page(company_id):
    st.title("💰 Sales")
    message = st.session_state.pop("sale_message", None)
    if message:
        st.toast(message, icon="✅")

    if not create_sale_tables():
        st.error("Could not set up the sales tables. Check the database connection.")
        return

    tab1, tab2 = st.tabs(["New Sale", "Bills & Payments"])
    with tab1:
        new_sale(company_id)
    with tab2:
        bills_and_payments(company_id)


def invoice_button(company_id, bill, place):
    number = bill["bill_number"]
    pdf = sales_invoice_pdf(get_company_details(company_id) or {}, bill,
                            get_sale_items(company_id, number), get_sale_payments(company_id, number))
    st.download_button("⬇️ Download Invoice", pdf, file_name=f"{number}.pdf", mime="application/pdf",
                       on_click="ignore", key=f"invoice_{place}_{number}")


def new_sale(company_id):
    last = st.session_state.get(f"last_sale_{company_id}")
    if last:
        bill = next((b for b in get_sale_bills(company_id) if b["bill_number"] == last), None)
        if bill:
            st.success(f"Bill {last} saved.")
            invoice_button(company_id, bill, "new")

    products = get_products(company_id)
    if not products:
        st.warning("Please add products before creating sales.")
        return

    # changing this number gives empty boxes after a sale is saved
    form = st.session_state.setdefault("sale_form", 0)
    cart = st.session_state.setdefault(f"sale_cart_{company_id}", [])

    st.subheader("Customer Details")
    col1, col2 = st.columns(2)
    kind = col1.selectbox("Customer type", CUSTOMER_TYPES, key=f"kind_{form}")
    name = col2.text_input("Customer name *", key=f"name_{form}").strip()
    phone = col1.text_input("Mobile no *", max_chars=10, key=f"phone_{form}").strip()
    shop = col2.text_input("Shop / business name (if any)", key=f"shop_{form}").strip()
    address = col1.text_area("Delivery address (if delivery is needed)", key=f"address_{form}").strip()
    gstin = col2.text_input("GSTIN (if any)", max_chars=15, key=f"gstin_{form}").strip().upper()

    st.subheader("Add Items")
    choices = {f"{p['product_name']} (#{p['product_id']})": p for p in products}
    col1, col2, col3 = st.columns([3, 1, 1])
    product = choices[col1.selectbox("Item", list(choices))]
    quantity = col2.number_input("Quantity", min_value=1, step=1)
    price = col3.number_input("Selling price (₹)", min_value=0.0,
                              value=float(product["selling_price"] or 0), key=f"price_{product['product_id']}")
    st.caption(f"In stock: {product['stock_quantity']} {product['unit'] or ''}")

    if st.button("➕ Add Item"):
        same = next((i for i in cart if i["product_id"] == product["product_id"]), None)
        wanted = int(quantity) + (same["quantity"] if same else 0)
        if price <= 0:
            st.warning("Enter the selling price.")
        elif wanted > product["stock_quantity"]:
            st.warning(f"Only {product['stock_quantity']} in stock.")
        else:
            if same:
                same.update(quantity=wanted, selling_price=price)
            else:
                cart.append({"product_id": product["product_id"], "product_name": product["product_name"],
                             "quantity": wanted, "selling_price": price})
            st.session_state.pop(f"last_sale_{company_id}", None)
            st.rerun()

    if not cart:
        return

    st.subheader("Current Bill")
    total = 0
    for number, item in enumerate(cart):
        amount = round(item["quantity"] * item["selling_price"], 2)
        total += amount
        col1, col2, col3 = st.columns([4, 3, 1])
        col1.write(item["product_name"])
        col2.write(f"{item['quantity']} × ₹{item['selling_price']:,.2f} = ₹{amount:,.2f}")
        if col3.button("❌", key=f"sale_remove_{number}"):
            cart.pop(number)
            st.rerun()
    total = round(total, 2)
    st.subheader(f"Total: ₹{total:,.2f}")

    status = st.radio("Payment", ["Paid", "Part paid", "Pending"], horizontal=True, key=f"status_{form}")
    paid, mode = (total if status == "Paid" else 0), None
    if status == "Part paid":
        paid = st.number_input("Amount paid (₹)", min_value=0.0, key=f"paid_{form}")
    if status != "Pending":
        mode = st.selectbox("Payment mode", MODES, key=f"mode_{form}")
    st.write(f"Pending: ₹{max(total - paid, 0):,.2f}")

    if st.button("Complete Sale", type="primary"):
        if not name:
            st.warning("Enter the customer name.")
        elif not (phone.isdigit() and len(phone) == 10):
            st.warning("Mobile number must be 10 digits.")
        elif gstin and len(gstin) != 15:
            st.warning("GSTIN must be 15 characters.")
        elif status == "Part paid" and not 0 < paid < total:
            st.warning("Part payment must be more than 0 and less than the total.")
        else:
            details = {"customer_type": kind, "shop_name": shop, "address": address, "gstin": gstin}
            result = add_sales_order(company_id, name, phone, date.today(), cart,
                                     details=details, paid=paid, mode=mode) or {}
            if result.get("status") == "SUCCESS":
                cart.clear()
                st.session_state.sale_form = form + 1
                st.session_state[f"last_sale_{company_id}"] = result["bill_number"]
                st.rerun()
            elif result.get("status") == "INSUFFICIENT_STOCK":
                st.error(f"Only {result['available']} of {result['product_name']} in stock.")
            else:
                st.error("Sale could not be saved.")


def status_of(bill):
    if bill["left"] <= 0:
        return "🟢 Paid"
    return "🟡 Part paid" if bill["paid"] > 0 else "🔴 Pending"


def bills_and_payments(company_id):
    bills = get_sale_bills(company_id)
    if not bills:
        st.info("No sales yet.")
        return

    col1, col2 = st.columns([3, 1])
    search = col1.text_input("🔍 Search bill no, customer, mobile or shop").strip().lower()
    status = col2.selectbox("Status", ["All", "🔴 Pending", "🟡 Part paid", "🟢 Paid"])
    shown = [b for b in bills
             if search in f"{b['bill_number']} {b['customer_name']} {b['customer_phone']} {b['shop_name'] or ''}".lower()
             and status in ("All", status_of(b))]

    col1, col2, col3 = st.columns(3)
    col1.metric("Total", f"₹{sum(b['total'] for b in shown):,.2f}")
    col2.metric("Received", f"₹{sum(b['paid'] for b in shown):,.2f}")
    col3.metric("Pending", f"₹{sum(b['left'] for b in shown):,.2f}")
    if not shown:
        st.info("No bills found.")
        return

    pages = (len(shown) - 1) // 20 + 1
    page = st.number_input(f"Page (of {pages})", min_value=1, max_value=pages, step=1) if pages > 1 else 1

    widths = [2, 3, 2, 2, 2, 2, 1]
    for column, title in zip(st.columns(widths), ["Bill No", "Customer", "Date", "Total", "Pending", "Status", "Open"]):
        column.markdown(f"**{title}**")
    for b in shown[(page - 1) * 20:page * 20]:
        row = st.columns(widths)
        values = [b["bill_number"], b["customer_name"], str(b["sale_date"]),
                  f"₹{b['total']:,.2f}", f"₹{b['left']:,.2f}", status_of(b)]
        for column, value in zip(row, values):
            column.write(value)
        if row[6].button("📝", key=f"sale_open_{b['bill_number']}"):
            bill_popup(company_id, b)


@st.dialog("Customer Bill", width="large")
def bill_popup(company_id, bill):
    number = bill["bill_number"]
    st.subheader(f"{number} - {bill['customer_name']}")
    labels = [("Type", "customer_type"), ("Shop", "shop_name"), ("Mobile", "customer_phone"),
              ("Address", "address"), ("GSTIN", "gstin")]
    for label, field in labels:
        if bill[field]:
            st.write(f"**{label}:** {bill[field]}")

    st.dataframe([{"Item": i["product_name"], "Quantity": i["quantity"], "Price": float(i["selling_price"]),
                   "Amount": float(i["total_amount"])} for i in get_sale_items(company_id, number)],
                 hide_index=True)
    st.write(f"Total: ₹{bill['total']:,.2f}  |  Paid: ₹{bill['paid']:,.2f}  |  Pending: ₹{bill['left']:,.2f}")
    for p in get_sale_payments(company_id, number):
        st.write(f"Paid ₹{float(p['amount']):,.2f} by {p['mode']} on {p['paid_date']}")
    invoice_button(company_id, bill, "popup")

    if bill["left"] > 0:
        amount = st.number_input("Amount received now (₹)", min_value=0.0, max_value=bill["left"],
                                 value=bill["left"], key=f"receive_{number}_{bill['paid']}")
        mode = st.selectbox("Payment mode", MODES, key=f"receive_mode_{number}")
        if st.button("Add Payment", key=f"receive_add_{number}"):
            if add_sale_payment(company_id, number, amount, mode, date.today()):
                st.session_state["sale_message"] = "Payment added."
                st.rerun()
            else:
                st.error("Could not add the payment.")