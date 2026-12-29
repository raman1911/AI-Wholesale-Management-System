"""The price a customer pays: a special price first, then their price category, else the selling price."""
COLUMNS = {"Selling price": "selling_price", "Retail price": "retail_price", "Direct price": "direct_price",
           "MRP": "mrp"}
BY_TYPE = {"Shopkeeper": "Retail price", "Direct customer": "Direct price"}


def price_for(product, customer, kind, name, phone, special):
    """special is the list of saved customer prices for this product."""
    rows = [r for r in special if r["customer_name"].lower() == name.lower()
            and r["customer_phone"] in (phone, "", None)]
    if name and rows:
        return float(max(rows, key=lambda r: r["customer_phone"] == phone)["price"])
    category = (customer or {}).get("price_category") or BY_TYPE.get(kind, "Selling price")
    return float(product.get(COLUMNS.get(category, "selling_price")) or product["selling_price"] or 0)