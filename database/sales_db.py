from .utils_db import _fetch_all
import pandas as pd

def get_sales_orders(company_id, search=None):
    query = """SELECT s.sale_id, s.product_id, s.bill_number, s.sale_date, s.quantity, s.selling_price, s.total_amount, s.customer_name, s.customer_phone, pr.product_name, s.created_at
    FROM sales s
    LEFT JOIN products pr
    ON s.product_id = pr.product_id
    WHERE s.company_id = %s"""

    params = [company_id]

    if search:
        query += """ AND (s.bill_number LIKE %s OR s.customer_name LIKE %s OR s.customer_phone LIKE %s OR pr.product_name LIKE %s)"""

        like_search = f"%{search}%"

        params.extend([like_search, like_search, like_search, like_search])

    query += """ ORDER BY s.sale_id DESC"""

    return _fetch_all(query, params)

def get_sales_data_for_ml(company_id):
    query = """SELECT sales.sale_id, sales.product_id, sales.quantity, sales.selling_price, sales.total_amount, sales.sale_date, products.product_name FROM sales
    JOIN products
    ON sales.product_id = products.product_id
    WHERE sales.company_id = %s
    ORDER BY sales.sale_date"""

    return pd.DataFrame(_fetch_all(query, (company_id,)))