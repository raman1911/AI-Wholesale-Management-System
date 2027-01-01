"""Warehouses: details, locations, stock, transfers, damaged and reserved stock, and reports."""
from datetime import date, timedelta
from io import BytesIO
import os
import tempfile
from xml.sax.saxutils import escape

import pandas as pd
import streamlit as st
from utils.ui import list_view, section
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table

from database import products_db as inv
from utils.ui import can
from utils.ui import AMBER, BLUE, RED, bar, top
from utils.dashboard_charts import kpi_cards, short_money, top_bar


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


def show_table(title, table, name):
    if not table:
        st.info("Nothing to show yet.")
        return
    list_view(table, f"wh_{name}_{title}", name, title)


def total(lines, key):
    return sum(x[key] for x in lines)


def grouped(lines, key, amount):
    out = {}
    for x in lines:
        out[x[key]] = out.get(x[key], 0) + amount(x)
    return out


def worth(x):
    return x["stock"] * x["rate"]


def low_lines(lines):
    return [x for x in lines if x["active"] and x["available"] <= x["minimum"]]


def warehouse_page(company_id):
    message = st.session_state.pop("warehouse_message", None)
    if message:
        st.toast(message, icon="✅")
    edit = can("Warehouse", "Edit")
    warehouses, lines = inv.get_warehouses(company_id), inv.stock_by_location(company_id)
    transfers = inv.get_transfers(company_id)

    if top_bar(company_id, "Warehouse Management", "➕ Add warehouse" if edit else None):
        open_form(company_id, {}, warehouses, lines, transfers)

    low = len({x["product_id"] for x in low_lines(lines)})
    pending = sum(t["status"] == "Requested" for t in transfers)
    short = sum(x["stock"] < 0 for x in lines)
    alerts = [m for n, m in ((low, f"{low} products are low on stock"), (pending, f"{pending} transfers await approval"),
                             (short, f"{short} stock lines are negative")) if n]
    if alerts:
        st.warning(". ".join(alerts) + ".", icon="⚠️")

    titles = ["Overview"] + (["All Warehouses"] if edit else []) + ["Stock Overview"] + (
        ["Transfers"] if edit else []) + ["Stock Control & Reports"]
    view = section(titles, "warehouse")
    if view == "All Warehouses":
        directory(company_id, warehouses, lines, transfers)
        return

    if view == "Overview":      # all warehouses, movements of the last 30 days
        moves = inv.get_movements(company_id, date.today() - timedelta(days=30), date.today())
        overview(warehouses, lines, transfers, moves, "All warehouses")
        return

    # these tabs show one warehouse: the manager's own, or the one the owner picks
    chosen = my_warehouse(warehouses)
    if not chosen:
        return
    place = chosen["name"]
    shown = [x for x in lines if x["warehouse_id"] == chosen["warehouse_id"]]
    if view == "Stock Overview":
        stock(company_id, place, shown)
        return

    c1, c2 = st.columns(2)
    start = c1.date_input("From", date.today() - timedelta(days=30), key="mv_from")
    end = c2.date_input("To", date.today(), key="mv_to")
    if start > end:
        st.warning("The 'From' date must be on or before the 'To' date.")
        return
    st.caption("Dates filter movements and transfers. Stock figures are as of now.")
    moves = [r for r in inv.get_movements(company_id, start, end) if r["Warehouse"] == place]

    if view == "Transfers":
        transfer_tab(company_id, warehouses, lines, transfers, place, start, end)
    else:
        if edit:
            holds(company_id, lines, place)
        reports(warehouses, shown, moves)


def my_warehouse(warehouses):
    """The owner picks any warehouse. A manager gets only the ones they manage."""
    user = st.session_state["user"]
    owner = user["role"] == "Admin"
    mine = {w["warehouse_id"]: w for w in warehouses if owner or w["manager_id"] == user["user_id"]}
    if not mine:
        st.info("Add a warehouse first." if owner else "No warehouse is assigned to you. Ask the owner to "
                "choose you as its manager.")
        return None
    if not owner and len(mine) == 1:
        chosen = next(iter(mine.values()))
        st.subheader(chosen["name"], anchor=False)
        return chosen
    return mine[st.selectbox("Warehouse", list(mine), format_func=lambda i: mine[i]["name"], key="wh_one")]


def overview(warehouses, lines, transfers, moves, place):
    here = {w["warehouse_id"] for w in warehouses if place in ("All warehouses", w["name"])}
    mine = [w for w in warehouses if w["warehouse_id"] in here]
    kpi_cards([("Total warehouses", len(mine)), ("Active warehouses", sum(bool(w["is_active"]) for w in mine)),
               ("Total stock", f"{total(lines, 'stock'):,.0f}")])
    kpi_cards([("Total stock value", short_money(sum(map(worth, lines)))),
               ("Low-stock products", len({x["product_id"] for x in low_lines(lines)})),
               ("Pending transfers", sum(t["status"] == "Requested" and (
                   place == "All warehouses" or bool(here & {t["from_id"], t["to_id"]})) for t in transfers))])
    a, b = st.columns(2)
    bar(a.container(border=True), "Stock value by warehouse (₹)", top(grouped(lines, "warehouse", worth)))
    bar(b.container(border=True), "Available, reserved and damaged",
        {k.title(): total(lines, k) for k in ("available", "reserved", "damaged")}, [BLUE, AMBER, RED])
    bar(a.container(border=True), "Top 10 products by stock",
        top(grouped(lines, "product", lambda x: x["stock"]), 10))
    bar(b.container(border=True), "Stock quantity by warehouse",
        top(grouped(lines, "warehouse", lambda x: x["stock"])))
    st.subheader("Recent stock movements")
    st.dataframe(moves[:10], hide_index=True, use_container_width=True)
    st.subheader("Low-stock alerts")
    st.dataframe([{**stock_row(x), "Minimum": x["minimum"]} for x in low_lines(lines)],
                 hide_index=True, use_container_width=True)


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
def view_warehouse(company_id, w, row, lines):
    for label, value in row.items():
        st.write(f"**{label}:** {value}")
    st.divider()
    layout(company_id, w, lines)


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


def directory(company_id, warehouses, lines, transfers):
    staff = inv.staff_names(company_id)
    left, right = st.columns([4, 1], vertical_alignment="bottom")
    term = left.text_input("🔍 Search by code, name, location or manager", key="list_term").strip().casefold()
    with right.popover("Filters", width="stretch"):
        place = st.selectbox("Warehouse", ["All warehouses"] + [w["name"] for w in warehouses], key="list_place")
        start = st.date_input("From", None, key="list_from")
        end = st.date_input("To", None, key="list_to")
        status = st.selectbox("Status", ["All", "Active", "Inactive"], key="list_status")
        column = st.selectbox("Sort by", ["Code", "Warehouse", "Location", "Manager", "Products",
                                          "Stock value", "Status"], key="list_sort")
        order = st.selectbox("Order", ["Ascending", "Descending"], key="list_order")
    if start and end and start > end:
        st.warning("The 'From' date must be on or before the 'To' date.")
        return

    found = []
    for w in warehouses:
        mine = [x for x in lines if x["warehouse_id"] == w["warehouse_id"]]
        value = sum(map(worth, mine))
        row = {"Code": w["code"], "Warehouse": w["name"], "Location": w["address"] or "-",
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

    widths = [1, 1.6, 1.6, 1.3, 1, 1.3, 0.9, 3.2]
    for cell, label in zip(st.columns(widths), [*found[0][1], "Action"]):
        cell.markdown(f"**{label}**")
    for w, row, _ in found:
        key = w["warehouse_id"]
        cells = st.columns(widths, vertical_alignment="center")
        for cell, value in zip(cells, row.values()):
            cell.write(str(value))
        view, edit, change = cells[-1].columns([1, 1, 1.5])
        if view.button("View", key=f"view_{key}"):
            view_warehouse(company_id, w, row, lines)
        if edit.button("Edit", key=f"edit_{key}"):
            open_form(company_id, w, warehouses, lines, transfers)
        if change.button("Deactivate" if w["is_active"] else "Activate", key=f"status_{key}"):
            if w["is_active"] and blocked(w, lines, transfers):
                st.warning(BUSY)
            elif inv.rename_warehouse(company_id, w, {"name": w["name"], "is_active": int(not w["is_active"])}):
                done("Warehouse status changed.")
            else:
                st.error("Could not change the status. Please try again.")
    export_row([row for _, row, _ in found])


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
        st.caption(f"Stored product categories: {categories_on(lines, w['warehouse_id'], rack)}")


def stock_row(x):
    return {"Warehouse": x["warehouse"], "Product": x["product"], "Packaging Type": x["packaging_type"], "Stock": x["stock"],
            "Damaged": x["damaged"], "Reserved": x["reserved"], "Available": x["available"]}


def stock_row(x):
    return {"Product": x["product"], "SKU": x["sku"], "Warehouse": x["warehouse"], "Rack": x["rack"],
            "Total stock": x["stock"], "Reserved": x["reserved"], "Damaged": x["damaged"],
            "Available": x["available"], "Stock value": round(worth(x), 2)}


def period(title, key):
    """A list heading with its own From and To, both today at first."""
    head, left, right = st.columns([3, 1, 1], vertical_alignment="bottom")
    head.subheader(title, anchor=False)
    start = left.date_input("From", date.today(), key=f"{key}_from")
    end = right.date_input("To", date.today(), key=f"{key}_to")
    if start > end:
        st.warning("The 'From' date must be on or before the 'To' date.")
        return None
    return start, end


def listing(title, table, name, empty):
    if not table:
        st.info(empty)
        return
    list_view(table, f"wh_{name}_{title}", name, title)


def stock(company_id, place, lines):
    with st.container(border=True):
        dates = period("Current inventory", "inv")
        if dates:
            moved = {}
            for r in inv.get_movements(company_id, *dates):
                if r["Warehouse"] == place:
                    counts = moved.setdefault(r["Product"], [0.0, 0.0])
                    counts[r["Quantity"] < 0] += abs(r["Quantity"])
            st.caption("Stock figures are as of now. Received and Dispatched cover the chosen dates.")
            listing(f"{place} - Current inventory", [{
                "Product": x["product"], "SKU": x["sku"], "Rack": x["rack"].split(" / ")[0],
                "Total stock": x["stock"], "Reserved": x["reserved"], "Damaged": x["damaged"],
                "Available": x["available"], "Packaging Type": x["packaging_type"],
                "Received": moved.get(x["product"], [0.0, 0.0])[0],
                "Dispatched": moved.get(x["product"], [0.0, 0.0])[1],
                "Stock value": round(worth(x), 2)} for x in lines], "current_inventory",
                "No products in this warehouse yet.")

    for title, key, wanted in (("Received stock", "received", lambda q: q > 0),
                               ("Dispatched stock", "dispatched", lambda q: q < 0),
                               ("Stock movement history", "movements", lambda q: True)):
        with st.container(border=True):
            dates = period(title, key)
            if not dates:
                continue
            table = [{"Date": r["Date"], "Product": r["Product"], "Type": r["Type"], "Reference": r["Reference"],
                      "Quantity": r["Quantity"] if key == "movements" else abs(r["Quantity"])}
                     for r in inv.get_movements(company_id, *dates)
                     if r["Warehouse"] == place and wanted(r["Quantity"])]
            listing(f"{place} - {title}", table, key, "No records for these dates.")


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


def transfer_tab(company_id, warehouses, lines, transfers, place, start, end):
    names = {w["warehouse_id"]: w["name"] for w in warehouses}
    admin = st.session_state["user"]["role"] == "Admin"
    here = [t for t in transfers if place == "All warehouses"
            or place in (names.get(t["from_id"], inv.UNASSIGNED), names.get(t["to_id"]))]
    dated = [t for t in here if str(start) <= str(t["created_at"])[:10] <= str(end)]
    count = lambda status: sum(t["status"] == status for t in dated)
    kpi_cards([("Total transfers", len(dated)), ("Pending approval", count("Requested")),
               ("Completed", count("Approved")), ("Rejected", count("Rejected"))])
    if st.button("➕ Add transfer", type="primary"):
        add_transfer(company_id, warehouses, [x for x in lines if x["warehouse"] == place])
    # Pending requests stay answerable whatever the date filter says.
    waiting = {t["transfer_id"]: t for t in here if t["status"] == "Requested"}
    if waiting and admin:
        st.subheader("Approve or reject")
        picked = st.selectbox("Request", list(waiting), format_func=lambda i: (
            f"TRF{i:03d} {waiting[i]['product_name']}: {float(waiting[i]['quantity']):g} from "
            f"{names.get(waiting[i]['from_id'], inv.UNASSIGNED)} to {names.get(waiting[i]['to_id'])}"))
        a, b = st.columns(2)
        if a.button("✅ Approve"):
            finish(inv.decide_transfer(company_id, picked, True, date.today()))
        if b.button("❌ Reject"):
            finish(inv.decide_transfer(company_id, picked, False, date.today()))
    rows = {t["transfer_id"]: {
        "Transfer ID": f"TRF{t['transfer_id']:03d}", "Date": str(t["created_at"])[:10], "Product": t["product_name"],
        "From": names.get(t["from_id"], inv.UNASSIGNED), "To": names.get(t["to_id"], "-"),
        "Quantity": float(t["quantity"]), "Status": "Pending" if t["status"] == "Requested" else t["status"],
        "Requested by": t["asked_by"] or "-", "Answered by": t["answered_by"] or "-"} for t in dated}
    show_table("Transfer history", list(rows.values()), "transfers")
    picked = st.selectbox("View transfer", list(rows), index=None, format_func=lambda i: rows[i]["Transfer ID"])
    if picked:
        st.table({**rows[picked], "Note": next(t["note"] for t in dated if t["transfer_id"] == picked) or "-"})


def hold_rows(company_id, lines):
    places = {(x["product_id"], x["warehouse_id"]): x["warehouse"] for x in lines}
    return [{"No": r["hold_id"], "Product": r["product_name"],
             "Warehouse": places.get((r["product_id"], r["warehouse_id"]), "-"), "Type": r["kind"],
             "Quantity": float(r["quantity"]), "Reason": r["note"] or "", "Date": str(r.get("created_at", ""))[:10]}
            for r in inv.get_holds(company_id)]


def holds(company_id, lines, place):
    st.subheader("Damaged and reserved stock")
    rows = [r for r in hold_rows(company_id, lines) if place in ("All warehouses", r["Warehouse"])]
    show_table("Damaged and reserved stock", rows, "holds")
    st.caption("Held stock is left out of 'available' and cannot be sold until released.")
    sources = [x for x in lines if x["available"] > 0 and place in ("All warehouses", x["warehouse"])]
    with st.expander("Mark stock as damaged or reserved"):
        if sources:
            labels = {n: f"{x['product']} - {x['warehouse']} (available {x['available']:g})"
                      for n, x in enumerate(sources)}
            source = sources[st.selectbox("Product", list(labels), format_func=labels.get, key="hold_item")]
            kind = st.selectbox("Mark as", ["Damaged", "Reserved"])
            amount = st.number_input("Quantity to mark", min_value=0.0, format="%g")
            note = st.text_input("Reason", max_chars=300).strip()
            if st.button("Save", disabled=not (amount and note)):
                finish(inv.add_hold(company_id, source["product_id"], source["warehouse_id"], kind, amount, note))
    by_no = {r["No"]: r for r in rows}
    old = st.selectbox("Update or release a record", list(by_no), index=None,
                       format_func=lambda i: f"#{i} {by_no[i]['Product']} {by_no[i]['Type']}")
    if old:
        amount = st.number_input("New quantity", min_value=0.0, value=by_no[old]["Quantity"], key=f"hq_{old}")
        note = st.text_input("New reason", by_no[old]["Reason"], max_chars=300, key=f"hn_{old}").strip()
        a, b = st.columns(2)
        if a.button("Update record", disabled=not (amount and note)):
            finish(inv.edit_hold(company_id, old, amount, note))
        if b.button("Release"):
            inv.release_hold(company_id, old)
            done("Stock released.")


def reports(warehouses, lines, moves):
    st.subheader("Warehouse reports")
    report = st.selectbox("Report", ["Stock valuation", "Inventory by warehouse", "Low stock", "Stock movement",
                                     "Damaged stock", "Reserved stock", "Warehouse performance"])
    st.caption("Value is stock × the product's current purchase price.")
    everything = sum(map(worth, lines))
    groups = {}
    for x in lines:
        groups.setdefault(x["warehouse"], []).append(x)
    if report == "Stock valuation":
        table = [{"Warehouse": k, "Products": len(g), "Stock value": round(sum(map(worth, g)), 2),
                  "Damaged value": round(sum(x["damaged"] * x["rate"] for x in g), 2)}
                 for k, g in sorted(groups.items())]
    elif report == "Stock movement":
        table = moves
    elif report == "Warehouse performance":
        table = [{"Warehouse": k, "Products": len(g), "Total stock": total(g, "stock"),
                  "Share of value %": round(100 * sum(map(worth, g)) / everything, 1) if everything else 0.0,
                  "Sellable %": round(100 * total(g, "available") / total(g, "stock"), 1) if total(g, "stock") else 0.0,
                  "Sold in period": -sum(r["Quantity"] for r in moves if r["Warehouse"] == k and r["Type"] == "Sale")}
                 for k, g in sorted(groups.items())]
    else:
        keep = {"Low stock": low_lines(lines), "Damaged stock": [x for x in lines if x["damaged"]],
                "Reserved stock": [x for x in lines if x["reserved"]]}.get(report, lines)
        table = [{**stock_row(x), **({"Minimum": x["minimum"]} if report == "Low stock" else {})}
                 for x in sorted(keep, key=lambda x: (x["warehouse"], x["product"]))]
    show_table(report, table, "warehouse_report")