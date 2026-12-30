"""Money and stock rules. No database needed."""
from services.sales_service import combine_items
from utils.helpers import money, show_quantity


def test_combine_items_and_money():
    lines = [{"product_id": 1, "quantity": 2.5}, {"product_id": "1", "quantity": 0.5}]
    assert [(i["product_id"], show_quantity(i["quantity"])) for i in combine_items(lines)] == [(1, 3)]
    assert combine_items([{"product_id": 1, "quantity": 0}]) is None
    assert money(0.1) + money(0.2) == money("0.30")