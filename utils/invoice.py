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
            ("Discount", -(bill.get("discount") or 0)),
            ("Returned", -(bill.get("returned") or 0))]
    rows = [(n, v) for n, v in rows if v] + [("Total Bill", bill["total"])]
    if bill["paid"]:
        rows.append(("Amount paid", bill["paid"]))
    if bill["left"] > 0:
        rows.append(("Amount pending", bill["left"]))
    return rows


def has_tax(items):
    """Sale lines carry HSN and GST. Purchase lines and old bills do not."""
    return any(i.get("hsn_code") or i.get("gst_rate") is not None for i in items)


def rate_text(item):
    if item.get("gst_rate") is None:
        return "-"
    return f"{float(item['gst_rate']):g}%" + (" incl." if item.get("tax_inclusive") else "")


def item_text(item):
    name = item["product_name"] or "-"
    return f"{name} (S/N: {', '.join(item['serials'])})" if item.get("serials") else name


def gst_summary(items):
    """[(HSN, rate, taxable value, GST)] for the taxed lines."""
    groups = {}
    for i in items:
        if i.get("gst_rate") is None:
            continue
        key = (i.get("hsn_code") or "-", float(i["gst_rate"]))
        taxable, gst = groups.get(key, (0.0, 0.0))
        groups[key] = (taxable + float(i["taxable_amount"]), gst + float(i["gst_amount"]))
    return [(hsn, rate, *values) for (hsn, rate), values in sorted(groups.items())]


def screen_rows(items, price_field, bill):
    taxed = has_tax(items)
    rows = []
    for n, i in enumerate(items, start=1):
        row = {"Sr No": str(n), "Items": item_text(i), "Quantity": str(i["quantity"]),
               "Price": f"{float(i[price_field]):,.2f}", "Amount": f"{float(i['total_amount']):,.2f}"}
        if taxed:
            row.update({"HSN": i.get("hsn_code") or "-", "GST": rate_text(i)})
        rows.append(row)
    blank = {"Sr No": "", "Items": "", "Quantity": "", **({"HSN": "", "GST": ""} if taxed else {})}
    order = ["Sr No", "Items", *(["HSN"] if taxed else []), "Quantity", "Price", *(["GST"] if taxed else []), "Amount"]
    rows += [{**blank, "Price": n, "Amount": f"{v:,.2f}"} for n, v in totals(bill)]
    return [{name: row[name] for name in order} for row in rows]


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

    taxed = has_tax(items)
    rows = [["Sr No", "Item", *(["HSN"] if taxed else []), "Quantity", "Price (Rs.)",
             *(["GST"] if taxed else []), "Amount (Rs.)"]]
    for n, i in enumerate(items, start=1):
        rows.append([n, text(item_text(i)), *([text(i.get("hsn_code") or "-")] if taxed else []), i["quantity"],
                     f"{float(i[price_field]):,.2f}", *([rate_text(i)] if taxed else []),
                     f"{float(i['total_amount']):,.2f}"])
    start = len(rows)
    label_at = len(rows[0]) - 2                  # the column just before the amount
    first = 3 if taxed else label_at             # labels may stretch over the columns before it
    spans = []
    for name, value in totals(bill):
        row = [""] * len(rows[0])
        row[first], row[-1] = name, f"{value:,.2f}"
        spans.append(("SPAN", (first, len(rows)), (label_at, len(rows))))
        rows.append(row)
    bold = start + [n for n, _ in totals(bill)].index("Total Bill")
    widths = [12, 54, 22, 18, 26, 18, 26] if taxed else [16, 68, 22, 34, 36]
    table = Table(rows, colWidths=[w * mm for w in widths], repeatRows=1)
    table.setStyle(TableStyle(grid + spans + [("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                                              ("BACKGROUND", (first, bold), (-1, bold), PALE),
                                              ("FONTNAME", (first, bold), (-1, bold), "Helvetica-Bold")]))
    story.append(table)
    story.append(text(f"No. of items: {len(items)}"))

    summary = gst_summary(items)
    if summary:
        tax = [["HSN", "GST %", "Taxable value (Rs.)", "GST (Rs.)"]] + [
            [hsn, f"{rate:g}", f"{taxable:,.2f}", f"{gst:,.2f}"] for hsn, rate, taxable, gst in summary]
        table = Table(tax, colWidths=[46 * mm, 30 * mm, 54 * mm, 46 * mm], repeatRows=1)
        table.setStyle(TableStyle(grid + [("ALIGN", (1, 0), (-1, -1), "RIGHT")]))
        story += [Spacer(1, 14), text("GST summary", "Heading3"), table]
        if any(i.get("tax_inclusive") and i.get("gst_rate") for i in items):
            story.append(text("GST marked incl. is already part of the price, so it is not added again."))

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