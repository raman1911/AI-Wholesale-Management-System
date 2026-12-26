"""Which suppliers can we buy a product from?"""


def clean(text):
    """Lower case with single spaces, so names compare fairly."""
    return f" {' '.join((text or '').lower().split())} "


def sellers(product, suppliers):
    """Only suppliers whose product names include this product."""
    name = clean(product["product_name"])
    return [s for s in suppliers
            if name.strip() and any(n.strip() and (clean(n) in name or name in clean(n))
                                    for n in (s["product_names"] or "").split(","))]


def size(product):
    """Pack size like '5 kg'."""
    quantity = float(product.get("unit_quantity") or 0)
    return f"{quantity:g} {product.get('unit') or ''}".strip() if quantity else ""


def label(product):
    pack = size(product)
    return f"{product['product_name']} ({pack})" if pack else product["product_name"]


def size_problem(products, name, quantity, unit, purchase, selling, skip_id=None):
    """Same name needs a different size, and a bigger pack needs higher prices."""
    def base(q, u):
        u = (u or "").lower()
        return float(q or 0) * (1000 if u in ("kg", "l") else 1), {"kg": "g", "l": "ml"}.get(u, u)

    mine, kind = base(quantity, unit)
    for p in products:
        if p["product_id"] == skip_id or p["product_name"].strip().lower() != name.lower():
            continue
        other, other_kind = base(p.get("unit_quantity"), p.get("unit"))
        if not mine or not other:
            return "Products with the same name need a unit quantity (edit the old one first)."
        if kind != other_kind:
            continue
        if mine == other:
            return f"{name} of this size already exists."
        for new, old, word in ((purchase, p["purchase_price"], "Purchase"), (selling, p["selling_price"], "Selling")):
            old = float(old or 0)
            if new and old and (new - old) * (mine - other) <= 0:
                return f"{word} price must be {'more' if mine > other else 'less'} than ₹{old:,.2f} of the {size(p)} pack."
    return None