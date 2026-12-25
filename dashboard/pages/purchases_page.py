from datetime import date
from urllib.parse import quote

import streamlit as st
from database import get_products
from database.auth_db import get_company_details
from database.dealers_db import get_dealers
from database.purchase_orders_db import (create_purchase_tables, create_order, get_orders,
                                         get_order_items, cancel_order)
from database.purchases_db import (add_purchase_order, get_bills, get_bill_items, add_payment,
                                   get_payments, get_supplied_product_ids)
from utils.rough_bill import rough_bill_pdf, rough_bill_text, rough_no
from utils.supplier_bill import supplier_bill_pdf


def purchase_page(company_id):
    st.title("🛒 Purchase")
    message = st.session_state.pop("purchase_message", None)
    if message:
        st.toast(message, icon="✅")

    if not create_purchase_tables():
        st.error("Could not set up the purchase tables. Check the database connection.")
        return

    tab1, tab2, tab3 = st.tabs(["New Order", "Order History", "Bills & Payments"])
    with tab1:
        new_order(company_id)
    with tab2:
        order_history(company_id)
    with tab3:
        bills_and_payments(company_id)


def done(message):
    """Close the popup and show a short message."""
    st.session_state["purchase_message"] = message
    st.rerun()


def supplies(dealer, product):
    """Is this product in the list of things the supplier sells?"""
    name = product["product_name"].lower()
    for item in (dealer["items"] or "").split(","):
        item = item.strip().lower()
        if item and item in name:
            return True
    return False


def estimate(items, products):
    """Expected amount using Product list prices. Also counts items with no price."""
    prices = {p["product_id"]: float(p["purchase_price"] or 0) for p in products}
    total = sum(item["quantity"] * prices.get(item["product_id"], 0) for item in items)
    missing = sum(1 for item in items if not prices.get(item["product_id"]))
    return round(total, 2), missing


def show_estimate(items, products):
    total, missing = estimate(items, products)
    st.subheader(f"Estimated total: ₹{total:,.2f}")
    st.caption("From Product list prices. The final amount comes from the supplier's bill.")
    if missing:
        st.caption(f"{missing} item(s) have no purchase price, so they are not counted.")


def share_rough_bill(company_id, order, items, place):
    company = get_company_details(company_id) or {}
    col1, col2 = st.columns(2)
    col1.download_button("⬇️ Download Rough Bill", rough_bill_pdf(company, order, items),
                         file_name=f"{rough_no(order['order_id'])}.pdf", mime="application/pdf", on_click="ignore",
                         key=f"pdf_{place}_{order['order_id']}")
    if place != "new":      # WhatsApp is only offered right after making the rough bill
        return
    phone = (order["phone"] or "").strip()
    number = f"91{phone}" if len(phone) == 10 and phone.isdigit() else ""
    col2.link_button("📲 Send on WhatsApp",
                     f"https://wa.me/{number}?text={quote(rough_bill_text(company, order, items))}")


# ---------- 1. make a rough bill ----------

def new_order(company_id):
    products = get_products(company_id)
    dealers = get_dealers(company_id)
    if not products or not dealers:
        st.warning("Add at least one product and one supplier first.")
        return

    # the rough bill just saved, ready to send
    last_id = st.session_state.get(f"last_order_{company_id}")
    if last_id:
        order = next((o for o in get_orders(company_id) if o["order_id"] == last_id), None)
        if order and order["status"] == "Waiting":
            st.success(f"Rough bill {rough_no(last_id)} for {order['company_name']} is ready.")
            share_rough_bill(company_id, order, get_order_items(company_id, last_id), "new")
            st.divider()

    cart = st.session_state.setdefault(f"purchase_cart_{company_id}", {"dealer_id": None, "items": []})
    items = cart["items"]

    # 1. supplier
    by_name = {d["company_name"]: d for d in dealers}
    name = st.selectbox("Supplier company name", sorted(by_name), index=None,
                        placeholder="Type the supplier company name", disabled=bool(items))
    if items:
        dealer = next((d for d in dealers if d["dealer_id"] == cart["dealer_id"]), None)
        if dealer is None or st.button("Clear items / change supplier"):
            items.clear()
            st.rerun()
        st.info(f"Supplier: {dealer['company_name']}")
    elif name is None:
        return
    else:
        dealer = by_name[name]

    # 2. items of this supplier
    bought = get_supplied_product_ids(company_id, dealer["dealer_id"])
    theirs = [p for p in products if p["product_id"] in bought or supplies(dealer, p)]
    if st.checkbox("Show all products", value=not theirs, key=f"all_{dealer['dealer_id']}"):
        theirs = products

    choices = {f"{p['product_name']} (#{p['product_id']})": p for p in theirs}
    col1, col2 = st.columns([3, 1])
    label = col1.selectbox("Item", list(choices), key=f"item_{dealer['dealer_id']}")
    quantity = col2.number_input("Quantity", min_value=1, step=1)

    if st.button("➕ Add Item") and label:
        product = choices[label]
        cart["dealer_id"] = dealer["dealer_id"]
        same = next((i for i in items if i["product_id"] == product["product_id"]), None)
        if same:
            same["quantity"] += int(quantity)
        else:
            items.append({"product_id": product["product_id"], "product_name": product["product_name"],
                          "unit": product.get("unit"), "quantity": int(quantity)})
        st.session_state.pop(f"last_order_{company_id}", None)
        st.rerun()

    if not items:
        return

    # 3. the list and the estimate
    st.subheader("Order Items")
    for number, item in enumerate(items):
        col1, col2, col3 = st.columns([4, 3, 1])
        col1.write(item["product_name"])
        col2.write(f"{item['quantity']} {item['unit'] or ''}")
        if col3.button("❌", key=f"remove_{number}"):
            items.pop(number)
            st.rerun()

    show_estimate(items, products)

    if st.button("✅ Done, make rough bill", type="primary"):
        order_id = create_order(company_id, dealer["dealer_id"], date.today(), items)
        if order_id:
            st.session_state.pop(f"purchase_cart_{company_id}")
            st.session_state[f"last_order_{company_id}"] = order_id
            st.rerun()
        else:
            st.error("Could not save the rough bill.")


# ---------- 2. waiting rough bills and receiving goods ----------

def order_history(company_id):
    waiting = [o for o in get_orders(company_id) if o["status"] == "Waiting"]
    if not waiting:
        st.info("No rough bills are waiting.")
        return

    widths = [2, 3, 2, 1]
    for column, title in zip(st.columns(widths), ["Rough Bill No", "Supplier", "Date", "Open"]):
        column.markdown(f"**{title}**")

    for o in waiting:
        row = st.columns(widths)
        row[0].write(rough_no(o["order_id"]))
        row[1].write(o["company_name"])
        row[2].write(str(o["order_date"]))
        if row[3].button("📝", key=f"open_{o['order_id']}"):
            order_popup(company_id, o)


@st.dialog("Receive Goods", width="large")
def order_popup(company_id, order):
    key = order["order_id"]
    items = get_order_items(company_id, key)
    products = get_products(company_id)
    by_id = {p["product_id"]: p for p in products}

    st.subheader(f"{rough_no(key)} - {order['company_name']}")
    share_rough_bill(company_id, order, items, "history")
    st.caption("Enter the supplier's bill below. Put quantity 0 for items that did not come.")

    ordered = {i["product_id"] for i in items}
    others = {f"{p['product_name']} (#{p['product_id']})": p for p in products if p["product_id"] not in ordered}
    extra = st.multiselect("Items in the bill that you did not order", list(others), key=f"extra_{key}")

    lines = [(i["product_id"], i["product_name"], i["quantity"], i["quantity"]) for i in items]
    lines += [(others[e]["product_id"], others[e]["product_name"], 0, 1) for e in extra]

    received = []
    for product_id, name, asked, start in lines:
        col1, col2, col3 = st.columns([3, 2, 2])
        list_price = float(by_id.get(product_id, {}).get("purchase_price") or 0)
        col1.write(f"**{name}**")
        col1.caption(f"Ordered: {asked}  |  List price: ₹{list_price:,.2f}")
        quantity = col2.number_input("Received quantity", min_value=0, value=start, step=1,
                                     key=f"qty_{key}_{product_id}")
        price = col3.number_input("Price per unit (₹)", min_value=0.0, value=None, format="%.2f",
                                  key=f"price_{key}_{product_id}")
        if quantity:
            received.append({"product_id": product_id, "quantity": int(quantity),
                             "purchase_price": float(price or 0)})

    total = round(sum(round(i["quantity"] * i["purchase_price"], 2) for i in received), 2)
    st.subheader(f"Bill total: ₹{total:,.2f}")

    col1, col2 = st.columns(2)
    bill_number = col1.text_input("Supplier bill number", key=f"bill_{key}").strip()
    bill_date = col2.date_input("Bill date", date.today(), key=f"date_{key}")

    payment = st.radio("Payment", ["Not paid yet", "Fully paid", "Part paid"], horizontal=True, key=f"how_{key}")
    paid = total if payment == "Fully paid" else 0
    if payment == "Part paid":
        paid = st.number_input("Amount paid (₹)", min_value=0.0, key=f"paid_{key}")
    st.write(f"Left to pay: ₹{max(total - paid, 0):,.2f}")

    if st.button("Save Purchase", type="primary", key=f"save_{key}"):
        if not received:
            st.warning("No item is received. Cancel the order if nothing will come.")
        elif any(i["purchase_price"] <= 0 for i in received):
            st.warning("Enter the price for every received item.")
        elif not bill_number:
            st.warning("Enter the supplier bill number.")
        elif payment == "Part paid" and not 0 < paid < total:
            st.warning("Part payment must be more than 0 and less than the total.")
        else:
            saved, message = add_purchase_order(company_id, order["dealer_id"], bill_number,
                                                bill_date, received, paid, order_id=key)
            if saved:
                done("Purchase saved and stock updated.")
            else:
                st.error(message)

    st.divider()
    sure = st.checkbox("I want to cancel this order", key=f"sure_{key}")
    if st.button("Cancel Order", disabled=not sure):
        if cancel_order(company_id, key):
            done("Order cancelled.")
        else:
            st.error("Could not cancel the order.")


# ---------- 3. bills and payments ----------

def bills_and_payments(company_id):
    bills = get_bills(company_id)
    if not bills:
        st.info("No purchases yet.")
        return

    # work out what is left on each bill
    for bill in bills:
        bill["total"] = float(bill["total"])
        bill["paid"] = float(bill["paid"])
        bill["left"] = round(bill["total"] - bill["paid"], 2)
        if bill["left"] <= 0:
            bill["status"] = "🟢 Paid"
        elif bill["paid"] > 0:
            bill["status"] = "🟡 Part paid"
        else:
            bill["status"] = "🔴 To pay"

    col1, col2 = st.columns(2)
    supplier = col1.selectbox("Supplier", ["All suppliers"] + sorted({b["company_name"] for b in bills}))
    status = col2.selectbox("Status", ["All", "🔴 To pay", "🟡 Part paid", "🟢 Paid"])

    shown = [b for b in bills
             if supplier in ("All suppliers", b["company_name"]) and status in ("All", b["status"])]

    col1, col2, col3 = st.columns(3)
    col1.metric("Total", f"₹{sum(b['total'] for b in shown):,.2f}")
    col2.metric("Paid", f"₹{sum(b['paid'] for b in shown):,.2f}")
    col3.metric("To pay", f"₹{sum(b['left'] for b in shown):,.2f}")

    if not shown:
        st.info("No bills found.")
        return

    # show 20 bills at a time so the page stays fast
    pages = (len(shown) - 1) // 20 + 1
    page = st.number_input(f"Page (of {pages})", min_value=1, max_value=pages, step=1) if pages > 1 else 1

    widths = [2, 3, 2, 2, 2, 2, 1]
    titles = ["Bill No", "Supplier", "Date", "Total", "To pay", "Status", "Open"]
    for column, title in zip(st.columns(widths), titles):
        column.markdown(f"**{title}**")

    for number, b in enumerate(shown[(page - 1) * 20:page * 20]):
        row = st.columns(widths)
        row[0].write(b["bill_number"])
        row[1].write(b["company_name"])
        row[2].write(str(b["bill_date"]))
        row[3].write(f"₹{b['total']:,.2f}")
        row[4].write(f"₹{b['left']:,.2f}")
        row[5].write(b["status"])
        if row[6].button("📝", key=f"bill_open_{b['dealer_id']}_{b['bill_number']}"):
            bill_popup(company_id, b)


@st.dialog("Supplier Bill", width="large")
def bill_popup(company_id, bill):
    st.subheader(f"{bill['bill_number']} - {bill['company_name']}")
    st.write(f"Total: ₹{bill['total']:,.2f}  |  Paid: ₹{bill['paid']:,.2f}  |  To pay: ₹{bill['left']:,.2f}")
    which = (company_id, bill["dealer_id"], bill["bill_number"])

    items = get_bill_items(*which)
    st.dataframe([{"Item": i["product_name"], "Quantity": i["quantity"],
                   "Price": float(i["purchase_price"]), "Amount": float(i["total_amount"])}
                  for i in items], hide_index=True)
    st.download_button("⬇️ Download Bill", supplier_bill_pdf(get_company_details(company_id) or {}, bill, items),
                       file_name=f"bill_{bill['bill_number']}.pdf", mime="application/pdf", on_click="ignore",
                       key=f"bill_pdf_{bill['dealer_id']}_{bill['bill_number']}")

    payments = get_payments(*which)
    for payment in payments:
        st.write(f"Paid ₹{float(payment['amount']):,.2f} on {payment['paid_date']}")

    if bill["left"] > 0:
        key = f"{bill['dealer_id']}_{bill['bill_number']}_{bill['paid']}"
        amount = st.number_input(f"Pay now (to pay ₹{bill['left']:,.2f})", min_value=0.0,
                                 max_value=bill["left"], value=bill["left"], key=f"pay_{key}")
        if st.button("Add Payment"):
            if amount <= 0:
                st.warning("Enter an amount.")
            elif add_payment(*which, amount, date.today()):
                done("Payment added.")
            else:
                st.error("Could not add the payment.")
    else:
        st.success("This bill is fully paid.")