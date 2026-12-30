"""Warehouses: details, locations, stock, transfers, damaged and reserved stock, and reports."""
from datetime import date, timedelta
from io import BytesIO
from xml.sax.saxutils import escape

import pandas as pd
import streamlit as st
from utils.lists import list_controls
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table

from database import inventory_db as inv
from utils.access import can
from utils.inventory_ui import AMBER, BLUE, RED, bar, top
from utils.dashboard_charts import header, kpi_cards, short_money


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


def show_table(title, table, name):
    if not table:
        st.info("Nothing to show yet.")
        return
    st.dataframe(table, hide_index=True, use_container_width=True)
    st.download_button("⬇️ Export to PDF", table_pdf(title, table), f"{name}.pdf",
                       "application/pdf", key=f"pdf_{name}", on_click="ignore")


def warehouse_page(company_id):
    message = st.session_state.pop("warehouse_message", None)
    if message:
        st.toast(message, icon="✅")
    header(company_id, "Warehouse Management", "Stock by location.")
    warehouses, lines = inv.get_warehouses(company_id), inv.stock_by_location(company_id)
    transfers = inv.get_transfers(company_id)
    low = {x["warehouse"] for x in lines if x["active"] and x["available"] <= x["minimum"]}
    kpi_cards([("Warehouses", sum(bool(w["is_active"]) for w in warehouses)),
               ("Total stock", f"{sum(x['stock'] for x in lines):,.0f}"),
               ("Transfers pending", sum(t["status"] == "Requested" for t in transfers)),
               ("Low-stock locations", len(low))])
    place = st.selectbox("Warehouse selector", ["All warehouses"] + sorted({x["warehouse"] for x in lines}))
    shown = [x for x in lines if place in ("All warehouses", x["warehouse"])]
    overview(shown, place)
    edit = can("Warehouse", "Edit")
    views = [(title, show) for title, needs_edit, show in (
        ("Warehouses", True, lambda: warehouse_list(company_id, warehouses, lines, transfers)),
        ("Locations", True, lambda: locations(company_id, warehouses)),
        ("Warehouse Stock", False, lambda: stock(warehouses, lines)),
        ("Transfers", True, lambda: transfer_tab(company_id, warehouses, lines, transfers)),
        ("Damaged & Reserved", True, lambda: holds(company_id, lines)),
        ("Received & Dispatched", False, lambda: movements(company_id)),
        ("Reports", False, lambda: reports(lines))) if edit or not needs_edit]
    for tab, (_, show) in zip(st.tabs([title for title, _ in views]), views):
        with tab:
            show()


def overview(lines, place):
    value, stock_of = {}, {}
    for x in lines:
        value[x["warehouse"]] = value.get(x["warehouse"], 0) + x["stock"] * x["rate"]
        stock_of[x["product"]] = stock_of.get(x["product"], 0) + x["stock"]
    left, right = st.columns([2, 1])
    if place == "All warehouses":
        bar(left.container(border=True), "Stock value by warehouse (₹)", top(value))
    else:
        bar(left.container(border=True), f"Top products in {place}", top(stock_of))
    bar(right.container(border=True), "Stock condition",
        {"Available": sum(x["available"] for x in lines), "Reserved": sum(x["reserved"] for x in lines),
         "Damaged": sum(x["damaged"] for x in lines)}, [BLUE, AMBER, RED])


def warehouse_list(company_id, warehouses, lines, transfers):
    staff = inv.staff_names(company_id)
    show_table("Warehouses", [{"Code": w["code"], "Name": w["name"], "Address": w["address"] or "-",
                               "Manager": staff.get(w["manager_id"], "-"),
                               "Status": "Active" if w["is_active"] else "Inactive"} for w in warehouses], "warehouses")
    known = {w["name"].lower() for w in warehouses}
    missing = sorted({x["warehouse"] for x in lines} - {inv.UNASSIGNED})
    missing = [name for name in missing if name.lower() not in known]
    if missing:
        st.info("Used by products but not added here yet: " + ", ".join(missing))

    by_name = {w["name"]: w for w in warehouses}
    picked = st.selectbox("Add new or edit", ["➕ New warehouse"] + list(by_name), key="wh_pick")
    w = by_name.get(picked, {})
    key = w.get("warehouse_id", "new")
    col1, col2 = st.columns(2)
    name = col1.text_input("Warehouse name", w.get("name", ""), max_chars=100, key=f"wn_{key}").strip()
    code = col2.text_input("Warehouse code", w.get("code", ""), max_chars=20, key=f"wc_{key}").strip().upper()
    address = st.text_input("Address", w.get("address") or "", max_chars=300, key=f"wa_{key}").strip()
    ids = [None] + list(staff)
    manager = st.selectbox("Manager", ids, index=ids.index(w.get("manager_id")) if w.get("manager_id") in ids else 0,
                           format_func=lambda i: staff.get(i, "No manager"), key=f"wm_{key}")
    active = True
    if w:
        active = st.checkbox("Active", bool(w["is_active"]), key=f"wx_{key}")
    if not st.button("Save warehouse", type="primary"):
        return
    data = {"name": name, "code": code, "address": address, "manager_id": manager, "is_active": int(active)}
    busy = w and not active and (
        any(x["warehouse_id"] == key and x["stock"] for x in lines)
        or any(t["status"] == "Requested" and key in (t["from_id"], t["to_id"]) for t in transfers))
    if not (name and code) or name == inv.UNASSIGNED:
        st.warning("Enter the warehouse name and code.")
    elif busy:
        st.warning("Move the stock and answer pending transfers before deactivating this warehouse.")
    elif (inv.rename_warehouse(company_id, w, data) if w
          else inv.add_row("warehouses", {"company_id": company_id, **data})):
        done("Warehouse saved.")
    else:
        st.error("Could not save. The name or code may already be used.")


def locations(company_id, warehouses):
    names = {w["warehouse_id"]: w["name"] for w in warehouses}
    if not names:
        st.info("Add a warehouse first.")
        return
    rows = inv.get_locations(company_id)
    show_table("Storage locations", [{"Warehouse": names.get(r["warehouse_id"], "-"), "Rack": r["rack"],
                                      "Shelf": r["shelf"], "Storage note": r["note"] or ""} for r in rows],
               "locations")
    with st.expander("Add many racks and shelves at once"):
        where = st.selectbox("Warehouse", list(names), format_func=names.get, key="bulk_wh")
        left, right = st.columns(2)
        racks = left.number_input("Number of racks", 1, 200, 1)
        shelves = right.number_input("Shelves in each rack", 1, 50, 1)
        if st.button("Create racks and shelves"):
            added = sum(bool(inv.add_row("warehouse_locations", {
                "company_id": company_id, "warehouse_id": where, "rack": f"Rack {r}", "shelf": f"Shelf {n}"}))
                for r in range(1, racks + 1) for n in range(1, shelves + 1)
                if not any((x["warehouse_id"], x["rack"], x["shelf"]) == (where, f"Rack {r}", f"Shelf {n}")
                           for x in rows))
            done(f"{added} locations added.")
    col1, col2, col3 = st.columns(3)
    place = col1.selectbox("Warehouse", list(names), format_func=names.get, key="loc_wh")
    rack = col2.text_input("Rack", max_chars=50).strip()
    shelf = col3.text_input("Shelf", max_chars=50).strip()
    note = st.text_input("Storage location note", max_chars=200).strip()
    if st.button("Add location", disabled=not rack):
        if inv.add_row("warehouse_locations", {"company_id": company_id, "warehouse_id": place, "rack": rack,
                                               "shelf": shelf, "note": note}):
            done("Location added.")
        st.error("This rack and shelf already exist.")
    if rows:
        labels = {r["location_id"]: f"{names.get(r['warehouse_id'])} - {r['rack']} {r['shelf']}" for r in rows}
        old = st.selectbox("Remove a location", list(labels), index=None, format_func=labels.get)
        if old and st.button("Remove location"):
            inv.delete_row("warehouse_locations", "location_id", company_id, old)
            done("Location removed.")


def stock_row(x):
    return {"Warehouse": x["warehouse"], "Product": x["product"], "Unit": x["unit"], "Stock": x["stock"],
            "Damaged": x["damaged"], "Reserved": x["reserved"], "Available": x["available"]}


def stock(warehouses, lines):
    names = sorted({x["warehouse"] for x in lines} | {w["name"] for w in warehouses})
    place = st.selectbox("Show warehouse", ["All"] + names)
    search = st.text_input("Search product").strip().lower()
    shown = [x for x in lines if place in ("All", x["warehouse"]) and search in x["product"].lower()]
    if any(x["stock"] < 0 for x in shown):
        st.warning("A negative figure means more was sold than this warehouse held. Transfer stock back to it.")
    table = [stock_row(x) for x in shown]
    if not table:
        st.info("Nothing to show yet.")
        return
    order, _, _ = list_controls(pd.DataFrame(table), "stock", "warehouse_stock", "Warehouse-wise stock",
                                make_pdf=lambda frame: table_pdf("Warehouse-wise stock", frame.to_dict("records")))
    st.dataframe([table[i] for i in order], hide_index=True, use_container_width=True)


def transfer_tab(company_id, warehouses, lines, transfers):
    names = {w["warehouse_id"]: w["name"] for w in warehouses}
    st.markdown("##### Request a transfer")
    active = [w["warehouse_id"] for w in warehouses if w["is_active"]]
    sources = [x for x in lines if x["active"] and x["available"] > 0]
    if not (active and sources):
        st.info("Add a warehouse and stock first.")
    else:
        labels = {n: f"{x['product']} - {x['warehouse']} (available {x['available']:g} {x['unit']})"
                  for n, x in enumerate(sources)}
        source = sources[st.selectbox("Product and source", list(labels), format_func=labels.get)]
        col1, col2 = st.columns(2)
        target = col1.selectbox("To warehouse", [i for i in active if i != source["warehouse_id"]],
                                format_func=names.get)
        amount = col2.number_input("Quantity to transfer", min_value=0.0, format="%g")
        note = st.text_input("Transfer note", max_chars=300).strip()
        if st.button("Send request", type="primary", disabled=target is None or not amount):
            if amount > source["available"]:
                st.warning("The quantity is more than the available stock.")
            elif inv.add_row("stock_transfers", {"company_id": company_id, "product_id": source["product_id"],
                                                 "from_id": source["warehouse_id"], "to_id": target,
                                                 "quantity": amount, "note": note, "status": "Requested"}):
                done("Transfer requested. Approve it below to move the stock.")

    waiting = {t["transfer_id"]: t for t in transfers if t["status"] == "Requested"}
    if waiting and st.session_state["user"]["role"] == "Admin":
        st.markdown("##### Approve or reject")
        picked = st.selectbox("Request", list(waiting), format_func=lambda i: (
            f"#{i} {waiting[i]['product_name']}: {float(waiting[i]['quantity']):g} from "
            f"{names.get(waiting[i]['from_id'], inv.UNASSIGNED)} to {names.get(waiting[i]['to_id'])}"))
        col1, col2 = st.columns(2)
        if col1.button("✅ Approve"):
            finish(inv.decide_transfer(company_id, picked, True, date.today()))
        if col2.button("❌ Reject"):
            finish(inv.decide_transfer(company_id, picked, False, date.today()))

    st.markdown("##### Transfer history")
    show_table("Transfer history", [
        {"No": t["transfer_id"], "Date": str(t["created_at"])[:10], "Product": t["product_name"],
         "From": names.get(t["from_id"], inv.UNASSIGNED), "To": names.get(t["to_id"], "-"),
         "Quantity": float(t["quantity"]), "Status": t["status"], "Requested by": t["asked_by"] or "-",
         "Answered by": t["answered_by"] or "-"} for t in transfers], "transfers")


def holds(company_id, lines):
    rows = inv.get_holds(company_id)
    places = {(x["product_id"], x["warehouse_id"]): x["warehouse"] for x in lines}
    show_table("Damaged and reserved stock", [
        {"No": r["hold_id"], "Product": r["product_name"],
         "Warehouse": places.get((r["product_id"], r["warehouse_id"]), "-"), "Type": r["kind"],
         "Quantity": float(r["quantity"]), "Note": r["note"] or ""} for r in rows], "holds")
    st.caption("Held stock is left out of 'available' here, and cannot be sold until released.")
    sources = [x for x in lines if x["available"] > 0]
    if sources:
        labels = {n: f"{x['product']} - {x['warehouse']} (available {x['available']:g})" for n, x in enumerate(sources)}
        source = sources[st.selectbox("Product", list(labels), format_func=labels.get, key="hold_item")]
        col1, col2 = st.columns(2)
        kind = col1.selectbox("Mark as", ["Damaged", "Reserved"])
        amount = col2.number_input("Quantity to mark", min_value=0.0, format="%g")
        note = st.text_input("Reason", max_chars=300).strip()
        if st.button("Save", disabled=not (amount and note)):
            finish(inv.add_hold(company_id, source["product_id"], source["warehouse_id"], kind, amount, note))
    if rows:
        labels = {r["hold_id"]: f"#{r['hold_id']} {r['product_name']} {r['kind']}" for r in rows}
        old = st.selectbox("Release (make available again)", list(labels), index=None, format_func=labels.get)
        if old and st.button("Release"):
            inv.release_hold(company_id, old)
            done("Stock released.")


def movements(company_id):
    col1, col2 = st.columns(2)
    start = col1.date_input("From", date.today() - timedelta(days=30), key="mv_from")
    end = col2.date_input("To", date.today(), key="mv_to")
    rows = inv.get_movements(company_id, start, end)
    way = st.radio("Show", ["Received", "Dispatched", "All"], horizontal=True)
    rows = [r for r in rows if way == "All" or (r["Quantity"] > 0) == (way == "Received")]
    st.caption("Bills without a chosen warehouse are counted in the product's own warehouse.")
    show_table(f"Stock {way.lower()} {start} to {end}", rows, "movements")


def reports(lines):
    report = st.selectbox("Report", ["Stock valuation", "Inventory by warehouse", "Low stock by warehouse"])
    st.caption("Value is stock × the product's current purchase price.")
    if report == "Stock valuation":
        groups = {}
        for x in lines:
            g = groups.setdefault(x["warehouse"], {"Products": 0, "Stock value": 0.0, "Damaged value": 0.0})
            g["Products"] += 1
            g["Stock value"] += x["stock"] * x["rate"]
            g["Damaged value"] += x["damaged"] * x["rate"]
        table = [{"Warehouse": k, **{n: round(v, 2) for n, v in g.items()}} for k, g in sorted(groups.items())]
    elif report == "Inventory by warehouse":
        table = [{**stock_row(x), "Value": round(x["stock"] * x["rate"], 2)}
                 for x in sorted(lines, key=lambda x: (x["warehouse"], x["product"]))]
    else:
        table = [{**stock_row(x), "Minimum": x["minimum"]} for x in lines
                 if x["active"] and x["available"] <= x["minimum"]]
    show_table(report, table, "warehouse_report")