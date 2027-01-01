import logging

import numpy as np
import pandas as pd
import seaborn as sns
import streamlit as st
from utils.ui import section, list_view
from matplotlib.dates import DateFormatter
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter
from datetime import date, timedelta

from database import get_products
from database.users_db import get_company_details
from database.sales_db import get_demand_predictions, save_demand_prediction
from database.sales_db import get_sales_predictions, save_sales_prediction
from database.core_db import _execute_commit, _fetch_all, actor

from ml_models.forecasting import FESTIVALS, daily_table, forecast, out_of_stock, repurchase
from ml_models.recommendation import business_insights
from utils.dashboard_charts import header, short, short_money, kpi_cards
from urllib.parse import quote
from database.products_db import company_prices
from database.purchases_db import create_order, get_order_items, get_orders, get_suppliers
from database.reports_db import get_sale_lines
from database.sales_db import get_sale_bills
from utils.ui import can
from utils.rules import active, credit_risk, health_score, label, restock_plan, sellers, sold_recently


MONEY = "₹{:,.0f}".format


log = logging.getLogger("analytics")


def _load(sql, company_id, date_col, numbers):
    df = pd.DataFrame(_fetch_all(sql, (company_id,)))
    if df.empty:
        df = pd.DataFrame(columns=[c.split(".")[-1] for c in sql.split("SELECT ")[1].split(" FROM")[0].split(", ")])
    df[date_col] = pd.to_datetime(df[date_col])
    df[numbers] = df[numbers].apply(pd.to_numeric).fillna(0).astype(float)
    return df


def load_data(company_id, products):
    sales = _load("SELECT s.product_id, s.bill_number, s.customer_name, s.customer_phone, b.customer_type, "
                  "s.quantity, s.total_amount, s.cost_price, s.sale_date FROM sales s LEFT JOIN sale_bills b "
                  "ON b.company_id=s.company_id AND b.bill_number=s.bill_number WHERE s.company_id=%s",
                  company_id, "sale_date", ["quantity", "total_amount"])
    buys = _load("SELECT t.product_id, s.company_name, t.quantity, t.purchase_price, t.total_amount, t.purchase_date "
                 "FROM purchases t LEFT JOIN suppliers s ON s.supplier_id=t.supplier_id WHERE t.company_id=%s",
                 company_id, "purchase_date", ["quantity", "purchase_price", "total_amount"])
    costs = _load("SELECT category, amount, expense_date FROM expenses WHERE company_id=%s AND cancelled=0",
                  company_id, "expense_date", ["amount"])
    items = pd.DataFrame(products)
    items["product_name"] = [label(p) for p in products]      # name with pack size
    for col in ("stock_quantity", "minimum_stock", "purchase_price"):
        items[col] = pd.to_numeric(items[col]).fillna(0).astype(float)
    # names are shown and grouped everywhere, so repeated names get their product ID
    repeated = items.product_name.str.strip().str.lower().duplicated(keep=False)
    items.loc[repeated, "product_name"] += " (#" + items.loc[repeated, "product_id"].astype(str) + ")"
    info = items.set_index("product_id")
    sales["product"] = sales.product_id.map(info.product_name)
    sales["category"] = sales.product_id.map(info.category).fillna("Other")
    # Cost recorded at the time of sale; today's price only if a line has none
    cost = pd.to_numeric(sales.cost_price).fillna(sales.product_id.map(info.purchase_price)).fillna(0)
    sales["profit"] = sales.total_amount - sales.quantity * cost.astype(float)
    # name + phone: two customers with the same name stay separate
    name, phone = sales.customer_name.fillna("").str.strip(), sales.customer_phone.fillna("").str.strip()
    sales["customer"] = name.where(phone == "", name + " (" + phone + ")").str.strip()
    sales.loc[(name == "") & (phone == ""), "customer"] = "Walk-in"
    buys["product"] = buys.product_id.map(info.product_name)
    return sales, buys, costs, items


def load_extra(company_id, sales, items):
    """Stock-out days, price changes and discounts for the product forecasts."""
    sold = daily_table(sales, "product_id", "quantity")
    if sold.empty:
        return None

    def rows(sql, columns):
        df = pd.DataFrame(_fetch_all(sql, (company_id,)), columns=columns)
        df[columns[-1]] = pd.to_datetime(df[columns[-1]])
        return df

    moves = [sales.assign(change=-sales.quantity, date=sales.sale_date)]
    bought = rows("SELECT product_id, quantity, purchase_date FROM purchases WHERE company_id=%s",
                  ["product_id", "quantity", "date"])
    moves.append(bought.assign(change=bought.quantity.astype(float)))
    back = rows("SELECT product_id, kind, quantity, return_date FROM returns WHERE company_id=%s",
                ["product_id", "kind", "quantity", "date"])
    moves.append(back.assign(change=back.quantity.astype(float) * back.kind.map({"sale": 1, "purchase": -1})))
    other = rows("SELECT product_id, quantity, move_date FROM stock_movements WHERE company_id=%s "
                 "AND kind NOT LIKE 'Transfer%%'", ["product_id", "quantity", "date"])
    moves.append(other.assign(change=other.quantity.astype(float)))
    moves = pd.concat([m[["product_id", "date", "change"]] for m in moves], ignore_index=True)
    moves["date"] = pd.to_datetime(moves.date)

    # List price on each day, compared with that product's usual price
    prices = rows("SELECT product_id, selling_price, changed_date FROM price_history WHERE company_id=%s "
                  "ORDER BY history_id", ["product_id", "price", "date"]).dropna()
    price = None
    usual = {}
    if not prices.empty:
        prices["price"] = prices.price.astype(float)
        table = prices.pivot_table(index=prices.date.dt.normalize(), columns="product_id", values="price",
                                   aggfunc="last")
        table = table.reindex(table.index.union(sold.index)).ffill().bfill().reindex(sold.index)
        usual = table.median().to_dict()
        price = table / table.median().replace(0, np.nan)

    # Share of each sale given away as a bill discount
    cuts = pd.DataFrame(_fetch_all("SELECT bill_number, discount FROM bill_charges WHERE company_id=%s "
                                   "AND kind='sale'", (company_id,)), columns=["bill_number", "discount"])
    totals = sales.groupby("bill_number").total_amount.sum()
    share = (cuts.groupby("bill_number").discount.sum().astype(float) / totals).dropna().clip(0, 1)
    given = sales.assign(cut=sales.total_amount * sales.bill_number.map(share).fillna(0),
                         day=sales.sale_date.dt.normalize()).groupby(["day", "product_id"])[["cut", "total_amount"]].sum()
    discount = (given.cut / given.total_amount.replace(0, np.nan)).unstack().reindex(sold.index).fillna(0)

    out = out_of_stock(items.set_index("product_id").stock_quantity, moves, sold)
    return {"out": out, "price": price, "discount": discount, "usual": usual}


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


MONEY_WORDS = ("amount", "price", "revenue", "profit", "spend", "sales", "value", "cost")


@st.dialog("Details")
def _view(row, link=None):
    for heading, value in row.items():
        st.write(f"**{heading}:** {value}")
    if link:
        st.link_button("📲 Remind on WhatsApp", link)


def _readable(df, money=False):
    """Rows as text the way the Capital page shows them: ₹ amounts, plain dates, clear headings."""
    if any(df.index.names):
        df = df.reset_index()
    df = df.reset_index(drop=True)
    shown = {}
    for column in df.columns:
        values, name = df[column], str(column)
        heading = name.replace("_", " ").capitalize() if name.islower() else name
        is_money = "₹" in name or (money and name != "product") or (
            "%" not in name and any(word in name.lower() for word in MONEY_WORDS))
        if pd.api.types.is_datetime64_any_dtype(values):
            values = values.dt.strftime("%Y-%m-%d")
        elif pd.api.types.is_numeric_dtype(values) and not pd.api.types.is_bool_dtype(values):
            style = "₹{:,.2f}" if is_money else "{:,.10g}"
            values = values.map(lambda v: style.format(round(float(v), 2)), na_action="ignore")
        shown[heading] = values.astype(object).where(values.notna(), "-")
    return pd.DataFrame(shown)


def _table(df, key, title, money=False, date_column=None, filters=None, links=None):
    """The list used on other pages: search, filters, one row per record with View, then export.
    date_column adds From and To boxes and shows the latest 10 first."""
    rows = _readable(df, money)
    if rows.empty:
        st.info("Nothing found.")
        return

    def actions(i):
        return [("View", lambda: _view(rows.loc[i].to_dict(), links[i] if links else None))]

    options = {"actions": actions, "filters": filters}
    if date_column:
        rows = rows.sort_values(date_column, ascending=False, kind="stable").reset_index(drop=True)

        def dates(columns, table):
            start = columns[0].date_input("From", None, key=f"{key}_from")
            end = columns[1].date_input("To", None, key=f"{key}_to")
            if start:
                table = table[table[date_column] >= str(start)]
            if end:
                table = table[table[date_column] <= str(end)]
            return table

        options.update(bar=([3, 1.3, 1.3, 1], dates), filters_last=True, latest=lambda: not (
            st.session_state.get(f"{key}_from") or st.session_state.get(f"{key}_to")))
    list_view(rows, key, key, title, **options)


def _recent(df, date_col, days, back=0):
    end = pd.Timestamp.today().normalize() - pd.Timedelta(days=back)
    return df[(df[date_col] > end - pd.Timedelta(days=days)) & (df[date_col] < end + pd.Timedelta(days=1))]


@st.cache_data(ttl=3600, show_spinner="Training forecast model...",
               hash_funcs={pd.DatetimeIndex: lambda days: days.asi8.tobytes()})   # the festival dates
def _predict(df, key, value, days=30, extra=None):
    return forecast(daily_table(df, key, value), days, extra)


def _on_date(df, key, value, series, when, extra=None):
    """(forecast, low, high) for one series on one day, up to 90 days ahead. low/high may be None."""
    future, scores = _predict(df, key, value, 90, extra)
    day = pd.Timestamp(when)
    if series not in future or day not in future.index:
        return None
    number = float(future.at[day, series])
    if not scores:
        return number, None, None
    band = scores["range"][series]
    return number, max(0.0, number + band["low"]), max(0.0, number + band["high"])


def sales_purchases(sales, buys, festivals=None):
    step = st.radio("Show by", ["Daily", "Weekly", "Monthly", "Yearly"], index=2, horizontal=True)
    rule = {"Daily": "D", "Weekly": "W", "Monthly": "MS", "Yearly": "YS"}[step]
    _lines(pd.DataFrame({
        "Sales": sales.set_index("sale_date").total_amount.resample(rule).sum(),
        "Purchases": buys.set_index("purchase_date").total_amount.resample(rule).sum()}).fillna(0), {"MS": "%b %Y", "YS": "%Y"}.get(rule, "%d %b %y"))
    st.subheader("Revenue forecast, next 30 days")
    future, scores = _predict(sales.assign(series="Revenue"), "series", "total_amount",
                               extra={"festivals": festivals})
    if future.empty:
        st.info("Not enough sales history to forecast.")
    else:
        st.metric("Expected revenue", short_money(future.Revenue.sum()), border=True)
        if scores:
            # Daily low and high from past test errors.
            band = scores["range"]["Revenue"]
            future = future.assign(Low=(future.Revenue + band.low).clip(lower=0), High=future.Revenue + band.high)
        _lines(future)
        st.caption(f"Model: {scores['Model']}. Low and High show past test errors, not a guaranteed range."
                   if scores else "Short history: using the recent average.")
    st.subheader("Best-selling products")
    _table(sales.groupby("product")[["quantity", "total_amount"]].sum().nlargest(10, "total_amount"),
           "best_sellers", "Best-selling products")


def inventory(sales, items, extra=None, on_order=None):
    sold = _recent(sales, "sale_date", 90).groupby("product_id").quantity.sum()
    view = items[["product_name", "stock_quantity", "minimum_stock"]].copy()
    daily = items.product_id.map(sold).fillna(0) / 90
    view["sold_90_days"] = daily * 90
    view["days_of_stock"] = (view.stock_quantity / daily.where(daily > 0)).round()
    future, _ = _predict(sales, "product_id", "quantity", extra=extra)
    need = items.product_id.map(future.sum() if not future.empty else {}).fillna(0).astype(float)
    view["forecast_30_days"] = need.round()
    view["on_order"] = items.product_id.map(on_order or {}).fillna(0).astype(float)
    view["reorder_qty"] = np.ceil(need + view.minimum_stock - view.stock_quantity - view.on_order).clip(lower=0)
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
    kpi_cards([("Stock value at purchase price", short_money((items.stock_quantity * items.purchase_price).sum()))])

    def by_status(table):
        pick = st.multiselect("Status", ["Reorder", "Dead stock", "Overstock", "Healthy"])
        return table[table["Status"].isin(pick)] if pick else table

    _table(view, "stock_status", "Stock status", filters=by_status)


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
    _table(view.sort_values("revenue", ascending=False), "customer_analysis", "Customers")


def suppliers(buys):
    if buys.empty:
        st.info("Record purchases to compare suppliers.")
        return
    _table(buys.groupby("company_name").agg(spend=("total_amount", "sum"), orders=("purchase_date", "nunique"),
                                            last_purchase=("purchase_date", "max"))
           .sort_values("spend", ascending=False), "supplier_spend", "Suppliers")
    st.subheader("Average price by supplier")
    _table(buys.pivot_table(index="product", columns="company_name", values="purchase_price", aggfunc="mean"),
           "supplier_prices", "Average price by supplier", money=True)


def profitability(sales, costs):
    revenue, gross, spent = sales.total_amount.sum(), sales.profit.sum(), costs.amount.sum()
    kpi_cards([("Gross profit (estimate)", short_money(gross)), ("Net profit (estimate)", short_money(gross - spent)),
               ("Gross margin", f"{gross / revenue * 100 if revenue else 0:.1f}%")])
    _lines((_monthly(sales, "sale_date", "profit").sub(
        _monthly(costs, "expense_date", "amount"), fill_value=0)).rename("Net profit").to_frame(), "%b %Y")
    for label, key in (("By product", "product"), ("By category", "category")):
        st.subheader(label)
        _table(sales.groupby(key)[["total_amount", "profit"]].sum().sort_values("profit", ascending=False),
               f"profit_{key}", f"Profit {label.lower()}")
    st.subheader("Unusual expenses")
    typical = costs.groupby("category").amount.transform("median")
    odd = costs[(costs.amount > typical * 2)]
    if odd.empty:
        st.caption("No expense is over twice its category's usual amount.")
    else:
        _table(odd, "unusual_expenses", "Unusual expenses", date_column="Expense date")


def history(company_id, sales, extra=None):
    st.subheader("Forecast model accuracy (last 28 days)")
    rows, per_product = [], None
    for name, df, key, value in (("Revenue", sales.assign(series="Revenue"), "series", "total_amount"),
                                 ("Product demand", sales, "product_id", "quantity")):
        scores = _predict(df, key, value, extra=extra if key == "product_id" else None)[1]
        if scores:
            rows.append({"Forecast": name, **{k: v for k, v in scores.items() if k not in ("range", "by_series")}})
            if key == "product_id":
                per_product = scores["by_series"]
    if rows:
        _table(pd.DataFrame(rows), "forecast_accuracy", "Forecast accuracy")
    else:
        st.info("Accuracy needs at least 12 weeks of sales.")
    if per_product is not None:
        st.subheader("Demand accuracy by product")
        names = sales.drop_duplicates("product_id").set_index("product_id")["product"]
        _table(per_product.rename(index=names).rename_axis("product"), "demand_accuracy", "Demand accuracy")
    for title, rows, date_col, predicted, actual in (
            ("Demand", get_demand_predictions(company_id), "forecast_date", "predicted_quantity", "quantity"),
            ("Sales", get_sales_predictions(company_id), "prediction_date", "predicted_sales", "total_amount")):
        st.subheader(f"{title}: actual versus predicted")
        if not rows:
            st.info("No predictions yet. Make one with the predict buttons above.")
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
            kpi_cards([("MAE", f"{error.abs().mean():,.2f}"), ("RMSE", f"{(error ** 2).mean() ** 0.5:,.2f}"),
                       ("MAPE", f"{(error[nonzero].abs() / done.actual[nonzero]).mean() * 100:.1f}%"
                        if nonzero.any() else "n/a")])
        shown = df.drop(columns=["prediction_id", "product_id"])
        if title == "Sales":
            shown = shown.rename(columns={"actual": "actual_sales"})
        _table(shown, f"predictions_{title.lower()}", f"{title} predictions",
               date_column=date_col.replace("_", " ").capitalize())


# ---------- Smart advisor: restock plan, credit risk, idle stock ----------

def best_supplier(company_id, product, suppliers):
    """(supplier, price): the lowest of each supplier's latest price."""
    latest = {}
    for h in company_prices(company_id, product["product_id"]):      # newest first
        latest.setdefault(h["company_name"], float(h["purchase_price"]))
    choices = [(s, latest.get(s["company_name"], float(product["purchase_price"] or 0)))
               for s in sellers(product, suppliers)]
    return min(choices, key=lambda c: c[1]) if choices else (None, float(product["purchase_price"] or 0))


def pending_orders(company_id):
    """{product_id: quantity still to arrive} on orders that are waiting."""
    pending = {}
    for order in get_orders(company_id):
        if order["status"] == "Waiting":
            for item in get_order_items(company_id, order["order_id"]):
                left = item["quantity"] - (item.get("received_quantity") or 0)     # part may have arrived
                pending[item["product_id"]] = pending.get(item["product_id"], 0) + max(left, 0)
    return pending


def health(company_id):
    products = active(get_products(company_id))
    units = sold_recently(get_sale_lines(company_id), date.today())
    bills = get_sale_bills(company_id)
    score, parts = health_score(products, units, bills, get_sale_lines(company_id))
    st.subheader(f"Business health score: {score}/100")
    st.progress(score / 100)
    kpi_cards([(name, f"{value}/{full}") for (name, value), full in zip(parts.items(), (30, 30, 25, 15))])


def restock(company_id):
    """Restock plan that becomes order slips, then money lying in idle stock."""
    today = date.today()
    products = active(get_products(company_id))
    units = sold_recently(get_sale_lines(company_id), today)
    st.subheader("📦 Smart restock plan")
    cover = st.slider("Keep stock for how many days?", 7, 60, 14)
    on_order = pending_orders(company_id)

    suppliers = active(get_suppliers(company_id))
    orders, table, cost = {}, [], 0
    for n, row in enumerate(restock_plan(products, units, on_order, cover), start=1):
        p = row["product"]
        supplier, price = best_supplier(company_id, p, suppliers)
        cost += price * row["need"]
        table.append({"Sr No": n, "Product": label(p), "Stock": p["stock_quantity"],
                      "Sold per day": round(row["daily"], 1),
                      "Days left": "-" if row["days_left"] is None else str(int(row["days_left"])),
                      "Order": row["need"], "Best supplier": supplier["company_name"] if supplier else "None",
                      "Cost (₹)": round(price * row["need"], 2)})
        if supplier:
            orders.setdefault(supplier["supplier_id"], []).append(
                {"product_id": p["product_id"], "product_name": label(p), "packaging_type": p["packaging_type"], "quantity": row["need"]})

    if not table:
        st.success("No restock needed. Waiting orders are already counted.")
    else:
        kpi_cards([("Products to order", len(table)), ("Estimated cost", short_money(cost))])
        _table(pd.DataFrame(table), "restock_plan", "Restock plan")
        if can("Purchase", "New order") and st.button(f"⚡ Create {len(orders)} order slip(s)", type="primary"):
            made = sum(bool(create_order(company_id, supplier_id, today, items))
                       for supplier_id, items in orders.items())
            st.session_state["advisor_message"] = f"{made} order slip(s) created. See Purchase → Order History."
            st.rerun()
    message = st.session_state.pop("advisor_message", None)
    if message:
        st.success(message)

    # money lying in stock
    st.subheader("🧊 Money stuck in stock")
    idle = sorted(((float(p["purchase_price"] or 0) * p["stock_quantity"], p) for p in products
                   if p["stock_quantity"] > 0 and p["product_id"] not in units), key=lambda x: -x[0])
    st.write(f"₹{sum(v for v, _ in idle):,.2f} is in {len(idle)} product(s) with no sale in 30 days.")
    if idle:
        _table(pd.DataFrame([{"Sr No": n, "Product": label(p), "Stock": p["stock_quantity"], "Value (₹)": round(v, 2)}
                             for n, (v, p) in enumerate(idle, start=1)]), "idle_stock", "Money stuck in stock")
    st.caption("Based on the last 30 days of sales. These are estimates to support your decision.")


def credit(company_id):
    st.subheader("💳 Credit risk")
    risks = credit_risk(get_sale_bills(company_id), date.today())
    if not risks:
        st.success("No customer payment is pending.")
    shop = (get_company_details(company_id) or {}).get("company_name", "")
    if not risks:
        return
    rows, links = [], []
    for r in risks:
        rows.append({"Customer": r["name"], "Phone": r["phone"] or "-", "Pending (₹)": float(r["pending"]),
                     "Oldest bill (days)": r["days"], "Risk": r["level"]})
        text = f"Hello {r['name']}, a payment of Rs. {r['pending']:,.2f} is pending with {shop}. Thank you."
        links.append(f"https://wa.me/91{r['phone']}?text={quote(text)}" if r["phone"] else None)
    st.caption("Press View on a customer to send a reminder.")
    _table(pd.DataFrame(rows), "credit_risk", "Credit risk", links=links)


def festival_rows(company_id):
    return _fetch_all("SELECT festival_id, festival_date, name FROM festivals WHERE company_id=%s "
                      "ORDER BY festival_date", (company_id,))


def festival_editor(company_id):
    """Extra festival dates for the forecasts, added by the owner."""
    with st.expander("Festival calendar"):
        st.caption(f"Built-in dates run to {FESTIVALS.max():%d-%m-%Y}. Add later and local festivals here.")
        rows = festival_rows(company_id)
        if rows:
            _table(pd.DataFrame([{"Date": f"{pd.Timestamp(r['festival_date']):%Y-%m-%d}", "Festival": r["name"]}
                                 for r in rows]), "festivals", "Festival calendar")
        if st.session_state["user"]["role"] != "Admin":
            return
        day = st.date_input("Festival date", key="festival_date")
        name = st.text_input("Festival name", key="festival_name").strip()
        if st.button("Add festival", disabled=not name):
            _execute_commit("INSERT IGNORE INTO festivals(company_id, festival_date, name, created_by) "
                            "VALUES(%s,%s,%s,%s)", (company_id, day, name[:100], actor()))
            st.rerun()
        if rows:
            labels = {r["festival_id"]: f"{r['festival_date']} {r['name']}" for r in rows}
            chosen = st.selectbox("Remove a date", list(labels), format_func=labels.get)
            if st.button("Remove festival"):
                _execute_commit("DELETE FROM festivals WHERE company_id=%s AND festival_id=%s", (company_id, chosen))
                st.rerun()


def business_analytics_page_content(company_id):

    company = get_company_details(company_id)
    if not company:
        st.error("Company details not found.")
        return
    
    products = get_products(company_id)
    if not products:
        st.warning("No products available.")
        return

    view = section(["Sales & Profit", "Stock", "Customers & Suppliers", "Forecast"], "analytics")
    sales, buys, costs, items = load_data(company_id, products)
    names = dict(zip(items.product_id, items.product_name))     # IDs are the choices; names are labels
    added = pd.DatetimeIndex([row["festival_date"] for row in festival_rows(company_id)])
    on_order = pending_orders(company_id) if view == "Stock" else {}
    extra = (load_extra(company_id, sales, items)
             if view in ("Stock", "Forecast") else None)
    if extra:
        extra["festivals"] = added
    if pd.Timestamp.today() + pd.Timedelta(days=90) > FESTIVALS.union(added).max():
        st.warning("The festival calendar is ending. Add the coming dates in the Forecast tab.")
    if view == "Sales & Profit":
        health(company_id)
        st.subheader("📈 Sales and purchases")
        sales_purchases(sales, buys, added)
        st.subheader("💰 Profit")
        profitability(sales, costs)

    if view == "Stock":
        restock(company_id)
        with st.expander("All products: stock status"):
            inventory(sales, items, extra, on_order)
        with st.expander("More suggestions"):
            future, _ = _predict(sales, "product_id", "quantity", extra=extra)
            insights = business_insights(sales, items, future.sum() if not future.empty else pd.Series(dtype=float),
                                         on_order)
            st.caption("The restock quantities use the trained demand forecast. The other lists are fixed business "
                       "rules (counting and thresholds), not machine learning.")
            for title, table in insights.items():
                st.markdown(f"**{title}**")
                if table.empty:
                    st.caption("Nothing to suggest from the current data.")
                else:
                    _table(table, "insight_" + title.lower().replace(" ", "_").replace(",", ""), title)

    if view == "Customers & Suppliers":
        credit(company_id)
        st.subheader("👥 Customers")
        customers(sales)
        st.subheader("🤝 Suppliers")
        suppliers(buys)

    if view == "Forecast":
        tab1, tab2 = st.columns(2, border=True)     # demand and revenue side by side

        with tab1:
            st.subheader("Demand")

            product_id = st.selectbox(
                "Select Product",
                list(names),
                format_func=names.get,
                key="demand_product"
            )
            selected_product = names[product_id]

            prediction_date = st.date_input(
                "Select Prediction Date",
                value=date.today(),
                min_value=date.today(),
                max_value=date.today() + timedelta(days=89),
                key="demand_date"
            )

            if st.button("Predict Demand", key="predict_demand_button", type="primary", width="stretch"):
                try:
                    result = _on_date(sales, "product_id", "quantity", product_id, prediction_date, extra)

                    if result is None:
                        st.warning(
                            "Not enough historical sales data for this product. "
                            "This product needs at least one sale before today."
                        )
                    else:
                        predicted_quantity, low, high = result
                        st.success(f"Predicted Demand: {round(predicted_quantity)} units")
                        if low is not None:
                            st.caption(f"Likely range from past errors: {low:.0f} to {high:.0f} units (not guaranteed).")
                        save_demand_prediction(company_id, product_id, prediction_date, round(predicted_quantity))
                        st.info(
                            f"For {selected_product} on "
                            f"{prediction_date.strftime('%d-%m-%Y')}"
                        )
                except Exception as e:
                    log.exception("Demand prediction failed: %s", e)
                    st.error("The demand prediction could not be completed. Please try again.")

        with tab2:
            st.subheader("Revenue")

            product_id = st.selectbox(
                "Select Product",
                list(names),
                format_func=names.get,
                key="sales_product"
            )
            selected_product = names[product_id]

            prediction_date = st.date_input(
                "Select Prediction Date",
                value=date.today(),
                min_value=date.today(),
                max_value=date.today() + timedelta(days=89),
                key="sales_date"
            )

            product = next(p for p in products if p["product_id"] == product_id)
            offers = {"Standard price": product.get("selling_price"), "Retail price": product.get("retail_price"),
                      "Direct customer price": product.get("direct_price")}
            for row in _fetch_all("SELECT customer_name, price FROM customer_prices WHERE company_id=%s "
                                  "AND product_id=%s", (company_id, product_id)):
                offers[f"Special price: {row['customer_name']}"] = row["price"]
            offers = {name: float(value) for name, value in offers.items() if value}
            price_type = st.selectbox("Price Type", list(offers) or ["Standard price"], key=f"price_type_{product_id}")
            selling_price = st.number_input(
                "Selling Price per Unit (₹)",
                min_value=0.0,
                value=offers.get(price_type, 0.0),
                step=1.0,
                key=f"sales_price_{product_id}_{price_type}"
            )
            discount = st.number_input("Planned Discount (%)", min_value=0.0, max_value=90.0, value=0.0,
                                       step=1.0, key="sales_discount")

            if st.button("Forecast Sales", key="forecast_sales_button", type="primary", width="stretch"):
                try:
                    # A changed standard price or a planned discount is passed to the demand model
                    plan_price = None
                    if extra and price_type == "Standard price" and extra["usual"].get(product_id):
                        plan_price = selling_price / extra["usual"][product_id]
                    plan = {product_id: (plan_price, discount / 100 if discount else None)}
                    result = _on_date(sales, "product_id", "quantity", product_id, prediction_date,
                                      {**extra, "plan": plan} if extra else None)

                    if result is None:
                        st.warning(
                            "Not enough historical sales data for this product. "
                            "This product needs at least one sale before today."
                        )
                    elif selling_price <= 0:
                        st.warning("Enter a selling price greater than zero.")
                    else:
                        number, low, high = result
                        units = round(number)
                        net_price = round(selling_price * (1 - discount / 100), 2)
                        predicted_sales = round(units * net_price, 2)
                        st.success(f"Expected Revenue: ₹{predicted_sales:,.2f} "
                                   f"({units} units × ₹{net_price:,.2f})")
                        if low is not None:
                            st.caption(f"Likely range from past errors: ₹{round(low) * net_price:,.2f} to "
                                       f"₹{round(high) * net_price:,.2f} (not guaranteed).")
                        save_sales_prediction(company_id, product_id, prediction_date, units,
                                              net_price, predicted_sales)
                        st.info(
                            f"For {selected_product} on "
                            f"{prediction_date.strftime('%d-%m-%Y')}"
                        )

                except Exception as e:
                    log.exception("Sales forecast failed: %s", e)
                    st.error("The sales forecast could not be completed. Please try again.")

        if st.toggle("Show forecast accuracy and past predictions"):
            history(company_id, sales, extra)
        festival_editor(company_id)


def business_analytics_page(company_id):
    header(company_id, "Business Analytics", "Demand forecasting, revenue outlook and insights.")
    business_analytics_page_content(company_id)