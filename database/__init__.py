from .core_db import connect_db
from .users_db import login_user, register_company, get_company_details
from .products_db import (
    get_products,
    get_product_by_id,
    get_low_stock_products,
    add_product,
    update_product,
    delete_product)
from .purchases_db import get_suppliers
from .purchases_db import get_purchase_orders
from .sales_db import get_sales_orders, get_sales_data_for_ml
from .sales_db import save_demand_prediction, get_demand_predictions
from .sales_db import save_sales_prediction, get_sales_predictions

__all__ = [
    "connect_db",
    "login_user",
    "register_company",
    "get_company_details",
    "add_product",
    "delete_product",
    "get_product_by_id",
    "get_products",
    "update_product",
    "get_suppliers",
    "get_purchase_orders",
    "get_sales_orders",
    "get_sales_data_for_ml",
    "save_demand_prediction",
    "get_demand_predictions",
    "save_sales_prediction",
    "get_sales_predictions",
]