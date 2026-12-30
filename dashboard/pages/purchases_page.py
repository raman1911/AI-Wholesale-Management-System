from utils.access import can
from datetime import date
from urllib.parse import quote

import streamlit as st
from utils.lists import list_controls
from database import get_products
from database.auth_db import get_company_details
from database.suppliers_db import get_suppliers
from database.purchase_orders_db import (create_order, get_orders,
                                         get_order_items, cancel_order,
                                         is_approved, approve_order)
from database.purchases_db import get_bills, get_bill_items, get_payments, get_return_lines
from services.purchase_service import save_bill, add_payments
from utils.numbers import show_quantity
from utils.suppliers import sellers, label as pack_label, active
from utils.payments import split_payment
from utils.rough_bill import rough_bill_pdf, rough_bill_text, rough_no
from utils.supplier_bill import supplier_bill_pdf
from utils.invoice import screen_rows
from utils.returns import return_entry, return_history
from utils.refunds import refund_box
from database.purchase_orders_db import close_order
from database.returns_db import opening_suppliers
from utils.dashboard_charts import header
from utils.dashboard_charts import kpi_cards
from utils.dashboard_charts import short_money
from utils.dashboard_charts import attachments
from database.billing_db import query_value
from database.billing_db import dues
import pandas as pd
from database.utils_db import _fetch_all
from utils.gst import RATES
from utils.inventory_ui import warehouse_box
from utils.rough_bill import order_totals
from utils.failure_box import failure_box


def purchase_page_content(company_id):
    message = st.session_state.pop("purchase_message", None)
    if message:
        st.toast(message, icon="✅")


    views = [(title, show) for title, action, show in (("Order Entry", "New order", order_entry), ("Order History", "Receive goods", order_history),
                                                  ("Bills & Payments", "View", bills_and_payments), ("Return to Supplier", "Receive goods", supplier_return),
                                                  ("Return History", "View", supplier_return_history))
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
    st.session_state[f"order_qty_{st.session_state.get('order_n', 0)}"] = float(max((product["minimum_stock"] or 0) - (product["stock_quantity"] or 0), 1))
    names = ", ".join(d["company_name"] for d in found)
    st.info(f"Ordering {product['product_name']}. Available from: {names}")


def estimate(items, products):
    """Expected amount using typed rates, else Product list prices. Also counts items with no price."""
    prices = {p["product_id"]: float(p["purchase_price"] or 0) for p in products}
    price = lambda i: prices.get(i["product_id"], 0) if i.get("rate") is None else i["rate"]
    total = sum(item["quantity"] * price(item) for item in items)
    missing = sum(1 for item in items if item.get("rate") is None and not prices.get(item["product_id"]))
    return round(total, 2), missing


def show_estimate(items, products, terms=(0, 0, 0)):
    total, missing = estimate(items, products)
    off, percent, delivery = terms
    discount = round(total * off / 100, 2)
    gst = round((total - discount) * percent / 100, 2)
    st.subheader(f"Estimated total: ₹{total - discount + gst + delivery:,.2f}")
    st.caption(f"Items ₹{total:,.2f}  |  Discount ₹{discount:,.2f}  |  GST ₹{gst:,.2f}  |  Delivery ₹{delivery:,.2f}")
    st.caption("Uses your rates, else Product list prices. The final amount comes from the supplier's bill.")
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


# ---------- 1. order slip or opening bill ----------

def order_entry(company_id):
    mode = st.radio("Entry type", ["Order slip", "Opening bill"], horizontal=True)
    (new_order if mode == "Order slip" else opening_bill)(company_id)


def opening_bill(company_id):
    st.caption("For stock you already had. Each supplier can have only one opening bill.")
    done_ids = opening_suppliers(company_id)
    suppliers = {s["company_name"]: s for s in active(get_suppliers(company_id)) if s["supplier_id"] not in done_ids}
    name = st.selectbox("Supplier company name", sorted(suppliers), index=None, key="open_supplier")
    if not name:
        return
    supplier = suppliers[name]
    key = f"open_{supplier['supplier_id']}"
    items = st.session_state.setdefault(f"{key}_{company_id}", [])
    products = active(get_products(company_id))
    choices = {f"{pack_label(p)} (#{p['product_id']})": p for p in products if sellers(p, [supplier])}

    warehouse = warehouse_box(st, company_id, "Stock is kept in warehouse", f"{key}_warehouse")
    n = st.session_state.get("open_n", 0)
    col1, col2, col3 = st.columns([3, 1, 1])
    picked = col1.selectbox("Item", list(choices), index=None, placeholder="Enter product name", key=f"oitem_{n}")
    quantity = col2.number_input("Quantity", min_value=0.0, step=1.0, format="%g", key=f"oqty_{n}")
    price = col3.number_input("Price per unit (₹)", min_value=0.0, value=None, key=f"oprice_{n}")
    if st.button("➕ Add Item", key="open_add"):
        if not picked or not quantity or price is None:
            st.warning("Enter the product, quantity and price (0 if free).")
            st.stop()
        product_id = choices[picked]["product_id"]
        items[:] = [i for i in items if i["product_id"] != product_id]
        items.append({"product_id": product_id, "name": picked, "quantity": show_quantity(quantity), "purchase_price": float(price)})
        st.session_state["open_n"] = n + 1
        st.rerun()
    if not items:
        return

    st.subheader("Opening Items")
    for number, item in enumerate(items):
        col1, col2, col3 = st.columns([4, 3, 1])
        col1.write(f"{number + 1}. {item['name']}")
        col2.write(f"{item['quantity']} × ₹{item['purchase_price']:,.2f}")
        if col3.button("❌", key=f"open_remove_{number}"):
            items.pop(number)
            st.rerun()

    total = round(sum(round(i["quantity"] * i["purchase_price"], 2) for i in items), 2)
    col1, col2, col3 = st.columns(3)
    rate_off = col1.number_input("Discount %", min_value=0.0, max_value=100.0, key=f"{key}_off")
    rate = col2.selectbox("GST %", RATES, key=f"{key}_gst")
    delivery = col3.number_input("Delivery charges (₹)", min_value=0.0, key=f"{key}_delivery")
    discount = round(total * rate_off / 100, 2)
    gst = round((total - discount) * rate / 100, 2)
    total = round(total - discount + gst + delivery, 2)
    st.subheader(f"Bill total: ₹{total:,.2f}")
    col1, col2 = st.columns(2)
    bill_number = col1.text_input("Supplier bill number", key=f"{key}_bill").strip()
    bill_date = col2.date_input("Bill date", date.today(), key=f"{key}_date")
    parts, paid = split_payment(st, f"{key}_pay")
    st.write(f"Left to pay: ₹{max(total - paid, 0):,.2f}")

    if st.button("Save opening bill", type="primary"):
        if not bill_number:
            st.warning("Enter the supplier bill number.")
        elif paid > total:
            st.warning("Paid amount is more than the bill total.")
        else:
            saved, message = save_bill(company_id, supplier["supplier_id"], bill_number, bill_date, items,
                                       charges=(delivery, gst, discount), payments=parts, opening=True,
                                       warehouse_id=warehouse)
            if not saved:
                st.error(message)
                return
            st.session_state.pop(f"{key}_{company_id}")
            done("Opening bill saved. Stock and supplier updated.")


def supplier_return(company_id):
    bills = {f"{b['bill_number']} | {b['company_name']}": (b["supplier_id"], b["bill_number"])
             for b in get_bills(company_id)}
    return_entry(company_id, "purchase", bills,
                 lambda supplier_id, number: get_return_lines(company_id, "purchase", supplier_id, number))


def supplier_return_history(company_id):
    return_history(company_id, "purchase")


# ---------- make a order slip ----------

def new_order(company_id):
    products = active(get_products(company_id))
    suppliers = active(get_suppliers(company_id))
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
    col1, col2, col3 = st.columns([3, 1, 1])
    label = col1.selectbox("Item", list(choices), index=None, placeholder="Enter product name",
                           key=f"item_{n}")
    quantity = col2.number_input("Quantity", min_value=0.0, step=1.0, format="%g", key=f"order_qty_{n}")
    rate = col3.number_input("Rate (₹, optional)", min_value=0.0, value=None, format="%.2f", key=f"order_rate_{n}")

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
            same["quantity"] = show_quantity(same["quantity"] + quantity)
            same["rate"] = same.get("rate") if rate is None else rate
        else:
            items.append({"product_id": product["product_id"], "product_name": pack_label(product),
                          "unit": product.get("unit"), "quantity": show_quantity(quantity), "rate": rate})
        st.session_state.pop(f"last_order_{company_id}", None)
        st.rerun()

    if not items:
        return

    # 3. the list and the estimate
    st.subheader("Order Items")
    for number, item in enumerate(items):
        col1, col2, col3 = st.columns([4, 3, 1])
        col1.write(f"{number + 1}. {item['product_name']}")
        price = "" if item.get("rate") is None else f" × ₹{item['rate']:,.2f}"
        col2.write(f"{item['quantity']} {item['unit'] or ''}{price}")
        if col3.button("❌", key=f"remove_{number}"):
            items.pop(number)
            st.rerun()

    st.caption(f"No. of items: {len(items)}")
    form = st.session_state.get("order_form", 0)
    col1, col2, col3 = st.columns(3)
    off = col1.number_input("Discount %", min_value=0.0, max_value=100.0, key=f"order_off_{form}")
    percent = col2.selectbox("GST %", RATES, key=f"order_gst_{form}")
    delivery = col3.number_input("Delivery charges (₹)", min_value=0.0, key=f"order_delivery_{form}")
    show_estimate(items, products, (off, percent, delivery))

    expected = st.date_input("Expected delivery date", None, min_value=date.today(), key="expected_date")
    if st.button("✅ Done, make order slip", type="primary"):
        order_id = create_order(company_id, supplier["supplier_id"], date.today(), items, expected,
                                (off, percent, delivery))
        if order_id:
            st.session_state["order_form"] = form + 1
            st.session_state.pop(f"purchase_cart_{company_id}")
            st.session_state[f"last_order_{company_id}"] = order_id
            st.rerun()
        else:
            st.error("Could not save the order slip.")


# ---------- 2. waiting order slips and receiving goods ----------

def order_history(company_id):
    orders = get_orders(company_id)
    names = {"Waiting": "Waiting", "Delivered": "Received", "Cancelled": "Cancelled"}
    counts = {k: sum(o["status"] == v for o in orders) for k, v in names.items()}
    view = st.radio("Status", list(names), horizontal=True, format_func=lambda k: f"{k} ({counts[k]})")
    waiting = [o for o in orders if o["status"] == names[view]]
    if not waiting:
        st.info(f"No {view.lower()} order slips.")
        return

    firm = st.selectbox("Company name", ["All"] + sorted({o["company_name"] for o in waiting}))
    waiting = [o for o in waiting if firm in ("All", o["company_name"])]

    widths = [1, 2, 3, 3, 2, 1]
    products = {o["order_id"]: ", ".join(i["product_name"] for i in order_items(company_id, o["order_id"]))
                for o in waiting}
    order, start, _ = list_controls(pd.DataFrame([{"Order No": rough_no(o["order_id"]), "Supplier": o["company_name"],
                                    "Products": products[o["order_id"]], "Date": str(o["order_date"]),
                                    **({} if view == "Waiting" else {"Bill No": o["bill_number"] or "-"})}
                                   for o in waiting]), f"orders_{view}", "order_slips", f"{view} order slips", search=True)
    for column, title in zip(st.columns(widths), ["Sr No", "Order No", "Supplier", "Products", "Date", "Open" if view == "Waiting" else "Bill No"]):
        column.markdown(f"**{title}**")

    for sr, o in enumerate((waiting[i] for i in order), start=start + 1):
        row = st.columns(widths)
        row[0].write(sr)
        row[1].write(rough_no(o["order_id"]))
        row[2].write(o["company_name"])
        row[3].write(products[o["order_id"]])
        row[4].write(str(o["order_date"]))
        if view == "Waiting":
            if row[5].button("📝", key=f"open_{o['order_id']}"):
                order_popup(company_id, o)
        else:
            row[5].write(o["bill_number"] or "-")


@st.dialog("Mark as Delivered", width="large")
def order_popup(company_id, order):
    key = order["order_id"]
    items = order_items(company_id, key)
    products = get_products(company_id)
    by_id = {p["product_id"]: p for p in products}

    st.subheader(f"{rough_no(key)} - {order['company_name']}")
    share_rough_bill(company_id, order, items, "history")
    if order["expected_date"]:
        st.write(f"**Expected delivery:** {order['expected_date']}")
    st.caption("Enter the supplier's bill below. Put quantity 0 for items that did not come.")

    ordered = {i["product_id"] for i in items}
    others = {f"{pack_label(p)} (#{p['product_id']})": p for p in active(products) if p["product_id"] not in ordered
              and any(d["supplier_id"] == order["supplier_id"] for d in sellers(p, get_suppliers(company_id)))}
    extra = st.multiselect("Items in the bill that you did not order", list(others), key=f"extra_{key}")

    for name, value in order_totals(order, items):
        st.caption(f"Order: {name} ₹{value:,.2f}")
    warehouse = warehouse_box(st, company_id, "Receive into warehouse", f"rwh_{key}")
    agreed = {i["product_id"]: i.get("rate") for i in items}

    got = {i["product_id"]: i["received_quantity"] or 0 for i in items}
    lines = [(i["product_id"], i["product_name"], i["quantity"],
              max(i["quantity"] - got[i["product_id"]], 0)) for i in items]
    lines += [(others[e]["product_id"], pack_label(others[e]), 0, 1) for e in extra]

    received, blank, untracked, unnumbered = [], False, [], []
    st.caption(f"No. of items: {len(lines)}")
    for sr, (product_id, name, asked, start) in enumerate(lines, start=1):
        col1, col2, col3 = st.columns([3, 2, 2])
        list_price = float(by_id.get(product_id, {}).get("purchase_price") or 0)
        col1.write(f"**{sr}. {name}**")
        col1.caption(f"Ordered: {asked}  |  Already received: {got.get(product_id, 0)}  |  List price: ₹{list_price:,.2f}")
        quantity = col2.number_input("Received quantity", min_value=0.0, value=float(start), step=1.0, format="%g",
                                     key=f"qty_{key}_{product_id}_{got.get(product_id, 0)}")
        price = col3.number_input("Price per unit (₹)", min_value=0.0, value=agreed.get(product_id), format="%.2f",
                                  key=f"price_{key}_{product_id}")
        product = by_id.get(product_id, {})
        batch = col2.text_input("Batch number", key=f"batch_{key}_{product_id}").strip()
        expiry = col3.date_input("Expiry date", None, key=f"expiry_{key}_{product_id}")
        serials = []
        if product.get("track_serial"):
            typed = st.text_area(f"Serial numbers of {name}, one on each line", key=f"serial_{key}_{product_id}")
            serials = [line.strip()[:100] for line in typed.splitlines() if line.strip()]
        if quantity:
            if product.get("track_serial") and (len(serials) != quantity or len(set(serials)) != len(serials)):
                unnumbered.append(name)
            blank = blank or price is None
            if (product.get("track_batch") and not batch) or (product.get("track_expiry") and not expiry):
                untracked.append(name)
            received.append({"product_id": product_id, "quantity": show_quantity(quantity),
                             "purchase_price": float(price or 0), "batch_no": batch, "expiry_date": expiry,
                             "serials": serials})

    total = round(sum(round(i["quantity"] * i["purchase_price"], 2) for i in received), 2)
    # delivery agreed on the order is filled in once, on the first delivery
    delivery = st.number_input("Delivery charges (₹)", min_value=0.0, key=f"delivery_{key}",
                               value=0.0 if any(got.values()) else float(order.get("delivery") or 0))
    col1, col2 = st.columns(2)
    rate_off = col1.number_input("Discount %", min_value=0.0, max_value=100.0, key=f"off_{key}",
                                 value=float(order.get("discount_percent") or 0))
    percent = int(order.get("gst_percent") or 0)
    rate = col2.selectbox("GST %", RATES, index=RATES.index(percent) if percent in RATES else 0, key=f"pgst_{key}")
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

    approved = is_approved(company_id, key)
    if not approved:
        st.warning("This order needs the owner's approval before goods can be received.")
        if st.session_state["user"]["role"] == "Admin" and st.button("Approve order", key=f"approve_{key}"):
            approved = bool(approve_order(company_id, key))
            if approved:
                st.success("Order approved.")
    if st.button("Save Purchase", type="primary", key=f"save_{key}", disabled=not approved):
        if untracked:
            st.warning("Enter the batch number or expiry date for: " + ", ".join(untracked))
        elif unnumbered:
            st.warning("Enter one different serial number for each unit of: " + ", ".join(unnumbered))
        elif not received:
            st.warning("No item is received. Cancel the order if nothing will come.")
        elif blank:
            st.warning("Enter the price for every received item (0 if it is free).")
        elif not bill_number:
            st.warning("Enter the supplier bill number.")
        elif paid > total:
            st.warning("Paid amount is more than the bill total.")
        else:
            saved, message = save_bill(company_id, order["supplier_id"], bill_number, bill_date, received,
                                       charges=(delivery, gst, discount), payments=parts, order_id=key,
                                       warehouse_id=warehouse)
            if saved:
                done("Purchase saved and stock updated.")
            else:
                st.error(message)

    if any(got.values()) and st.button("Close order (the rest will not come)", key=f"close_{key}"):
        close_order(company_id, key)
        done("Order closed.")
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
            bill["status"] = "Paid"
        else:
            bill["status"] = "Pending"

    period = st.date_input("Bill dates (empty = all)", (), key="purchase_dates")
    if len(period) == 2:
        bills = [b for b in bills if period[0] <= b["bill_date"] <= period[1]]
    col1, col2 = st.columns(2)
    supplier = col1.selectbox("Supplier", ["All suppliers"] + sorted({b["company_name"] for b in bills}))
    status = col2.radio("Status", ["Pending", "Paid"], horizontal=True)

    shown = [b for b in bills
             if supplier in ("All suppliers", b["company_name"]) and b["status"] == status]

    col1, col2, col3 = st.columns(3)
    col1.metric("Total", f"₹{sum(b['total'] for b in shown):,.2f}")
    col2.metric("Paid", f"₹{sum(b['paid'] for b in shown):,.2f}")
    col3.metric("To pay", f"₹{sum(b['left'] for b in shown):,.2f}")

    if not shown:
        st.info("No bills found.")
        return

    order, start, _ = list_controls(pd.DataFrame([{"Bill": b["bill_number"], "Supplier": b["company_name"],
                                    "Date": str(b["bill_date"]), "Total": b["total"], "Paid": b["paid"],
                                    "To pay": b["left"], "Status": b["status"]} for b in shown]),
                                    "purchase_bills", "purchase_bills", "Purchase bills", search=True)

    widths = [1, 2, 3, 2, 2, 2, 2, 1]
    titles = ["Sr No", "Bill No", "Supplier", "Date", "Total", "To pay", "Status", "Open"]
    for column, title in zip(st.columns(widths), titles):
        column.markdown(f"**{title}**")

    for number, b in enumerate(shown[i] for i in order):
        row = st.columns(widths)
        row[0].write(start + number + 1)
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
    if can("Purchase", "Payments"):
        failure_box(company_id, "purchase", bill["supplier_id"], bill["bill_number"])

    if bill["left"] > 0 and not can("Purchase", "Payments"):
        st.info("You do not have access to add payments.")
    elif bill["left"] > 0:
        key = f"{bill['supplier_id']}_{bill['bill_number']}_{bill['paid']}"
        parts, amount = split_payment(st, f"pay_{key}")
        if st.button("Add Payment"):
            if not 0 < amount <= bill["left"]:
                st.warning(f"Enter an amount up to ₹{bill['left']:,.2f}.")
            elif add_payments(*which, parts, date.today()):
                done("Payment added.")
            else:
                st.error("Could not add the payment.")
    elif bill["left"] < 0 and can("Purchase", "Payments"):
        refund_box(company_id, "purchase", bill["supplier_id"], bill)
    else:
        st.success("This bill is fully paid.")


def summary_cards(company_id):
    base = "SELECT COUNT(*) AS n FROM purchase_orders WHERE company_id=%s AND status=%s"
    bills = "SELECT COUNT(DISTINCT supplier_id, bill_number) AS n FROM purchases WHERE company_id=%s"
    return [("Open orders", int(query_value(base, company_id, "Waiting"))),
            ("Received orders", int(query_value(base, company_id, "Received"))),
            ("Purchase bills", int(query_value(bills, company_id))),
            ("Pending payments", short_money(dues(company_id, "purchase")[0]))]


def extra_tools(company_id):
    bills = _fetch_all("""SELECT DISTINCT p.supplier_id, p.bill_number, s.company_name FROM purchases p
                          JOIN suppliers s ON s.supplier_id=p.supplier_id WHERE p.company_id=%s""", (company_id,))
    if not bills:
        return
    with st.expander("Batches and expiry dates"):
        batches = _fetch_all("""SELECT p.product_name, b.batch_no, b.expiry_date, b.quantity AS received,
                                       b.quantity - COALESCE((SELECT SUM(u.quantity) FROM batch_uses u
                                       WHERE u.company_id=b.company_id AND u.batch_id=b.batch_id), 0) AS remaining,
                                       b.bill_number FROM product_batches b
                                JOIN products p ON p.product_id=b.product_id
                                WHERE b.company_id=%s ORDER BY b.expiry_date IS NULL, b.expiry_date""",
                             (company_id,))
        st.caption("Sales and supplier returns reduce what is left in each batch.")
        st.dataframe(pd.DataFrame(batches), hide_index=True)
    with st.expander("Purchase bill attachments"):
        bill = st.selectbox("Bill", bills, format_func=lambda b: f"{b['company_name']} · {b['bill_number']}")
        safe = "".join(c if c.isalnum() else f"_{ord(c)}_" for c in bill["bill_number"])
        attachments(company_id, "purchases", f"{bill['supplier_id']}-{safe}", can("Purchase", "Receive goods"))


def purchase_page(company_id):
    header(company_id, "Purchase", "Orders, receiving, bills, payments and supplier returns.")
    kpi_cards(summary_cards(company_id))
    purchase_page_content(company_id)
    extra_tools(company_id)