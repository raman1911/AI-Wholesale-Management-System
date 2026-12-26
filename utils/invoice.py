"""One professional layout for bills, on screen and in PDF."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

BLUE, PALE = colors.HexColor("#1F3A5F"), colors.HexColor("#EEF2F7")


def totals(bill):
    """(label, amount) rows under the items. Zero rows are left out."""
    rows = [("Delivery charges", bill.get("delivery")), ("GST", bill.get("gst")),
            ("Discount", -(bill.get("discount") or 0))]
    rows = [(n, v) for n, v in rows if v] + [("Total Bill", bill["total"])]
    if bill["paid"]:
        rows.append(("Amount paid", bill["paid"]))
    if bill["left"] > 0:
        rows.append(("Amount pending", bill["left"]))
    return rows


def screen_rows(items, price_field, bill):
    rows = [{"Sr No": str(n), "Items": i["product_name"], "Quantity": str(i["quantity"]),
             "Price": f"{float(i[price_field]):,.2f}", "Amount": f"{float(i['total_amount']):,.2f}"} for n, i in enumerate(items, start=1)]
    return rows + [{"Sr No": "", "Items": "", "Quantity": "", "Price": n, "Amount": f"{v:,.2f}"} for n, v in totals(bill)]


def header(company):
    """Company name and address in the centre, GSTIN and phone on the left."""
    base = getSampleStyleSheet()["Normal"]

    def line(value, size, centre=False, bold=False):
        style = ParagraphStyle("head", parent=base, fontSize=size, leading=size * 1.35, alignment=1 if centre else 0,
                               fontName="Helvetica-Bold" if bold else "Helvetica", textColor=BLUE if bold else colors.black)
        return Paragraph(escape(str(value)), style)

    address = ", ".join(str(company[f]) for f in ("address", "city", "state", "pincode") if company.get(f))
    story = [line(company.get("company_name") or "", 22, True, True)]
    if address:
        story.append(line(address, 12, True))
    story.append(Spacer(1, 6))
    if company.get("gst_number"):
        story.append(line(f"GSTIN: {company['gst_number']}", 10))
    if company.get("phone"):
        story.append(line(f"Phone: {company['phone']}", 9))
    return story + [HRFlowable(width="100%", color=BLUE, thickness=1.2, spaceBefore=4, spaceAfter=6)]


def invoice_pdf(company, title, details, items, price_field, bill, payments=None):
    styles = getSampleStyleSheet()
    text = lambda value, style="Normal": Paragraph(escape(str(value)), styles[style])
    grid = [("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.lightgrey), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("BACKGROUND", (0, 0), (-1, 0), BLUE), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]

    story = header(company)
    story += [Spacer(1, 8), text(title, "Heading2")]
    story += [text(f"{name}: {value}") for name, value in details if value]
    story.append(Spacer(1, 10))

    rows = [["Sr No", "Item", "Quantity", "Price (Rs.)", "Amount (Rs.)"]]
    rows += [[n, text(i["product_name"] or "-"), i["quantity"], f"{float(i[price_field]):,.2f}",
              f"{float(i['total_amount']):,.2f}"] for n, i in enumerate(items, start=1)]
    start = len(rows)
    rows += [["", "", "", name, f"{value:,.2f}"] for name, value in totals(bill)]
    bold = start + [n for n, _ in totals(bill)].index("Total Bill")
    table = Table(rows, colWidths=[16 * mm, 68 * mm, 22 * mm, 34 * mm, 36 * mm], repeatRows=1)
    table.setStyle(TableStyle(grid + [("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                                      ("BACKGROUND", (3, bold), (-1, bold), PALE),
                                      ("FONTNAME", (3, bold), (-1, bold), "Helvetica-Bold")]))
    story.append(table)
    story.append(text(f"No. of items: {len(items)}"))

    if payments:
        paid = [["Sr No", "Amount (Rs.)", "Mode", "Date"]] + [
            [n, f"{float(p['amount']):,.2f}", p.get("mode") or "-", str(p["paid_date"])] for n, p in enumerate(payments, start=1)]
        table = Table(paid, colWidths=[16 * mm, 46 * mm, 54 * mm, 60 * mm])
        table.setStyle(TableStyle(grid))
        story += [Spacer(1, 14), text("Payments", "Heading3"), table]

    story += [Spacer(1, 24), text("Thank you for your business.")]
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=17 * mm, rightMargin=17 * mm).build(story)
    return buffer.getvalue()