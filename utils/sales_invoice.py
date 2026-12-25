"""The invoice given to a customer."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def sales_invoice_pdf(company, bill, items, payments):
    styles = getSampleStyleSheet()
    text = lambda value, style="Normal": Paragraph(escape(str(value)), styles[style])

    story = [text(company.get("company_name") or "", "Title")]
    details = [("", ", ".join(str(company[f]) for f in ("address", "city", "state", "pincode") if company.get(f))),
               ("Phone: ", company.get("phone")), ("GSTIN: ", company.get("gst_number"))]
    story += [text(label + str(value)) for label, value in details if value]
    story += [Spacer(1, 8), text("Invoice", "Heading2")]

    details = [("Bill No: ", bill["bill_number"]), ("Date: ", bill["sale_date"]),
               ("Customer: ", bill["customer_name"]), ("Shop / Business: ", bill["shop_name"]),
               ("Mobile: ", bill["customer_phone"]), ("Address: ", bill["address"]), ("GSTIN: ", bill["gstin"])]
    story += [text(label + str(value)) for label, value in details if value]
    story.append(Spacer(1, 10))

    rows = [["#", "Item", "Quantity", "Price (Rs.)", "Amount (Rs.)"]]
    for number, item in enumerate(items, start=1):
        rows.append([number, text(item["product_name"] or "-"), f"{item['quantity']} {item['unit'] or ''}",
                     f"{float(item['selling_price']):,.2f}", f"{float(item['total_amount']):,.2f}"])
    for label, field in (("Total", "total"), ("Paid", "paid"), ("Pending", "left")):
        rows.append(["", label, "", "", f"{bill[field]:,.2f}"])

    table = Table(rows, colWidths=[12 * mm, 78 * mm, 25 * mm, 28 * mm, 34 * mm], repeatRows=1)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                               ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("ALIGN", (2, 0), (-1, -1), "RIGHT")]))
    story.append(table)
    for p in payments:
        story.append(text(f"Paid Rs. {float(p['amount']):,.2f} by {p['mode']} on {p['paid_date']}"))

    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4).build(story)
    return buffer.getvalue()