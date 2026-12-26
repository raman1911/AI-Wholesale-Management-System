"""The order slip sent to a supplier. It never shows prices or amounts."""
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


def rough_bill_pdf(company, order, items):
    styles = getSampleStyleSheet()
    text = lambda value: Paragraph(escape(str(value)), styles["Normal"])

    story = header(company) + [text(f"Order No: {rough_no(order['order_id'])}"),
                               text(f"Date: {order['order_date']}"),
                               text(f"Company Name: {order['company_name']}"), Spacer(1, 10)]
    rows = [["Sr No", "Item", "Quantity"]]
    rows += [[n, text(i["product_name"]), i["quantity"]] for n, i in enumerate(items, start=1)]
    table = Table(rows, colWidths=[18 * mm, 122 * mm, 36 * mm], repeatRows=1)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                               ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story += [table, text(f"No. of items: {len(items)}")]

    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=17 * mm, rightMargin=17 * mm).build(story)
    return buffer.getvalue()


def rough_bill_text(company, order, items):
    """The same order as a short message, for WhatsApp."""
    lines = [f"Order from {company.get('company_name') or ''}", f"Order No: {rough_no(order['order_id'])}",
             f"Date: {order['order_date']}", f"Company Name: {order['company_name']}", ""]
    lines += [f"{n}. {i['product_name']} - {i['quantity']}" for n, i in enumerate(items, start=1)]
    return "\n".join(lines)