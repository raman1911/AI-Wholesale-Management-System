import pandas as pd
from sklearn.linear_model import LinearRegression
from database.sales_db import get_sales_data_for_ml

# Prepare Product Sales Data
def prepare_product_sales(company_id, product_id):
    data = get_sales_data_for_ml(company_id)

    if not data:
        return None

    df = pd.DataFrame(data)

    # Select product only
    df = df[df["product_id"] == product_id]

    if len(df) < 2:
        return None

    # Convert date
    df["sale_date"] = pd.to_datetime(df["sale_date"])

    # Create time features
    df["day"] = df["sale_date"].dt.day
    df["month"] = df["sale_date"].dt.month
    df["year"] = df["sale_date"].dt.year

    return df

# Train Demand Model
def train_demand_model(company_id, product_id):
    df = prepare_product_sales(company_id, product_id)

    if df is None:
        return None

    X = df[["day", "month", "year"]]
    y = df["quantity"]
    model = LinearRegression()

    model.fit(X, y)

    return model

# Predict Future Demand
def predict_product_demand(company_id, product_id, day, month, year):
    model = train_demand_model(company_id, product_id)

    if model is None:
        return None

    future_data = pd.DataFrame([{"day": day, "month": month, "year": year}])
    prediction = model.predict(future_data)
    demand = round(float(prediction[0]))

    if demand < 0:
        demand = 0

    return demand