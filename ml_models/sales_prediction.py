import pandas as pd
from sklearn.linear_model import LinearRegression
from database.sales_db import get_sales_data_for_ml

# Prepare Sales Data
def prepare_sales_data(company_id):
    data = get_sales_data_for_ml(company_id)

    if not data:
        return None

    df = pd.DataFrame(data)
    df["sale_date"] = pd.to_datetime(df["sale_date"])
    df["day"] = df["sale_date"].dt.day
    df["month"] = df["sale_date"].dt.month
    df["year"] = df["sale_date"].dt.year

    return df

# Train Sales Prediction Model
def train_sales_model(company_id):
    df = prepare_sales_data(company_id)

    if df is None or len(df) < 2:
        return None

    X = df[["day", "month", "year", "quantity", "selling_price"]]
    y = df["total_amount"]
    model = LinearRegression()

    model.fit(X, y)

    return model

# Predict Future Sales
def predict_sales(company_id, day, month, year, quantity, selling_price):

    model = train_sales_model(company_id)

    if model is None:
        return None

    prediction_data = pd.DataFrame([{"day": day, "month": month, "year": year, "quantity": quantity, "selling_price": selling_price}])

    prediction = model.predict(prediction_data)

    return round(float(prediction[0]), 2)