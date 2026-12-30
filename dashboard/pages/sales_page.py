from utils.access import can
from datetime import date

import streamlit as st
from utils.lists import list_controls

from database import get_products
from database import customers_db
from database.inventory_db import get_customer_prices
from utils.pricing import price_for
from services.bill_service import cancel_bill, cancelled
from utils.refunds import refund_box
from database.auth_db import get_company_details
from services.sales_service import complete_sale, add_payments
from utils.numbers import show_quantity
from database.sale_bills_db import get_sale_bills, get_sale_items, get_sale_payments
from utils.sales_invoice import sales_invoice_pdf
from utils.payments import split_payment
from utils.invoice import screen_rows
from utils.suppliers import label as pack_label, active
from utils.returns import return_entry, return_history
from database.purchases_db import get_return_lines
from utils.dashboard_charts import header
from utils.dashboard_charts import kpi_cards
from utils.dashboard_charts import short_money
from utils.dashboard_charts import ledger
from database.billing_db import entries
from database.billing_db import query_value
from database.billing_db import period_total
from database.billing_db import dues
import pandas as pd
from database.utils_db import _fetch_all
from database.stock_db import active_warehouses, open_batches, stock_serials
from utils.gst import RATES, line_taxes
from utils.inventory_ui import warehouse_box
from utils.payments import manage_methods
from utils.failure_box import failure_box

CUSTOMER_TYPES = ["Wholesaler", "Shopkeeper", "Direct customer"]


def sales_page_content(company_id):
    message = st.session_state.pop("sale_message", None)
    if message:
        st.toast(message, icon="✅")

    views = [(title, show) for title, action, show in (("New Sale", "New sale", new_sale), ("Bills & Payments", "View", bills_and_payments),
                                                  ("Customer Return", "New sale", customer_return),
                                                  ("Return History", "View", customer_return_history))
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

    products = active(get_products(company_id))
    if not products:
        st.warning("Please add products before creating sales.")
        return

    # changing this number gives empty boxes after a sale is saved
    form = st.session_state.setdefault("sale_form", 0)
    cart = st.session_state.setdefault(f"sale_cart_{company_id}", [])

    for field, value in st.session_state.pop("fill", {}).items():
        st.session_state[field] = value

    editing = st.session_state.get(f"editing_{company_id}")
    if editing:
        left, right = st.columns([4, 1])
        left.info(f"Editing bill **{editing['number']}**. Its payments (₹{editing['paid']:,.2f}) stay. "
                  "Change the items or details, then press Save changes.")
        if right.button("Stop editing"):
            stop_editing(company_id)
            st.rerun()

    st.subheader("Customer Details")
    col1, col2 = st.columns(2)
    kind = col1.selectbox("Customer type", CUSTOMER_TYPES, key=f"kind_{form}")
    customers_db.import_from_sales(company_id)
    bills = get_sale_bills(company_id)          # newest first
    customers = active(customers_db.get_customers(company_id))
    names = sorted({c["name"].strip() for c in customers}, key=str.lower)
    name = (col2.selectbox("Customer name *", names, index=None, accept_new_options=True,
                           placeholder="Choose, or type a new name", key=f"name_{form}") or "").strip()

    known = {c["phone"]: c for c in customers if name and c["name"].strip().lower() == name.lower()}
    old = None
    if known:
        number = col2.selectbox("Saved mobile no", list(known), key=f"known_{form}_{name}")
        old = known[number]
        if st.session_state.get("filled") != (form, name.lower(), number):
            # boxes already on screen can only be filled on the next run
            st.session_state["filled"] = (form, name.lower(), number)
            st.session_state["fill"] = {
                f"phone_{form}": number or "", f"shop_{form}": old["shop_name"] or "",
                f"address_{form}": old["delivery_address"] or old["billing_address"] or "",
                f"gstin_{form}": old["gstin"] or ""}
            if old["customer_type"] in CUSTOMER_TYPES:
                st.session_state["fill"][f"kind_{form}"] = old["customer_type"]
            st.rerun()
        limit = float(old["credit_limit"] or 0)
        st.info(f"Saved customer. Price: {old['price_category'] or 'by customer type'}."
                + (f" Credit limit ₹{limit:,.0f}." if limit else ""))
    elif name:
        st.info("New customer: details will be saved with this sale.")
    # unpaid bills of this customer, oldest first
    dues = [b for b in reversed(bills) if old and b["left"] > 0
            and b["customer_phone"] == old["phone"]
            and (b["customer_name"] or "").strip().lower() == name.lower()]
    due = round(sum(b["left"] for b in dues), 2)
    phone = col1.text_input("Mobile no *", max_chars=10, key=f"phone_{form}").strip()
    shop = col2.text_input("Shop / business name (if any)", key=f"shop_{form}").strip()
    deliver = col1.radio("Delivery needed?", ["No", "Yes"], horizontal=True, key=f"deliver_{form}") == "Yes"
    address = col1.text_area("Delivery address *", key=f"address_{form}").strip() if deliver else ""
    gstin = col2.text_input("GSTIN (if any)", max_chars=15, key=f"gstin_{form}").strip().upper()

    st.subheader("Add Items")
    warehouse = warehouse_box(st, company_id, "Sell from warehouse", f"swh_{form}")
    choices = {f"{pack_label(p)} (#{p['product_id']})": p for p in products}
    n = st.session_state.get("sale_n", 0)
    col1, col2, col3, col4 = st.columns([3, 1, 1, 1])
    picked = col1.selectbox("Item", list(choices), index=None, placeholder="Enter product name", key=f"sitem_{n}")
    product = choices.get(picked)
    quantity = col2.number_input("Quantity", min_value=0.0, step=1.0, format="%g", key=f"sqty_{n}")
    def suggested(item):
        return price_for(item, old, kind, name, phone, get_customer_prices(company_id, item["product_id"]))

    default = suggested(product) if product else 0.0
    price = col3.number_input("Selling price (₹)", min_value=0.0, value=default, key=f"sprice_{n}_{picked}_{default}")
    # prices that were not typed by hand follow the chosen customer
    rate = int(product.get("tax_rate") or 0) if product else 0
    line_rate = col4.selectbox("GST %", RATES, index=RATES.index(rate) if rate in RATES else 0,
                               key=f"sgst_{n}_{picked}")
    inclusive = bool(product) and product.get("tax_pricing") == "Tax included"
    by_id = {p["product_id"]: p for p in products}
    held = editing["held"] if editing else {}     # stock this bill already holds
    for item in cart:
        if item.get("auto") and item["product_id"] in by_id:
            item["selling_price"] = suggested(by_id[item["product_id"]])
    serials, batch = [], None
    if product:
        st.caption(f"In stock: {product['stock_quantity']}  |  HSN: {product.get('hsn_code') or '-'}  |  "
                   + ("Price includes GST" if inclusive else "GST is added to the price"))
        batches = {b["batch_id"]: b for b in open_batches(company_id, product["product_id"])}
        if batches:
            batch = st.selectbox(
                "Batch", [None, *batches], key=f"sbatch_{n}_{picked}",
                format_func=lambda i: "Automatic (earliest expiry first)" if i is None else
                f"{batches[i]['batch_no'] or '-'} | expiry {batches[i]['expiry_date'] or '-'} | "
                f"{float(batches[i]['remaining']):g} left")
            expired = [b["batch_no"] or "-" for b in batches.values()
                       if b["expiry_date"] and b["expiry_date"] < date.today()]
            if expired:
                st.warning("Expired stock in batch: " + ", ".join(expired))
        in_stock = stock_serials(company_id, product["product_id"])
        if in_stock:
            serials = st.multiselect("Serial numbers sold", in_stock, key=f"sserial_{n}_{picked}")

    if st.button("➕ Add Item"):
        if not product or not quantity:
            st.warning("Enter the product name and number of products.")
            st.stop()
        same = next((i for i in cart if i["product_id"] == product["product_id"]), None)
        wanted = show_quantity(quantity + (same["quantity"] if same else 0))
        if price < 0:
            st.warning("Enter the selling price.")
        elif wanted > product["stock_quantity"] + held.get(product["product_id"], 0):
            st.warning(f"Only {product['stock_quantity'] + held.get(product['product_id'], 0)} in stock.")
        elif len(set(serials) | set(same.get("serials", []) if same else [])) > wanted:
            st.warning("More serial numbers are chosen than the quantity.")
        else:
            line = {"selling_price": price, "auto": price == default, "gst_rate": line_rate,
                    "tax_inclusive": inclusive, "batch_id": batch}
            if same:
                same.update(line, quantity=wanted,
                            serials=list(dict.fromkeys(same.get("serials", []) + serials)))
            else:
                cart.append({"product_id": product["product_id"], "product_name": pack_label(product),
                             "quantity": wanted, "serials": serials, **line})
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
        col2.write(f"{item['quantity']} × ₹{item['selling_price']:,.2f} = ₹{amount:,.2f}  |  "
                   f"GST {item['gst_rate']:g}%{' incl.' if item['tax_inclusive'] else ''}")
        if item.get("serials"):
            col1.caption("S/N: " + ", ".join(item["serials"]))
        if col3.button("❌", key=f"sale_remove_{number}"):
            cart.pop(number)
            st.rerun()
    total = round(total, 2)
    st.caption(f"No. of items: {len(cart)}")
    st.subheader(f"Total: ₹{total:,.2f}")

    col1, col2, col3 = st.columns(3)
    if editing:
        discount = col1.number_input("Discount (₹)", min_value=0.0, max_value=float(total),
                                     value=min(editing["discount"], float(total)), key=f"disc_{form}")
    else:
        off = col1.number_input("Discount %", min_value=0.0, max_value=100.0, key=f"disc_{form}")
        discount = round(total * off / 100, 2)
    taxes = line_taxes(cart, discount)
    gst = float(sum(added for _, _, added in taxes))
    all_gst = float(sum(tax for _, tax, _ in taxes))
    col2.metric("GST on items", f"₹{all_gst:,.2f}")
    delivery = (col3.number_input("Delivery charges (₹)", min_value=0.0, key=f"dc_{form}",
                                  value=editing["delivery"] if editing else 0.0) if deliver else 0.0)
    total = round(total - discount + gst + delivery, 2)
    st.caption(f"Items ₹{sum(i['quantity'] * i['selling_price'] for i in cart):,.2f}  |  Discount ₹{discount:,.2f}  |  "
               f"GST added ₹{gst:,.2f}  |  GST already in prices ₹{all_gst - gst:,.2f}")
    st.subheader(f"To pay for this bill: ₹{total:,.2f}")
    payable = total
    if editing:
        due, dues = 0, []
        payable = round(total - editing["paid"], 2)
        if payable < 0:
            st.warning(f"The customer has paid ₹{-payable:,.2f} more than the new total. "
                       "After saving, open the bill to record the refund.")
    if due:
        st.warning(f"Previous pending: ₹{due:,.2f} ({', '.join(b['bill_number'] for b in dues)})")
        if st.checkbox("Add previous pending to this payment", key=f"old_{form}"):
            payable = round(total + due, 2)
            st.write(f"**To collect: ₹{payable:,.2f}** (money clears old bills first)")

    parts, paid = split_payment(st, f"sale_{form}")
    st.write(f"Pending: ₹{max(payable - paid, 0):,.2f}")

    reason = st.text_input("Reason for the change *", max_chars=250, key=f"edit_why_{form}").strip() if editing else ""
    if st.button("Save changes" if editing else "Complete Sale", type="primary"):
        if not name:
            st.warning("Enter the customer name.")
        elif not (phone.isdigit() and len(phone) == 10):
            st.warning("Mobile number must be 10 digits.")
        elif gstin and len(gstin) != 15:
            st.warning("GSTIN must be 15 characters.")
        elif deliver and not address:
            st.warning("Enter the delivery address.")
        elif editing and not reason:
            st.warning("Enter the reason for the change.")
        elif paid > max(payable, 0):
            st.warning("Paid amount is more than the amount to collect.")
        else:
            details = {"customer_type": kind, "shop_name": shop, "address": address, "gstin": gstin}
            result = complete_sale(company_id, name, phone, date.today(), cart, details,
                                   charges=(delivery, gst, discount), payments=parts,
                                   old_bills=[b["bill_number"] for b in dues], warehouse_id=warehouse,
                                   edit_bill=editing["number"] if editing else None, reason=reason)
            if result.get("status") == "SUCCESS":
                cart.clear()
                st.session_state.pop(f"editing_{company_id}", None)
                st.session_state.sale_form = form + 1
                st.session_state[f"last_sale_{company_id}"] = result["bill_number"]
                st.rerun()
            elif result.get("status") == "INSUFFICIENT_STOCK":
                st.error(f"Only {result['available']} of {result['product_name']} in stock.")
            else:
                st.error(result.get("message") or "Sale could not be saved.")


def stop_editing(company_id):
    st.session_state.pop(f"editing_{company_id}", None)
    st.session_state.pop(f"sale_cart_{company_id}", None)
    st.session_state["sale_form"] = st.session_state.get("sale_form", 0) + 1


def customer_return(company_id):
    bills = {f"{b['bill_number']} | {b['customer_name']} | {b['customer_phone']}": (0, b["bill_number"])
             for b in get_sale_bills(company_id)}
    return_entry(company_id, "sale", bills,
                 lambda _, number: get_return_lines(company_id, "sale", 0, number))


def customer_return_history(company_id):
    return_history(company_id, "sale")


def status_of(bill):
    if bill["left"] <= 0:
        return "🟢 Paid"
    return "🔴 Pending"


def bills_and_payments(company_id):
    bills = get_sale_bills(company_id)
    if not bills:
        st.info("No sales yet.")
        return

    past = cancelled(company_id)
    if past:
        with st.expander(f"Cancelled and edited bills ({len(past)})"):
            st.dataframe(past, hide_index=True)
    period = st.date_input("Bill dates (empty = all)", (), key="sale_dates")
    if len(period) == 2:
        bills = [b for b in bills if period[0] <= b["sale_date"] <= period[1]]
    col1, col2 = st.columns([3, 1])
    search = col1.text_input("🔍 Type customer name, bill no, mobile or shop").strip().lower()
    status = col2.radio("Status", ["🔴 Pending", "🟢 Paid"], horizontal=True)
    shown = [b for b in bills
             if search in f"{b['bill_number']} {b['customer_name']} {b['customer_phone']} {b['shop_name'] or ''}".lower()
             and status_of(b) == status]

    col1, col2, col3 = st.columns(3)
    col1.metric("Total", f"₹{sum(b['total'] for b in shown):,.2f}")
    col2.metric("Received", f"₹{sum(b['paid'] for b in shown):,.2f}")
    col3.metric("Pending", f"₹{sum(b['left'] for b in shown):,.2f}")
    if not shown:
        st.info("No bills found.")
        return

    order, start, _ = list_controls(pd.DataFrame([{"Bill": b["bill_number"], "Date": str(b["sale_date"]), "Customer": b["customer_name"],
                                "Mobile": b["customer_phone"], "Total": round(b["total"], 2),
                                "Paid": round(b["paid"], 2), "Pending": b["left"]} for b in shown]),
                 "sale_bills", "sale_bills", "Sale bills")

    widths = [1, 2, 3, 2, 2, 2, 2, 1]
    for column, title in zip(st.columns(widths), ["Sr No", "Bill No", "Customer", "Date", "Total", "Pending", "Status", "Open"]):
        column.markdown(f"**{title}**")
    for sr, b in enumerate((shown[i] for i in order), start=start + 1):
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
    if bill["left"] < 0 and can("Sales", "Payments"):
        refund_box(company_id, "sale", 0, bill)
    if can("Sales", "Cancel bill"):
        cancel_box(company_id, bill)
    if can("Sales", "Payments"):
        failure_box(company_id, "sale", 0, number)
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
            elif add_payments(company_id, number, parts, date.today()):
                st.session_state["sale_message"] = "Payment added."
                st.rerun()
            else:
                st.error("Could not add the payment.")


def cancel_box(company_id, bill):
    number = bill["bill_number"]
    with st.expander("Edit or cancel this bill"):
        st.caption("Edit opens this bill in New Sale and keeps its number, date and payments. "
                   "Cancel removes the bill and restores stock. "
                   f"Paid on this bill: ₹{bill['paid']:,.2f}.")
        reason = st.text_input("Reason for cancelling", max_chars=300, key=f"why_{number}").strip()
        left, right = st.columns(2)
        if left.button("✏️ Edit bill", key=f"edit_{number}"):
            start_editing(company_id, bill)
        if right.button("Cancel bill", disabled=not reason, key=f"void_{number}"):
            saved, message = cancel_bill(company_id, number, reason)
            if not saved:
                st.error(message)
                return
            st.session_state["sale_message"] = message
            st.rerun()


def start_editing(company_id, bill):
    """Puts the saved bill into the New Sale form. Nothing changes until Save changes is pressed."""
    number = bill["bill_number"]
    if not can("Sales", "New sale"):
        st.error("You need permission to create sales to edit a bill.")
        return
    if _fetch_all("SELECT return_id FROM returns WHERE company_id=%s AND kind='sale' AND bill_number=%s LIMIT 1",
                  (company_id, number)):
        st.error("A bill with a return cannot be edited.")
        return
    lines = _fetch_all("""SELECT s.product_id, p.product_name, s.quantity, s.selling_price, s.tax_inclusive,
                          s.warehouse_id, COALESCE(s.gst_rate, p.tax_rate, 0) AS gst_rate FROM sales s
                          JOIN products p ON p.product_id=s.product_id
                          WHERE s.company_id=%s AND s.bill_number=%s""", (company_id, number))
    serials = {i["product_id"]: i["serials"] for i in get_sale_items(company_id, number)}
    form = st.session_state.get("sale_form", 0) + 1
    name = bill["customer_name"]
    st.session_state["sale_form"] = form
    st.session_state[f"sale_cart_{company_id}"] = [
        {"product_id": x["product_id"], "product_name": x["product_name"], "quantity": float(x["quantity"]),
         "selling_price": float(x["selling_price"]), "gst_rate": float(x["gst_rate"]),
         "tax_inclusive": bool(x["tax_inclusive"]), "serials": serials.get(x["product_id"], [])} for x in lines]
    held = {}
    for x in lines:
        held[x["product_id"]] = held.get(x["product_id"], 0) + float(x["quantity"])
    st.session_state[f"editing_{company_id}"] = {"number": number, "paid": bill["paid"], "held": held,
                                                 "discount": bill["discount"], "delivery": bill["delivery"]}
    fill = {f"name_{form}": name, f"known_{form}_{name}": bill["customer_phone"]}
    if bill["delivery"] or bill["address"]:
        fill[f"deliver_{form}"] = "Yes"
    if lines and lines[0]["warehouse_id"] in [w["warehouse_id"] for w in active_warehouses(company_id)]:
        fill[f"swh_{form}"] = lines[0]["warehouse_id"]
    # the saved details of this bill win over the customer's usual details
    fill.update({f"phone_{form}": bill["customer_phone"] or "", f"shop_{form}": bill["shop_name"] or "",
                 f"address_{form}": bill["address"] or "", f"gstin_{form}": bill["gstin"] or ""})
    st.session_state["fill"] = fill
    st.session_state["filled"] = (form, (name or "").strip().lower(), bill["customer_phone"])
    st.session_state["sale_message"] = f"Open the New Sale tab to edit {number}."
    st.rerun()


def summary_cards(company_id):
    today = date.today()
    bills = "SELECT COUNT(DISTINCT bill_number) AS n FROM sales WHERE company_id=%s"
    returned = "SELECT SUM(amount) AS n FROM returns WHERE company_id=%s AND kind='sale'"
    return [("Today's sales", short_money(period_total("sales", "total_amount", "sale_date", company_id, today, today))),
            ("Bills created", int(query_value(bills, company_id))),
            ("Pending collection", short_money(dues(company_id, "sale")[0])),
            ("Returns", short_money(query_value(returned, company_id)))]


def extra_tools(company_id):
    sold = pd.DataFrame(_fetch_all(
        """SELECT s.bill_number AS bill, s.customer_name, s.customer_phone, s.total_amount, s.sale_date,
                  u.username FROM sales s LEFT JOIN users u ON u.user_id=s.created_by
           WHERE s.company_id=%s""", (company_id,)))
    if sold.empty:
        return
    sold["customer"] = (sold.customer_name.fillna("").replace("", "Walk-in") + " "
                        + sold.customer_phone.fillna("")).str.strip()
    with st.expander("Customer ledger and statement"):
        chosen = st.selectbox("Customer", sorted(sold.customer.unique()))
        rows = entries(company_id, "sale")
        ledger(chosen, rows[rows.bill.isin(sold[sold.customer == chosen].bill)], "customer")
        st.caption("Bills without a payment record are left out.")
    with st.expander("Salesperson performance (before returns, charges and discounts)"):
        period = st.date_input("Period", (date.today().replace(day=1), date.today()), key="person_period")
        if len(period) == 2:
            days = pd.to_datetime(sold.sale_date).dt.date
            chosen_rows = sold[(days >= period[0]) & (days <= period[1])].fillna({"username": "Unknown"})
            report = chosen_rows.groupby("username").agg(bills=("bill", "nunique"), sales=("total_amount", "sum"))
            st.dataframe(report)


def sales_page(company_id):
    header(company_id, "Sales", "Fast billing for wholesalers, shopkeepers and direct customers.")
    kpi_cards(summary_cards(company_id))
    sales_page_content(company_id)
    extra_tools(company_id)
    if st.session_state["user"]["role"] == "Admin":
        manage_methods(company_id)