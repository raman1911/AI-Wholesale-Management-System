from .utils_db import _execute_commit, _fetch_all, actor


def save_demand_prediction(company_id, product_id, forecast_date, predicted_quantity):
    return bool(_execute_commit("""INSERT INTO demand_prediction_history(company_id, product_id, forecast_date,
        predicted_quantity, created_by) VALUES(%s,%s,%s,%s,%s)""",
                                (company_id, product_id, forecast_date, predicted_quantity, actor())))


def get_demand_predictions(company_id):
    return _fetch_all("""SELECT dp.prediction_id, dp.product_id, p.product_name, dp.forecast_date,
        dp.predicted_quantity, dp.created_at FROM demand_prediction_history dp
        JOIN products p ON dp.product_id=p.product_id AND p.company_id=dp.company_id
        WHERE dp.company_id=%s ORDER BY dp.prediction_id DESC""", (company_id,))