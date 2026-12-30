"""Dashboard charts, drawn with Matplotlib and Seaborn."""
import numpy as np
import seaborn as sns
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter
from scipy.interpolate import PchipInterpolator
import io
from datetime import date
from pathlib import Path
import pandas as pd
import streamlit as st
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table
from database.core_db import _fetch_all
from database.purchases_db import search_suppliers
from utils.ui import can

VIOLET, RED, GREY = "#6C4CF1", "#E5484D", "#6B7280"


def short(value):
    """74.5K, 3.4L, 1.2Cr"""
    sign, value = "-" if value < 0 else "", abs(value)
    for size, unit in ((1e7, "Cr"), (1e5, "L"), (1e3, "K")):
        if value >= size:
            return f"{sign}{value / size:.1f}".removesuffix(".0") + unit
    return f"{sign}{value:,.0f}"


def clean(ax):
    sns.despine(ax=ax, left=True, bottom=True)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: short(v)))
    ax.grid(axis="y", color="#E5E7EB", linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0, colors=GREY, labelsize=9)


def trend_chart(labels, series):
    """Smooth filled lines. series is {name: (values, colour)}."""
    figure = Figure(figsize=(8, 3.6), layout="constrained")
    ax = figure.subplots()
    x = np.arange(len(labels))
    smooth = np.linspace(0, len(labels) - 1, 300)
    for number, (name, (values, colour)) in enumerate(series.items()):
        line = PchipInterpolator(x, values)(smooth) if len(x) > 1 else values
        points = smooth if len(x) > 1 else x
        ax.plot(points, line, color=colour, linewidth=2, label=name)
        ax.fill_between(points, line, color=colour, alpha=0.08)
        ax.scatter(x, values, color=colour, s=30, zorder=3)
        if len(labels) <= 12:
            for position, value in zip(x, values):
                if value:
                    ax.annotate(short(value), (position, value), textcoords="offset points", color=colour,
                                xytext=(0, 7 if number == 0 else -13), ha="center", fontsize=8, fontweight="bold")
    step = max(1, len(labels) // 10)
    ax.set_xticks(x[::step], labels[::step])
    ax.margins(y=0.18)
    clean(ax)
    ax.legend(frameon=False, loc="upper right", ncols=len(series), fontsize=9)
    return figure


def bar_chart(labels, values, colour=VIOLET):
    figure = Figure(figsize=(5, 3.2), layout="constrained")
    ax = figure.subplots()
    sns.barplot(x=list(labels), y=list(values), color=colour, ax=ax, width=0.6)
    ax.bar_label(ax.containers[0], labels=[short(v) for v in values], fontsize=8, color=GREY, padding=2)
    ax.margins(y=0.15)
    clean(ax)
    if len(labels) > 4:
        ax.tick_params(axis="x", rotation=30)
    return figure


FILES = Path(__file__).resolve().parents[1] / "attachments"


def short_money(value):
    for size, mark in ((1e7, "Cr"), (1e5, "L"), (1e3, "K")):
        if abs(value) >= size:
            return f"₹{value / size:,.2f}{mark}"
    return f"₹{value:,.0f}"


def kpi_cards(items):
    for column, (label, value) in zip(st.columns(len(items)), items):
        column.metric(label, value, border=True)


def search_records(company_id, text):
    like = f"%{text}%"
    for page, find in (("Products", lambda: _fetch_all("""SELECT product_name, category, stock_quantity,
                            selling_price FROM products WHERE company_id=%s AND product_name LIKE %s LIMIT 20""",
                                                      (company_id, like))),
                       ("Suppliers", lambda: search_suppliers(company_id, text))):
        if can(page):
            rows = find()
            st.write(f"**{page}: {len(rows)} found**")
            if rows:
                st.dataframe(pd.DataFrame(rows), hide_index=True)


# One look for tabs and buttons on every page; colors follow .streamlit/config.toml
STYLE = """<style>
.stTabs [role="tablist"] {background:#FFFFFF; border:1px solid #DDE4EF; border-radius:10px; padding:4px; gap:4px;
                         flex-wrap:wrap;}
.stTabs [role="tab"] {height:36px; padding:0 14px; border-radius:7px;}
.stTabs [role="tab"][aria-selected="true"] {background:#2F6FED;}
.stTabs [role="tab"][aria-selected="true"] p {color:#FFFFFF; font-weight:600;}
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] {display:none;}
.stButton button, .stDownloadButton button {min-height:40px; font-weight:600;}
</style>"""


def header(company_id, title, subtitle):
    """Page title, search box and notification bell. subtitle is no longer shown, to keep pages clean."""
    st.html(STYLE)
    left, right, bell = st.columns([6, 3, 1], vertical_alignment="bottom")
    if st.session_state["user"]["role"] == "Admin":
        bell.button("🔔", key="bell", help="Notifications", on_click=st.session_state.__setitem__,
                    args=("menu", "🔔 Notifications"))
    left.title(title, anchor=False)
    text = right.text_input("Search", placeholder="Search products or suppliers",
                            label_visibility="collapsed", key="global_search").strip()
    if text:
        search_records(company_id, text)


def statement_pdf(title, table):
    out, style = io.BytesIO(), getSampleStyleSheet()
    data = [list(table.columns)] + table.astype(str).values.tolist()
    safe = title.replace("&", "&amp;").replace("<", "&lt;")
    SimpleDocTemplate(out).build([Paragraph(safe, style["Title"]),
                                  Table(data, repeatRows=1, style=[("GRID", (0, 0), (-1, -1), 0.5, "grey")])])
    return out.getvalue()


def ledger(name, rows, key):
    start = st.date_input("From", date(date.today().year, 1, 1), key=f"{key}_from")
    end = st.date_input("To", date.today(), key=f"{key}_to")
    rows = rows.sort_values("day", kind="stable")
    opening = rows[rows.day < start].amount.sum()
    shown = rows[(rows.day >= start) & (rows.day <= end)][["day", "type", "bill", "amount"]].copy()
    shown["balance"] = (opening + shown.amount.cumsum()).round(2)
    closing = opening + shown.amount.sum()
    st.caption(f"Opening balance {opening:,.2f} · Closing balance {closing:,.2f}")
    st.dataframe(shown, hide_index=True)
    title = f"{name}: {start} to {end}, opening {opening:,.2f}, closing {closing:,.2f}"
    st.download_button("Statement PDF", statement_pdf(title, shown), "statement.pdf", key=f"{key}_pdf")


def attachments(company_id, group, party_id, allowed):
    folder = FILES / str(company_id) / group / str(party_id)
    if allowed:
        upload = st.file_uploader("Add a document", ["pdf", "png", "jpg", "jpeg"], key=f"{group}_up")
        if upload and st.button("Save document", key=f"{group}_save"):
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / Path(upload.name).name
            if target.exists():
                st.error("A file with this name is already saved.")
            else:
                target.write_bytes(upload.getvalue())
                st.success("Saved.")
    for path in sorted(folder.glob("*")):
        st.download_button(path.name, path.read_bytes(), path.name, key=f"{group}_{party_id}_{path.name}")