import csv
from datetime import date
from io import StringIO

import altair as alt
import streamlit as st

from database.auth_db import get_company_details
from database.report_db import save_report, list_reports, get_report_pdf
from utils.report import build_report, report_pdf, summary_rows
from utils.dashboard_charts import header
from utils.dashboard_charts import kpi_cards
from utils.dashboard_charts import short_money
from database.billing_db import query_value
from database.inventory_db import stock_counts


def bars(rows, title):
    st.markdown(f"##### {title}")
    if not rows:
        st.caption("No data.")
        return
    chart = alt.Chart(alt.Data(values=[{"name": k, "amount": v} for k, v in rows])).mark_bar().encode(
        x=alt.X("amount:Q", title="₹"), y=alt.Y("name:N", sort="-x", title=None), tooltip=["name:N", "amount:Q"])
    st.altair_chart(chart, use_container_width=True)


def donut(rows, title):
    st.markdown(f"##### {title}")
    if not rows:
        st.caption("No data.")
        return
    chart = alt.Chart(alt.Data(values=[{"name": k, "amount": v} for k, v in rows])).mark_arc(innerRadius=60).encode(
        theta="amount:Q", color=alt.Color("name:N", title=None), tooltip=["name:N", "amount:Q"])
    st.altair_chart(chart, use_container_width=True)


def reports_page_content(company_id):
    tab1, tab2 = st.tabs(["Report", "Saved Reports"])

    with tab1:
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
            st.bar_chart([{"Date": k, "Sales": v} for k, v in data["trend"]], x="Date", y="Sales")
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
            st.dataframe([{"Sr No": n, "Product": p["product_name"], "Stock": p["stock_quantity"],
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
        col1, col2, col3 = st.columns(3)
        col1.download_button("⬇️ Download PDF", pdf, f"{name}.pdf", "application/pdf", on_click="ignore")
        col2.download_button("⬇️ Download Excel (CSV)", sheet.getvalue().encode("utf-8-sig"), f"{name}.csv",
                             "text/csv", on_click="ignore")
        if col3.button("💾 Save in app"):
            if save_report(company_id, data["title"], st.session_state.user["username"], pdf):
                st.success("Report saved.")
            else:
                st.error("Could not save the report.")

    with tab2:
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
    kpi_cards(summary_cards(company_id))
    reports_page_content(company_id)