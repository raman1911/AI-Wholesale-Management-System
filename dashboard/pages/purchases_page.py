from utils.ui import list_view, can
from datetime import date
from urllib.parse import quote

import pandas as pd
import streamlit as st
from utils.ui import section
from utils.ui import list_controls
from database import get_products
from database.users_db import get_company_details
from database.purchases_db import get_suppliers
from database.purchases_db import (
    create_order,
    get_orders,
    get_order_items,
    cancel_order,
    is_approved,
    approve_order)
from database.purchases_db import get_bills, get_bill_items, get_payments, get_return_lines
from services.purchase_service import save_bill, add_payments
from utils.helpers import show_quantity
from utils.rules import sellers, label as pack_label, active
from utils.ui import bill_payment
from utils.documents import rough_bill_pdf, rough_no
from utils.documents import supplier_bill_pdf
from utils.documents import screen_rows
from utils.ui import refund_box
from database.purchases_db import close_order
from database.billing_db import opening_suppliers
from utils.dashboard_charts import STYLE, attachments
from database.purchases_db import get_slips, get_slip_items, returnable, create_slip, cancel_slip, receive_slip
from database.billing_db import get_returns, return_factor
from database.products_db import bill_serials
from utils.documents import to_pdf, rough_bill_text
from utils.ui import REASONS
from database.core_db import _fetch_all, product_label
from utils.helpers import RATES
from utils.ui import warehouse_box
from utils.documents import order_totals
from utils.ui import failure_box


def purchase_page_content(company_id):
    message = st.session_state.pop("purchase_message", None)
    if message:
        st.toast(message, icon="✅")

    views = [(title, show) for title, action, show in (
        ("Order Entry", "New order", order_entry), ("Order Tracking", "Receive goods", order_tracking),
        ("Bills & Payment", "View", bills_and_payments), ("Return Entry", "Receive goods", return_entry),
        ("Return Tracking", "Receive goods", return_tracking), ("Return History", "View", return_history))
        if can("Purchase", action)]
    if views:
        view = section([title for title, _ in views], "purchase")
        dict(views)[view](company_id)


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
        st.warning(f"No matching supplier for {pack_label(product)} here. "
                   "Add its name in the supplier's Product Names, or clear the current items.")
        return

    supplier = found[0]
    st.session_state["order_only"] = product_id
    st.session_state["order_supplier"] = supplier["company_name"]
    st.session_state[f"item_{st.session_state.get('order_n', 0)}"] = f"{pack_label(product)} (#{product_id})"
    st.session_state[f"order_qty_{st.session_state.get('order_n', 0)}"] = float(max((product["minimum_stock"] or 0) - (product["stock_quantity"] or 0), 1))
    names = ", ".join(d["company_name"] for d in found)
    st.info(f"Ordering {pack_label(product)}. Available from: {names}")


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
    st.subheader(f"Expected bill amount: ₹{total - discount + gst + delivery:,.2f}")
    st.caption(f"Items ₹{total:,.2f}  |  Discount ₹{discount:,.2f}  |  GST ₹{gst:,.2f}  |  Delivery ₹{delivery:,.2f}")
    st.caption("Only for you, not printed on the order slip. The final rates come from the supplier's bill.")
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
    st.caption("For your first order from a supplier. Each supplier can have only one opening bill. "
               "Rates and payment are entered when the supplier's bill comes (Order Tracking > Received).")
    last_id = st.session_state.get(f"last_opening_{company_id}")
    if last_id:
        order = next((o for o in get_orders(company_id) if o["order_id"] == last_id), None)
        if order and order["status"] == "Waiting":
            st.success(f"Order slip {rough_no(last_id)} for {order['company_name']} is ready.")
            share_rough_bill(company_id, order, get_order_items(company_id, last_id), "new")
            st.divider()

    done_ids = set(opening_suppliers(company_id))
    done_ids |= {o["supplier_id"] for o in get_orders(company_id) if o["is_opening"] and o["status"] == "Waiting"}
    suppliers = {s["company_name"]: s for s in active(get_suppliers(company_id)) if s["supplier_id"] not in done_ids}
    name = st.selectbox("Supplier company name", sorted(suppliers), index=None, key="open_supplier")
    if not name:
        return
    supplier = suppliers[name]
    key = f"open_{supplier['supplier_id']}"
    items = st.session_state.setdefault(f"{key}_{company_id}", [])
    products = active(get_products(company_id))
    choices = {f"{pack_label(p)} (#{p['product_id']})": p for p in products if sellers(p, [supplier])}

    n = st.session_state.get("open_n", 0)
    col1, col2 = st.columns([3, 1])
    picked = col1.selectbox("Item", list(choices), index=None, placeholder="Enter product name", key=f"oitem_{n}")
    quantity = col2.number_input("Quantity", min_value=0.0, step=1.0, format="%g", key=f"oqty_{n}")
    if st.button("➕ Add Item", key="open_add"):
        if not picked or not quantity:
            st.warning("Enter the product name and quantity.")
        else:
            product = choices[picked]
            same = next((i for i in items if i["product_id"] == product["product_id"]), None)
            if same:
                same["quantity"] = show_quantity(same["quantity"] + quantity)
            else:
                items.append({"product_id": product["product_id"], "product_name": pack_label(product),
                              "unit": product.get("unit"), "quantity": show_quantity(quantity)})
            st.session_state["open_n"] = n + 1
            st.rerun()
    if not items:
        return

    st.subheader("Opening Items")
    for number, item in enumerate(items):
        col1, col2, col3 = st.columns([4, 3, 1])
        col1.write(f"{number + 1}. {item['product_name']}")
        col2.write(f"{item['quantity']} {item['unit'] or ''}")
        if col3.button("❌", key=f"open_remove_{number}"):
            items.pop(number)
            st.rerun()

    col1, col2, col3 = st.columns(3)
    off = col1.number_input("Discount %", min_value=0.0, max_value=100.0, key=f"{key}_off")
    percent = col2.selectbox("GST %", RATES, key=f"{key}_gst")
    delivery = col3.number_input("Delivery charges (₹)", min_value=0.0, key=f"{key}_delivery")
    show_estimate(items, products, (off, percent, delivery))

    expected = st.date_input("Expected delivery date", None, min_value=date.today(), key=f"{key}_expected")
    if st.button("✅ Done, make order slip", type="primary", key="open_save"):
        order_id = create_order(company_id, supplier["supplier_id"], date.today(), items, expected,
                                (off, percent, delivery), opening=True)
        if not order_id:
            st.error("Could not save the order slip.")
            return
        st.session_state.pop(f"{key}_{company_id}")
        st.session_state[f"last_opening_{company_id}"] = order_id
        st.rerun()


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
    col1, col2 = st.columns([3, 1])
    label = col1.selectbox("Item", list(choices), index=None, placeholder="Enter product name",
                           key=f"item_{n}")
    quantity = col2.number_input("Quantity", min_value=0.0, step=1.0, format="%g", key=f"order_qty_{n}")

    if st.button("➕ Add Item"):
        if not label or not quantity:
            st.warning("Enter the product name and number of products.")
        elif not supplier:
            st.warning("Choose the supplier company.")
        else:
            st.session_state["order_n"] = n + 1     # empties the boxes
            product = choices[label]
            cart["supplier_id"] = supplier["supplier_id"]
            same = next((i for i in items if i["product_id"] == product["product_id"]), None)
            if same:
                same["quantity"] = show_quantity(same["quantity"] + quantity)
            else:
                items.append({"product_id": product["product_id"], "product_name": pack_label(product),
                              "unit": product.get("unit"), "quantity": show_quantity(quantity)})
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

def order_tracking(company_id):
    orders = get_orders(company_id)
    opened = {(r["supplier_id"], r["bill_number"]) for r in _fetch_all(
        "SELECT supplier_id, bill_number FROM opening_bills WHERE company_id=%s", (company_id,))}
    rows = [{"no": rough_no(o["order_id"]), "kind": "Opening bill" if o["is_opening"] else "Order slip", "status": o["status"], "name": o["company_name"],
             "date": o["order_date"], "bill": o["bill_number"], "order": o} for o in orders]
    rows += [{"no": "Opening", "kind": "Opening bill", "status": "Received", "name": b["company_name"],
              "date": b["bill_date"], "bill": b["bill_number"], "opening": b}
             for b in get_bills(company_id) if (b["supplier_id"], b["bill_number"]) in opened]

    view, shown = status_filter(rows, "orders")
    if not shown:
        return

    def actions(i):
        row = shown[i]
        found = [("View", lambda: slip_view(company_id, row))]
        if row["status"] == "Waiting":
            order = row["order"]
            found.append(("Received", lambda: order_popup(company_id, order)))
            if order["bill_number"]:      # partly received earlier: it can be closed, not cancelled
                found.append(("Close", lambda: confirm_box(
                    "The rest of this order will not come.", lambda: close_order(company_id, order["order_id"]),
                    "Order closed.")))
            else:
                found.append(("Cancelled", lambda: confirm_box(
                    f"Cancel order {row['no']}?", lambda: cancel_order(company_id, order["order_id"]),
                    "Order cancelled.")))
        return found

    list_view([{"Order No": r["no"], "Type": r["kind"], "Supplier": r["name"], "Date": str(r["date"]),
                "Bill No": r["bill"] or "-", "Status": r["status"]} for r in shown],
              f"orders_{view}", "order_slips", f"{view} order slips", actions=actions)


def status_filter(rows, key):
    """Waiting / Received / Cancelled and supplier filters. Returns (status, matching rows)."""
    counts = {k: sum(r["status"] == k for r in rows) for k in ("Waiting", "Received", "Cancelled")}
    view = st.radio("Status", list(counts), horizontal=True, format_func=lambda k: f"{k} ({counts[k]})",
                    key=f"{key}_status")
    shown = [r for r in rows if r["status"] == view]
    if not shown:
        st.info(f"Nothing is {view.lower()}.")
        return view, []
    firm = st.selectbox("Company name", ["All"] + sorted({r["name"] for r in shown}), key=f"{key}_firm")
    return view, [r for r in shown if firm in ("All", r["name"])]


@st.dialog("Please confirm")
def confirm_box(question, run, message):
    st.write(question)
    if st.button("Yes, continue", type="primary"):
        if run():
            done(message)
        st.error("Could not save. It may already be received or cancelled.")


@st.dialog("Order Slip", width="large")
def slip_view(company_id, row):
    """The full slip, read only: no supplier entry."""
    st.subheader(f"{row['no']} - {row['name']}")
    st.write(f"**Date:** {row['date']}  |  **Status:** {row['status']}  |  **Bill No:** {row['bill'] or '-'}")
    if "opening" in row:
        bill = row["opening"]
        items = get_bill_items(company_id, bill["supplier_id"], bill["bill_number"])
        st.dataframe([{"Item": i["product_name"], "Quantity": str(i["quantity"]),
                       "Price (₹)": float(i["purchase_price"]), "Amount (₹)": float(i["total_amount"])}
                      for i in items], hide_index=True)
        st.write(f"**Bill total:** ₹{float(bill['total']):,.2f}")
        return
    order = row["order"]
    items = order_items(company_id, order["order_id"])
    if order["expected_date"]:
        st.write(f"**Expected delivery:** {order['expected_date']}")
    st.dataframe([{"Sr No": n, "Item": i["product_name"], "Quantity": f"{float(i['quantity']):g} {i['unit'] or ''}",
                   "Rate (₹)": "-" if i["rate"] is None else f"{float(i['rate']):,.2f}"}
                  for n, i in enumerate(items, start=1)], hide_index=True)
    for name, value in order_totals(order, items):
        st.write(f"{name}: ₹{value:,.2f}")
    share_rough_bill(company_id, order, items, "history")


@st.dialog("Receive Order", width="large")
def order_popup(company_id, order):
    key = order["order_id"]
    items = order_items(company_id, key)
    products = get_products(company_id)
    by_id = {p["product_id"]: p for p in products}

    st.subheader(f"{rough_no(key)} - {order['company_name']}")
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

    parts, paid = bill_payment(st, f"recv_{key}")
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
            st.warning("No item is received. Use Cancelled if nothing will come.")
        elif blank:
            st.warning("Enter the price for every received item (0 if it is free).")
        elif not bill_number:
            st.warning("Enter the supplier bill number.")
        elif paid > total:
            st.warning("Paid amount is more than the bill total.")
        else:
            saved, message = save_bill(company_id, order["supplier_id"], bill_number, bill_date, received,
                                       charges=(delivery, gst, discount), payments=parts, order_id=key,
                                       opening=bool(order.get("is_opening")), warehouse_id=warehouse)
            if saved:
                done("Order received. Supplier bill saved in Bills & Payment.")
            else:
                st.error(message)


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

    list_view([{"Bill No": b["bill_number"], "Supplier": b["company_name"], "Date": str(b["bill_date"]),
                "Total (₹)": float(b["total"]), "Paid (₹)": float(b["paid"]), "To pay (₹)": float(b["left"]),
                "Status": b["status"]} for b in shown],
              "purchase_bills", "purchase_bills", "Purchase bills",
              actions=lambda i: [("Open", lambda: bill_popup(company_id, shown[i]))])


@st.dialog("Supplier Bill", width="large")
def bill_popup(company_id, bill):
    st.write(f"**Bill No:** {bill['bill_number']}")
    st.write(f"**Company Name:** {bill['company_name']}")
    st.write(f"**Bill date:** {bill['bill_date']}  |  **Total:** ₹{bill['total']:,.2f}  |  "
             f"**Paid:** ₹{bill['paid']:,.2f}  |  **To pay:** ₹{max(bill['left'], 0):,.2f}")
    bill_extras(company_id, bill)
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
        parts, amount = bill_payment(st, f"pay_{key}")
        if st.button("Add Payment"):
            if not 0 < amount <= bill["left"]:
                st.warning(f"Enter an amount up to ₹{bill['left']:,.2f}.")
            elif add_payments(*which, parts, date.today()):
                done("Payment added.")
            else:
                st.error("Could not add the payment.")
    elif bill["left"] < 0 and can("Purchase", "Payments"):
        refund_box(company_id, "purchase", bill["supplier_id"], bill)
    elif bill["left"] == 0:
        st.success("This bill is fully paid.")


def bill_extras(company_id, bill):
    batches = _fetch_all(f"""SELECT {product_label('p')} AS product_name, b.batch_no, b.expiry_date, b.quantity AS received,
                                   b.quantity - COALESCE((SELECT SUM(u.quantity) FROM batch_uses u
                                   WHERE u.company_id=b.company_id AND u.batch_id=b.batch_id), 0) AS remaining
                            FROM product_batches b JOIN products p ON p.product_id=b.product_id
                            WHERE b.company_id=%s AND b.supplier_id=%s AND b.bill_number=%s""",
                         (company_id, bill["supplier_id"], bill["bill_number"]))
    if batches:
        with st.expander("Batches and expiry dates"):
            st.dataframe(batches, hide_index=True)
    with st.expander("Bill attachments"):
        safe = "".join(c if c.isalnum() else f"_{ord(c)}_" for c in bill["bill_number"])
        attachments(company_id, "purchases", f"{bill['supplier_id']}-{safe}", can("Purchase", "Receive goods"))


# ---------- 4. return slip ----------

def return_no(slip_id):
    return f"RET-{slip_id:04d}"


def return_pdf(company_id, title, rows):
    company = (get_company_details(company_id) or {}).get("company_name") or ""
    return to_pdf(f"{company} - {title}", pd.DataFrame(rows))


def slip_rows(items):
    return [{"Sr No": n, "Item": i["product_name"], "Quantity": f"{float(i['quantity']):g}", "Reason": i["reason"]}
            for n, i in enumerate(items, start=1)]


def share_return_slip(company_id, slip, items):
    title = f"Return slip {return_no(slip['slip_id'])}, {slip['company_name']}, bill {slip['bill_number']}"
    col1, col2 = st.columns(2)
    col1.download_button("⬇️ Download Return Slip", return_pdf(company_id, title, slip_rows(items)),
                         f"{return_no(slip['slip_id'])}.pdf", "application/pdf", on_click="ignore",
                         key=f"rpdf_{slip['slip_id']}")
    phone = (slip["phone"] or "").strip()
    number = f"91{phone}" if len(phone) == 10 and phone.isdigit() else ""
    text = "\n".join([title] + [f"{r['Sr No']}. {r['Item']} - {r['Quantity']} ({r['Reason']})" for r in slip_rows(items)])
    col2.link_button("📲 Send on WhatsApp", f"https://wa.me/{number}?text={quote(text)}")


def return_entry(company_id):
    last_id = st.session_state.get(f"last_return_{company_id}")
    last = next((r for r in get_slips(company_id) if r["slip_id"] == last_id), None)
    if last and last["status"] == "Waiting":
        st.success(f"Return slip {return_no(last_id)} is ready and saved in Return Tracking.")
        share_return_slip(company_id, last, get_slip_items(company_id, last_id))
        st.divider()

    bills = {f"{b['bill_number']} | {b['company_name']}": (b["supplier_id"], b["bill_number"])
             for b in get_bills(company_id)}
    if not bills:
        st.info("No bills to return from yet.")
        return
    picked = st.selectbox("Supplier bill", list(bills), index=None, placeholder="Type bill number or name",
                          key="return_bill")
    if not picked:
        return
    supplier_id, number = bills[picked]
    cart_key = f"return_cart_{company_id}_{supplier_id}_{number}"
    items = st.session_state.setdefault(cart_key, [])
    lines = {f"{x['product_name']} (can return {x['left']:g}) #{x['product_id']}": x
             for x in returnable(company_id, supplier_id, number)
             if x["left"] > 0 and x["product_id"] not in {i["product_id"] for i in items}}

    n = st.session_state.get("return_n", 0)
    col1, col2, col3 = st.columns([3, 1, 2])
    label = col1.selectbox("Item", list(lines), index=None, key=f"ritem_{n}_{number}")
    quantity = col2.number_input("Return quantity", min_value=0.0, step=1.0, format="%g", key=f"rqty_{n}_{number}")
    reason = col3.selectbox("Reason", REASONS, index=None, accept_new_options=True, key=f"rwhy_{n}_{number}")
    if st.button("➕ Add Item", key="return_add"):
        if not label or not quantity or not reason:
            st.warning("Enter the item, quantity and reason.")
        elif quantity > lines[label]["left"]:
            st.warning(f"Only {lines[label]['left']:g} can be returned.")
        else:
            line = lines[label]
            items.append({"product_id": line["product_id"], "product_name": line["product_name"],
                          "quantity": show_quantity(quantity), "reason": reason[:200]})
            st.session_state["return_n"] = n + 1
            st.rerun()
    if not items:
        return

    st.subheader("Return Items")
    for index, item in enumerate(items):
        col1, col2, col3 = st.columns([4, 3, 1])
        col1.write(f"{index + 1}. {item['product_name']}")
        col2.write(f"{item['quantity']} - {item['reason']}")
        if col3.button("❌", key=f"return_remove_{index}"):
            items.pop(index)
            st.rerun()
    if st.button("✅ Done, make return slip", type="primary"):
        slip_id = create_slip(company_id, supplier_id, number, date.today(), items)
        if slip_id:
            st.session_state.pop(cart_key)
            st.session_state[f"last_return_{company_id}"] = slip_id
            st.rerun()
        st.error("Could not save the return slip.")


# ---------- 5. return tracking ----------

def return_tracking(company_id):
    rows = [{**r, "status": r["status"], "name": r["company_name"]} for r in get_slips(company_id)]
    view, shown = status_filter(rows, "returns")
    if not shown:
        return

    def actions(i):
        slip = shown[i]
        found = [("View", lambda: return_view(company_id, slip))]
        if slip["status"] == "Waiting":
            found.append(("Received", lambda: return_popup(company_id, slip)))
            found.append(("Cancelled", lambda: confirm_box(
                f"Cancel return {return_no(slip['slip_id'])}?", lambda: cancel_slip(company_id, slip["slip_id"]),
                "Return cancelled.")))
        return found

    list_view([{"Return No": return_no(r["slip_id"]), "Supplier": r["name"], "Bill No": r["bill_number"],
                "Date": str(r["slip_date"]), "Status": r["status"]} for r in shown],
              f"return_slips_{view}", "return_slips", f"{view} return slips", actions=actions)


@st.dialog("Return Slip", width="large")
def return_view(company_id, slip):
    items = get_slip_items(company_id, slip["slip_id"])
    st.subheader(f"{return_no(slip['slip_id'])} - {slip['company_name']}")
    st.write(f"**Bill No:** {slip['bill_number']}  |  **Date:** {slip['slip_date']}  |  **Status:** {slip['status']}")
    st.dataframe(slip_rows(items), hide_index=True)
    share_return_slip(company_id, slip, items)


@st.dialog("Receive Return", width="large")
def return_popup(company_id, slip):
    """The supplier has taken the goods back: enter the credit note."""
    key, number, supplier_id = slip["slip_id"], slip["bill_number"], slip["supplier_id"]
    st.subheader(f"{return_no(key)} - {slip['company_name']} - bill {number}")
    st.caption("Put quantity 0 for items the supplier did not accept.")
    prices = {x["product_id"]: float(x["price"]) for x in get_return_lines(company_id, "purchase", supplier_id, number)}
    factor = return_factor(company_id, "purchase", supplier_id, number)
    lines, total, unnumbered = [], 0.0, []
    for item in get_slip_items(company_id, key):
        product_id, asked = item["product_id"], float(item["quantity"])
        col1, col2 = st.columns([3, 2])
        col1.write(f"**{item['product_name']}**")
        col1.caption(f"Returning: {asked:g}  |  Reason: {item['reason']}")
        count = col2.number_input("Accepted quantity", 0.0, asked, asked, format="%g", key=f"acc_{item['item_id']}")
        numbers = bill_serials(company_id, "purchase", supplier_id, product_id, number)
        serials = st.multiselect(f"Serial numbers of {item['product_name']}", numbers,
                                 key=f"acs_{item['item_id']}") if numbers else []
        if count:
            if numbers and len(serials) != count:
                unnumbered.append(item["product_name"])
            price = prices.get(product_id, 0)
            total += count * price * factor
            lines.append({"item_id": item["item_id"], "product_id": product_id, "quantity": count, "price": price,
                          "reason": item["reason"], "serials": serials})
    st.subheader(f"Credit value: ₹{total:,.2f}")
    col1, col2 = st.columns(2)
    credit_note = col1.text_input("Supplier credit note number", key=f"cn_{key}", max_chars=50).strip()
    day = col2.date_input("Credit note date", date.today(), key=f"cnd_{key}")
    if st.button("Save Return", type="primary", key=f"rsave_{key}"):
        if not lines:
            st.warning("No item is accepted. Use Cancelled instead.")
        elif unnumbered:
            st.warning("Choose one serial number for each unit of: " + ", ".join(unnumbered))
        elif not credit_note:
            st.warning("Enter the credit note number.")
        else:
            saved, message = receive_slip(company_id, slip, credit_note, day, lines)
            if saved:
                done("Return saved. Stock and supplier bill updated.")
            st.error(message)


# ---------- 6. return history ----------

def return_history(company_id):
    returns = get_returns(company_id, "purchase")
    if not returns:
        st.info("No returns yet.")
        return
    bills = {(b["supplier_id"], b["bill_number"]): b for b in get_bills(company_id)}
    groups = {}
    for r in returns:
        groups.setdefault((r["party_id"], r["bill_number"]), []).append(r)
    records = []
    for key, rows in groups.items():
        bill = bills.get(key)
        if not bill:
            continue
        total, paid = float(bill["total"]), float(bill["paid"])
        records.append({"key": key, "rows": rows, "name": bill["company_name"],
                        "bill": {**bill, "total": total, "paid": paid, "left": round(total - paid, 2)},
                        "value": sum(float(r["amount"]) for r in rows)})

    col1, col2 = st.columns(2)
    supplier = col1.selectbox("Supplier", ["All suppliers"] + sorted({r["name"] for r in records}), key="rh_firm")
    status = col2.radio("Refund status", ["All", "Refund due", "Settled"], horizontal=True)
    state = lambda r: "Refund due" if r["bill"]["left"] < 0 else "Settled"
    shown = [r for r in records if supplier in ("All suppliers", r["name"]) and status in ("All", state(r))]
    col1, col2 = st.columns(2)
    col1.metric("Returned value", f"₹{sum(r['value'] for r in shown):,.2f}")
    col2.metric("Refund due", f"₹{sum(max(-r['bill']['left'], 0) for r in shown):,.2f}")
    if not shown:
        st.info("No returns found.")
        return
    list_view([{"Bill No": r["key"][1], "Supplier": r["name"], "Last return": str(max(x["return_date"] for x in r["rows"])),
                "Returned (₹)": r["value"], "Refund due (₹)": max(-r["bill"]["left"], 0), "Status": state(r)}
               for r in shown], "return_history", "purchase_returns", "Purchase returns",
              actions=lambda i: [("Open", lambda: credit_popup(company_id, shown[i]))])


@st.dialog("Return Details", width="large")
def credit_popup(company_id, record):
    bill = record["bill"]
    supplier_id, number = record["key"]
    st.write(f"**Bill No:** {number}  |  **Company Name:** {record['name']}")
    notes = [s["credit_note"] for s in get_slips(company_id)
             if s["status"] == "Received" and (s["supplier_id"], s["bill_number"]) == record["key"]]
    if notes:
        st.write(f"**Credit notes:** {', '.join(notes)}")
    rows = [{"Date": str(r["return_date"]), "Item": r["product_name"], "Quantity": f"{float(r['quantity']):g}",
             "Value (₹)": f"{float(r['amount']):,.2f}", "Reason": r["reason"]} for r in record["rows"]]
    st.dataframe(rows, hide_index=True)
    st.write(f"**Bill after returns:** ₹{bill['total']:,.2f}  |  **Paid:** ₹{bill['paid']:,.2f}")
    st.download_button("⬇️ Download Return Statement",
                       return_pdf(company_id, f"Returns, {record['name']}, bill {number}", rows),
                       "returns.pdf", "application/pdf", on_click="ignore")
    payments = get_payments(company_id, supplier_id, number)
    if payments:
        st.dataframe([{"Amount": float(x["amount"]), "Mode": x["mode"] or "-", "Date": str(x["paid_date"])}
                      for x in payments], hide_index=True)
    if bill["left"] < 0 and can("Purchase", "Payments"):
        refund_box(company_id, "purchase", supplier_id, bill)
    elif bill["left"] > 0:
        st.info(f"₹{bill['left']:,.2f} is still to be paid on this bill. Pay it from Bills & Payment.")


def purchase_page(company_id):
    st.html(STYLE)
    with st.container(horizontal=True, vertical_alignment="center"):
        st.title("Purchase", anchor=False, width="content")
        if st.session_state["user"]["role"] == "Admin":
            st.button("🔔", key="bell", help="Notifications", on_click=st.session_state.__setitem__,
                      args=("menu", "🔔 Notifications"))
    purchase_page_content(company_id)