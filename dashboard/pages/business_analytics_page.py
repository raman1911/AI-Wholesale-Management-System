import numpy as np
import pandas as pd
import seaborn as sns
import streamlit as st
from matplotlib.dates import DateFormatter
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter
from datetime import date, timedelta

from dashboard.advisor import smart_advisor
from database import get_products
from database.auth_db import get_company_details
from database.demand_prediction_db import get_demand_predictions, save_demand_prediction
from database.sales_prediction_db import get_sales_predictions, save_sales_prediction
from database.utils_db import _fetch_all

from ml_models.forecasting import daily_table, forecast, repurchase
from ml_models.recommendation import business_insights
from utils.dashboard_charts import header, short


MONEY = "₹{:,.0f}".format


def _load(sql, company_id, date_col, numbers):
    df = pd.DataFrame(_fetch_all(sql, (company_id,)))
    if df.empty:
        df = pd.DataFrame(columns=[c.split(".")[-1] for c in sql.split("SELECT ")[1].split(" FROM")[0].split(", ")])
    df[date_col] = pd.to_datetime(df[date_col])
    df[numbers] = df[numbers].apply(pd.to_numeric).fillna(0).astype(float)
    return df


def load_data(company_id, products):
    sales = _load("SELECT s.product_id, s.bill_number, s.customer_name, s.customer_phone, b.customer_type, "
                  "s.quantity, s.total_amount, s.sale_date FROM sales s LEFT JOIN sale_bills b "
                  "ON b.company_id=s.company_id AND b.bill_number=s.bill_number WHERE s.company_id=%s",
                  company_id, "sale_date", ["quantity", "total_amount"])
    buys = _load("SELECT t.product_id, s.company_name, t.quantity, t.purchase_price, t.total_amount, t.purchase_date "
                 "FROM purchases t LEFT JOIN suppliers s ON s.supplier_id=t.supplier_id WHERE t.company_id=%s",
                 company_id, "purchase_date", ["quantity", "purchase_price", "total_amount"])
    costs = _load("SELECT category, amount, expense_date FROM expenses WHERE company_id=%s AND cancelled=0",
                  company_id, "expense_date", ["amount"])
    items = pd.DataFrame(products)
    for col in ("stock_quantity", "minimum_stock", "purchase_price"):
        items[col] = pd.to_numeric(items[col]).fillna(0).astype(float)
    info = items.set_index("product_id")
    sales["product"] = sales.product_id.map(info.product_name)
    sales["category"] = sales.product_id.map(info.category).fillna("Other")
    # Estimate: uses today's purchase price, not the price when sold.
    sales["profit"] = sales.total_amount - sales.quantity * sales.product_id.map(info.purchase_price).fillna(0)
    sales["customer"] = sales.customer_name.fillna("").replace("", "Walk-in")
    buys["product"] = buys.product_id.map(info.product_name)
    return sales, buys, costs, items


def _monthly(df, date_col, value):
    return df.set_index(date_col)[value].resample("MS").sum()


def _lines(frame, dates="%d %b"):
    """Line chart of a table indexed by date, one line per column."""
    if frame.empty:
        st.caption("No data.")
        return
    figure = Figure(figsize=(10, 3.4), layout="constrained")
    ax = figure.subplots()
    frame = frame.rename_axis(None).astype(float)
    sns.lineplot(data=frame, ax=ax, dashes=False, marker="o" if len(frame) <= 31 else None)
    if len(frame) <= 12:     # one label per point, so none repeats
        ax.set_xticks(frame.index)
    ax.xaxis.set_major_formatter(DateFormatter(dates))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: short(value)))
    ax.tick_params(labelsize=9)
    ax.grid(axis="y", alpha=0.3)
    ax.legend(frameon=False, fontsize=9)
    sns.despine(ax=ax)
    st.pyplot(figure)


def _table(df):
    st.dataframe(df)


def _recent(df, date_col, days, back=0):
    end = pd.Timestamp.today().normalize() - pd.Timedelta(days=back)
    return df[(df[date_col] > end - pd.Timedelta(days=days)) & (df[date_col] < end + pd.Timedelta(days=1))]


@st.cache_data(ttl=3600, show_spinner="Training forecast model...")
def _predict(df, key, value, days=30):
    return forecast(daily_table(df, key, value), days)


def _on_date(df, key, value, series, when):
    """Forecast for one series on one day, up to 90 days ahead."""
    future, _ = _predict(df, key, value, 90)
    day = pd.Timestamp(when)
    if series not in future or day not in future.index:
        return None
    return float(future.at[day, series])


def overview(sales, buys, costs, items):
    now, before = _recent(sales, "sale_date", 30), _recent(sales, "sale_date", 30, 30)
    change = None
    if before.total_amount.sum():
        change = f"{(now.total_amount.sum() / before.total_amount.sum() - 1) * 100:+.1f}%"
    a, b, c = st.columns(3)
    a.metric("Sales, last 30 days", MONEY(now.total_amount.sum()), change)
    b.metric("Purchases, last 30 days", MONEY(_recent(buys, "purchase_date", 30).total_amount.sum()))
    c.metric("Estimated gross profit, 30 days", MONEY(now.profit.sum()))
    st.subheader("Monthly sales and purchases")
    _lines(pd.DataFrame({"Sales": _monthly(sales, "sale_date", "total_amount"),
                                "Purchases": _monthly(buys, "purchase_date", "total_amount")}).fillna(0), "%b %Y")
    low = int((items.stock_quantity <= items.minimum_stock).sum())
    if low:
        st.warning(f"{low} products are at or below minimum stock.")


def sales_purchases(sales, buys):
    step = st.radio("Show by", ["Daily", "Weekly", "Monthly", "Yearly"], index=2, horizontal=True)
    rule = {"Daily": "D", "Weekly": "W", "Monthly": "MS", "Yearly": "YS"}[step]
    _lines(pd.DataFrame({
        "Sales": sales.set_index("sale_date").total_amount.resample(rule).sum(),
        "Purchases": buys.set_index("purchase_date").total_amount.resample(rule).sum()}).fillna(0), {"MS": "%b %Y", "YS": "%Y"}.get(rule, "%d %b %y"))
    st.subheader("Revenue forecast, next 30 days")
    future, scores = _predict(sales.assign(series="Revenue"), "series", "total_amount")
    if future.empty:
        st.info("Not enough sales history to forecast.")
    else:
        st.metric("Expected revenue", MONEY(future.Revenue.sum()))
        if scores:
            # Daily low and high from past test errors.
            band = scores["range"]["Revenue"]
            future = future.assign(Low=(future.Revenue + band.low).clip(lower=0), High=future.Revenue + band.high)
        _lines(future)
        st.caption(f"Model: {scores['Model']}. Low and High show past test errors, not a guaranteed range."
                   if scores else "Short history: using the recent average.")
    st.subheader("Best-selling products")
    _table(sales.groupby("product")[["quantity", "total_amount"]].sum().nlargest(10, "total_amount"))


def inventory(sales, items):
    sold = _recent(sales, "sale_date", 90).groupby("product_id").quantity.sum()
    view = items[["product_name", "stock_quantity", "minimum_stock"]].copy()
    daily = items.product_id.map(sold).fillna(0) / 90
    view["sold_90_days"] = daily * 90
    view["days_of_stock"] = (view.stock_quantity / daily.where(daily > 0)).round()
    future, _ = _predict(sales, "product_id", "quantity")
    need = items.product_id.map(future.sum() if not future.empty else {}).fillna(0).astype(float)
    view["forecast_30_days"] = need.round()
    view["reorder_qty"] = np.ceil(need + view.minimum_stock - view.stock_quantity).clip(lower=0)
    # First forecast day on which total demand reaches current stock.
    out = []
    for pid, stock in zip(items.product_id, items.stock_quantity):
        hit = future[pid].cumsum() >= stock if pid in future else pd.Series(dtype=bool)
        out.append(hit.idxmax().date() if stock > 0 and hit.any() else None)
    view["stockout_date"] = out
    view["status"] = "Healthy"
    view.loc[view.days_of_stock > 180, "status"] = "Overstock"
    view.loc[(view.sold_90_days == 0) & (view.stock_quantity > 0), "status"] = "Dead stock"
    view.loc[view.stockout_date.notna() | (view.days_of_stock <= 14) | (view.stock_quantity <= view.minimum_stock), "status"] = "Reorder"
    st.metric("Stock value at purchase price", MONEY((items.stock_quantity * items.purchase_price).sum()))
    pick = st.multiselect("Status", ["Reorder", "Dead stock", "Overstock", "Healthy"])
    _table(view[view.status.isin(pick)] if pick else view)


def customers(sales):
    known = sales[sales.customer != "Walk-in"]
    if known.empty:
        st.info("Add customer names to sales to see customer analysis.")
        return
    view = known.groupby(["customer", known.customer_phone.fillna("")]).agg(
        revenue=("total_amount", "sum"), profit=("profit", "sum"),
        purchase_days=("sale_date", "nunique"), last_purchase=("sale_date", "max"))
    view["share_%"] = (view.revenue / sales.total_amount.sum() * 100).round(1)
    idle = (pd.Timestamp.today() - view.last_purchase).dt.days
    view["status"] = "Occasional"
    view.loc[view.purchase_days >= 3, "status"] = "Regular"
    view.loc[idle > 60, "status"] = "Inactive"
    # Next purchase estimate: last date plus the usual gap (needs 3 purchase days).
    gaps = known.assign(day=known.sale_date.dt.normalize(), phone=known.customer_phone.fillna(""))
    gaps = gaps.groupby(["customer", "phone"]).day.apply(lambda d: d.drop_duplicates().sort_values().diff().dt.days.median())
    view["next_purchase"] = (view.last_purchase.dt.normalize() + pd.to_timedelta(gaps.to_numpy(), unit="D")).where(view.purchase_days >= 3)
    chance, scores = repurchase(known)
    if chance is not None:
        best = view.index.get_level_values("customer").map(chance)
        view["buy_in_30_days_%"] = (best.to_numpy(dtype=float) * 100).round()
        st.caption("Repurchase model, tested on the last 30 days: "
                   + ", ".join(f"{name} {value:.2f}" for name, value in scores.items()))
    _table(view.sort_values("revenue", ascending=False))


def suppliers(buys):
    if buys.empty:
        st.info("Record purchases to compare suppliers.")
        return
    _table(buys.groupby("company_name").agg(spend=("total_amount", "sum"), orders=("purchase_date", "nunique"),
                                            last_purchase=("purchase_date", "max"))
           .sort_values("spend", ascending=False))
    st.subheader("Average price by supplier")
    _table(buys.pivot_table(index="product", columns="company_name", values="purchase_price", aggfunc="mean"))


def profitability(sales, costs):
    revenue, gross, spent = sales.total_amount.sum(), sales.profit.sum(), costs.amount.sum()
    a, b, c = st.columns(3)
    a.metric("Gross profit (estimate)", MONEY(gross))
    b.metric("Net profit (estimate)", MONEY(gross - spent))
    c.metric("Gross margin", f"{gross / revenue * 100 if revenue else 0:.1f}%")
    _lines((_monthly(sales, "sale_date", "profit").sub(
        _monthly(costs, "expense_date", "amount"), fill_value=0)).rename("Net profit").to_frame(), "%b %Y")
    for label, key in (("By product", "product"), ("By category", "category")):
        st.subheader(label)
        _table(sales.groupby(key)[["total_amount", "profit"]].sum().sort_values("profit", ascending=False))
    st.subheader("Unusual expenses")
    typical = costs.groupby("category").amount.transform("median")
    odd = costs[(costs.amount > typical * 2)]
    _table(odd) if not odd.empty else st.caption("No expense is over twice its category's usual amount.")


def history(company_id, sales):
    st.subheader("Forecast model accuracy (last 28 days)")
    rows, per_product = [], None
    for name, df, key, value in (("Revenue", sales.assign(series="Revenue"), "series", "total_amount"),
                                 ("Product demand", sales, "product_id", "quantity")):
        scores = _predict(df, key, value)[1]
        if scores:
            rows.append({"Forecast": name, **{k: v for k, v in scores.items() if k not in ("range", "by_series")}})
            if key == "product_id":
                per_product = scores["by_series"]
    if rows:
        _table(pd.DataFrame(rows))
    else:
        st.info("Accuracy needs at least 12 weeks of sales.")
    if per_product is not None:
        st.subheader("Demand accuracy by product")
        names = sales.drop_duplicates("product_id").set_index("product_id")["product"]
        _table(per_product.rename(index=names))
    for title, rows, date_col, predicted, actual in (
            ("Demand", get_demand_predictions(company_id), "forecast_date", "predicted_quantity", "quantity"),
            ("Sales", get_sales_predictions(company_id), "prediction_date", "predicted_sales", "total_amount")):
        st.subheader(f"{title}: actual versus predicted")
        if not rows:
            st.info("No predictions yet. Make one in AI Insights & Recommendations.")
            continue
        df = pd.DataFrame(rows)
        df[date_col] = pd.to_datetime(df[date_col])
        df[predicted] = df[predicted].astype(float)
        real = sales.groupby(["product_id", sales.sale_date.dt.normalize()])[actual].sum()
        df["actual"] = [real.get((p, d), 0.0) for p, d in zip(df.product_id, df[date_col])]
        # Score only finished days.
        done = df[df[date_col] < pd.Timestamp.today().normalize()]
        if not done.empty:
            error = done.actual - done[predicted]
            nonzero = done.actual != 0
            a, b, c = st.columns(3)
            a.metric("MAE", f"{error.abs().mean():,.2f}")
            b.metric("RMSE", f"{(error ** 2).mean() ** 0.5:,.2f}")
            c.metric("MAPE", f"{(error[nonzero].abs() / done.actual[nonzero]).mean() * 100:.1f}%" if nonzero.any() else "n/a")
        _table(df.drop(columns=["prediction_id", "product_id"]))


def business_analytics_page_content(company_id):

    st.write("Use AI and machine learning to understand sales, demand and inventory.")

    company = get_company_details(company_id)
    if not company:
        st.error("Company details not found.")
        return
    
    products = get_products(company_id)
    if not products:
        st.warning("No products available.")
        return

    product_options = {}
    for product in products:
        product_id = product["product_id"]
        product_name = product["product_name"]
        product_options[product_name] = product_id

    tabs = st.tabs(["Overview", "Sales & Purchase Analysis", "Inventory Analysis", "Customer Analysis",
                    "Supplier Analysis", "Profitability & Financial Analysis",
                    "AI Insights & Recommendations", "Prediction History"])
    sales, buys, costs, items = load_data(company_id, products)
    with tabs[0]:
        overview(sales, buys, costs, items)
    with tabs[1]:
        sales_purchases(sales, buys)
    with tabs[2]:
        inventory(sales, items)
    with tabs[3]:
        customers(sales)
    with tabs[4]:
        suppliers(buys)
    with tabs[5]:
        profitability(sales, costs)
    advisor = tab1 = tab2 = tab3 = tabs[6]

    with advisor:
        smart_advisor(company_id)

    with tab1:
        st.subheader("Product Demand Prediction")
        st.write("Predict the expected quantity of a product for a future date.")

        selected_product = st.selectbox(
            "Select Product",
            list(product_options.keys()),
            key="demand_product"
        )

        prediction_date = st.date_input(
            "Select Prediction Date",
            value=date.today(),
            min_value=date.today(),
            max_value=date.today() + timedelta(days=89),
            key="demand_date"
        )

        product_id = product_options[selected_product]

        if st.button("Predict Demand", key="predict_demand_button"):
            try:
                predicted_quantity = _on_date(sales, "product_id", "quantity", product_id, prediction_date)

                if predicted_quantity is None:
                    st.warning(
                        "Not enough historical sales data for this product. "
                        "This product needs at least one sale before today."
                    )
                else:
                    st.success(f"Predicted Demand: {round(predicted_quantity)} units")
                    save_demand_prediction(company_id, product_id, prediction_date, round(predicted_quantity))
                    st.info(
                        f"For {selected_product} on "
                        f"{prediction_date.strftime('%d-%m-%Y')}"
                    )
            except Exception as e:
                st.error(f"Demand prediction failed: {e}")

    with tab2:
        st.subheader("Sales Revenue Forecast")
        st.write("Predict the expected sales revenue for a product on a future date.")

        selected_product = st.selectbox(
            "Select Product",
            list(product_options.keys()),
            key="sales_product"
        )

        prediction_date = st.date_input(
            "Select Prediction Date",
            value=date.today(),
            min_value=date.today(),
            max_value=date.today() + timedelta(days=89),
            key="sales_date"
        )

        product_id = product_options[selected_product]

        product = next(p for p in products if p["product_id"] == product_id)
        selling_price = st.number_input(
            "Selling Price per Unit (₹)",
            min_value=0.0,
            value=float(product.get("selling_price") or 0),
            step=1.0,
            key=f"sales_price_{product_id}"
        )

        if st.button("Forecast Sales", key="forecast_sales_button"):
            try:
                units = _on_date(sales, "product_id", "quantity", product_id, prediction_date)

                if units is None:
                    st.warning(
                        "Not enough historical sales data for this product. "
                        "This product needs at least one sale before today."
                    )
                elif selling_price <= 0:
                    st.warning("Enter a selling price greater than zero.")
                else:
                    units = round(units)
                    predicted_sales = round(units * selling_price, 2)
                    st.success(f"Expected Revenue: ₹{predicted_sales:,.2f} "
                               f"({units} units × ₹{selling_price:,.2f})")
                    save_sales_prediction(company_id, product_id, prediction_date, units,
                                          selling_price, predicted_sales)
                    st.info(
                        f"For {selected_product} on "
                        f"{prediction_date.strftime('%d-%m-%Y')}"
                    )

            except Exception as e:
                st.error(f"Sales forecasting failed: {e}")

    with tab3:
        st.subheader("Business Recommendations")
        future, _ = _predict(sales, "product_id", "quantity")
        insights = business_insights(sales, items, future.sum() if not future.empty else pd.Series(dtype=float))
        for title, table in insights.items():
            st.markdown(f"**{title}**")
            if table.empty:
                st.caption("Nothing to suggest from the current data.")
            else:
                st.dataframe(table, hide_index=True)

    with tabs[7]:
        history(company_id, sales)


def business_analytics_page(company_id):
    header(company_id, "Business Analytics", "Demand forecasting, revenue outlook and insights.")
    business_analytics_page_content(company_id)