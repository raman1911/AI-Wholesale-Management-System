"""Exact money and quantity values."""
from decimal import Decimal, ROUND_HALF_UP


def money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def quantity(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.001"), ROUND_HALF_UP)


def show_quantity(value):
    """2 instead of 2.0, but 2.5 stays 2.5."""
    value = quantity(value)
    return int(value) if value == int(value) else float(value)