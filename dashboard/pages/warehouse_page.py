"""Warehouses: details, locations, stock, transfers, damaged and reserved stock, and reports."""
from datetime import date
from io import BytesIO
import os
import tempfile
from xml.sax.saxutils import escape

import pandas as pd
import streamlit as st
from utils.ui import section
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table

from database import products_db as inv
from utils.ui import can
from utils.dashboard_charts import kpi_cards, top_bar


def done(message):
    st.session_state["warehouse_message"] = message
    st.rerun()


def finish(result):
    saved, message = result
    if saved:
        done(message)
    st.error(message)


def table_pdf(title, table):
    """A landscape page with wrapped text, so wide tables fit."""
    styles = getSampleStyleSheet()
    small = styles["BodyText"]
    small.fontSize, small.leading = 7, 9
    keys = list(table[0])
    data = [[Paragraph(escape(f"{v:,.2f}" if isinstance(v, float) else str(v)), small) for v in row]
            for row in [keys] + [[r[k] for k in keys] for r in table]]
    width = landscape(A4)[0] - 50
    grid = Table(data, colWidths=[width / len(keys)] * len(keys), repeatRows=1,
                 style=[("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                        ("VALIGN", (0, 0), (-1, -1), "TOP")])
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=25, rightMargin=25).build(
        [Paragraph(escape(title), styles["Title"]), grid])
    return buffer.getvalue()


def excel(table):
    buffer = BytesIO()
    safe = [{k: "'" + v if isinstance(v, str) and v.startswith("=") else v for k, v in r.items()} for r in table]
    pd.DataFrame(safe).to_excel(buffer, index=False)
    return buffer.getvalue()


def worth(x):
    return x["stock"] * x["rate"]


def low_lines(lines):
    # a rack kept for the product in another warehouse, with nothing on it, is not a low stock line
    return [x for x in lines if x["active"] and x["available"] <= x["minimum"]
            and (x["home"] or x["stock"] or x["damaged"] or x["reserved"])]


def warehouse_page(company_id):
    message = st.session_state.pop("warehouse_message", None)
    if message and inv.NO_RACK in message:
        st.warning(message, icon="⚠️")
    elif message:
        st.toast(message, icon="✅")
    edit = can("Warehouse", "Edit")
    warehouses, lines = inv.get_warehouses(company_id), inv.stock_by_location(company_id)
    transfers = inv.get_transfers(company_id)

    if edit:
        move, add = top_bar(company_id, "Warehouse Management", "➕ Add warehouse", second="🔁 Add transfer")
        if move:
            add_transfer(company_id, warehouses, own_lines(warehouses, lines))
        elif add:
            open_form(company_id, {}, warehouses, lines, transfers)
    else:
        top_bar(company_id, "Warehouse Management")

    low = len({x["product_id"] for x in low_lines(lines)})
    pending = sum(t["status"] == "Requested" for t in transfers)
    short = sum(x["stock"] < 0 for x in lines)
    alerts = [m for n, m in ((low, f"{low} products are low on stock"), (pending, f"{pending} transfers await approval"),
                             (short, f"{short} stock lines are negative")) if n]
    if alerts:
        st.warning(". ".join(alerts) + ".", icon="⚠️")

    if section(["Warehouse", "Transfer"], "warehouse") == "Transfer":
        transfer_tab(company_id, warehouses, transfers)
        return
    active = sum(bool(w["is_active"]) for w in warehouses)
    kpi_cards([("Total warehouses", len(warehouses)), ("Active warehouses", active),
               ("Inactive warehouses", len(warehouses) - active)])
    directory(company_id, warehouses, lines, transfers, edit)
    chosen = st.session_state.pop("warehouse_edit", None)
    for w in warehouses:
        if w["warehouse_id"] == chosen:
            open_form(company_id, w, warehouses, lines, transfers)


def my_warehouses(warehouses):
    """The owner works with every warehouse, a manager with the ones they manage."""
    user = st.session_state["user"]
    return {w["warehouse_id"]: w for w in warehouses
            if user["role"] == "Admin" or w["manager_id"] == user["user_id"]}


def own_lines(warehouses, lines):
    mine = my_warehouses(warehouses)
    return [x for x in lines if x["warehouse_id"] in mine]


def blocked(w, lines, transfers):
    key = w["warehouse_id"]
    return any(x["warehouse_id"] == key and x["stock"] for x in lines) or any(
        t["status"] == "Requested" and key in (t["from_id"], t["to_id"]) for t in transfers)


BUSY = "Move the stock and answer pending transfers before deactivating this warehouse."


def open_form(company_id, w, warehouses, lines, transfers):
    key = w.get("warehouse_id", "new")
    for name in ("racks_", "new_rack_", "new_floor_", "rack_note_"):
        st.session_state.pop(f"{name}{key}", None)
    warehouse_form(company_id, w, warehouses, lines, transfers)


def add_rack(key, code):
    state = st.session_state
    rack = state.get(f"new_rack_{key}", "").strip()
    racks = state[f"racks_{key}"]
    if not rack:
        state[f"rack_note_{key}"] = "Enter the rack name."
    elif rack.casefold() in (r["rack"].casefold() for r in racks):
        state[f"rack_note_{key}"] = "This rack is already in the list."
    else:
        used = [int(r["code"].rsplit("-R", 1)[1]) for r in racks
                if "-R" in r["code"] and r["code"].rsplit("-R", 1)[1].isdecimal()]
        racks.append({"rack": rack, "code": f"{code}-R{max(used, default=0) + 1:02d}",
                      "floor": state.get(f"new_floor_{key}", "").strip(), "ids": []})
        state[f"new_rack_{key}"] = state[f"new_floor_{key}"] = ""


def remove_rack(key, index, lines):
    rack = st.session_state[f"racks_{key}"][index]
    if rack["ids"] and any(x["warehouse_id"] == key and x["rack"].split(" / ")[0] == rack["rack"] for x in lines):
        st.session_state[f"rack_note_{key}"] = f"{rack['rack']} has products on it. Move them first."
    else:
        st.session_state[f"racks_{key}"].pop(index)


def saved_racks(rows, code):
    """One entry per rack, from the saved location rows."""
    racks = {}
    for r in rows:
        rack = racks.setdefault(r["rack"], {"rack": r["rack"], "code": r.get("rack_code") or "",
                                            "floor": r.get("floor") or "", "ids": []})
        rack["ids"].append(r["location_id"])
    for n, rack in enumerate(racks.values(), 1):
        rack["code"] = rack["code"] or f"{code}-R{n:02d}"
    return list(racks.values())


def categories_on(lines, warehouse_id, rack):
    """Product categories kept on a rack, taken from the products placed there."""
    found = sorted({x["category"] for x in lines if x["warehouse_id"] == warehouse_id
                    and x["rack"].split(" / ")[0] == rack and x["category"] != "-"})
    return ", ".join(found) or "No products assigned yet"


@st.dialog("Warehouse details", width="large")
def warehouse_form(company_id, w, warehouses, lines, transfers):
    staff = inv.staff_names(company_id)
    key = w.get("warehouse_id", "new")
    rows = [r for r in inv.get_locations(company_id) if r["warehouse_id"] == key]

    with st.container(border=True):
        st.subheader("1. Warehouse information", anchor=False)
        left, right = st.columns(2)
        name = left.text_input("Warehouse name", w.get("name", ""), max_chars=100, key=f"wn_{key}",
                               disabled=bool(w)).strip()
        numbers = [int(x["code"][2:]) for x in warehouses if x["code"][:2] == "WH" and x["code"][2:].isdecimal()]
        code = w.get("code") or f"WH{max(numbers, default=0) + 1:03d}"
        right.text_input("Warehouse code", code, disabled=True, key=f"wc_{key}_{code}")
        address = left.text_input("Location", w.get("address") or "", max_chars=300, key=f"wa_{key}").strip()
        ids = [None] + list(staff)
        manager = right.selectbox("Manager", ids, key=f"wm_{key}",
                                  index=ids.index(w.get("manager_id")) if w.get("manager_id") in ids else 0,
                                  format_func=lambda i: staff.get(i, "Owner (default)"))
        active = st.checkbox("Active", bool(w["is_active"]), key=f"wx_{key}") if w else True

    draft = f"racks_{key}"
    if draft not in st.session_state:
        st.session_state[draft] = saved_racks(rows, code)
    with st.container(border=True):
        st.subheader("2. Rack details", anchor=False)
        widths = [2, 1.6, 1.6, 2.4, 0.6]
        if st.session_state[draft]:
            for cell, label in zip(st.columns(widths), ["Rack name", "Rack code", "Floor / area",
                                                        "Stored product categories", ""]):
                cell.markdown(f"**{label}**")
        else:
            st.info("No racks added yet.")
        for n, r in enumerate(st.session_state[draft]):
            cells = st.columns(widths, vertical_alignment="center")
            stored = categories_on(lines, key, r["rack"]) if r["ids"] else "No products assigned yet"
            for cell, value in zip(cells, [r["rack"], r["code"], r["floor"] or "-", stored]):
                cell.text(value)
            cells[4].button("✖", key=f"drop_{key}_{n}", help="Remove rack",
                            on_click=remove_rack, args=(key, n, lines))
        left, middle, right = st.columns([3, 3, 1], vertical_alignment="bottom")
        left.text_input("Rack name", max_chars=50, key=f"new_rack_{key}")
        middle.text_input("Floor / area", max_chars=50, placeholder="Ground floor", key=f"new_floor_{key}")
        right.button("Add", key=f"add_rack_{key}", on_click=add_rack, args=(key, code), width="stretch")
        note = st.session_state.pop(f"rack_note_{key}", None)
        if note:
            st.warning(note)

    if not st.button("Save warehouse", type="primary", key=f"save_{key}"):
        return
    if not name or name == inv.UNASSIGNED:
        st.warning("Enter the warehouse name.")
    elif st.session_state.get(f"new_rack_{key}", "").strip():
        st.warning("Click Add to put the typed rack in the list, or clear the box.")
    elif w and not active and blocked(w, lines, transfers):
        st.warning(BUSY)
    else:
        data = {"name": name, "code": code, "address": address, "manager_id": manager, "is_active": int(active)}
        if w:
            warehouse_id = key if inv.rename_warehouse(company_id, w, data) else None
        else:
            warehouse_id = inv.add_row("warehouses", {"company_id": company_id, **data})
        if not warehouse_id:
            st.error("Could not save. The warehouse name may already be used.")
            return
        racks = st.session_state[draft]
        kept = {i for r in racks for i in r["ids"]}
        for r in rows:
            if r["location_id"] not in kept:
                inv.delete_row("warehouse_locations", "location_id", company_id, r["location_id"])
        failed = [r["rack"] for r in racks if not r["ids"] and not inv.add_row("warehouse_locations", {
            "company_id": company_id, "warehouse_id": warehouse_id, "rack": r["rack"],
            "rack_code": r["code"], "floor": r["floor"]})]
        if not failed:
            done("Warehouse saved.")
        st.error(f"The warehouse was saved, but these racks were not: {', '.join(failed)}.")


@st.dialog("Warehouse view", width="large")
def view_warehouse(company_id, w, row, lines, transfers, edit):
    for label, value in row.items():
        st.write(f"**{label}:** {value}")
    st.divider()
    layout(company_id, w, lines)
    if not edit:
        return
    left, right = st.columns(2)
    if left.button("Edit", key=f"edit_{w['warehouse_id']}", width="stretch"):
        # one window cannot open another, so the page opens the edit form after closing this one
        st.session_state["warehouse_edit"] = w["warehouse_id"]
        st.rerun()
    if right.button("Deactivate" if w["is_active"] else "Activate", key=f"status_{w['warehouse_id']}",
                    width="stretch"):
        if w["is_active"] and blocked(w, lines, transfers):
            st.warning(BUSY)
        elif inv.rename_warehouse(company_id, w, {"name": w["name"], "is_active": int(not w["is_active"])}):
            done("Warehouse status changed.")
        else:
            st.error("Could not change the status. Please try again.")


def print_table(title, table):
    """Sends the list to this computer's printer. Works when the app runs on your own Windows PC."""
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as file:
        file.write(table_pdf(title, table))
    try:
        os.startfile(file.name, "print")
        st.success("Sent to the printer.")
    except (AttributeError, OSError):
        st.error("Could not print from here. Download the PDF and print it instead.")


def export_row(table, name="warehouses", title="Warehouses"):
    # the PDF font has no rupee sign
    plain = [{k: str(v).replace("₹", "Rs ") for k, v in row.items()} for row in table]
    _, a, b, c, d = st.columns([4, 1, 1, 1, 1])
    a.download_button("CSV", pd.DataFrame(table).to_csv(index=False).encode("utf-8-sig"), f"{name}.csv",
                      "text/csv", key=f"csv_{name}", on_click="ignore", width="stretch")
    b.download_button("Excel", excel(table), f"{name}.xlsx", key=f"xlsx_{name}", on_click="ignore", width="stretch")
    c.download_button("PDF", table_pdf(title, plain), f"{name}.pdf", "application/pdf",
                      key=f"pdfx_{name}", on_click="ignore", width="stretch")
    if d.button("🖨️ Print", key=f"print_{name}", width="stretch"):
        print_table(title, plain)


LAST_TEN = "Showing the last 10 entries. Search or filter to see older ones."
SEARCH_ROW = [3, 1.3, 1.3, 1]     # search, From, To, Filters: as on the Capital page


def entry_list(rows, shown, on_view):
    """Same list as the Capital page: equal columns, bold headings, one View button per row."""
    widths = [1] * (len(shown) + 1)
    for cell, label in zip(st.columns(widths), [*shown, "Action"]):
        cell.markdown(f"**{label}**")
    for number, row in enumerate(rows):
        cells = st.columns(widths, vertical_alignment="center")
        for cell, label in zip(cells, shown):
            cell.write(str(row[label]))
        if cells[-1].button("View", key=f"view_{row[shown[0]]}"):
            on_view(number)


def directory(company_id, warehouses, lines, transfers, edit):
    staff = inv.staff_names(company_id)
    search_box, from_box, to_box, more = st.columns(SEARCH_ROW, vertical_alignment="bottom")
    term = search_box.text_input("🔍 Search by code, name, location or manager", key="list_term").strip().casefold()
    start = from_box.date_input("From", None, key="list_from")
    end = to_box.date_input("To", None, key="list_to")
    with more.popover("Filters", width="stretch"):
        place = st.selectbox("Warehouse", ["All warehouses"] + [w["name"] for w in warehouses], key="list_place")
        status = st.selectbox("Status", ["All", "Active", "Inactive"], key="list_status")
        column = st.selectbox("Sort by", ["Code", "Warehouse", "Location", "Manager", "Products",
                                          "Stock value", "Status"], key="list_sort")
        order = st.selectbox("Order", ["Ascending", "Descending"], key="list_order")
    if start and end and start > end:
        st.warning("The 'From' date must be on or before the 'To' date.")
        return

    numbers = {key: n for n, key in enumerate(sorted(w["warehouse_id"] for w in warehouses), 1)}
    found = []
    for w in warehouses:
        mine = [x for x in lines if x["warehouse_id"] == w["warehouse_id"]]
        value = sum(map(worth, mine))
        row = {"No": numbers[w["warehouse_id"]], "Code": w["code"], "Warehouse": w["name"], "Location": w["address"] or "-",
               "Manager": staff.get(w["manager_id"], "Owner"), "Products": len(mine),
               "Stock value": f"₹{value:,.2f}", "Status": "Active" if w["is_active"] else "Inactive"}
        added = str(w.get("created_at") or "")[:10]      # From and To use the date it was added
        if (term in " ".join(map(str, row.values())).casefold()
                and place in ("All warehouses", w["name"]) and status in ("All", row["Status"])
                and (not start or added >= str(start)) and (not end or "" < added <= str(end))):
            found.append((w, row, value))
    if not found:
        st.info("No warehouses match your search or filters." if warehouses else "No warehouse added yet.")
        return
    found.sort(key=lambda f: f[2] if column == "Stock value" else f[1][column] if column == "Products"
               else str(f[1][column]).casefold(), reverse=order == "Descending")

    if not (term or start or end or place != "All warehouses" or status != "All") and len(found) > 10:
        found = found[:10]
        st.caption(LAST_TEN)
    rows = [row for _, row, _ in found]
    entry_list(rows, list(rows[0]),
               lambda n: view_warehouse(company_id, found[n][0], rows[n], lines, transfers, edit))
    export_row(rows)


def layout(company_id, w, lines):
    racks = {}
    for r in inv.get_locations(company_id):
        if r["warehouse_id"] == w["warehouse_id"]:
            racks.setdefault(r["rack"], []).append(r)
    if not racks:
        st.info("No racks yet. Use the Edit button to add them.")
    for rack, rows in racks.items():
        first = rows[0]
        st.markdown(f"**{rack}** · {first.get('rack_code') or '-'} · {first.get('floor') or 'Floor not set'}")
        holder = [x["product"] for x in lines if x["warehouse_id"] == w["warehouse_id"] and x["rack"] == rack]
        st.caption(f"Product: {', '.join(holder) or 'Empty'} · "
                   f"Categories: {categories_on(lines, w['warehouse_id'], rack)}")


@st.dialog("Add transfer")
def add_transfer(company_id, warehouses, lines):
    names = {w["warehouse_id"]: w["name"] for w in warehouses}
    sources = [x for x in lines if x["active"] and x["available"] > 0]
    if not sources:
        st.info("Add a warehouse and stock first.")
        return
    places = {x["warehouse_id"]: x["warehouse"] for x in sources}
    source_id = st.selectbox("Source warehouse", list(places), format_func=places.get)
    target = st.selectbox("Destination warehouse", [w["warehouse_id"] for w in warehouses
                          if w["is_active"] and w["warehouse_id"] != source_id], format_func=names.get)
    items = {x["product_id"]: x for x in sources if x["warehouse_id"] == source_id}
    source = items[st.selectbox("Product", list(items), format_func=lambda i: items[i]["product"])]
    st.info(f"Available stock: {source['available']:g} {source['packaging_type']}")
    amount = st.number_input("Transfer quantity", min_value=0.0, format="%g")
    note = st.text_input("Transfer note", max_chars=300).strip()
    st.text_input("Requested by", st.session_state["user"].get("username", "You"), disabled=True)
    if st.button("Send request", type="primary", disabled=target is None or not amount):
        if amount > source["available"]:
            st.warning("The quantity is more than the available stock.")
        elif inv.add_row("stock_transfers", {"company_id": company_id, "product_id": source["product_id"],
                                             "from_id": source_id, "to_id": target,
                                             "quantity": amount, "note": note, "status": "Requested"}):
            done("Transfer requested. It needs approval before stock moves.")
        else:
            st.error("Could not send the request.")


@st.dialog("Transfer")
def view_transfer(company_id, transfer_id, details, can_answer):
    for label, value in details.items():
        st.write(f"**{label}:** {value}")
    if not can_answer:
        return
    left, right = st.columns(2)
    if left.button("✅ Approve", key=f"approve_{transfer_id}", width="stretch"):
        finish(inv.decide_transfer(company_id, transfer_id, True, date.today()))
    if right.button("❌ Reject", key=f"reject_{transfer_id}", width="stretch"):
        finish(inv.decide_transfer(company_id, transfer_id, False, date.today()))


def transfer_tab(company_id, warehouses, transfers):
    names = {w["warehouse_id"]: w["name"] for w in warehouses}
    numbers = {key: n for n, key in enumerate(sorted(t["transfer_id"] for t in transfers), 1)}
    admin = st.session_state["user"]["role"] == "Admin"
    mine = my_warehouses(warehouses)
    if not admin:
        transfers = [t for t in transfers if t["from_id"] in mine or t["to_id"] in mine]
    transfers = sorted(transfers, key=lambda t: t["transfer_id"], reverse=True)     # newest first
    rows = [{"No": str(numbers[t["transfer_id"]]), "Transfer ID": f"TRF{t['transfer_id']:03d}", "Date": str(t["created_at"])[:10],
             "Product": t["product_name"], "From": names.get(t["from_id"], inv.UNASSIGNED),
             "To": names.get(t["to_id"], "-"), "Quantity": f"{float(t['quantity']):g}",
             "Status": "Pending" if t["status"] == "Requested" else t["status"],
             "Requested by": t["asked_by"] or "-", "Answered by": t["answered_by"] or "-",
             "Note": t["note"] or "-"} for t in transfers]

    cards = st.container()      # filled after the filters are read, and shown above them
    search_box, from_box, to_box, more = st.columns(SEARCH_ROW, vertical_alignment="bottom")
    term = search_box.text_input("🔍 Search transfers", key="tr_term").strip().casefold()
    start = from_box.date_input("From", None, key="tr_from")
    end = to_box.date_input("To", None, key="tr_to")
    with more.popover("Filters", width="stretch"):
        place = st.selectbox("Warehouse", ["All warehouses"] + [w["name"] for w in mine.values()], key="tr_place")
        status = st.selectbox("Status", ["All", "Pending", "Approved", "Rejected"], key="tr_status")
        column = st.selectbox("Sort by", ["Date", "Transfer ID", "Product", "From", "To", "Quantity", "Status"],
                              key="tr_sort")
        order = st.selectbox("Order", ["Descending", "Ascending"], key="tr_order")

    found = [(t, row) for t, row in zip(transfers, rows)
             if term in " ".join(row.values()).casefold() and place in ("All warehouses", row["From"], row["To"])
             and status in ("All", row["Status"]) and (not start or row["Date"] >= str(start))
             and (not end or row["Date"] <= str(end))]
    count = lambda wanted: sum(row["Status"] == wanted for _, row in found)
    with cards:
        kpi_cards([("Total transfers", len(found)), ("Pending approval", count("Pending")),
                   ("Completed", count("Approved")), ("Rejected", count("Rejected"))])
    if start and end and start > end:
        st.warning("The 'From' date must be on or before the 'To' date.")
        return
    if not found:
        st.info("No transfers match your search or filters." if rows else "No transfers yet.")
        return
    found.sort(key=lambda f: float(f[1][column]) if column == "Quantity" else f[0]["transfer_id"]
               if column == "Transfer ID" else f[1][column].casefold(), reverse=order == "Descending")
    if not (term or start or end or place != "All warehouses" or status != "All") and len(found) > 10:
        found = found[:10]
        st.caption(LAST_TEN)

    def view(number):
        t, row = found[number]
        view_transfer(company_id, t["transfer_id"], row, admin and t["status"] == "Requested")

    entry_list([row for _, row in found], ["No", "Transfer ID", "Date", "Product", "From", "To", "Quantity", "Status"], view)
    export_row([row for _, row in found], "transfers", "Transfers")