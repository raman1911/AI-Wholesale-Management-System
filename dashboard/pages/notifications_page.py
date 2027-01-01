"""Notifications: what other users did, what waits for approval, and alerts. Only unread ones are listed."""
from datetime import date

import streamlit as st

from database import hr_db as hr
from database import products_db as inv
from database import purchases_db as pur
from database import reports_db as db
from utils.dashboard_charts import header, kpi_cards

SHOWN = 20      # rows drawn in one tab
ICONS = {"Critical": "🔴", "Warning": "🟠", "Info": "🔵"}


def decide(company_id, kind, number, approve):
    if kind == "transfer":
        saved, message = inv.decide_transfer(company_id, number, approve, date.today())
    elif kind in ("order", "return"):      # rejecting cancels the slip
        yes, no = (pur.approve_order, pur.cancel_order) if kind == "order" else (pur.approve_slip, pur.cancel_slip)
        saved = bool((yes if approve else no)(company_id, number))
        name = "Order slip" if kind == "order" else "Return slip"
        message = (f"{name} {'approved' if approve else 'rejected and cancelled'}." if saved
                   else "Could not save the decision. It may already be answered.")
    else:
        saved = hr.decide_leave(company_id, number, approve, None)
        message = (f"Leave {'approved' if approve else 'rejected'}." if saved
                   else "Could not save the decision. It may already be answered.")
    st.session_state["decision"] = (saved, message)


def unread_list(company_id, me, items, tab, empty):
    if not items:
        st.success(empty, icon="✅")
        return
    left, right = st.columns([4, 1], vertical_alignment="center")
    left.caption(f"{len(items)} unread" + (f" · showing {SHOWN}" if len(items) > SHOWN else ""))
    right.button("Mark all as read", key=f"all_{tab}", on_click=db.mark,
                 args=(company_id, me, [x["key"] for x in items]), width="stretch")
    for item in items[:SHOWN]:
        with st.container(border=True):
            text, button = st.columns([5, 1], vertical_alignment="center")
            text.markdown(f"{ICONS[item['Priority']]} **{item['Category']}**")
            text.text(item["Message"])
            by = f"By {item['By']} · " if item.get("By") else ""
            text.caption(f"{by}{item['Date']}")
            if item.get("ask"):      # waiting for the owner's answer
                for label, approve in (("✅ Approve", True), ("❌ Reject", False)):
                    button.button(label, key=f"{'yes' if approve else 'no'}_{item['key']}", on_click=decide,
                                  args=(company_id, *item["ask"], approve), width="stretch")
            if item.get("ask", ("",))[0] != "leave":    # stays until it is approved or rejected
                button.button("✓ Mark as read", key=f"read_{tab}_{item['key']}", on_click=db.mark,
                              args=(company_id, me, [item["key"]]), width="stretch")


def notifications_page(company_id):
    header(company_id, "Notifications", "")
    if "decision" in st.session_state:
        saved, message = st.session_state.pop("decision")
        (st.warning if inv.NO_RACK in message else st.success if saved else st.error)(message)
    user = st.session_state["user"]
    me, admin = user["user_id"], user["role"] == "Admin"
    read = db.read_keys(company_id, me)
    alerts = db.alerts(company_id, admin)
    activity, approvals = [], []
    if admin:       # other users' work and approvals are for the owner
        activity = db.activity(company_id, me)
        transfers = [t for t in inv.get_transfers(company_id) if t["status"] == "Requested"]
        approvals = [{"key": f"approve:transfer:{t['transfer_id']}", "Category": "Stock transfer",
                      "Priority": "Warning", "By": t["asked_by"], "Date": str(t["created_at"])[:16],
                      "ask": ("transfer", t["transfer_id"]),
                      "Message": f"TRF{t['transfer_id']:03d}: {float(t['quantity']):g} x {t['product_name']}"}
                     for t in transfers]
        places = {w["warehouse_id"]: w["name"] for w in inv.get_warehouses(company_id)}
        for item, t in zip(approvals, transfers):
            item["Message"] += (f", {places.get(t['from_id'], inv.UNASSIGNED)} → "
                                f"{places.get(t['to_id'], inv.UNASSIGNED)}")
        approvals += [{"key": f"leave:{r['leave_id']}", "Category": "Leave request", "Priority": "Warning",
                       "By": r["name"], "Date": str(r["from_date"]), "ask": ("leave", r["leave_id"]),
                       "Message": f"{r['leave_type']} leave, {r['from_date']} to {r['to_date']} "
                                  f"({r['days']} day(s)). {r['reason'] or ''}"}
                      for r in hr.leaves(company_id) if r["status"] == "Pending"]
        approvals += [{"key": f"approve:order:{o['order_id']}", "Category": "Order slip", "Priority": "Warning",
                       "By": o["asked_by"], "Date": str(o["order_date"]), "ask": ("order", o["order_id"]),
                       "Message": f"Order slip {o['order_id']} for {o['company_name']}"}
                      for o in pur.unapproved_orders(company_id)]
        approvals += [{"key": f"approve:return:{r['slip_id']}", "Category": "Return slip", "Priority": "Warning",
                       "By": None, "Date": str(r["slip_date"]), "ask": ("return", r["slip_id"]),
                       "Message": f"Return slip {r['slip_id']} for {r['company_name']}, bill {r['bill_number']}"}
                      for r in pur.get_slips(company_id) if r["status"] == "Approval"]
        # these are already listed under Activity or Approvals
        alerts = [a for a in alerts if not a["key"].startswith(("leave:", "goods:", "order:", "paid:", "return:"))]
    waiting = len(approvals)
    alerts = sorted((a for a in alerts if a["key"] not in read), key=lambda a: list(ICONS).index(a["Priority"]))
    activity = [a for a in activity if a["key"] not in read]
    approvals = [a for a in approvals if a["key"] not in read or a["ask"][0] == "leave"]
    critical = sum(a["Priority"] == "Critical" for a in alerts)

    if not admin:
        kpi_cards([("Unread alerts", len(alerts)), ("Critical", critical)])
        unread_list(company_id, me, alerts, "alerts", "No unread alerts.")
        return
    kpi_cards([("Unread activity", len(activity)), ("Pending approvals", waiting),
               ("Unread alerts", len(alerts)), ("Critical", critical)])
    first, second, third = st.tabs(["🧾 Activity", "✅ Approvals", "⚠️ Alerts"])
    with first:
        unread_list(company_id, me, activity, "activity", "No new activity from other users.")
    with second:
        unread_list(company_id, me, approvals, "approvals", "No unread approval requests.")
    with third:
        unread_list(company_id, me, alerts, "alerts", "No unread alerts.")