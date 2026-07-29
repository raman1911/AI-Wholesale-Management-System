import pandas as pd
from database.sales_db import get_sales_data_for_ml
from database.products_db import get_products

# Prepare Sales Data
def prepare_sales_analysis(company_id):
    sales_data = get_sales_data_for_ml(company_id)

    if not sales_data:
        return None

    df = pd.DataFrame(sales_data)

    return df

# Best Selling Product
def get_best_selling_product(company_id):
    df = prepare_sales_analysis(company_id)

    if df is None or df.empty:
        return None

    product_sales = (df.groupby("product_name")["quantity"].sum().sort_values(ascending=False))

    return product_sales.index[0]

# Highest Revenue Product
def get_highest_revenue_product(company_id):
    df = prepare_sales_analysis(company_id)

    if df is None or df.empty:
        return None

    revenue = (df.groupby("product_name")["total_amount"].sum().sort_values(ascending=False))

    return revenue.index[0]

# Low Stock Recommendation
def get_stock_recommendations(company_id):
    products = get_products(company_id)

    if not products:
        return []

    product_df = pd.DataFrame(products)

    low_stock = product_df[ product_df["stock_quantity"] <= product_df["minimum_stock"]]

    if low_stock.empty:
        return []

    return low_stock[["product_name", "stock_quantity", "minimum_stock"]].to_dict("records")

# Complete AI Recommendation
def generate_business_recommendations(company_id):
    recommendations = []
    best_product = get_best_selling_product(company_id)

    if best_product:
        recommendations.append(f"🔥 Increase stock of {best_product}. It has the highest sales demand.")

    revenue_product = get_highest_revenue_product(company_id)

    if revenue_product:
        recommendations.append(f"💰 Focus on {revenue_product}. It generates maximum revenue.")

    low_stock = get_stock_recommendations(company_id)

    for item in low_stock:
        recommendations.append(f"⚠️ Restock {item['product_name']} because stock is below required level.")

    if not recommendations:
        recommendations.append("✅ Business inventory and sales performance look healthy.")

    return recommendations