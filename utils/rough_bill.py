"""The order slip sent to a supplier. Prices and amounts appear only when rates were typed on the order."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from utils.invoice import header


def rough_no(order_id):
    """The order number shown to the user, like ORD-0001."""
    return f"ORD-{order_id:04d}"


def order_totals(order, items):
    """[(label, amount)] from the typed rates. Empty when no rate was typed."""
    priced = [i for i in items if i.get("rate") is not None]
    if not priced:
        return []
    total = round(sum(round(float(i["quantity"]) * float(i["rate"]), 2) for i in priced), 2)
    discount = round(total * float(order.get("discount_percent") or 0) / 100, 2)
    percent = float(order.get("gst_percent") or 0)
    gst = round((total - discount) * percent / 100, 2)
    delivery = float(order.get("delivery") or 0)
    rows = [("Items", total), ("Discount", -discount), (f"GST {percent:g}%", gst), ("Delivery charges", delivery)]
    return [r for r in rows if r[1]] + [("Order total", round(total - discount + gst + delivery, 2))]


def rough_bill_pdf(company, order, items):
    styles = getSampleStyleSheet()
    text = lambda value: Paragraph(escape(str(value)), styles["Normal"])

    story = header(company) + [text(f"Order No: {rough_no(order['order_id'])}"),
                               text(f"Date: {order['order_date']}"),
                               text(f"Company Name: {order['company_name']}"),
                               text(f"Expected delivery: {order.get('expected_date') or '-'}"), Spacer(1, 10)]
    money = order_totals(order, items)
    rows = [["Sr No", "Item", "Quantity"] + (["Rate (Rs.)", "Amount (Rs.)"] if money else [])]
    for n, i in enumerate(items, start=1):
        row = [n, text(i["product_name"]), i["quantity"]]
        if money:
            rate = i.get("rate")
            row += ["-", "-"] if rate is None else [f"{float(rate):,.2f}",
                                                    f"{float(rate) * float(i['quantity']):,.2f}"]
        rows.append(row)
    rows += [["", "", "", name, f"{value:,.2f}"] for name, value in money]
    widths = [15, 77, 22, 30, 32] if money else [18, 122, 36]
    table = Table(rows, colWidths=[w * mm for w in widths], repeatRows=1)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                               ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story += [table, text(f"No. of items: {len(items)}")]
    if any(i.get("rate") is None for i in items) and money:
        story.append(text("Items without a rate are not counted in the total."))

    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=17 * mm, rightMargin=17 * mm).build(story)
    return buffer.getvalue()


def rough_bill_text(company, order, items):
    """The same order as a short message, for WhatsApp."""
    lines = [f"Order from {company.get('company_name') or ''}", f"Order No: {rough_no(order['order_id'])}",
             f"Date: {order['order_date']}", f"Company Name: {order['company_name']}", ""]
    for n, i in enumerate(items, start=1):
        rate = i.get("rate")
        price = "" if rate is None else f" @ Rs.{float(rate):,.2f}"
        lines.append(f"{n}. {i['product_name']} - {i['quantity']}{price}")
    lines += [f"{name}: Rs.{value:,.2f}" for name, value in order_totals(order, items)]
    return "\n".join(lines)