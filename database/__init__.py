from .connection_db import connect_db
from .auth_db import login_user, register_company
from .products_db import (
    get_products,
    get_product_by_id,
    get_low_stock_products,
    add_product,
    update_product,
    delete_product
)
from .dealers_db import (
    add_dealer,
    delete_dealer,
    get_dealer_by_id,
    get_dealers,
    update_dealer,
)
from .purchases_db import add_purchase, get_purchase_orders
from .sales_db import (
    add_sale,
    get_sales_orders,
    get_sales_data_for_ml
)



__all__ = [
    "connect_db",
    "login_user",
    "register_company",
    "add_product",
    "delete_product",
    "get_product_by_id",
    "get_products",
    "update_product",
    "add_dealer",
    "delete_dealer",
    "get_dealer_by_id",
    "get_dealers",
    "update_dealer",
    "add_purchase",
    "get_purchase_orders",
    "add_sale",
    "get_sales_orders",
]

