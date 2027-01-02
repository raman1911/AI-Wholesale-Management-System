"""Stock and payment rules against a real temporary database."""
from datetime import date

import pytest

pytestmark = pytest.mark.db
DETAILS = {"customer_type": "Shopkeeper", "shop_name": "Shop", "address": "Road", "gstin": ""}


def test_stock_payments_edit_and_cancel(database):
    from database.core_db import _fetch_one
    from database.migrations import migrate
    from database.products_db import save_product
    from database.users_db import register_company
    from services.bill_service import cancel_bill, refund
    from services.sales_service import add_payments, complete_sale

    migrate()
    saved, message = register_company("Test Co", "Tester", "Wholesale", "", "9000000000", "", "Test address",
                                      "City", "Punjab", "143001", "test_owner", "Test@12345")
    assert saved, message
    company = _fetch_one("SELECT company_id FROM users WHERE username=%s", ("test_owner",))["company_id"]
    product = save_product(company, None, {"product_name": "Tea", "purchase_price": 80, "selling_price": 100, "stock_quantity": 10, "minimum_stock": 2}, [], date.today())
    assert product

    def one(column, table, bill=None):
        where = " AND bill_number=%s" if bill else ""
        return _fetch_one(f"SELECT {column} AS n FROM {table} WHERE company_id=%s{where}",
                          (company, bill) if bill else (company,))["n"]

    def sell(quantity, cash=None, **more):
        item = {"product_id": product, "product_name": "Tea", "quantity": quantity, "selling_price": 100}
        payments = {"Cash": cash} if cash is not None else None
        return complete_sale(company, "Asha", "9111111111", date.today(), [item], DETAILS,
                             payments=payments, **more)

    # More than the stock, or more money than the bill: nothing is saved
    assert sell(11, 0)["status"] == "INSUFFICIENT_STOCK"
    assert sell(2, 500)["status"] == "ERROR" and one("stock_quantity", "products") == 10

    # Sell 4 for 400 and receive 150 now
    result = sell(4, 150)
    assert result["status"] == "SUCCESS", result
    bill = result["bill_number"]
    assert one("stock_quantity", "products") == 6 and one("SUM(amount)", "sale_payments", bill) == 150

    # Only the 250 still due can be received
    assert not add_payments(company, bill, {"Cash": 300}, date.today())
    assert add_payments(company, bill, {"Cash": 250}, date.today())
    assert one("SUM(amount)", "sale_payments", bill) == 400
    assert not refund(company, "sale", 0, bill, 50, "Cash", date.today())      # nothing is owed back

    # The cost is the one at the time of sale, even after the price changes and the bill is edited
    assert one("cost_price", "sales", bill) == 80
    assert save_product(company, product, {"purchase_price": 95}, [], date.today())
    edit = sell(4, edit_bill=bill, reason="Test")
    assert edit["status"] == "SUCCESS", edit
    assert one("cost_price", "sales", bill) == 80 and one("stock_quantity", "products") == 6

    # Cancelling restores the stock and removes the sale, keeping a copy
    done, message = cancel_bill(company, bill, "Test")
    assert done, message
    assert one("stock_quantity", "products") == 10
    assert one("COUNT(*)", "sales") == 0 and one("COUNT(*)", "cancelled_bills") == 2