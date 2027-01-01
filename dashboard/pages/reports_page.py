"""Reports: one business overview and one tab for each report, laid out like the other list pages."""
import csv
from datetime import date
from io import StringIO

import pandas as pd
import seaborn as sns
import streamlit as st
from matplotlib.figure import Figure

from dashboard.pages.warehouse_page import export_row
from database import get_products
from database.billing_db import get_returns
from database.finance_db import get_expenses
from database.purchases_db import get_bills
from database.reports_db import get_report_pdf, get_sale_lines, list_reports, save_report
from database.sales_db import get_sale_bills
from database.users_db import get_company_details
from utils.dashboard_charts import GREY, VIOLET, bar_chart, kpi_cards, short, short_money, top_bar
from utils.documents import print_button, to_excel
from utils.reports import (build_report, employee_table, profit_and_loss, report_pdf, returns_table,
                           summary_rows)
from utils.rules import active, label
from utils.ui import section

SEARCH_ROW = [3, 1.3, 1.3, 1]     # search, From, To, Filters: as on the Capital page


# ---------- parts used by every tab (the Home page uses table() too) ----------
def table(rows, money=()):
    """Bold headings and one line for each row."""
    if not rows:
        st.info("Nothing to show.")
        return
    widths = [0.6 if title == "No" else 1.4 for title in rows[0]]
    for cell, title in zip(st.columns(widths), rows[0]):
        cell.markdown(f"**{title}**")
    for row in rows:
        for cell, (title, value) in zip(st.columns(widths), row.items()):
            cell.write(f"₹{value:,.2f}" if title in money else str(value))


def controls(key, dated=True):
    """Search, From, To and the Filters button. Returns (search text, from, to, filters)."""
    if not dated:
        left, right = st.columns([4, 1], vertical_alignment="bottom")
        term = left.text_input("🔍 Search", key=f"{key}_find")
        return term.strip().casefold(), None, None, right.popover("Filters", width="stretch")
    one, two, three, four = st.columns(SEARCH_ROW, vertical_alignment="bottom")
    term = one.text_input("🔍 Search", key=f"{key}_find")
    start = two.date_input("From", date.today().replace(day=1), key=f"{key}_from")
    end = three.date_input("To", date.today(), key=f"{key}_to")
    if start > end:
        st.warning("'From' is after 'To', so nothing can be shown.")
    return term.strip().casefold(), start, end, four.popover("Filters", width="stretch")


def listing(rows, key, name, title, term, filters, money=(), choose=()):
    """Filters, sorts, numbers and shows the rows, with CSV, Excel, PDF and Print below."""
    with filters:
        for column in choose:
            options = ["All"] + sorted({str(r[column]) for r in rows})
            wanted = st.selectbox(column, options, key=f"{key}_{column}")
            if wanted != "All":
                rows = [r for r in rows if str(r[column]) == wanted]
        columns = list(rows[0]) if rows else ["-"]
        by = st.selectbox("Sort by", columns, key=f"{key}_sort")
        order = st.selectbox("Order", ["Descending", "Ascending"], key=f"{key}_order")
    rows = [r for r in rows if term in " ".join(str(v) for v in r.values()).casefold()]
    if not rows:
        st.info("No entries for these dates or filters.")
        return

    def value(row):
        x = row[by]
        return (0, x, "") if isinstance(x, (int, float)) else (1, 0, str(x).casefold())

    rows = [{"No": n, **r} for n, r in enumerate(sorted(rows, key=value, reverse=order == "Descending"), 1)]
    if len(rows) > 10 and not term:
        st.caption("Showing the first 10 entries. Search to find others; the downloads have all of them.")
    table(rows if term else rows[:10], money)
    export_row(rows, name, title)


def bars(rows, title):
    """Horizontal bars in a card, the largest at the top."""
    with st.container(border=True):
        st.markdown(f"**{title}**")
        if not rows:
            st.caption("No data.")
            return
        rows = sorted(rows, key=lambda r: float(r[1]), reverse=True)
        names, values = [str(k) for k, _ in rows], [float(v) for _, v in rows]
        figure = Figure(figsize=(5, 0.4 * len(rows) + 0.8), layout="constrained")
        ax = figure.subplots()
        sns.barplot(x=values, y=names, color=VIOLET, orient="h", ax=ax)
        ax.bar_label(ax.containers[0], labels=[short(v) for v in values], fontsize=8, color=GREY, padding=3)
        ax.margins(x=0.15)
        sns.despine(ax=ax, left=True, bottom=True)
        ax.set_xticks([])
        ax.set_ylabel("")
        ax.tick_params(length=0, colors=GREY, labelsize=9)
        st.pyplot(figure)


def top(pairs, limit=8):
    totals = {}
    for name, amount in pairs:
        totals[name or "Other"] = totals.get(name or "Other", 0) + float(amount)
    return sorted(totals.items(), key=lambda x: -x[1])[:limit]


def time_chart(pairs, start, end, title):
    """One bar for each day, or for each month when the period is long."""
    monthly = (end - start).days > 31
    totals = {}
    for day, amount in sorted(pairs, key=lambda p: p[0]):
        name = f"{day:%b %y}" if monthly else f"{day:%d %b}"
        totals[name] = totals.get(name, 0) + float(amount)
    with st.container(border=True):
        st.markdown(f"**{title}**")
        if not totals:
            st.caption("No data.")
            return
        figure = bar_chart(list(totals), list(totals.values()))
        figure.set_size_inches(10, 3.2)
        if len(totals) > 15:      # too many bars to label each one
            for text in list(figure.axes[0].texts):
                text.remove()
        st.pyplot(figure)


# ---------- one function for each tab ----------
def overall_report(company_id):
    col1, col2 = st.columns(2)
    kind = col1.radio("Report type", ["Daily", "Monthly", "Annual"], index=1, horizontal=True)
    day = col2.date_input("Any date inside the period", date.today())
    data = build_report(company_id, kind, day)
    st.subheader(data["title"], anchor=False)
    for column, (name, value) in zip(st.columns(4), data["now"].items()):
        old = data["before"][name]
        change = f"{(value - old) / abs(old) * 100:+.1f}%" if old else None
        column.metric(name, value if name == "Bills" else short_money(value), change, border=True)
    kpi_cards([("Stock value", short_money(data["stock_value"])),
               ("To collect (all dates)", short_money(data["to_collect"])),
               ("To pay (all dates)", short_money(data["to_pay"]))])
    if data["notes"]:
        with st.container(border=True):
            st.markdown("**Findings and recommendations**")
            st.markdown("\n".join(f"- {note}" for note in data["notes"]))
    with st.container(border=True):
        st.markdown("**Sales trend**")
        if data["trend"]:
            figure = bar_chart([str(k) for k, _ in data["trend"]], [float(v) for _, v in data["trend"]])
            figure.set_size_inches(10, 3.2)
            if len(data["trend"]) > 15:
                for text in list(figure.axes[0].texts):
                    text.remove()
            st.pyplot(figure)
        else:
            st.caption("No data.")
    left, right = st.columns(2)
    with left:
        bars(data["products"], "Top products (₹)")
        bars(data["customers"], "Top customers (₹)")
        bars(data["suppliers"], "Purchases by supplier (₹)")
    with right:
        bars(data["categories"], "Sales by category (₹)")
        bars(data["modes"], "Money received by mode (₹)")
    if data["low"]:
        st.markdown("**Reorder list**")
        table([{"No": n, "Product": label(p), "Stock": p["stock_quantity"], "Minimum": p["minimum_stock"]}
               for n, p in enumerate(data["low"], 1)])
    downloads(company_id, data)


def downloads(company_id, data):
    keys = ("products", "categories", "customers", "modes", "suppliers")
    sheet = StringIO()
    writer = csv.writer(sheet)
    writer.writerow([data["title"]])
    writer.writerows([list(summary_rows(data)[0])] + [list(r.values()) for r in summary_rows(data)])
    sheets = {"Summary": pd.DataFrame(summary_rows(data))}
    for key in keys:
        writer.writerows([[], [key.title(), "Amount"]] + [list(r) for r in data[key]])
        if data[key]:
            sheets[key.title()] = pd.DataFrame(data[key], columns=["Name", "Amount"])
    pdf = report_pdf(get_company_details(company_id) or {}, data)
    name = data["title"].replace(" ", "_")
    _, one, two, three, four, five = st.columns([2, 1, 1, 1, 1, 1.2])
    one.download_button("CSV", sheet.getvalue().encode("utf-8-sig"), f"{name}.csv", "text/csv",
                        on_click="ignore", width="stretch")
    two.download_button("Excel", to_excel(sheets), f"{name}.xlsx", on_click="ignore", width="stretch")
    three.download_button("PDF", pdf, f"{name}.pdf", "application/pdf", on_click="ignore", width="stretch")
    print_button(pdf, "business_report", four)
    if five.button("💾 Save in app", width="stretch"):
        if save_report(company_id, data["title"], st.session_state.user["username"], pdf):
            st.success("Report saved.")
        else:
            st.error("Could not save the report.")


def sales_report(company_id):
    term, start, end, filters = controls("rsales")
    bills = [b for b in get_sale_bills(company_id) if start <= b["sale_date"] <= end]
    kpi_cards([("Bills", len(bills)), ("Sales", short_money(sum(b["total"] for b in bills))),
               ("Received", short_money(sum(b["paid"] for b in bills))),
               ("Due", short_money(sum(max(b["left"], 0) for b in bills)))])
    time_chart([(b["sale_date"], b["total"]) for b in bills], start, end, "Sales over time (₹)")
    left, right = st.columns(2)
    with left:
        bars(top((label(x) if x["product_name"] else "Deleted product", x["total_amount"])
                 for x in get_sale_lines(company_id) if start <= x["sale_date"] <= end), "Top products (₹)")
    with right:
        bars(top((b["customer_name"] or "Customer", b["total"]) for b in bills), "Top customers (₹)")
    rows = [{"Date": b["sale_date"], "Bill": b["bill_number"], "Customer": b["customer_name"] or "-",
             "Total": float(b["total"]), "Received": float(b["paid"]), "Due": float(max(b["left"], 0)),
             "Status": "Due" if b["left"] > 0 else "Paid"} for b in bills]
    listing(rows, "rsales", "sales_report", f"Sales {start} to {end}", term, filters,
            money=("Total", "Received", "Due"), choose=("Status", "Customer"))


def purchase_report(company_id):
    term, start, end, filters = controls("rbuy")
    bills = [b for b in get_bills(company_id) if start <= b["bill_date"] <= end]
    rows = [{"Date": b["bill_date"], "Bill": b["bill_number"], "Supplier": b["company_name"],
             "Total": float(b["total"]), "Paid": float(b["paid"]),
             "Due": max(round(float(b["total"]) - float(b["paid"]), 2), 0.0)} for b in bills]
    for row in rows:
        row["Status"] = "Due" if row["Due"] > 0 else "Paid"
    kpi_cards([("Bills", len(rows)), ("Purchases", short_money(sum(r["Total"] for r in rows))),
               ("Paid", short_money(sum(r["Paid"] for r in rows))),
               ("Due", short_money(sum(r["Due"] for r in rows)))])
    left, right = st.columns([3, 2])
    with left:
        time_chart([(r["Date"], r["Total"]) for r in rows], start, end, "Purchases over time (₹)")
    with right:
        bars(top((r["Supplier"], r["Total"]) for r in rows), "Top suppliers (₹)")
    listing(rows, "rbuy", "purchase_report", f"Purchases {start} to {end}", term, filters,
            money=("Total", "Paid", "Due"), choose=("Status", "Supplier"))


def stock_report(company_id):
    term, _, _, filters = controls("rstock", dated=False)
    rows = []
    for p in active(get_products(company_id) or []):
        stock, minimum = p["stock_quantity"], p["minimum_stock"] or 0
        rows.append({"Product": label(p), "Category": p["category"] or "-", "Stock": stock, "Minimum": minimum,
                     "Stock value": float(p["purchase_price"] or 0) * max(stock, 0),
                     "Status": "Out of stock" if stock <= 0 else "Low" if stock <= minimum else "In stock"})
    kpi_cards([("Products", len(rows)), ("Stock value", short_money(sum(r["Stock value"] for r in rows))),
               ("Low stock", sum(r["Status"] == "Low" for r in rows)),
               ("Out of stock", sum(r["Status"] == "Out of stock" for r in rows))])
    bars(top((r["Category"], r["Stock value"]) for r in rows if r["Stock value"] > 0),
         "Stock value by category (₹)")
    listing(rows, "rstock", "stock_report", f"Stock on {date.today()}", term, filters,
            money=("Stock value",), choose=("Status", "Category"))


def expense_report(company_id):
    term, start, end, filters = controls("rexp")
    rows = [{"Date": e["expense_date"], "Category": e["category"], "Paid to": e.get("payee") or "-",
             "Note": e.get("note") or "-", "Amount": float(e["amount"])}
            for e in get_expenses(company_id) if not e["cancelled"] and start <= e["expense_date"] <= end]
    kpi_cards([("Entries", len(rows)), ("Total expenses", short_money(sum(r["Amount"] for r in rows)))])
    bars(top((r["Category"], r["Amount"]) for r in rows), "Expenses by category (₹)")
    listing(rows, "rexp", "expense_report", f"Expenses {start} to {end}", term, filters,
            money=("Amount",), choose=("Category",))


def returns_report(company_id):
    term, start, end, filters = controls("rret")
    rows = returns_table(company_id, start, end).to_dict("records")
    sold = sum(r["Amount"] for r in rows if r["Type"] == "Sales return")
    bought = sum(r["Amount"] for r in rows if r["Type"] == "Purchase return")
    kpi_cards([("Returns", len(rows)), ("Sales returns", short_money(sold)),
               ("Purchase returns", short_money(bought))])
    bars(top((r["Product"], r["Amount"]) for r in rows), "Most returned products (₹)")
    listing(rows, "rret", "returns_report", f"Returns {start} to {end}", term, filters,
            money=("Amount",), choose=("Type",))


def period(key):
    one, two, _ = st.columns([1.3, 1.3, 4])
    start = one.date_input("From", date.today().replace(day=1), key=f"{key}_from")
    end = two.date_input("To", date.today(), key=f"{key}_to")
    if start > end:
        st.warning("'From' is after 'To', so nothing can be shown.")
    return start, end


def profit_report(company_id):
    start, end = period("rpl")
    statement, expenses = profit_and_loss(company_id, start, end)
    amounts = dict(zip(statement["Particulars"], statement["Amount (Rs.)"]))
    kpi_cards([("Net sales", short_money(amounts["Net sales"])),
               ("Gross profit", short_money(amounts["Gross profit"])),
               ("Total expenses", short_money(-amounts["Total expenses"])),
               ("Net profit / loss", short_money(amounts["Net profit / loss"]))])
    rows = [{"Particulars": name, "Amount": float(value)} for name, value in amounts.items()]
    with st.container(border=True):
        table(rows, money=("Amount",))
    st.caption("Estimate: cost of goods uses each product's current purchase price.")
    export_row(rows, "profit_and_loss", f"Profit and Loss {start} to {end}")
    bars(list(expenses.itertuples(index=False, name=None)), "Expenses by category (₹)")


def employee_report(company_id):
    start, end = period("remp")
    frame = employee_table(company_id, start, end)
    if frame.empty:
        st.info("No employees yet.")
        return
    rows = frame.to_dict("records")
    kpi_cards([("Employees", len(rows)), ("Salary paid", short_money(frame["Salary paid"].sum())),
               ("Sales billed", short_money(frame["Sales"].sum()))])
    table(rows, money=("Salary paid", "Sales"))
    st.caption("Leave is counted by its start date. Sales are before returns and bill discounts.")
    export_row(rows, "employee_report", f"Employees {start} to {end}")


def saved_reports(company_id):
    saved = list_reports(company_id)
    if not saved:
        st.info("No saved reports yet. Save one from the Business Overview tab.")
        return
    widths = [3, 1.6, 1.4, 1]
    for cell, title in zip(st.columns(widths), ("Report", "Saved on", "Saved by", "Action")):
        cell.markdown(f"**{title}**")
    # only the chosen report's PDF is read from the database
    for r in saved:
        cells = st.columns(widths, vertical_alignment="center")
        cells[0].write(r["title"])
        cells[1].write(str(r["saved_at"]))
        cells[2].write(r["saved_by"] or "-")
        if cells[3].button("Open", key=f"saved_{r['report_id']}", width="stretch"):
            st.session_state["saved_report"] = r["report_id"]
    chosen = st.session_state.get("saved_report")
    if chosen in [r["report_id"] for r in saved]:
        st.download_button("Download the opened report", get_report_pdf(company_id, chosen),
                           f"report_{chosen}.pdf", "application/pdf", on_click="ignore")


def reports_page_content(company_id):
    pages = {"Business Overview": overall_report, "Sales": sales_report, "Purchases": purchase_report,
             "Stock": stock_report, "Returns": returns_report}
    if st.session_state["user"]["role"] == "Admin":      # money and staff figures are for the owner only
        pages.update({"Expenses": expense_report, "Profit & Loss": profit_report, "Employees": employee_report})
    pages["Saved Reports"] = saved_reports
    pages[section(list(pages), "reports")](company_id)


def reports_page(company_id):
    top_bar(company_id, "Reports")
    reports_page_content(company_id)