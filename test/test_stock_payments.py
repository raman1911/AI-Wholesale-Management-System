"""Stock and payment rules, run against a real but EMPTY test database. It writes data there.
Create a database with "test" in its name, add TEST_DB_NAME=that_name to .env, then run:
    python test/test_stock_payments.py"""
import os
import sys
import uuid
from datetime import date

from dotenv import load_dotenv

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

load_dotenv()
name = os.getenv("TEST_DB_NAME") or ""
if "test" not in name.lower() or name == os.getenv("DB_NAME"):
    sys.exit("Stopped: set TEST_DB_NAME in .env to a separate database with 'test' in its name.")
os.environ["DB_NAME"] = name      # set before the app connects, so live data is never touched

from database.auth_db import register_company
from database.inventory_db import add_product
from database.migrations import migrate
from database.utils_db import _fetch_one
from services.bill_service import cancel_bill, refund
from services.sales_service import add_payments, complete_sale

migrate()

tag = uuid.uuid4().hex[:8]
saved, message = register_company(f"Test {tag}", "Tester", "Wholesale", "", "9000000000", "", "Test address",
                                  "City", "Punjab", "143001", f"test_{tag}", "Test@12345")
assert saved, message
company = _fetch_one("SELECT company_id FROM users WHERE username=%s", (f"test_{tag}",))["company_id"]
product = add_product(company, "Tea", "Grocery", "Brand", "pcs", 80, 100, 10, 2, "")
assert product


def stock():
    return _fetch_one("SELECT stock_quantity FROM products WHERE company_id=%s AND product_id=%s",
                      (company, product))["stock_quantity"]


def paid(bill):
    return _fetch_one("SELECT COALESCE(SUM(amount),0) AS n FROM sale_payments WHERE company_id=%s "
                      "AND bill_number=%s", (company, bill))["n"]


def sell(quantity, cash):
    details = {"customer_type": "Shopkeeper", "shop_name": "Shop", "address": "Road", "gstin": ""}
    item = {"product_id": product, "product_name": "Tea", "quantity": quantity, "selling_price": 100}
    return complete_sale(company, "Asha", "9111111111", date.today(), [item], details, payments={"Cash": cash})


# More than the stock, or more money than the bill: nothing is saved
assert sell(11, 0)["status"] == "INSUFFICIENT_STOCK" and stock() == 10
assert sell(2, 500)["status"] == "ERROR" and stock() == 10

# Sell 4 for 400 and receive 150 now
result = sell(4, 150)
assert result["status"] == "SUCCESS", result
bill = result["bill_number"]
assert stock() == 6 and paid(bill) == 150

# Only the 250 still due can be received
assert not add_payments(company, bill, {"Cash": 300}, date.today())
assert add_payments(company, bill, {"Cash": 250}, date.today()) and paid(bill) == 400
assert not refund(company, "sale", 0, bill, 50, "Cash", date.today())      # nothing is owed back

# Cancelling restores the stock and removes the sale, keeping a copy
done, message = cancel_bill(company, bill, "Test")
assert done, message
assert stock() == 10
assert _fetch_one("SELECT COUNT(*) AS n FROM sales WHERE company_id=%s", (company,))["n"] == 0
assert _fetch_one("SELECT COUNT(*) AS n FROM cancelled_bills WHERE company_id=%s", (company,))["n"] == 1
print("All checks passed.")