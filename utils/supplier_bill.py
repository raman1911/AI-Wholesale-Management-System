"""Our own copy of a supplier's bill, with prices and payment."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def supplier_bill_pdf(company, bill, items):
    styles = getSampleStyleSheet()
    text = lambda value, style="Normal": Paragraph(escape(str(value)), styles[style])

    story = [text(company.get("company_name") or "", "Title"), text("Purchase Bill", "Heading2"),
             text(f"Supplier: {bill['company_name']}"),
             text(f"Supplier Bill No: {bill['bill_number']}    Date: {bill['bill_date']}"),
             Spacer(1, 10)]

    # "Rs." because the built-in PDF font cannot print the rupee sign
    rows = [["#", "Item", "Quantity", "Price (Rs.)", "Amount (Rs.)"]]
    for number, item in enumerate(items, start=1):
        rows.append([number, text(item["product_name"] or "-"), item["quantity"],
                     f"{float(item['purchase_price']):,.2f}", f"{float(item['total_amount']):,.2f}"])
    for label, field in (("Total", "total"), ("Paid", "paid"), ("To pay", "left")):
        rows.append(["", label, "", "", f"{bill[field]:,.2f}"])

    table = Table(rows, colWidths=[12 * mm, 78 * mm, 22 * mm, 30 * mm, 35 * mm], repeatRows=1)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                               ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("FONTNAME", (0, -3), (-1, -1), "Helvetica-Bold"),
                               ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story.append(table)

    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4).build(story)
    return buffer.getvalue()