"""ui: access, notifications, keyboard, lists, records, inventory_ui, payments, returns, refunds, failure_box, setup_check in one file."""
from utils.rules import by_label
import io
import json
import functools
import pandas as pd
from database.core_db import DatabaseError
import re
import seaborn as sns
import streamlit as st
import streamlit.components.v1 as components
import time
from streamlit_autorefresh import st_autorefresh
from utils.documents import download_row
from decimal import Decimal
from database.users_db import add_record_log, get_record_log, set_status
from matplotlib.figure import Figure
from database.products_db import active_warehouses, bill_serials
from database.finance_db import add_method, get_methods, set_method_active
from datetime import date
from database.billing_db import add_return, get_returns, return_factor
from services.bill_service import refund
from services.payment_failures import mark_failed, payments_of
from database import products_db as inv
from database.purchases_db import get_suppliers


# ========== access ==========
# Who can open which page and do what. The owner (Admin) can do everything.

PAGE_ACTIONS = {
    "Home": ["View"], "Warehouse": ["View", "Edit"], "Product Setup": ["View", "Edit"],
    "Products": ["View", "Add", "Edit", "Delete"],
    "Suppliers": ["View", "Add", "Edit", "Delete"],
    "Purchase": ["View", "New order", "Receive goods", "Payments"],
    "Sales": ["View", "New sale", "Payments", "Cancel bill"],
    "Capital & Expenses": ["View", "Add", "Edit", "Delete"],
    "Customers": ["View", "Add", "Edit", "Delete"],
    "Reports": ["View"], "Business Analytics": ["View"],
    # account rights: only the owner can grant these
    "Company Settings": ["View"], "Deactivate Account": ["View"],
}

# used until the owner chooses access for an employee
ROLE_DEFAULTS = {
    "Manager": {p: PAGE_ACTIONS[p] for p in ("Home", "Warehouse", "Product Setup", "Products", "Suppliers", "Reports", "Business Analytics")},
    "Sales Person": {"Home": ["View"], "Products": ["View"], "Sales": ["View", "New sale", "Payments"]},
    "Purchase Person": {"Home": ["View"], "Products": ["View"], "Suppliers": ["View"],
                        "Purchase": PAGE_ACTIONS["Purchase"]},
    "Store Keeper": {"Home": ["View"], "Warehouse": ["View"], "Products": ["View"]},
}


def can(page, action="View"):
    user = st.session_state["user"]
    if user["role"] == "Admin":
        return True
    allowed = user.get("permissions")
    if allowed is None:
        allowed = ROLE_DEFAULTS.get(user["role"], {})
    return action in allowed.get(page, [])


# ========== notifications ==========

def set_timed_success(st, key, message):
    st.session_state[f"{key}_success_message"] = message
    st.session_state[f"{key}_success_until"] = time.time() + 10
    st.rerun()

def show_timed_success(st, key):
    expires_at = st.session_state.get(f"{key}_success_until", 0)
    remaining_ms = int((expires_at - time.time()) * 1000)

    if remaining_ms > 0:
        st.success(st.session_state.get(f"{key}_success_message", "Saved successfully."))
        st_autorefresh(
            interval=max(1, remaining_ms),
            limit=1,
            key=f"{key}_success_{expires_at}",
        )


# ========== keyboard ==========
# Move between entry boxes with the arrow keys.

SCRIPT = """
document.addEventListener('keydown', function (e) {
  const el = e.target, key = e.key;
  if (!key.startsWith('Arrow') || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (!el.matches('input, textarea') || el.type === 'radio' || el.type === 'checkbox') return;
  if (el.getAttribute('aria-expanded') === 'true') return;      // open drop-down keeps its arrows
  const forward = key === 'ArrowRight' || key === 'ArrowDown';
  const sideways = key === 'ArrowLeft' || key === 'ArrowRight';
  // inside text, arrows move the cursor first and change box only at the edge
  if ((sideways || el.tagName === 'TEXTAREA') && el.type !== 'number' && el.selectionStart !== null) {
    if (el.selectionStart !== el.selectionEnd || el.selectionStart !== (forward ? el.value.length : 0)) return;
  }
  const area = el.closest('[role="dialog"]') || document.body;
  const place = x => x.getBoundingClientRect();
  const boxes = [...area.querySelectorAll('input:not([type=radio]):not([type=checkbox]):not([type=file]), textarea')]
    .filter(x => !x.disabled && x.offsetParent !== null)
    .sort((a, b) => (place(a).top - place(b).top) || (place(a).left - place(b).left));
  let next;
  if (sideways) {
    next = boxes[boxes.indexOf(el) + (forward ? 1 : -1)];
  } else {
    const here = place(el), gap = x => (place(x).top - here.top) * (forward ? 1 : -1);
    next = boxes.filter(x => gap(x) > 10)
      .sort((a, b) => (gap(a) - gap(b)) || Math.abs(place(a).left - here.left) - Math.abs(place(b).left - here.left))[0];
  }
  e.preventDefault();
  e.stopPropagation();
  if (next) next.focus();
}, true);
"""


def enable_arrow_keys():
    # added to the main page once, so it also works inside popups
    components.html(f"""<script>
    const page = window.parent.document;
    if (!page.getElementById('arrow-keys')) {{
        const tag = page.createElement('script');
        tag.id = 'arrow-keys';
        tag.textContent = {SCRIPT!r};
        page.head.appendChild(tag);
    }}
    </script>""", height=0)


# ========== lists ==========
# Search, sorting, pagination and export, the same on every list page.

PAGE_SIZES = [20, 50, 100]
AS_SHOWN = "Default order"


def _sort_key(column):
    """Numbers by value, dates by date, and text so that INV-2 comes before INV-10."""
    if pd.api.types.is_numeric_dtype(column) or pd.api.types.is_datetime64_any_dtype(column):
        return column
    values = column.astype(object).where(column.notna() & ~column.isin(["", "-"]), None)
    number = lambda v: pd.to_numeric(v.map(lambda x: x.replace("₹", "").replace(",", "") if isinstance(x, str) else x))
    for convert in (number, lambda v: pd.to_datetime(v, format="%d-%b-%Y %H:%M")):
        try:
            return convert(values)
        except (ValueError, TypeError):
            pass
    return values.map(lambda v: None if v is None else
                      re.sub(r"\d+", lambda m: m.group().zfill(20), str(v).casefold()))


def list_controls(table, key, name, title, search=False, make_pdf=None):
    """Draws the controls and export buttons for a list.

    table has one row per record, in the page's own order. Returns (picked, start, token):
    picked are the row numbers of table to show on this page, start is how many rows come
    before them, and token changes with them (put it in the key of a selectable table).
    The export holds every matching row in the chosen order, not only this page.
    """
    from dashboard.pages.warehouse_page import export_row     # here to avoid a circular import
    table = table.reset_index(drop=True)
    left, right = st.columns([4, 1], vertical_alignment="bottom")
    term = left.text_input("🔍 Search", key=f"{key}_find").strip().casefold()
    with right.popover("Filters", width="stretch"):
        column = st.selectbox("Sort by", [AS_SHOWN, *table.columns], key=f"{key}_sort")
        order = st.selectbox("Order", ["Ascending", "Descending"], key=f"{key}_order", disabled=column == AS_SHOWN)
    if term:
        found = table.apply(lambda row: term in " ".join(str(v) for v in row if pd.notna(v)).casefold(), axis=1)
        table = table[found]
    if table.empty:
        st.info("Nothing found.")
        return [], 0, "empty"
    if column != AS_SHOWN:
        table = table.sort_values(column, ascending=order == "Ascending", key=_sort_key,
                                  kind="stable", na_position="last")
    if make_pdf:     # pages with their own PDF design keep it
        download_row(table, name, title, key, make_pdf)
    else:
        export_row(table.to_dict("records"), key, title)
    token = hash(tuple(table.astype(str).iloc[:, :3].itertuples(index=False, name=None)))
    return list(table.index), 0, token


PAGE_ROWS = 25


def _cell(value):
    if value is None or (pd.api.types.is_scalar(value) and pd.isna(value)):
        return "-"
    return f"{value:,.2f}" if isinstance(value, float) else str(value)


def list_view(table, key, name, title, actions=None, make_pdf=None, select=False, pick=None, bar=None, summary=None, search=True, filters_last=False, latest=None, filters=None, export=True):
    """The list layout used everywhere: search and filters, one row per record, then the export buttons.

    table is a DataFrame or a list of dicts. actions(i) returns [(label, function), ...] for record i.
    pick=(column, label) adds a drop down beside the search box that shows one value of that column.
    bar=(widths, draw) puts more boxes in the search row: two or more before Filters and one after it.
    draw(columns, table) draws them and returns the matching rows. summary(table) is shown above the row.
    filters(table) draws more boxes inside Filters and returns the matching rows.
    export=False leaves out the export buttons.
    With select=True each row has a tick box and the ticked record numbers are returned.
    """
    from dashboard.pages.warehouse_page import export_row     # here to avoid a circular import
    table = pd.DataFrame(table).reset_index(drop=True)
    top = st.empty() if summary else None
    if bar:
        columns = st.columns(bar[0], vertical_alignment="bottom")
        left, right = columns[0], columns[-1] if filters_last or not search else columns[-2]
    elif pick:
        left, middle, right = st.columns([3, 2, 1], vertical_alignment="bottom")
    else:
        left, right = st.columns([4, 1], vertical_alignment="bottom")
    term = left.text_input("🔍 Search", key=f"{key}_find").strip().casefold() if search else ""
    if pick:
        values = sorted(set(table[pick[0]]), key=str.casefold)
        chosen = middle.selectbox(pick[1], ["All", *values], key=f"{key}_pick")
        if chosen != "All":
            table = table[table[pick[0]] == chosen]
    with right.popover("Filters", width="stretch"):
        column = st.selectbox("Sort by", [AS_SHOWN, *table.columns], key=f"{key}_sort")
        order = st.selectbox("Order", ["Ascending", "Descending"], key=f"{key}_order", disabled=column == AS_SHOWN)
        if filters:
            table = filters(table)
    if bar:
        rest = [c for n, c in enumerate(columns) if c is not right and (n or not search)]
        table = bar[1](rest, table)
    if term and not table.empty:
        table = table[table.apply(lambda r: term in " ".join(map(_cell, r)).casefold(), axis=1).astype(bool)]
    if summary:
        with top.container():
            summary(table)
    if latest and not term and latest() and len(table) > 10:     # latest() is True when no filter is set
        table = table.head(10)
        st.caption("Showing the last 10 entries. Search or filter to see older ones.")
    if table.empty:
        st.info("Nothing found.")
        return []
    if column != AS_SHOWN:
        table = table.sort_values(column, ascending=order == "Ascending", key=_sort_key,
                                  kind="stable", na_position="last")

    shown, pages = table, -(-len(table) // PAGE_ROWS)
    if pages > 1:      # hundreds of rows with buttons would make the page slow
        if st.session_state.get(f"{key}_page", 1) > pages:
            st.session_state[f"{key}_page"] = pages
        number = st.number_input(f"Page (of {pages})", 1, pages, key=f"{key}_page")
        shown = table.iloc[(number - 1) * PAGE_ROWS:number * PAGE_ROWS]

    headings = [str(c) for c in table.columns]
    widths = [min(max(len(h), *(len(_cell(v)) for v in shown[c]), 8), 24) / 8
              for h, c in zip(headings, shown.columns)]
    most = max(len(actions(i)) for i in shown.index) if actions else 0
    if most:
        widths.append(1.2 * most)
        headings.append("Action")
    if select:
        widths.insert(0, 0.4)
        headings.insert(0, "")
    for cell, label in zip(st.columns(widths), headings):
        cell.markdown(f"**{label}**")

    ticked = []
    for i, row in zip(shown.index, shown.itertuples(index=False, name=None)):
        cells = st.columns(widths, vertical_alignment="center")
        if select and cells[0].checkbox(f"Select row {i + 1}", key=f"{key}_tick_{i}", label_visibility="collapsed"):
            ticked.append(i)
        for cell, value in zip(cells[int(select):], row):
            cell.text(_cell(value))
        if most:
            for n, (slot, (label, run)) in enumerate(zip(cells[-1].columns(most), actions(i))):
                if slot.button(label, key=f"{key}_act_{i}_{n}"):
                    run()

    if not export:
        return ticked
    if make_pdf:     # pages with their own PDF design keep it
        download_row(table, name, title, key, make_pdf)
    else:
        export_row(table.to_dict("records"), key, title)
    return ticked


# ========== records ==========
# Shared by the Products and Suppliers pages: status change and edit history.

def as_text(value):
    """Makes saved and typed values comparable, so 10 and Decimal('10.00') are the same."""
    if isinstance(value, (int, float, Decimal)):
        value = f"{float(value):.2f}".rstrip("0").rstrip(".")
        return "-" if value == "0" else value
    return str(value).strip() if value not in (None, "") else "-"


def find_changes(old, new, labels):
    """[[label, before, after], ...] for the fields that are different."""
    changes = []
    for field, value in new.items():
        before, after = as_text(old.get(field)), as_text(value)
        if before != after:
            changes.append([labels.get(field, field.replace("_", " ").title()), before, after])
    return changes


def save_history(company_id, table, item_id, changes):
    if changes:
        add_record_log(company_id, table, item_id, st.session_state.user["username"], json.dumps(changes))


def show_history(company_id, table, item_id, hide=""):
    from dashboard.pages.employees_page import history_rows     # here to avoid a circular import
    st.divider()
    st.markdown("##### Update history")
    rows = history_rows(get_record_log(company_id, table, item_id))
    if hide:
        rows = [r for r in rows if not r["What changed"].startswith(hide)] or history_rows([])
    st.table(rows)


def status_form(company_id, table, item_id, name, active, leave_reasons, return_reasons):
    """The inside of the status popup. Returns the new status after it is saved."""
    current, new = ("Active", "Inactive") if active else ("Inactive", "Active")
    st.write(f"**{name}** is **{current}**. Change to **{new}**.")

    key = f"{table}_{item_id}_{new}"
    reason = st.selectbox("Reason *", leave_reasons if active else return_reasons, index=None,
                          placeholder="Select or type", accept_new_options=True, key=f"reason_{key}")
    note = st.text_area("Description", max_chars=500, placeholder="Write a brief note", key=f"note_{key}").strip()

    if not st.button(f"Mark as {new}", type="primary", use_container_width=True, key=f"change_{key}"):
        return None
    if not (reason or "").strip():
        st.error("Select or type a reason.")
        return None
    if not set_status(company_id, table, item_id, not active):
        st.error("Could not change the status. Please try again.")
        return None

    changes = [["Status", current, new], ["Reason", "-", reason.strip()]]
    if note:
        changes.append(["Description", "-", note])
    save_history(company_id, table, item_id, changes)
    return new


# ========== inventory_ui ==========
# PDF-style cards and Seaborn/Matplotlib charts for the inventory pages.

BLUE, GREEN, AMBER, RED, GREY = "#2F6FED", "#1F9D6A", "#D68A23", "#D94A55", "#6B7A90"

def card(title):
    box = st.container(border=True)
    box.markdown(f"**{title}**")
    return box


def warehouse_box(column, company_id, label, key):
    """The chosen warehouse id. None means each product's own, also when there are no warehouses."""
    names = {w["warehouse_id"]: w["name"] for w in active_warehouses(company_id)}
    if not names:
        return None
    return column.selectbox(label, [None, *names], key=key,
                            format_func=lambda i: names.get(i, "Each product's own warehouse"))


@st.cache_data(max_entries=100, show_spinner=False)
def _bar_image(labels, values, colours):
    figure = Figure(figsize=(5, max(2.2, 0.42 * len(labels) + 0.6)), layout="constrained")
    ax = figure.subplots()
    sns.barplot(x=values, y=labels, hue=labels, legend=False, ax=ax, orient="h",
                palette=colours if isinstance(colours, list) else [colours] * len(labels))
    for container in ax.containers:
        ax.bar_label(container, fmt="{:,.0f}", padding=3, fontsize=8, color=GREY)
    sns.despine(ax=ax, left=True, bottom=True)
    ax.set(xticks=[], xlabel="", ylabel="")
    ax.tick_params(length=0, labelsize=8, colors=GREY)
    ax.margins(x=0.15)
    image = io.BytesIO()
    figure.savefig(image, format="png", dpi=150, transparent=True)
    return image.getvalue()


def bar(box, title, data, colours=BLUE):
    """data is {label: number}. Draws a horizontal bar chart."""
    with box:
        st.markdown(f"**{title}**")
        if not data or not any(data.values()):
            st.caption("No data yet.")
            return
        st.image(_bar_image([str(k)[:22] for k in data], [float(v) for v in data.values()], colours))


def top(data, count=8):
    return dict(sorted(data.items(), key=lambda item: -item[1])[:count])


# ========== payments ==========
# Boxes to split one payment into cash, UPI and the company's own payment methods.

MODES = ["Cash", "UPI", "Card", "Bank transfer", "Cheque"]


def modes():
    """Built-in modes plus the active ones added by this company."""
    company_id = st.session_state["user"]["company_id"]
    return MODES + [m["name"] for m in get_methods(company_id) if m["is_active"]]


def split_payment(st, key, names=None):
    st.caption("Enter the amount for each mode used. Leave others at 0.")
    parts, names = {}, names or modes()
    for start in range(0, len(names), len(MODES)):
        for column, mode in zip(st.columns(len(MODES)), names[start:start + len(MODES)]):
            amount = column.number_input(mode, min_value=0.0, key=f"{key}_{mode}")
            if amount:
                parts[mode] = round(amount, 2)
    return parts, round(sum(parts.values()), 2)


def bill_payment(st, key):
    """One bill paid by one mode, or split over several. Returns ({mode: amount}, total)."""
    if st.radio("Payment type", ["Single mode", "Multi mode"], horizontal=True, key=f"{key}__type") == "Multi mode":
        parts, total = split_payment(st, key)
        if parts:
            split = " + ".join(f"{mode} ₹{amount:,.2f}" for mode, amount in parts.items())
            st.write(f"**Paying ₹{total:,.2f}** = {split}")
        return parts, total
    left, right = st.columns(2)
    mode = left.selectbox("Payment mode", modes(), key=f"{key}__mode")
    amount = round(right.number_input("Amount (₹)", min_value=0.0, key=f"{key}__amount"), 2)
    return ({mode: amount} if amount else {}), amount


def manage_methods(company_id):
    """Add your own payment methods, or switch them off. Old payments keep their names."""
    with st.expander("Payment methods"):
        st.caption("Built in: " + ", ".join(MODES))
        rows = get_methods(company_id)
        for row in rows:
            left, right = st.columns([4, 1])
            left.write(f"{row['name']} ({row['account']}){'' if row['is_active'] else ' - off'}")
            if right.button("Turn off" if row["is_active"] else "Turn on", key=f"method_{row['method_id']}"):
                set_method_active(company_id, row["method_id"], not row["is_active"])
                st.rerun()
        left, right = st.columns([3, 1])
        name = left.text_input("New payment method", max_chars=30, key="new_method").strip()
        account = right.selectbox("Money goes to", ["Bank", "Cash"], key="new_method_account")
        if st.button("Add payment method", disabled=not name):
            if name.lower() in (m.lower() for m in MODES) or not add_method(company_id, name, account):
                st.error("This payment method already exists.")
            else:
                st.rerun()


# ========== returns ==========
# Return entry and return history, shared by Purchase and Sales.

REASONS = ["Damaged", "Expired", "Wrong item", "Extra quantity", "Quality issue"]


def return_entry(company_id, kind, bills, get_lines):
    """bills: {label: (party_id, bill_number)}. get_lines(party_id, bill_number) gives the bill items."""
    st.subheader("Return to supplier" if kind == "purchase" else "Return from customer")
    if not bills:
        st.info("No bills to return from yet.")
        return
    with st.container(border=True):
        picked = st.selectbox("Bill", list(bills), index=None, placeholder="Type bill number or name",
                              key=f"rbill_{kind}")
        if not picked:
            return
        party_id, number = bills[picked]
        lines = by_label(get_lines(party_id, number),
                         lambda x: f"{x['product_name']} (billed {x['quantity']})")
        if not lines:
            st.info("This bill has no items to return.")
            return
        line = lines[st.selectbox("Item", list(lines), key=f"ritem_{kind}_{number}")]
        price = float(line["price"])
        col1, col2 = st.columns(2)
        quantity = col1.number_input("Return quantity", min_value=0.0, step=1.0, format="%g", key=f"rqty_{kind}_{number}")
        reason = col2.selectbox("Reason", REASONS, index=None, accept_new_options=True, key=f"rwhy_{kind}")
        numbers = bill_serials(company_id, kind, party_id, line["product_id"], number)
        serials = st.multiselect("Serial numbers being returned", numbers,
                                 key=f"rserial_{kind}_{number}_{line['product_id']}") if numbers else []
        factor = return_factor(company_id, kind, party_id, number, line["product_id"])
        st.metric("Return value", f"₹{quantity * price * factor:,.2f}")
        if st.button("Save return", type="primary", key=f"rsave_{kind}"):
            if not quantity or not reason:
                st.warning("Enter the quantity and reason.")
                return
            saved, message = add_return(company_id, kind, party_id, number, line["product_id"],
                                        quantity, price, reason, date.today(), serials)
            if saved:
                st.session_state["purchase_message" if kind == "purchase" else "sale_message"] = "Return saved."
                st.session_state.pop(f"rqty_{kind}_{number}", None)
                st.rerun()
            st.error(message)


def return_history(company_id, kind):
    rows = get_returns(company_id, kind)
    if not rows:
        st.info("No returns yet.")
        return
    search = st.text_input("Search bill, item or reason", key=f"rfind_{kind}").strip().lower()
    table = [{"Date": str(r["return_date"]), "Bill No": r["bill_number"],
              **({"Supplier": r["company_name"]} if kind == "purchase" else {}),
              "Item": r["product_name"], "Quantity": r["quantity"], "Value (₹)": float(r["amount"]),
              "Reason": r["reason"]} for r in rows]
    table = [r for r in table if search in " ".join(map(str, r.values())).lower()]
    col1, col2 = st.columns(2)
    col1.metric("Returns", len(table))
    col2.metric("Total value", f"₹{sum(r['Value (₹)'] for r in table):,.2f}")
    list_view(table, f"returns_{kind}", f"{kind}_returns", f"{kind.title()} returns")


# ========== refunds ==========

def refund_box(company_id, kind, supplier_id, bill):
    credit = round(-bill["left"], 2)
    st.info(f"Credit on this bill: ₹{credit:,.2f}")
    key = f"refund_{kind}_{supplier_id}_{bill['bill_number']}"
    amount = st.number_input("Refund amount", 0.0, credit, credit, key=f"{key}_amount")
    mode = st.selectbox("Refund mode", modes(), key=f"{key}_mode")
    if st.button("Record refund", key=key, disabled=amount <= 0):
        if refund(company_id, kind, supplier_id, bill["bill_number"], amount, mode, date.today()):
            st.session_state["sale_message" if kind == "sale" else "purchase_message"] = "Refund recorded."
            st.rerun()
        st.error("Could not record the refund.")


# ========== failure_box ==========
# The 'report a failed payment' box on a bill.

def failure_box(company_id, kind, supplier_id, bill_number):
    rows = payments_of(company_id, kind, supplier_id, bill_number)
    if not rows:
        return
    with st.expander("Report a failed payment"):
        st.caption("Use this for a bounced cheque or a failed UPI, card or bank payment.")
        choices = {r["payment_id"]: f"₹{float(r['amount']):,.2f} by {r['mode']} on {r['paid_date']}" for r in rows}
        key = f"{kind}_{supplier_id}_{bill_number}"
        chosen = st.selectbox("Payment", list(choices), format_func=choices.get, key=f"fail_pick_{key}")
        reason = st.text_input("Reason *", max_chars=300, key=f"fail_why_{key}").strip()
        if st.button("Mark as failed", disabled=not reason, key=f"fail_go_{key}"):
            saved, message = mark_failed(company_id, kind, chosen, reason, date.today())
            if saved:
                st.session_state["sale_message" if kind == "sale" else "purchase_message"] = message
                st.rerun()
            st.error(message)


# ========== setup_check ==========
# Warns when a supplier lists something that is not in the master lists yet.

def setup_alert(company_id):
    suppliers = get_suppliers(company_id)
    checks = (("Categories", "category", [c["name"] for c in inv.get_categories(company_id)]),
              ("Brands", "brand_name", [b["name"] for b in inv.get_brands(company_id)]),
              ("Products", "product_names", [p["product_name"] for p in inv.get_products(company_id)]))
    lines = []
    for title, field, have in checks:
        have = {x.strip().lower() for x in have}
        missing = {n.strip() for s in suppliers for n in (s.get(field) or "").split(",")
                   if n.strip() and n.strip().lower() not in have}
        if missing:
            lines.append(f"**{title} to add:** {', '.join(sorted(missing))}")
    if lines:
        st.warning("Add in this order: category, brand, packaging type, then product.\n\n" + "\n\n".join(lines))

# ========== sections ==========
# Only the chosen section of a page is loaded. st.tabs would run every one of them.

def section(titles, key):
    """Tab bar like the Suppliers page. Returns the open tab's title, so only that tab's content runs."""
    tabs = st.tabs(titles, key=f"section_{key}", on_change="rerun")
    return next((title for title, tab in zip(titles, tabs) if tab.open), titles[0])


def keep(prefixes):
    """Keeps what was typed in a section while another section is open."""
    for name in list(st.session_state):
        if str(name).startswith(prefixes):
            st.session_state[name] = st.session_state[name]


def instant(page):
    """Makes the buttons and boxes of one entry screen rerun only that screen,
    not the sidebar, top bar and the rest of the page."""
    @functools.wraps(page)
    def screen(company_id):
        from authentication.login import check_session     # here, to avoid a circular import
        # the login is still checked while only this screen is rerunning
        if time.time() - st.session_state.get("last_seen", 0) > 30:
            check_session()
        try:
            page(company_id)
        except DatabaseError as error:
            st.error(f"We could not load or save your data. {error}", icon="⚠️")
    return st.fragment(screen)