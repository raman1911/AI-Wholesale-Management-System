"""Download any table as CSV, Excel or PDF, and print it where that is possible."""
import os
import tempfile
from io import BytesIO
from xml.sax.saxutils import escape

import pandas as pd
import streamlit as st
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle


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