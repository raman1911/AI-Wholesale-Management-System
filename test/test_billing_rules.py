"""GST, prices, account lock and permissions. Needs the installed libraries, but no database.
Run: python test/test_billing_rules.py"""
import os
import sys
from types import SimpleNamespace

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import utils.access
from database.auth_db import next_failure
from utils.gst import check_digit_ok, line_taxes, price_parts, split_gst
from utils.numbers import money
from utils.pricing import price_for


def line(price, quantity, rate, inclusive=False):
    return {"selling_price": price, "quantity": quantity, "gst_rate": rate, "tax_inclusive": inclusive}


def amounts(*values):
    return tuple(money(v) for v in values)


# GST added on top, and GST already inside the price: (taxable, gst, added)
assert line_taxes([line(100, 2, 18)]) == [amounts(200, 36, 36)]
assert line_taxes([line(118, 1, 18, True)]) == [amounts(100, 18, 0)]
# A bill discount is shared by line value, before GST
assert line_taxes([line(100, 1, 5), line(200, 1, 5)], discount=30) == [amounts(90, "4.50", "4.50"),
                                                                       amounts(180, 9, 9)]
assert price_parts(100, 5, False) == amounts(100, 5, 105)

# Same state: CGST + SGST add up to the GST, even with an odd paisa. Other state: IGST.
assert split_gst("10.01", "03ABC", "03XYZ") == amounts("5.01", "5.00", 0)
assert split_gst(10, "03ABC", "07XYZ") == amounts(0, 0, 10)
assert split_gst(10, "03ABC", "") == amounts(5, 5, 0)
assert check_digit_ok("27AAPFU0939F1ZV") and not check_digit_ok("27AAPFU0939F1ZA")

# Which price a customer pays
product = {"selling_price": 100, "retail_price": 90, "direct_price": None}
assert price_for(product, None, "Shopkeeper", "", "", []) == 90
assert price_for(product, None, "Direct customer", "", "", []) == 100       # no direct price saved
special = [{"customer_name": "Asha", "customer_phone": "", "price": 80}]
assert price_for(product, None, "Shopkeeper", "asha", "99", special) == 80

# The 5th wrong password locks the account, each new lock for longer, up to one hour
assert next_failure(0, 0)[3:] == (4, 0)
assert [next_failure(4, n)[4] for n in (0, 1, 10)] == [60, 300, 3600]


# Permissions
def can_as(role, page, action="View", permissions=None):
    user = {"role": role, "permissions": permissions}
    utils.access.st = SimpleNamespace(session_state={"user": user})
    return utils.access.can(page, action)


assert can_as("Admin", "Sales", "Cancel bill")
assert can_as("Sales Person", "Sales", "New sale") and not can_as("Sales Person", "Sales", "Cancel bill")
assert not can_as("Store Keeper", "Sales")
assert not can_as("Manager", "Products", permissions={})     # the owner removed all access
print("All checks passed.")