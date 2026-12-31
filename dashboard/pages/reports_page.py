import csv
from datetime import date
from io import StringIO

import seaborn as sns
import streamlit as st
from utils.rules import label
from utils.ui import section
from matplotlib.figure import Figure

from database.users_db import get_company_details
from database.reports_db import save_report, list_reports, get_report_pdf
from utils.reports import build_report, report_pdf, summary_rows
from utils.dashboard_charts import header
from utils.dashboard_charts import kpi_cards
from utils.dashboard_charts import short_money
from utils.dashboard_charts import GREY, VIOLET, bar_chart, short
from database.billing_db import query_value
from database.products_db import stock_counts
from utils.documents import download_row, print_button, to_excel
from utils.reports import employee_table, profit_and_loss, returns_table
import pandas as pd


def bars(rows, title):
    """Horizontal bars, the largest at the top."""
    st.markdown(f"##### {title}")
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


def donut(rows, title):
    st.markdown(f"##### {title}")
    rows = [(str(k), float(v)) for k, v in rows if float(v) > 0]     # a pie cannot show zero or less
    if not rows:
        st.caption("No data.")
        return
    total = sum(v for _, v in rows)
    figure = Figure(figsize=(5, 3.2), layout="constrained")
    ax = figure.subplots()
    wedges, _ = ax.pie([v for _, v in rows], colors=sns.color_palette("husl", len(rows)), startangle=90,
                       counterclock=False, wedgeprops={"width": 0.4, "edgecolor": "white"})
    ax.legend(wedges, [f"{k}: {short(v)} ({v / total:.0%})" for k, v in rows],
              loc="center left", bbox_to_anchor=(1, 0.5), frameon=False, fontsize=9)
    st.pyplot(figure)


def pick_period(key):
    period = st.date_input("Period", (date.today().replace(day=1), date.today()), key=key)
    return period if len(period) == 2 else None


def draw(figure):
    st.pyplot(figure)
    figure.clear()


def profit_report(company_id):
    period = pick_period("pl_period")
    if not period:
        return
    statement, expenses = profit_and_loss(company_id, *period)
    st.dataframe(statement, hide_index=True)
    result = statement["Amount (Rs.)"].iloc[-1]
    (st.success if result >= 0 else st.error)(f"Net {'profit' if result >= 0 else 'loss'}: ₹{abs(result):,.2f}")
    st.caption("Estimate: cost of goods uses each product's current purchase price.")
    download_row(statement, "profit_and_loss", f"Profit and Loss {period[0]} to {period[1]}", "pl")
    if not expenses.empty:
        figure = Figure(figsize=(8, 0.4 * len(expenses) + 1), layout="constrained")
        ax = figure.subplots()
        sns.barplot(data=expenses, x="Amount", y="Category", color=VIOLET, ax=ax)
        ax.set(xlabel="Expenses (₹)", ylabel="")
        draw(figure)


def returns_report(company_id):
    period = pick_period("ret_period")
    if not period:
        return
    table = returns_table(company_id, *period)
    if table.empty:
        st.info("No returns in this period.")
        return
    kind = st.selectbox("Type", ["All", "Sales return", "Purchase return"], key="ret_kind")
    if kind != "All":
        table = table[table.Type == kind]
    st.metric("Returned value", f"₹{table.Amount.sum():,.2f}")
    st.dataframe(table, hide_index=True)
    download_row(table, "returns_report", f"Returns {period[0]} to {period[1]}", "returns")
    if not table.empty:
        top = table.groupby(["Product", "Type"], as_index=False).Amount.sum().nlargest(10, "Amount")
        figure = Figure(figsize=(8, 0.4 * len(top) + 1), layout="constrained")
        ax = figure.subplots()
        sns.barplot(data=top, x="Amount", y="Product", hue="Type", ax=ax)
        ax.set(xlabel="Returned value (₹)", ylabel="")
        draw(figure)


def employee_report(company_id):
    period = pick_period("emp_period")
    if not period:
        return
    table = employee_table(company_id, *period)
    if table.empty:
        st.info("No employees yet.")
        return
    st.dataframe(table, hide_index=True)
    download_row(table, "employee_report", f"Employees {period[0]} to {period[1]}", "employees_report")
    st.caption("Leave is counted by its start date. Sales are before returns and bill discounts.")
    for column, title in (("Present", "Days present"), ("Sales", "Sales billed (₹)")):
        if table[column].any():
            figure = Figure(figsize=(8, 0.4 * len(table) + 1), layout="constrained")
            ax = figure.subplots()
            sns.barplot(data=table, x=column, y="Employee", color=VIOLET, ax=ax)
            ax.set(xlabel=title, ylabel="")
            draw(figure)


def reports_page_content(company_id):
    user = st.session_state["user"]
    titles = ["Report", "Returns", "Saved Reports"]
    if user["role"] == "Admin":      # money and staff figures are for the owner only
        titles[1:1] = ["Profit & Loss", "Employees"]
    view = section(["Overview", *titles], "reports")
    if view == "Overview":
        kpi_cards(summary_cards(company_id))
    if view == "Returns":
        returns_report(company_id)
    if view == "Profit & Loss":
        profit_report(company_id)
    if view == "Employees":
        employee_report(company_id)

    if view == "Report":
        col1, col2 = st.columns(2)
        kind = col1.radio("Report type", ["Daily", "Monthly", "Annual"], index=1, horizontal=True)
        day = col2.date_input("Any date inside the period", date.today())
        data = build_report(company_id, kind, day)
        st.subheader(data["title"])

        for column, (name, value) in zip(st.columns(4), data["now"].items()):
            old = data["before"][name]
            change = f"{(value - old) / abs(old) * 100:+.1f}%" if old else None
            column.metric(name, value if name == "Bills" else f"₹{value:,.0f}", change)
        col1, col2, col3 = st.columns(3)
        col1.metric("Stock value", f"₹{data['stock_value']:,.0f}")
        col2.metric("To collect (all dates)", f"₹{data['to_collect']:,.0f}")
        col3.metric("To pay (all dates)", f"₹{data['to_pay']:,.0f}")

        st.markdown("##### Findings and recommendations")
        st.info("\n".join(f"{n}. {note}" for n, note in enumerate(data["notes"], start=1)))

        st.markdown("##### Sales trend")
        if data["trend"]:
            figure = bar_chart([str(k) for k, _ in data["trend"]], [float(v) for _, v in data["trend"]])
            figure.set_size_inches(10, 3.2)
            if len(data["trend"]) > 15:     # too many bars to label each one
                for text in list(figure.axes[0].texts):
                    text.remove()
            st.pyplot(figure)
        else:
            st.caption("No data.")
        col1, col2 = st.columns(2)
        with col1:
            bars(data["products"], "Top products")
            bars(data["customers"], "Top customers")
            bars(data["suppliers"], "Purchases by supplier")
        with col2:
            donut(data["categories"], "Sales by category")
            donut(data["modes"], "Money received by mode")
        if data["low"]:
            st.markdown("##### Reorder list")
            st.dataframe([{"Sr No": n, "Product": label(p), "Stock": p["stock_quantity"],
                           "Minimum": p["minimum_stock"]} for n, p in enumerate(data["low"], start=1)],
                         hide_index=True)

        sheet = StringIO()
        writer = csv.writer(sheet)
        writer.writerow([data["title"]])
        writer.writerows([list(summary_rows(data)[0])] + [list(r.values()) for r in summary_rows(data)])
        for key in ("products", "categories", "customers", "modes", "suppliers"):
            writer.writerows([[], [key.title(), "Amount"]] + [list(r) for r in data[key]])

        pdf = report_pdf(get_company_details(company_id) or {}, data)
        name = data["title"].replace(" ", "_")
        sheets = {"Summary": pd.DataFrame(summary_rows(data))}
        for key in ("products", "categories", "customers", "modes", "suppliers"):
            if data[key]:
                sheets[key.title()] = pd.DataFrame(data[key], columns=["Name", "Amount"])
        col1, col2, col3, col4 = st.columns(4)
        col1.download_button("⬇️ Download PDF", pdf, f"{name}.pdf", "application/pdf", on_click="ignore")
        col2.download_button("⬇️ Download Excel", to_excel(sheets), f"{name}.xlsx", on_click="ignore",
                             mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        col3.download_button("⬇️ Download CSV", sheet.getvalue().encode("utf-8-sig"), f"{name}.csv",
                             "text/csv", on_click="ignore")
        print_button(pdf, "business_report")
        if col4.button("💾 Save in app"):
            if save_report(company_id, data["title"], st.session_state.user["username"], pdf):
                st.success("Report saved.")
            else:
                st.error("Could not save the report.")

    if view == "Saved Reports":
        saved = list_reports(company_id)
        if not saved:
            st.info("No saved reports yet.")
            return
        choices = {f"{r['title']} (saved {r['saved_at']} by {r['saved_by']})": r for r in saved}
        chosen = choices[st.selectbox("Saved report", list(choices))]
        st.download_button("⬇️ Download saved report", get_report_pdf(company_id, chosen["report_id"]),
                           f"report_{chosen['report_id']}.pdf", "application/pdf", on_click="ignore")


def summary_cards(company_id):
    return [("Sales total", short_money(query_value("SELECT SUM(total_amount) AS n FROM sales WHERE company_id=%s", company_id))),
            ("Purchase total", short_money(query_value("SELECT SUM(total_amount) AS n FROM purchases WHERE company_id=%s",
                                         company_id))),
            ("Inventory value", short_money(float(stock_counts(company_id)["value"] or 0)))]


def reports_page(company_id):
    header(company_id, "Reports", "Date-filtered operational and financial reports.")
    reports_page_content(company_id)