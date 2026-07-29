from ml_models.sales_prediction import predict_sales


result = predict_sales(
    company_id=1,
    day=30,
    month=8,
    year=2026,
    quantity=25,
    selling_price=500
)


print(result)