from utils.access import can
from datetime import date
from urllib.parse import quote

import streamlit as st
from database import get_products
from database.auth_db import get_company_details
from database.suppliers_db import get_suppliers
from database.purchase_orders_db import (create_purchase_tables, create_order, get_orders,
                                         get_order_items, cancel_order)
from database.purchases_db import add_purchase_order, get_bills, get_bill_items, add_payment, get_payments
from utils.suppliers import sellers, label as pack_label
from utils.payments import split_payment
from database.extras_db import create_extra_tables, save_charges
from utils.rough_bill import rough_bill_pdf, rough_bill_text, rough_no
from utils.supplier_bill import supplier_bill_pdf
from utils.invoice import screen_rows


def purchase_page(company_id):
    st.title("🛒 Purchase")
    message = st.session_state.pop("purchase_message", None)
    if message:
        st.toast(message, icon="✅")

    if not (create_purchase_tables() and create_extra_tables()):
        st.error("Could not set up the purchase tables. Check the database connection.")
        return

    views = [(title, show) for title, action, show in (("New Order", "New order", new_order), ("Order History", "Receive goods", order_history), ("Bills & Payments", "View", bills_and_payments))
             if can("Purchase", action)]
    for tab, (_, show) in zip(st.tabs([title for title, _ in views]), views):
        with tab:
            show(company_id)


def order_items(company_id, order_id):
    packs = {p["product_id"]: pack_label(p) for p in get_products(company_id)}
    items = get_order_items(company_id, order_id)
    for item in items:
        item["product_name"] = packs.get(item["product_id"], item["product_name"])
    return items


def done(message):
    """Close the popup and show a short message."""
    st.session_state["purchase_message"] = message
    st.rerun()


def choose_product(product_id, products, suppliers, cart):
    """Fill the order boxes for a product picked on the Products page."""
    product = next((p for p in products if p["product_id"] == product_id), None)
    if not product:
        return

    found = sellers(product, suppliers)
    if cart["items"]:
        found = [d for d in found if d["supplier_id"] == cart["supplier_id"]]
    if not found:
        st.warning(f"No matching supplier for {product['product_name']} here. "
                   "Add its name in the supplier's Product Names, or clear the current items.")
        return

    supplier = found[0]
    st.session_state["order_only"] = product_id
    st.session_state["order_supplier"] = supplier["company_name"]
    st.session_state[f"item_{st.session_state.get('order_n', 0)}"] = f"{pack_label(product)} (#{product_id})"
    st.session_state[f"order_qty_{st.session_state.get('order_n', 0)}"] = max(int(product["minimum_stock"] or 0) - int(product["stock_quantity"] or 0), 1)
    names = ", ".join(d["company_name"] for d in found)
    st.info(f"Ordering {product['product_name']}. Available from: {names}")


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
    col1.download_button("⬇️ Download Order Slip", rough_bill_pdf(company, order, items),
                         file_name=f"{rough_no(order['order_id'])}.pdf", mime="application/pdf", on_click="ignore",
                         key=f"pdf_{place}_{order['order_id']}")
    if place != "new":      # WhatsApp is only offered right after making the order slip
        return
    phone = (order["phone"] or "").strip()
    number = f"91{phone}" if len(phone) == 10 and phone.isdigit() else ""
    col2.link_button("📲 Send on WhatsApp",
                     f"https://wa.me/{number}?text={quote(rough_bill_text(company, order, items))}")


# ---------- 1. make a order slip ----------

def new_order(company_id):
    products = get_products(company_id)
    suppliers = get_suppliers(company_id)
    if not products or not suppliers:
        st.warning("Add at least one product and one supplier first.")
        return

    # the order slip just saved, ready to send
    last_id = st.session_state.get(f"last_order_{company_id}")
    if last_id:
        order = next((o for o in get_orders(company_id) if o["order_id"] == last_id), None)
        if order and order["status"] == "Waiting":
            st.success(f"Order slip {rough_no(last_id)} for {order['company_name']} is ready.")
            share_rough_bill(company_id, order, get_order_items(company_id, last_id), "new")
            st.divider()

    cart = st.session_state.setdefault(f"purchase_cart_{company_id}", {"supplier_id": None, "items": []})
    items = cart["items"]

    # 1. supplier
    by_name = {d["company_name"]: d for d in suppliers}
    target = st.session_state.pop("order_product", None)
    if target:
        choose_product(target, products, suppliers, cart)
    only = next((p for p in products if p["product_id"] == st.session_state.get("order_only")), None)
    if only and not items:
        having = sellers(only, suppliers)
        suppliers = having
    by_name = {d["company_name"]: d for d in suppliers}
    picked_key = f"item_{st.session_state.get('order_n', 0)}"
    chosen = next((p for p in products if f"{pack_label(p)} (#{p['product_id']})" == st.session_state.get(picked_key)), None)
    if chosen and not items:
        by_name = {d["company_name"]: d for d in sellers(chosen, suppliers)}
        if not by_name:
            st.warning("No supplier lists this product. Add its name in the supplier's Product Names.")
        if st.session_state.get("order_supplier") not in by_name:
            st.session_state.pop("order_supplier", None)
    name = st.selectbox("Supplier company name", sorted(by_name), index=None,
                        placeholder="Type the supplier company name", disabled=bool(items),
                        key="order_supplier")
    if items:
        supplier = next((d for d in suppliers if d["supplier_id"] == cart["supplier_id"]), None)
        if supplier is None or st.button("Clear items / change supplier"):
            items.clear()
            st.rerun()
        st.info(f"Supplier: {supplier['company_name']}")
    else:
        supplier = by_name.get(name)

    # 2. items of this supplier
    theirs = [p for p in products if not supplier
              or any(d["supplier_id"] == supplier["supplier_id"] for d in sellers(p, suppliers))]
    choices = {f"{pack_label(p)} (#{p['product_id']})": p for p in theirs}
    n = st.session_state.get("order_n", 0)
    col1, col2 = st.columns([3, 1])
    label = col1.selectbox("Item", list(choices), index=None, placeholder="Enter product name",
                           key=f"item_{n}")
    quantity = col2.number_input("No. of products", min_value=0, step=1, key=f"order_qty_{n}")

    if st.button("➕ Add Item"):
        if not label or not quantity:
            st.warning("Enter the product name and number of products.")
            st.stop()
        if not supplier:
            st.warning("Choose the supplier company.")
            st.stop()
        st.session_state["order_n"] = n + 1     # empties the boxes
        product = choices[label]
        cart["supplier_id"] = supplier["supplier_id"]
        same = next((i for i in items if i["product_id"] == product["product_id"]), None)
        if same:
            same["quantity"] += int(quantity)
        else:
            items.append({"product_id": product["product_id"], "product_name": pack_label(product),
                          "unit": product.get("unit"), "quantity": int(quantity)})
        st.session_state.pop(f"last_order_{company_id}", None)
        st.rerun()

    if not items:
        return

    # 3. the list and the estimate
    st.subheader("Order Items")
    for number, item in enumerate(items):
        col1, col2, col3 = st.columns([4, 3, 1])
        col1.write(f"{number + 1}. {item['product_name']}")
        col2.write(f"{item['quantity']} {item['unit'] or ''}")
        if col3.button("❌", key=f"remove_{number}"):
            items.pop(number)
            st.rerun()

    st.caption(f"No. of items: {len(items)}")
    show_estimate(items, products)

    if st.button("✅ Done, make order slip", type="primary"):
        order_id = create_order(company_id, supplier["supplier_id"], date.today(), items)
        if order_id:
            st.session_state.pop(f"purchase_cart_{company_id}")
            st.session_state[f"last_order_{company_id}"] = order_id
            st.rerun()
        else:
            st.error("Could not save the order slip.")


# ---------- 2. waiting order slips and receiving goods ----------

def order_history(company_id):
    waiting = [o for o in get_orders(company_id) if o["status"] == "Waiting"]
    if not waiting:
        st.info("No order slips are waiting.")
        return

    firm = st.selectbox("Company name", ["All"] + sorted({o["company_name"] for o in waiting}))
    waiting = [o for o in waiting if firm in ("All", o["company_name"])]

    widths = [1, 2, 3, 3, 2, 1]
    st.caption(f"No. of orders: {len(waiting)}")
    for column, title in zip(st.columns(widths), ["Sr No", "Order No", "Supplier", "Products", "Date", "Open"]):
        column.markdown(f"**{title}**")

    for sr, o in enumerate(waiting, start=1):
        row = st.columns(widths)
        row[0].write(sr)
        row[1].write(rough_no(o["order_id"]))
        row[2].write(o["company_name"])
        row[3].write(", ".join(i["product_name"] for i in order_items(company_id, o["order_id"])))
        row[4].write(str(o["order_date"]))
        if row[5].button("📝", key=f"open_{o['order_id']}"):
            order_popup(company_id, o)


@st.dialog("Receive Goods", width="large")
def order_popup(company_id, order):
    key = order["order_id"]
    items = order_items(company_id, key)
    products = get_products(company_id)
    by_id = {p["product_id"]: p for p in products}

    st.subheader(f"{rough_no(key)} - {order['company_name']}")
    share_rough_bill(company_id, order, items, "history")
    st.caption("Enter the supplier's bill below. Put quantity 0 for items that did not come.")

    ordered = {i["product_id"] for i in items}
    others = {f"{pack_label(p)} (#{p['product_id']})": p for p in products if p["product_id"] not in ordered
              and any(d["supplier_id"] == order["supplier_id"] for d in sellers(p, get_suppliers(company_id)))}
    extra = st.multiselect("Items in the bill that you did not order", list(others), key=f"extra_{key}")

    lines = [(i["product_id"], i["product_name"], i["quantity"], i["quantity"]) for i in items]
    lines += [(others[e]["product_id"], pack_label(others[e]), 0, 1) for e in extra]

    received, blank = [], False
    st.caption(f"No. of items: {len(lines)}")
    for sr, (product_id, name, asked, start) in enumerate(lines, start=1):
        col1, col2, col3 = st.columns([3, 2, 2])
        list_price = float(by_id.get(product_id, {}).get("purchase_price") or 0)
        col1.write(f"**{sr}. {name}**")
        col1.caption(f"Ordered: {asked}  |  List price: ₹{list_price:,.2f}")
        quantity = col2.number_input("Received quantity", min_value=0, value=start, step=1,
                                     key=f"qty_{key}_{product_id}")
        price = col3.number_input("Price per unit (₹)", min_value=0.0, value=None, format="%.2f",
                                  key=f"price_{key}_{product_id}")
        if quantity:
            blank = blank or price is None
            received.append({"product_id": product_id, "quantity": int(quantity),
                             "purchase_price": float(price or 0)})

    total = round(sum(round(i["quantity"] * i["purchase_price"], 2) for i in received), 2)
    delivery = st.number_input("Delivery charges (₹)", min_value=0.0, key=f"delivery_{key}")
    col1, col2 = st.columns(2)
    rate_off = col1.number_input("Discount %", min_value=0.0, max_value=100.0, key=f"off_{key}")
    rate = col2.selectbox("GST %", [0, 5, 12, 18, 28], key=f"pgst_{key}")
    discount = round(total * rate_off / 100, 2)
    gst = round((total - discount) * rate / 100, 2)
    st.caption(f"Items ₹{total:,.2f}  |  Discount ₹{discount:,.2f}  |  GST ₹{gst:,.2f}")
    total = round(total - discount + gst + delivery, 2)
    st.subheader(f"Bill total: ₹{total:,.2f}")

    col1, col2 = st.columns(2)
    bill_number = col1.text_input("Supplier bill number", key=f"bill_{key}").strip()
    bill_date = col2.date_input("Bill date", date.today(), key=f"date_{key}")

    parts, paid = split_payment(st, f"recv_{key}")
    st.write(f"Left to pay: ₹{max(total - paid, 0):,.2f}")

    if st.button("Save Purchase", type="primary", key=f"save_{key}"):
        if not received:
            st.warning("No item is received. Cancel the order if nothing will come.")
        elif blank:
            st.warning("Enter the price for every received item (0 if it is free).")
        elif not bill_number:
            st.warning("Enter the supplier bill number.")
        elif paid > total:
            st.warning("Paid amount is more than the bill total.")
        else:
            saved, message = add_purchase_order(company_id, order["supplier_id"], bill_number,
                                                bill_date, received, 0, order_id=key)
            if saved:
                if delivery or gst or discount:
                    save_charges(company_id, "purchase", order["supplier_id"], bill_number, delivery, gst, discount)
                for mode, amount in parts.items():
                    add_payment(company_id, order["supplier_id"], bill_number, amount, bill_date, mode)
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

    widths = [1, 2, 3, 2, 2, 2, 2, 1]
    st.caption(f"No. of bills: {len(shown)}")
    titles = ["Sr No", "Bill No", "Supplier", "Date", "Total", "To pay", "Status", "Open"]
    for column, title in zip(st.columns(widths), titles):
        column.markdown(f"**{title}**")

    for number, b in enumerate(shown[(page - 1) * 20:page * 20]):
        row = st.columns(widths)
        row[0].write((page - 1) * 20 + number + 1)
        row[1].write(b["bill_number"])
        row[2].write(b["company_name"])
        row[3].write(str(b["bill_date"]))
        row[4].write(f"₹{b['total']:,.2f}")
        row[5].write(f"₹{b['left']:,.2f}")
        row[6].write(b["status"])
        if row[7].button("📝", key=f"bill_open_{b['supplier_id']}_{b['bill_number']}"):
            bill_popup(company_id, b)


@st.dialog("Supplier Bill", width="large")
def bill_popup(company_id, bill):
    st.write(f"**Bill No:** {bill['bill_number']}")
    st.write(f"**Company Name:** {bill['company_name']}")
    which = (company_id, bill["supplier_id"], bill["bill_number"])
    items, payments = get_bill_items(*which), get_payments(*which)
    st.dataframe(screen_rows(items, "purchase_price", bill), hide_index=True)

    with_payments = st.checkbox("Add payment table to invoice", key=f"with_{bill['supplier_id']}_{bill['bill_number']}")
    pdf = supplier_bill_pdf(get_company_details(company_id) or {}, bill, items, payments if with_payments else None)
    st.download_button("⬇️ Download Invoice", pdf, file_name=f"bill_{bill['bill_number']}.pdf",
                       mime="application/pdf", on_click="ignore",
                       key=f"bill_pdf_{bill['supplier_id']}_{bill['bill_number']}")
    if payments:
        st.dataframe([{"Sr No": n + 1, "Amount": float(x["amount"]), "Mode": x["mode"] or "-", "Date": str(x["paid_date"])}
                      for n, x in enumerate(payments)], hide_index=True)

    if bill["left"] > 0 and not can("Purchase", "Payments"):
        st.info("You do not have access to add payments.")
    elif bill["left"] > 0:
        key = f"{bill['supplier_id']}_{bill['bill_number']}_{bill['paid']}"
        parts, amount = split_payment(st, f"pay_{key}")
        if st.button("Add Payment"):
            if not 0 < amount <= bill["left"]:
                st.warning(f"Enter an amount up to ₹{bill['left']:,.2f}.")
            elif all([add_payment(*which, value, date.today(), mode) for mode, value in parts.items()]):
                done("Payment added.")
            else:
                st.error("Could not add the payment.")
    else:
        st.success("This bill is fully paid.")