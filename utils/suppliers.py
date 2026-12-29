"""Which suppliers can we buy a product from?"""
import json


def clean(text):
    """Lower case with single spaces, so names compare fairly."""
    return f" {' '.join((text or '').lower().split())} "


def sellers(product, suppliers):
    """Only suppliers whose product names include this product."""
    name = clean(product["product_name"])
    return [s for s in suppliers
            if name.strip() and any(clean(n) == name
                                    for n in (s["product_names"] or "").split(","))]


def active(rows):
    """Leaves out products or suppliers marked Inactive."""
    return [row for row in rows if row.get("is_active") != 0]


def size(product):
    """Pack size like '5 kg'."""
    quantity = float(product.get("unit_quantity") or 0)
    return f"{quantity:g} {product.get('unit') or ''}".strip() if quantity else ""


def label(product):
    pack = size(product)
    return f"{product['product_name']} ({pack})" if pack else product["product_name"]


def base_size(product):
    """Pack size in the smallest unit, so 1 kg and 1000 g compare as equal."""
    unit = (product.get("unit") or "").strip().lower()
    quantity = float(product.get("unit_quantity") or 0) * (1000 if unit in ("kg", "l") else 1)
    return quantity, {"kg": "g", "l": "ml"}.get(unit, unit)


def kind_of(product):
    """Everything except the pack size that tells one product from another."""
    specs = json.loads(product.get("specifications") or "{}")
    return (clean(product.get("product_name")), clean(product.get("brand")),
            clean(product.get("package_type")), int(product.get("units_per_pack") or 0),
            tuple(sorted((clean(name), clean(str(value))) for name, value in specs.items())))


def identity(product):
    """Two products with the same identity are the same product."""
    return kind_of(product), base_size(product)


def find_duplicate(products, new, skip_id=None):
    """The saved product that matches the new one, or None."""
    wanted = identity(new)
    return next((p for p in products if p["product_id"] != skip_id and identity(p) == wanted), None)


def size_problem(products, new, purchase, selling, skip_id=None):
    """A bigger pack of the same product needs higher prices, a smaller pack lower prices."""
    mine, unit = base_size(new)
    for p in products:
        if p["product_id"] == skip_id or kind_of(p) != kind_of(new):
            continue
        other, other_unit = base_size(p)
        if not mine or not other:
            return "The same product in another size needs a pack size (edit the old one first)."
        if unit != other_unit or mine == other:
            continue
        for price, old, word in ((purchase, p["purchase_price"], "Purchase"), (selling, p["selling_price"], "Selling")):
            old = float(old or 0)
            if price and old and (price - old) * (mine - other) <= 0:
                return f"{word} price must be {'more' if mine > other else 'less'} than ₹{old:,.2f} of the {size(p)} pack."
    return None