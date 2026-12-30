from .utils_db import _execute_commit, _fetch_all, actor


def save_sales_prediction(company_id, product_id, prediction_date, quantity, selling_price, predicted_sales):
    return bool(_execute_commit("""INSERT INTO sales_prediction_history(company_id, product_id, prediction_date,
        quantity, selling_price, predicted_sales, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s)""",
        (company_id, product_id, prediction_date, quantity, selling_price, predicted_sales, actor())))


def get_sales_predictions(company_id):
    return _fetch_all("""SELECT sp.prediction_id, sp.product_id, p.product_name, sp.prediction_date, sp.quantity,
        sp.selling_price, sp.predicted_sales, sp.created_at FROM sales_prediction_history sp
        JOIN products p ON sp.product_id=p.product_id AND p.company_id=sp.company_id
        WHERE sp.company_id=%s ORDER BY sp.prediction_id DESC""", (company_id,))