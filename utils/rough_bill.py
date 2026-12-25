"""The rough bill that is sent to a supplier. It never shows prices or amounts."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def rough_no(order_id):
    """The rough bill number shown to the user, like RB-0001."""
    return f"RB-{order_id:04d}"


def rough_bill_pdf(company, order, items):
    styles = getSampleStyleSheet()
    text = lambda value, style="Normal": Paragraph(escape(str(value)), styles[style])

    story = [text(company.get("company_name") or "", "Title")]
    address = ", ".join(str(company[f]) for f in ("address", "city", "state", "pincode") if company.get(f))
    if address:
        story.append(text(address))
    if company.get("phone"):
        story.append(text(f"Phone: {company['phone']}"))

    story += [Spacer(1, 10), text("Order Slip (Rough Bill)", "Heading2"),
              text(f"Supplier: {order['company_name']}"),
              text(f"Rough Bill No: {rough_no(order['order_id'])}    Date: {order['order_date']}"),
              Spacer(1, 10)]

    rows = [["#", "Item", "Quantity", "Unit"]]
    for number, item in enumerate(items, start=1):
        rows.append([number, text(item["product_name"]), item["quantity"], item["unit"] or "-"])

    table = Table(rows, colWidths=[12 * mm, 108 * mm, 30 * mm, 30 * mm], repeatRows=1)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                               ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story.append(table)

    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4).build(story)
    return buffer.getvalue()


def rough_bill_text(company, order, items):
    """The same order as a short message, for WhatsApp."""
    lines = [f"Order from {company.get('company_name') or ''}",
             f"To: {order['company_name']}",
             f"Rough Bill No: {rough_no(order['order_id'])}  Date: {order['order_date']}", ""]
    for number, item in enumerate(items, start=1):
        lines.append(f"{number}. {item['product_name']} - {item['quantity']} {item['unit'] or ''}".rstrip())
    return "\n".join(lines)