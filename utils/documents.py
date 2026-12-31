"""documents: exports, invoice, sales_invoice, supplier_bill, rough_bill in one file."""
import os
import pandas as pd
import streamlit as st
import tempfile
from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.lib.units import mm


# ========== exports ==========
# Download any table as CSV, Excel or PDF, and print it where that is possible.

def _safe(value):
    """Stops typed text such as =HYPERLINK(...) from running as a formula in a spreadsheet."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r") and value != "-":
        return "'" + value
    return value


def to_csv(frame):
    return frame.map(_safe).to_csv(index=False).encode("utf-8-sig")


@st.cache_data(max_entries=30, show_spinner=False)
def to_excel(sheets):
    """sheets is {sheet name: DataFrame}."""
    out = BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        for name, frame in sheets.items():
            title = "".join(c for c in name if c not in "[]:*?/\\")[:31] or "Sheet"
            frame.map(_safe).to_excel(writer, sheet_name=title, index=False)
            for column in writer.sheets[title].columns:
                width = max(len(str(cell.value or "")) for cell in column)
                writer.sheets[title].column_dimensions[column[0].column_letter].width = min(width + 2, 45)
    return out.getvalue()


@st.cache_data(max_entries=30, show_spinner=False)
def to_pdf(title, frame):
    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("cell", fontSize=8, leading=10)
    text = lambda v: Paragraph(escape(str("" if pd.isna(v) else v).replace("₹", "Rs. ")), small)
    rows = [[text(c) for c in frame.columns]] + [[text(v) for v in row] for row in frame.itertuples(index=False)]
    table = Table(rows, repeatRows=1, colWidths=[780 / max(len(frame.columns), 1)] * len(frame.columns))
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8E5FD")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    out = BytesIO()
    SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=30, rightMargin=30).build(
        [Paragraph(escape(title.replace("₹", "Rs. ")), styles["Title"]), table])
    return out.getvalue()


def print_button(pdf, key, place=st):
    """Sends the PDF to the default printer. Only possible when the app runs on your own Windows computer."""
    if os.name != "nt":
        return
    if place.button("🖨️ Print", key=f"print_{key}"):
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as file:
                file.write(pdf)
            os.startfile(file.name, "print")
            st.success("Sent to the default printer.")
        except OSError:
            st.error("This computer's PDF app cannot print directly. Download the PDF and print it.")


def download_row(frame, name, title, key, make_pdf=None):
    """CSV, Excel and PDF buttons (and Print on Windows) under a table."""
    if frame.empty:
        return
    pdf = make_pdf(frame) if make_pdf else to_pdf(title, frame)
    a, b, c, d = st.columns(4)
    a.download_button("⬇️ CSV", to_csv(frame), f"{name}.csv", "text/csv", key=f"csv_{key}", on_click="ignore")
    b.download_button("⬇️ Excel", to_excel({name: frame}), f"{name}.xlsx", key=f"xlsx_{key}", on_click="ignore",
                      mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    c.download_button("⬇️ PDF", pdf, f"{name}.pdf", "application/pdf", key=f"pdf_{key}", on_click="ignore")
    print_button(pdf, key, d)


# ========== invoice ==========
# One professional layout for bills, on screen and in PDF.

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


# ========== sales_invoice ==========

def sales_invoice_pdf(company, bill, items):
    details = [("Bill No", bill["bill_number"]), ("Date", bill["sale_date"]),
               ("Customer Name", bill["customer_name"]), ("Mobile No", bill["customer_phone"]),
               ("Shop", bill.get("shop_name")), ("Address", bill.get("address")), ("GSTIN", bill.get("gstin"))]
    return invoice_pdf(company, "Invoice", details, items, "selling_price", bill)


# ========== supplier_bill ==========

def supplier_bill_pdf(company, bill, items, payments=None):
    details = [("Bill No", bill["bill_number"]), ("Date", bill["bill_date"]), ("Company Name", bill["company_name"])]
    return invoice_pdf(company, "Purchase Bill", details, items, "purchase_price", bill, payments)


# ========== rough_bill ==========
# The order slip sent to a supplier. Prices and amounts appear only when rates were typed on the order.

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
    return [r for r in rows if r[1]] + [("Expected bill amount", round(total - discount + gst + delivery, 2))]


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