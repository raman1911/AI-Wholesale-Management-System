from utils.access import can
from datetime import date

import streamlit as st

from database import get_products
from database.auth_db import get_company_details
from database.sales_db import add_sales_order
from database.sale_bills_db import (create_sale_tables, get_sale_bills, get_sale_items,
                                    get_sale_payments, add_sale_payment)
from utils.sales_invoice import sales_invoice_pdf
from utils.payments import split_payment
from utils.invoice import screen_rows
from database.extras_db import create_extra_tables, save_charges
from utils.suppliers import label as pack_label

CUSTOMER_TYPES = ["Shopkeeper", "Local customer", "Wholesaler", "Other"]
MODES = ["Cash", "UPI", "Card", "Bank transfer", "Cheque"]


def sales_page(company_id):
    st.title("💰 Sales")
    message = st.session_state.pop("sale_message", None)
    if message:
        st.toast(message, icon="✅")

    if not (create_sale_tables() and create_extra_tables()):
        st.error("Could not set up the sales tables. Check the database connection.")
        return

    views = [(title, show) for title, action, show in (("New Sale", "New sale", new_sale), ("Bills & Payments", "View", bills_and_payments))
             if can("Sales", action)]
    for tab, (_, show) in zip(st.tabs([title for title, _ in views]), views):
        with tab:
            show(company_id)


def invoice_button(company_id, bill, place):
    number = bill["bill_number"]
    pdf = sales_invoice_pdf(get_company_details(company_id) or {}, bill, get_sale_items(company_id, number))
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

    for field, value in st.session_state.pop("fill", {}).items():
        st.session_state[field] = value

    st.subheader("Customer Details")
    col1, col2 = st.columns(2)
    kind = col1.selectbox("Customer type", CUSTOMER_TYPES, key=f"kind_{form}")
    bills = get_sale_bills(company_id)          # newest first
    names = sorted({b["customer_name"].strip() for b in bills if b["customer_name"]}, key=str.lower)
    name = (col2.selectbox("Customer name *", names, index=None, accept_new_options=True,
                           placeholder="Choose, or type a new name", key=f"name_{form}") or "").strip()

    known = {}
    for b in bills:
        if name and (b["customer_name"] or "").strip().lower() == name.lower():
            known.setdefault(b["customer_phone"], b)
    old = None
    if known:
        number = col2.selectbox("Saved mobile no", list(known), key=f"known_{form}_{name}")
        old = known[number]
        if st.session_state.get("filled") != (form, name.lower(), number):
            # boxes already on screen can only be filled on the next run
            st.session_state["filled"] = (form, name.lower(), number)
            st.session_state["fill"] = {f"phone_{form}": number or "", f"shop_{form}": old["shop_name"] or "",
                                        f"address_{form}": old["address"] or "", f"gstin_{form}": old["gstin"] or ""}
            if old["customer_type"] in CUSTOMER_TYPES:
                st.session_state["fill"][f"kind_{form}"] = old["customer_type"]
            st.rerun()
        st.info("Old customer: details filled. You can change them.")
    elif name:
        st.info("New customer: details will be saved with this sale.")
    # unpaid bills of this customer, oldest first
    dues = [b for b in reversed(bills) if old and b["left"] > 0
            and b["customer_phone"] == old["customer_phone"]
            and (b["customer_name"] or "").strip().lower() == name.lower()]
    due = round(sum(b["left"] for b in dues), 2)
    phone = col1.text_input("Mobile no *", max_chars=10, key=f"phone_{form}").strip()
    shop = col2.text_input("Shop / business name (if any)", key=f"shop_{form}").strip()
    deliver = col1.radio("Delivery needed?", ["No", "Yes"], horizontal=True, key=f"deliver_{form}") == "Yes"
    address = col1.text_area("Delivery address *", key=f"address_{form}").strip() if deliver else ""
    gstin = col2.text_input("GSTIN (if any)", max_chars=15, key=f"gstin_{form}").strip().upper()

    st.subheader("Add Items")
    choices = {f"{pack_label(p)} (#{p['product_id']})": p for p in products}
    n = st.session_state.get("sale_n", 0)
    col1, col2, col3 = st.columns([3, 1, 1])
    picked = col1.selectbox("Item", list(choices), index=None, placeholder="Enter product name", key=f"sitem_{n}")
    product = choices.get(picked)
    quantity = col2.number_input("No. of products", min_value=0, step=1, key=f"sqty_{n}")
    price = col3.number_input("Selling price (₹)", min_value=0.0,
                              value=float(product["selling_price"] or 0) if product else 0.0, key=f"sprice_{n}_{picked}")
    if product:
        st.caption(f"In stock: {product['stock_quantity']}")

    if st.button("➕ Add Item"):
        if not product or not quantity:
            st.warning("Enter the product name and number of products.")
            st.stop()
        same = next((i for i in cart if i["product_id"] == product["product_id"]), None)
        wanted = int(quantity) + (same["quantity"] if same else 0)
        if price < 0:
            st.warning("Enter the selling price.")
        elif wanted > product["stock_quantity"]:
            st.warning(f"Only {product['stock_quantity']} in stock.")
        else:
            if same:
                same.update(quantity=wanted, selling_price=price)
            else:
                cart.append({"product_id": product["product_id"], "product_name": pack_label(product),
                             "quantity": wanted, "selling_price": price})
            st.session_state["sale_n"] = n + 1     # empties the boxes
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
        col1.write(f"{number + 1}. {item['product_name']}")
        col2.write(f"{item['quantity']} × ₹{item['selling_price']:,.2f} = ₹{amount:,.2f}")
        if col3.button("❌", key=f"sale_remove_{number}"):
            cart.pop(number)
            st.rerun()
    total = round(total, 2)
    st.caption(f"No. of items: {len(cart)}")
    st.subheader(f"Total: ₹{total:,.2f}")

    col1, col2, col3 = st.columns(3)
    off = col1.number_input("Discount %", min_value=0.0, max_value=100.0, key=f"disc_{form}")
    discount = round(total * off / 100, 2)
    rate = col2.selectbox("GST %", [0, 5, 12, 18, 28], key=f"gst_{form}")
    delivery = col3.number_input("Delivery charges (₹)", min_value=0.0, key=f"dc_{form}") if deliver else 0.0
    gst = round((total - discount) * rate / 100, 2)
    total = round(total - discount + gst + delivery, 2)
    st.caption(f"Items ₹{sum(i['quantity'] * i['selling_price'] for i in cart):,.2f}  |  Discount ₹{discount:,.2f}  |  GST ₹{gst:,.2f}")
    st.subheader(f"To pay for this bill: ₹{total:,.2f}")
    payable = total
    if due:
        st.warning(f"Previous pending: ₹{due:,.2f} ({', '.join(b['bill_number'] for b in dues)})")
        if st.checkbox("Add previous pending to this payment", key=f"old_{form}"):
            payable = round(total + due, 2)
            st.write(f"**To collect: ₹{payable:,.2f}** (money clears old bills first)")

    parts, paid = split_payment(st, f"sale_{form}")
    st.write(f"Pending: ₹{max(payable - paid, 0):,.2f}")

    if st.button("Complete Sale", type="primary"):
        if not name:
            st.warning("Enter the customer name.")
        elif not (phone.isdigit() and len(phone) == 10):
            st.warning("Mobile number must be 10 digits.")
        elif gstin and len(gstin) != 15:
            st.warning("GSTIN must be 15 characters.")
        elif deliver and not address:
            st.warning("Enter the delivery address.")
        elif paid > payable:
            st.warning("Paid amount is more than the amount to collect.")
        else:
            details = {"customer_type": kind, "shop_name": shop, "address": address, "gstin": gstin}
            result = add_sales_order(company_id, name, phone, date.today(), cart,
                                     details=details, paid=0) or {}
            if result.get("status") == "SUCCESS":
                number = result["bill_number"]
                if delivery or gst or discount:
                    save_charges(company_id, "sale", 0, number, delivery, gst, discount)
                queue = list(parts.items())
                new_bill = {"bill_number": number, "left": total}
                for b in dues + [new_bill]:     # oldest bill first
                    need = b["left"]
                    while queue and need > 0.004:
                        mode, money = queue.pop(0)
                        part = round(min(money, need), 2)
                        if not add_sale_payment(company_id, b["bill_number"], part, mode, date.today()):
                            st.session_state["sale_message"] = f"Payment on {b['bill_number']} not saved."
                        need = round(need - part, 2)
                        if money > part:
                            queue.insert(0, (mode, round(money - part, 2)))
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
    search = col1.text_input("🔍 Type customer name, bill no, mobile or shop").strip().lower()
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

    widths = [1, 2, 3, 2, 2, 2, 2, 1]
    st.caption(f"No. of bills: {len(shown)}")
    for column, title in zip(st.columns(widths), ["Sr No", "Bill No", "Customer", "Date", "Total", "Pending", "Status", "Open"]):
        column.markdown(f"**{title}**")
    for sr, b in enumerate(shown[(page - 1) * 20:page * 20], start=(page - 1) * 20 + 1):
        row = st.columns(widths)
        values = [sr, b["bill_number"], b["customer_name"], str(b["sale_date"]),
                  f"₹{b['total']:,.2f}", f"₹{b['left']:,.2f}", status_of(b)]
        for column, value in zip(row, values):
            column.write(value)
        if row[7].button("📝", key=f"sale_open_{b['bill_number']}"):
            bill_popup(company_id, b)


@st.dialog("Customer Bill", width="large")
def bill_popup(company_id, bill):
    number = bill["bill_number"]
    for title, field in (("Bill No", "bill_number"), ("Customer Name", "customer_name"),
                         ("Type", "customer_type"), ("Mobile No", "customer_phone"), ("Shop", "shop_name"),
                         ("Address", "address"), ("GSTIN", "gstin")):
        if bill[field]:
            st.write(f"**{title}:** {bill[field]}")
    st.dataframe(screen_rows(get_sale_items(company_id, number), "selling_price", bill), hide_index=True)
    invoice_button(company_id, bill, "popup")
    payments = get_sale_payments(company_id, number)
    if payments:
        st.dataframe([{"Sr No": n + 1, "Amount": float(x["amount"]), "Mode": x["mode"], "Date": str(x["paid_date"])}
                      for n, x in enumerate(payments)], hide_index=True)

    if bill["left"] > 0 and not can("Sales", "Payments"):
        st.info("You do not have access to add payments.")
    elif bill["left"] > 0:
        parts, amount = split_payment(st, f"receive_{number}_{bill['paid']}")
        if st.button("Add Payment", key=f"receive_add_{number}"):
            if not 0 < amount <= bill["left"]:
                st.warning(f"Enter an amount up to ₹{bill['left']:,.2f}.")
            elif all([add_sale_payment(company_id, number, value, mode, date.today()) for mode, value in parts.items()]):
                st.session_state["sale_message"] = "Payment added."
                st.rerun()
            else:
                st.error("Could not add the payment.")