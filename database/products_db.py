"""products_db: inventory_db, stock_db, product_details_db in one file."""
from datetime import date
from utils.helpers import money, quantity, quantity as qty, show_quantity
from database.core_db import DatabaseError, _execute_commit, _fetch_all, _fetch_one, actor, transaction

UNASSIGNED = "Not assigned"
NO_RACK = "This product doesn't have an assigned rack in this warehouse."


def add_row(table, data):
    """Returns the new id, or None (for example when the name already exists)."""
    data = {**data, "created_by": actor()}
    columns, places = ", ".join(data), ", ".join(["%s"] * len(data))
    return _execute_commit(f"INSERT INTO {table}({columns}) VALUES({places})", tuple(data.values()), fetch_lastrow=True)


def update_row(table, key, company_id, row_id, data):
    data = {**data, "updated_by": actor()}
    changes = ", ".join(f"{column}=%s" for column in data)
    return _execute_commit(f"UPDATE {table} SET {changes} WHERE company_id=%s AND {key}=%s",
                           (*data.values(), company_id, row_id))


def delete_row(table, key, company_id, row_id):
    return _execute_commit(f"DELETE FROM {table} WHERE company_id=%s AND {key}=%s", (company_id, row_id))


def rows_of(table, company_id, order):
    return _fetch_all(f"SELECT * FROM {table} WHERE company_id=%s ORDER BY {order}", (company_id,))


# ---- categories, brands and packaging types. Products store their names, so a rename updates the products too.
def get_categories(company_id):
    return rows_of("categories", company_id, "parent, name")


def get_brands(company_id):
    return rows_of("brands", company_id, "name")


def get_packaging_types(company_id):
    return rows_of("packaging_types", company_id, "name")


def get_measure_units(company_id):
    return rows_of("measure_units", company_id, "name")


def import_from_products(company_id):
    """Adds the categories, brands, packaging types and units already typed on products to the master lists."""
    products = _fetch_all("SELECT category, sub_category, brand, packaging_type, unit_measure FROM products WHERE company_id=%s",
                          (company_id,))
    have_c = {(c["parent"].lower(), c["name"].lower()) for c in get_categories(company_id)}
    have_b = {b["name"].lower() for b in get_brands(company_id)}
    have_p = {x["name"].lower() for x in get_packaging_types(company_id)}
    have_u = {str(u.get(f) or "").lower() for u in get_measure_units(company_id) for f in ("name", "symbol")}
    for p in products:
        measure = (p["unit_measure"] or "").strip()
        if measure and measure.lower() not in have_u:
            add_row("measure_units", {"company_id": company_id, "name": measure, "symbol": measure,
                                      "unit_type": "Other", "is_active": 1})
            have_u.add(measure.lower())
        main, sub = (p["category"] or "").strip(), (p["sub_category"] or "").strip()
        for parent, name in (("", main), (main, sub)):
            if name and (parent.lower(), name.lower()) not in have_c:
                add_row("categories", {"company_id": company_id, "parent": parent, "name": name, "is_active": 1})
                have_c.add((parent.lower(), name.lower()))
        brand, pack = (p["brand"] or "").strip(), (p["packaging_type"] or "").strip()
        if brand and brand.lower() not in have_b:
            add_row("brands", {"company_id": company_id, "name": brand, "is_active": 1})
            have_b.add(brand.lower())
        if pack and pack.lower() not in have_p:
            add_row("packaging_types", {"company_id": company_id, "name": pack, "factor": 1, "is_active": 1})
            have_p.add(pack.lower())


def rename_category(company_id, row, name, description, active):
    try:
        with transaction() as cursor:
            cursor.execute("""UPDATE categories SET name=%s, description=%s, is_active=%s, updated_by=%s
                              WHERE company_id=%s AND category_id=%s""",
                           (name, description, active, actor(), company_id, row["category_id"]))
            if name != row["name"]:
                if row["parent"]:
                    cursor.execute("""UPDATE products SET sub_category=%s
                                      WHERE company_id=%s AND category=%s AND sub_category=%s""",
                                   (name, company_id, row["parent"], row["name"]))
                else:
                    cursor.execute("UPDATE products SET category=%s WHERE company_id=%s AND category=%s",
                                   (name, company_id, row["name"]))
                    cursor.execute("UPDATE categories SET parent=%s WHERE company_id=%s AND parent=%s",
                                   (name, company_id, row["name"]))
        return True
    except DatabaseError:
        return False


def category_use(company_id, row):
    if row["parent"]:
        query = "SELECT product_name FROM products WHERE company_id=%s AND category=%s AND sub_category=%s"
        params = (company_id, row["parent"], row["name"])
    else:
        query, params = "SELECT product_name FROM products WHERE company_id=%s AND category=%s", (company_id, row["name"])
    return [r["product_name"] for r in _fetch_all(query, params)]


def delete_category(company_id, row, move_to=None):
    """A category in use is deleted only after its products are moved to move_to (a category row)."""
    if category_use(company_id, row) and not move_to:
        return False
    if not row["parent"] and any(c["parent"] == row["name"] for c in get_categories(company_id)):
        return False     # delete or move the subcategories first
    try:
        with transaction() as cursor:
            if move_to and row["parent"]:
                cursor.execute("""UPDATE products SET category=%s, sub_category=%s
                                  WHERE company_id=%s AND category=%s AND sub_category=%s""",
                               (move_to["parent"], move_to["name"], company_id, row["parent"], row["name"]))
            elif move_to:
                cursor.execute("UPDATE products SET category=%s, sub_category='' WHERE company_id=%s AND category=%s",
                               (move_to["name"], company_id, row["name"]))
            cursor.execute("DELETE FROM categories WHERE company_id=%s AND category_id=%s",
                           (company_id, row["category_id"]))
        return True
    except DatabaseError:
        return False


def rename_brand(company_id, table, column, key, row, data):
    """table is brands. column is the products column that stores the name."""
    data = {**data, "updated_by": actor()}
    try:
        with transaction() as cursor:
            changes = ", ".join(f"{c}=%s" for c in data)
            cursor.execute(f"UPDATE {table} SET {changes} WHERE company_id=%s AND {key}=%s",
                           (*data.values(), company_id, row[key]))
            if data["name"] != row["name"]:
                cursor.execute(f"UPDATE products SET {column}=%s WHERE company_id=%s AND {column}=%s",
                               (data["name"], company_id, row["name"]))
        return True
    except DatabaseError:
        return False


def name_use(company_id, column, name):
    return _fetch_all(f"SELECT product_name FROM products WHERE company_id=%s AND {column}=%s", (company_id, name))


def delete_brand(company_id, table, column, key, row, move_to=None):
    if name_use(company_id, column, row["name"]) and not move_to:
        return False
    try:
        with transaction() as cursor:
            if move_to:
                cursor.execute(f"UPDATE products SET {column}=%s WHERE company_id=%s AND {column}=%s",
                               (move_to, company_id, row["name"]))
            cursor.execute(f"DELETE FROM {table} WHERE company_id=%s AND {key}=%s", (company_id, row[key]))
        return True
    except DatabaseError:
        return False


# ---- warehouses and stock by location
def get_warehouses(company_id):
    return rows_of("warehouses", company_id, "name")


def get_locations(company_id):
    return rows_of("warehouse_locations", company_id, "warehouse_id, rack")


def rename_warehouse(company_id, row, data):
    data = {**data, "updated_by": actor()}
    try:
        with transaction() as cursor:
            changes = ", ".join(f"{c}=%s" for c in data)
            cursor.execute(f"UPDATE warehouses SET {changes} WHERE company_id=%s AND warehouse_id=%s",
                           (*data.values(), company_id, row["warehouse_id"]))
            if data["name"] != row["name"]:
                cursor.execute("UPDATE products SET warehouse=%s WHERE company_id=%s AND warehouse=%s",
                               (data["name"], company_id, row["name"]))
        return True
    except DatabaseError:
        return False


# ---- racks. A product has one rack in each of its warehouses, and a rack holds one product.
def rack_map(company_id):
    """{(product_id, warehouse_id): rack, or "" when it has none there} for active products."""
    other = _fetch_all("""SELECT r.product_id, r.warehouse_id, r.rack FROM product_racks r
                          JOIN products p ON p.company_id=r.company_id AND p.product_id=r.product_id
                          WHERE r.company_id=%s AND COALESCE(p.is_active,1)=1""", (company_id,))
    own = _fetch_all("""SELECT p.product_id, w.warehouse_id, p.rack FROM products p
                        JOIN warehouses w ON w.company_id=p.company_id AND LOWER(w.name)=LOWER(TRIM(p.warehouse))
                        WHERE p.company_id=%s AND COALESCE(p.is_active,1)=1 AND p.rack<>''""", (company_id,))
    return {(r["product_id"], r["warehouse_id"]): r["rack"] or "" for r in other + own}


def taken_racks(racks, warehouse_id, skip_id=None):
    """Racks of this warehouse held by other products. racks comes from rack_map."""
    return {rack for (pid, wid), rack in racks.items() if wid == warehouse_id and rack and pid != skip_id}


def assign_rack(cursor, company_id, product_id, warehouse_id):
    """Gives the product the first empty rack, unless it already has one there.
    Returns the message to add after a transfer. Needs a dictionary cursor."""
    # the lock stops two approvals from taking the same rack
    cursor.execute("SELECT name FROM warehouses WHERE company_id=%s AND warehouse_id=%s FOR UPDATE",
                   (company_id, warehouse_id))
    warehouse = cursor.fetchone()
    cursor.execute("SELECT warehouse, rack, is_active FROM products WHERE company_id=%s AND product_id=%s",
                   (company_id, product_id))
    product = cursor.fetchone()
    if not warehouse or product["is_active"] == 0:      # an inactive product holds no rack
        return ""
    name = warehouse["name"]
    home = (product["warehouse"] or "").strip().lower() == name.strip().lower()
    if home:
        current = product["rack"]
    else:
        cursor.execute("""SELECT rack FROM product_racks
                          WHERE company_id=%s AND product_id=%s AND warehouse_id=%s""",
                       (company_id, product_id, warehouse_id))
        row = cursor.fetchone()
        current = row["rack"] if row else None
    if current:
        return ""
    cursor.execute("SELECT rack FROM warehouse_locations WHERE company_id=%s AND warehouse_id=%s",
                   (company_id, warehouse_id))
    racks = {r["rack"] for r in cursor.fetchall()}
    cursor.execute("""SELECT rack FROM products WHERE company_id=%s AND LOWER(TRIM(warehouse))=LOWER(%s)
                      AND product_id<>%s AND COALESCE(is_active,1)=1 AND rack<>''
                      UNION SELECT r.rack FROM product_racks r
                      JOIN products p ON p.company_id=r.company_id AND p.product_id=r.product_id
                      WHERE r.company_id=%s AND r.warehouse_id=%s AND r.product_id<>%s
                      AND COALESCE(p.is_active,1)=1 AND r.rack<>''""",
                   (company_id, name.strip(), product_id, company_id, warehouse_id, product_id))
    free = sorted(racks - {r["rack"] for r in cursor.fetchall()}, key=lambda v: (len(v), v))
    rack = free[0] if free else None
    if home:
        if rack:
            cursor.execute("UPDATE products SET rack=%s, updated_by=%s WHERE company_id=%s AND product_id=%s",
                           (rack, actor(), company_id, product_id))
    else:       # kept even without a rack, so the product is listed in this warehouse
        cursor.execute("DELETE FROM product_racks WHERE company_id=%s AND product_id=%s AND warehouse_id=%s",
                       (company_id, product_id, warehouse_id))
        cursor.execute("""INSERT INTO product_racks(company_id, product_id, warehouse_id, rack, created_by)
                          VALUES(%s,%s,%s,%s,%s)""", (company_id, product_id, warehouse_id, rack, actor()))
    return f"Rack {rack} in {name} was assigned to it." if rack else f"No empty rack in {name}. {NO_RACK}"


def stock_by_location(company_id):
    """One line per product and warehouse.

    Other warehouses are listed in warehouse_stock (by transfers, and by bills that chose them), so the
    product's own warehouse holds whatever is not listed elsewhere."""
    products = _fetch_all("SELECT * FROM products WHERE company_id=%s ORDER BY product_name", (company_id,))
    warehouses = get_warehouses(company_id)
    names = {w["warehouse_id"]: w["name"] for w in warehouses}
    ids = {w["name"].lower(): w["warehouse_id"] for w in warehouses}
    moved, held = {}, {}
    assigned = rack_map(company_id)
    for r in _fetch_all("SELECT * FROM warehouse_stock WHERE company_id=%s", (company_id,)):
        moved.setdefault(r["product_id"], {})[r["warehouse_id"]] = float(r["quantity"])
    for r in _fetch_all("SELECT * FROM stock_holds WHERE company_id=%s AND released=0", (company_id,)):
        key = (r["product_id"], r["warehouse_id"], r["kind"])
        held[key] = held.get(key, 0.0) + float(r["quantity"])
    lines = []
    for p in products:
        pid, home = p["product_id"], ids.get((p.get("warehouse") or "").strip().lower(), 0)
        places = {w: q for w, q in moved.get(pid, {}).items() if w != home}
        places[home] = float(p["stock_quantity"] or 0) - sum(places.values())
        for held_pid, wid, _ in held:
            if held_pid == pid:
                places.setdefault(wid, 0.0)
        for assigned_pid, wid in assigned:
            if assigned_pid == pid:
                places.setdefault(wid, 0.0)
        for wid, total in places.items():
            if wid != home and not total and (pid, wid) not in assigned and not any((pid, wid, k) in held for k in ("Damaged", "Reserved")):
                continue
            damaged, reserved = held.get((pid, wid, "Damaged"), 0.0), held.get((pid, wid, "Reserved"), 0.0)
            name = names.get(wid) or (p.get("warehouse") if wid == home else None) or UNASSIGNED
            lines.append({"product_id": pid, "product": p["product_name"], "warehouse_id": wid, "warehouse": name,
                          "stock": round(total, 3), "damaged": damaged, "reserved": reserved,
                          "available": round(total - damaged - reserved, 3), "packaging_type": p["packaging_type"] or "",
                          "rate": float(p["purchase_price"] or 0), "active": p.get("is_active") != 0,
                          "minimum": float(p["minimum_stock"] or 0), "home": wid == home,
                          "rack": assigned.get((pid, wid), ""), "category": p.get("category") or "-"})
    return lines


def _locked_stock(cursor, company_id, product_id, warehouse_id):
    """(total, stock at this warehouse, available there, is the product's home). Locks the product."""
    cursor.execute("SELECT stock_quantity, warehouse FROM products WHERE company_id=%s AND product_id=%s FOR UPDATE",
                   (company_id, product_id))
    product = cursor.fetchone()
    if not product:
        raise ValueError("Product not found.")
    cursor.execute("""SELECT warehouse_id FROM warehouses WHERE company_id=%s AND LOWER(name)=LOWER(%s)""",
                   (company_id, (product["warehouse"] or "").strip()))
    row = cursor.fetchone()
    home = row["warehouse_id"] if row else 0
    total = qty(product["stock_quantity"])
    cursor.execute("SELECT warehouse_id, quantity FROM warehouse_stock WHERE company_id=%s AND product_id=%s",
                   (company_id, product_id))
    others = {r["warehouse_id"]: qty(r["quantity"]) for r in cursor.fetchall() if r["warehouse_id"] != home}
    here = total - sum(others.values()) if warehouse_id == home else others.get(warehouse_id, qty(0))
    cursor.execute("""SELECT COALESCE(SUM(quantity),0) AS n FROM stock_holds
                      WHERE company_id=%s AND product_id=%s AND warehouse_id=%s AND released=0""",
                   (company_id, product_id, warehouse_id))
    return total, here, here - qty(cursor.fetchone()["n"]), warehouse_id == home


def _set_away(cursor, company_id, product_id, warehouse_id, amount):
    cursor.execute("DELETE FROM warehouse_stock WHERE company_id=%s AND product_id=%s AND warehouse_id=%s",
                   (company_id, product_id, warehouse_id))
    if amount:
        cursor.execute("""INSERT INTO warehouse_stock(company_id, product_id, warehouse_id, quantity, created_by)
                          VALUES(%s,%s,%s,%s,%s)""", (company_id, product_id, warehouse_id, amount, actor()))


def _log(cursor, company_id, product_id, warehouse_id, kind, amount, note, day):
    cursor.execute("""INSERT INTO stock_movements(company_id, product_id, warehouse_id, kind, quantity, note,
                      move_date, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                   (company_id, product_id, warehouse_id, kind, amount, note[:300], day, actor()))


def _run(action):
    """(saved, message) for a change that must happen all together."""
    try:
        with transaction(dictionary=True) as cursor:
            return True, action(cursor)
    except (ValueError, DatabaseError) as error:
        return False, str(error)


def adjust_stock(company_id, product_id, warehouse_id, change, reason, day):
    """change is positive to add stock and negative to remove it."""
    def action(cursor):
        total, here, available, home = _locked_stock(cursor, company_id, product_id, warehouse_id)
        amount = qty(change)
        if not amount or (amount < 0 and -amount > available):
            raise ValueError("There is not enough available stock at this warehouse.")
        cursor.execute("""UPDATE products SET stock_quantity=%s, updated_by=%s
                          WHERE company_id=%s AND product_id=%s""", (total + amount, actor(), company_id, product_id))
        if not home:
            _set_away(cursor, company_id, product_id, warehouse_id, here + amount)
        _log(cursor, company_id, product_id, warehouse_id, "Adjustment", amount, reason, day)
        return "Stock adjusted."
    return _run(action)


def add_hold(company_id, product_id, warehouse_id, kind, amount, note):
    """Marks stock as Damaged or Reserved. It stays in stock but is not available."""
    def action(cursor):
        available = _locked_stock(cursor, company_id, product_id, warehouse_id)[2]
        if not 0 < qty(amount) <= available:
            raise ValueError("The quantity is more than the available stock here.")
        cursor.execute("""INSERT INTO stock_holds(company_id, product_id, warehouse_id, kind, quantity, note,
                          released, created_by) VALUES(%s,%s,%s,%s,%s,%s,0,%s)""",
                       (company_id, product_id, warehouse_id, kind, qty(amount), note[:300], actor()))
        return f"Stock marked as {kind.lower()}."
    return _run(action)


def release_hold(company_id, hold_id):
    return update_row("stock_holds", "hold_id", company_id, hold_id, {"released": 1})


def get_holds(company_id):
    return _fetch_all("""SELECT h.*, p.product_name FROM stock_holds h JOIN products p ON p.product_id=h.product_id
                         WHERE h.company_id=%s AND h.released=0 ORDER BY h.hold_id DESC""", (company_id,))


def get_transfers(company_id):
    return _fetch_all("""SELECT t.*, p.product_name, a.username AS asked_by, b.username AS answered_by
                         FROM stock_transfers t JOIN products p ON p.product_id=t.product_id
                         LEFT JOIN users a ON a.user_id=t.created_by LEFT JOIN users b ON b.user_id=t.updated_by
                         WHERE t.company_id=%s ORDER BY t.transfer_id DESC""", (company_id,))


def decide_transfer(company_id, transfer_id, approve, day):
    """Stock moves only when a waiting request is approved."""
    def action(cursor):
        cursor.execute("""SELECT * FROM stock_transfers WHERE company_id=%s AND transfer_id=%s FOR UPDATE""",
                       (company_id, transfer_id))
        t = cursor.fetchone()
        if not t or t["status"] != "Requested":
            raise ValueError("This request has already been answered.")
        if approve:
            pid, amount = t["product_id"], qty(t["quantity"])
            _, here, available, home = _locked_stock(cursor, company_id, pid, t["from_id"])
            if amount > available:
                raise ValueError("Not enough available stock at the source warehouse.")
            _, there, _, to_home = _locked_stock(cursor, company_id, pid, t["to_id"])
            if not home:
                _set_away(cursor, company_id, pid, t["from_id"], here - amount)
            if not to_home:
                _set_away(cursor, company_id, pid, t["to_id"], there + amount)
            _log(cursor, company_id, pid, t["from_id"], "Transfer out", -amount, f"Transfer #{transfer_id}", day)
            _log(cursor, company_id, pid, t["to_id"], "Transfer in", amount, f"Transfer #{transfer_id}", day)
            rack_note = assign_rack(cursor, company_id, pid, t["to_id"])
        status = "Approved" if approve else "Rejected"
        cursor.execute("""UPDATE stock_transfers SET status=%s, updated_by=%s
                          WHERE company_id=%s AND transfer_id=%s""", (status, actor(), company_id, transfer_id))
        return f"Transfer {status.lower()}. {rack_note if approve else ''}".strip()
    return _run(action)


def get_movements(company_id, start, end, product_id=None):
    """Purchases, sales, returns, adjustments and transfers. A bill without a chosen warehouse belongs to the product's own."""
    query = """SELECT m.day, m.product_id, p.product_name, p.warehouse AS home, m.warehouse_id, m.kind,
                      m.reference, m.quantity FROM (
                 SELECT company_id, product_id, purchase_date AS day, warehouse_id, 'Purchase' AS kind,
                        bill_number AS reference, quantity FROM purchases
                 UNION ALL SELECT company_id, product_id, sale_date, warehouse_id, 'Sale', bill_number, -quantity FROM sales
                 UNION ALL SELECT company_id, product_id, return_date, warehouse_id,
                        CASE WHEN kind='sale' THEN 'Sales return' ELSE 'Purchase return' END, bill_number,
                        CASE WHEN kind='sale' THEN quantity ELSE -quantity END FROM returns
                 UNION ALL SELECT company_id, product_id, move_date, warehouse_id, kind, note, quantity
                        FROM stock_movements) m
               JOIN products p ON p.product_id=m.product_id AND p.company_id=m.company_id
               WHERE m.company_id=%s AND m.day BETWEEN %s AND %s"""
    params = [company_id, start, end]
    if product_id:
        query += " AND m.product_id=%s"
        params.append(product_id)
    names = {w["warehouse_id"]: w["name"] for w in get_warehouses(company_id)}
    rows = _fetch_all(query + " ORDER BY m.day DESC", params)
    return [{"Date": str(r["day"]), "Product": r["product_name"], "Type": r["kind"], "Reference": r["reference"] or "-",
             "Warehouse": (r["home"] if r["warehouse_id"] is None else names.get(r["warehouse_id"])) or UNASSIGNED,
             "Quantity": float(r["quantity"])} for r in rows]


# ---- batches, serial numbers and customer prices
def get_batches(company_id):
    return _fetch_all("""SELECT b.*, p.product_name, b.quantity - COALESCE((SELECT SUM(u.quantity)
                         FROM batch_uses u WHERE u.company_id=b.company_id AND u.batch_id=b.batch_id), 0) AS remaining
                         FROM product_batches b JOIN products p ON p.product_id=b.product_id
                         WHERE b.company_id=%s ORDER BY b.expiry_date""", (company_id,))


def add_batch(company_id, product_id, batch_no, expiry, amount):
    return _execute_commit("""INSERT INTO product_batches(company_id, product_id, supplier_id, bill_number, batch_no,
                              expiry_date, quantity, created_by) VALUES(%s,%s,0,'',%s,%s,%s,%s)""",
                           (company_id, product_id, batch_no, expiry, qty(amount), actor()))


def get_serials(company_id, product_id):
    return _fetch_all("""SELECT serial_id, serial_no, status, bill_number, sale_bill FROM product_serials
                         WHERE company_id=%s AND product_id=%s ORDER BY serial_id""", (company_id, product_id))


def get_customer_prices(company_id, product_id):
    return _fetch_all("""SELECT price_id, customer_name, customer_phone, price FROM customer_prices
                         WHERE company_id=%s AND product_id=%s ORDER BY customer_name""", (company_id, product_id))

# ---------- products, prices and suppliers ----------

def record_prices(company_id):
    """Add a row for every product whose price differs from its last saved row."""
    query = """INSERT INTO price_history(company_id, product_id, purchase_price, selling_price, created_by)
               SELECT p.company_id, p.product_id, p.purchase_price, p.selling_price, %s
               FROM products p
               LEFT JOIN price_history h ON h.history_id =
                    (SELECT MAX(history_id) FROM price_history WHERE product_id = p.product_id)
               WHERE p.company_id=%s AND (h.history_id IS NULL
                     OR COALESCE(h.purchase_price, -1) <> COALESCE(p.purchase_price, -1)
                     OR COALESCE(h.selling_price, -1) <> COALESCE(p.selling_price, -1))"""
    return _execute_commit(query, (actor(), company_id))


def get_price_history(company_id, product_id):
    query = """SELECT purchase_price, selling_price, changed_date FROM price_history
               WHERE company_id=%s AND product_id=%s ORDER BY history_id DESC"""
    return _fetch_all(query, (company_id, product_id))


def get_products(company_id, search=""):
    query = """ SELECT * FROM products WHERE company_id=%s"""
    params = [company_id]

    if search:
        query += """ AND product_name LIKE %s"""
        params.append("%" + search + "%")

    query += """ ORDER BY product_name ASC, product_id ASC"""

    return _fetch_all(query, params)


def get_product_by_id(product_id, company_id):
    query = """SELECT * FROM products WHERE product_id=%s AND company_id=%s"""
    return _fetch_one(query, (product_id, company_id))


def add_product(company_id, product_name, category, brand, packaging_type, purchase_price, selling_price, stock_quantity, minimum_stock, description, same_name_ok=False):
    if not same_name_ok and product_exists(company_id, product_name):
        return False

    query = """INSERT INTO products(company_id, product_name, category, brand, packaging_type, purchase_price, selling_price, stock_quantity, minimum_stock, description) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"""

    product_id = _execute_commit(query, (company_id, product_name, category, brand, packaging_type, purchase_price, selling_price, stock_quantity, minimum_stock, description), fetch_lastrow=True)
    if product_id:
        record_prices(company_id)
    return product_id


def update_product(product_id, company_id, product_name, category, brand, packaging_type, purchase_price, selling_price, stock_quantity, minimum_stock, description, same_name_ok=False):
    query = """UPDATE products
    SET product_name=%s, category=%s, brand=%s, packaging_type=%s, purchase_price=%s, selling_price=%s, stock_quantity=%s, minimum_stock=%s, description=%s
    WHERE product_id=%s AND company_id=%s
    """

    old = _fetch_one("SELECT stock_quantity FROM products WHERE product_id=%s AND company_id=%s",
                     (product_id, company_id))
    saved = _execute_commit(query, (product_name, category, brand, packaging_type, purchase_price, selling_price, stock_quantity, minimum_stock, description, product_id, company_id))
    if saved:
        change = qty(stock_quantity) - qty(old["stock_quantity"] or 0) if old else 0
        if change:     # logged so past stock levels can be worked out
            _execute_commit("""INSERT INTO stock_movements(company_id, product_id, warehouse_id, kind, quantity,
                               note, move_date, created_by) VALUES(%s,%s,0,'Adjustment',%s,'Product edit',%s,%s)""",
                            (company_id, product_id, change, date.today(), actor()))
        record_prices(company_id)
    return saved


def delete_product(product_id, company_id):
    _execute_commit("DELETE FROM product_racks WHERE product_id=%s AND company_id=%s", (product_id, company_id))
    query = """DELETE FROM products WHERE product_id=%s AND company_id=%s"""
    return _execute_commit(query, (product_id, company_id))


def get_low_stock_products(company_id):
    query = """SELECT * FROM products
    WHERE company_id=%s AND stock_quantity <= minimum_stock 
    ORDER BY stock_quantity ASC"""

    return _fetch_all(query, (company_id,))


def product_is_used(company_id, product_id):
    query = """SELECT 1 AS used FROM sales WHERE company_id=%s AND product_id=%s
               UNION ALL
               SELECT 1 FROM purchases WHERE company_id=%s AND product_id=%s
               LIMIT 1"""
    if _fetch_one(query, (company_id, product_id, company_id, product_id)) is not None:
        return True

    # a rough bill still waiting for goods also needs this product
    query = """SELECT i.item_id FROM purchase_order_items i
               JOIN purchase_orders o ON o.order_id = i.order_id
               WHERE o.company_id=%s AND i.product_id=%s AND o.status='Waiting' LIMIT 1"""
    return _fetch_one(query, (company_id, product_id)) is not None


def stock_counts(company_id):
    return _fetch_all("""SELECT COUNT(*) AS total,
        SUM(is_active=1 AND stock_quantity>0 AND stock_quantity<=minimum_stock) AS low,
        SUM(is_active=1 AND stock_quantity<=0) AS `empty`, SUM(is_active=1) AS active,
        SUM(stock_quantity*purchase_price) AS value FROM products WHERE company_id=%s""", (company_id,))[0]


def company_prices(company_id, product_id):
    """Purchase prices from typed entries and from bills, newest first."""
    query = """SELECT s.company_name, x.purchase_price, x.day FROM (
                 SELECT supplier_id, purchase_price, price_date AS day FROM supplier_prices
                 WHERE company_id=%s AND product_id=%s
                 UNION ALL
                 SELECT supplier_id, purchase_price, purchase_date AS day FROM purchases
                 WHERE company_id=%s AND product_id=%s) x
               JOIN suppliers s ON s.supplier_id = x.supplier_id WHERE x.purchase_price > 0 ORDER BY x.day DESC"""
    return _fetch_all(query, (company_id, product_id, company_id, product_id))


def save_product(company_id, product_id, data, company_prices, day, other_racks=None):
    """product_id None adds a new product. company_prices is [(supplier_id, price)].
    other_racks is [(warehouse_id, rack or None)] for the other warehouses; None leaves them unchanged.
    Returns the product_id, or None if nothing was saved."""
    try:
        with transaction() as cursor:
            if product_id:
                data = {**data, "updated_by": actor()}
                changes = ", ".join(f"{column}=%s" for column in data)
                cursor.execute(f"UPDATE products SET {changes} WHERE product_id=%s AND company_id=%s",
                               (*data.values(), product_id, company_id))
            else:
                data = {"company_id": company_id, **data, "created_by": actor()}
                cursor.execute(f"INSERT INTO products({', '.join(data)}) VALUES({', '.join(['%s'] * len(data))})",
                               tuple(data.values()))
                product_id = cursor.lastrowid
            if other_racks is not None:
                cursor.execute("DELETE FROM product_racks WHERE company_id=%s AND product_id=%s",
                               (company_id, product_id))
                for warehouse_id, rack in other_racks:
                    cursor.execute("""INSERT INTO product_racks(company_id, product_id, warehouse_id, rack,
                                      created_by) VALUES(%s,%s,%s,%s,%s)""",
                                   (company_id, product_id, warehouse_id, rack, actor()))
            for supplier_id, price in company_prices:
                cursor.execute("""INSERT INTO supplier_prices(company_id, product_id, supplier_id, purchase_price,
                                  price_date, created_by) VALUES(%s,%s,%s,%s,%s,%s)""",
                               (company_id, product_id, supplier_id, price, day, actor()))
        record_prices(company_id)
        return product_id
    except DatabaseError:
        return None


def apply_updates(company_id, table):
    """Blank cells are left unchanged. All rows are saved, or none."""
    columns = {"new_purchase_price": ("purchase_price", money), "new_selling_price": ("selling_price", money),
               "new_stock": ("stock_quantity", quantity)}
    record_prices(company_id)
    count = 0
    with transaction() as cursor:
        for line, row in enumerate(table.to_dict("records"), start=2):
            changes = {}
            for name, (column, convert) in columns.items():
                text = str(row.get(name, "")).strip()
                if text:
                    try:
                        changes[column] = convert(text)
                        valid = changes[column] >= 0
                    except (ValueError, ArithmeticError):
                        valid = False
                    if not valid:
                        raise ValueError(f"Row {line}: {name} is not a valid number.")
            if not changes:
                continue
            key = (int(row["product_id"]), company_id)
            cursor.execute("""SELECT stock_quantity FROM products WHERE product_id=%s AND company_id=%s
                              FOR UPDATE""", key)
            old = cursor.fetchone()
            if old is None:
                raise ValueError(f"Row {line}: product not found.")
            difference = changes.get("stock_quantity", quantity(old[0])) - quantity(old[0])
            if difference:
                cursor.execute("""INSERT INTO stock_movements(company_id, product_id, warehouse_id, kind, quantity,
                                  note, move_date, created_by) SELECT company_id, product_id, COALESCE((SELECT
                                  warehouse_id FROM warehouses w WHERE w.company_id=products.company_id
                                  AND LOWER(w.name)=LOWER(products.warehouse)), 0), 'Adjustment', %s,
                                  'Bulk update', %s, %s FROM products WHERE product_id=%s AND company_id=%s""",
                               (difference, date.today(), actor(), *key))
            sets = ", ".join(f"{column}=%s" for column in changes)
            cursor.execute(f"UPDATE products SET {sets}, updated_by=%s WHERE product_id=%s AND company_id=%s",
                           (*changes.values(), actor(), *key))
            count += 1
    record_prices(company_id)
    return count


def price_list(company_id):
    return _fetch_all("""SELECT product_id, product_name, barcode, purchase_price, selling_price, stock_quantity
                         FROM products WHERE company_id=%s""", (company_id,))


def packed_products(company_id):
    return _fetch_all("""SELECT product_id, product_name, package_type, units_per_pack, packaging_type FROM products
                         WHERE company_id=%s AND units_per_pack > 0 ORDER BY product_name""", (company_id,))


def products_by_category(company_id):
    return _fetch_all("""SELECT category, sub_category, product_name, brand, packaging_type, stock_quantity FROM products
                         WHERE company_id=%s ORDER BY category, sub_category, product_name""", (company_id,))


def staff_names(company_id):
    rows = _fetch_all("SELECT user_id, name, username FROM users WHERE company_id=%s AND role <> 'Admin'",
                      (company_id,))
    return {r["user_id"]: r["name"] or r["username"] for r in rows}


def product_exists(company_id, product_name):
    query = """SELECT product_id FROM products WHERE company_id=%s AND product_name=%s"""
    return _fetch_one(query,(company_id, product_name))


# ========== stock_db ==========
# Warehouse, batch and serial number changes made by bills. Every function runs inside the

def _one(cursor, query, params):
    cursor.execute(query, params)
    row = cursor.fetchone()
    return row[0] if row else None


def active_warehouses(company_id):
    return _fetch_all("SELECT warehouse_id, name FROM warehouses WHERE company_id=%s AND is_active=1 ORDER BY name",
                      (company_id,))


# ---------- warehouses ----------

def home_of(cursor, company_id, product_id):
    """The product's own warehouse, or 0 when it has none."""
    return _one(cursor, """SELECT w.warehouse_id FROM products p JOIN warehouses w ON w.company_id=p.company_id
                           AND LOWER(w.name)=LOWER(TRIM(p.warehouse))
                           WHERE p.company_id=%s AND p.product_id=%s""", (company_id, product_id)) or 0


def away(cursor, company_id, product_id, warehouse_id):
    """The warehouse to save on a bill line: None means the product's own warehouse."""
    if warehouse_id is None or warehouse_id == home_of(cursor, company_id, product_id):
        return None
    return warehouse_id


def available_at(cursor, company_id, product_id, warehouse_id):
    """Stock at one warehouse (None: the product's own) less what is damaged or reserved there."""
    home = home_of(cursor, company_id, product_id)
    place = home if warehouse_id is None else warehouse_id
    cursor.execute("SELECT warehouse_id, quantity FROM warehouse_stock WHERE company_id=%s AND product_id=%s",
                   (company_id, product_id))
    others = {w: quantity(n) for w, n in cursor.fetchall() if w != home}
    if place == home:
        total = quantity(_one(cursor, "SELECT stock_quantity FROM products WHERE company_id=%s AND product_id=%s",
                              (company_id, product_id)))
        here = total - sum(others.values())
    else:
        here = others.get(place, quantity(0))
    held = _one(cursor, """SELECT COALESCE(SUM(quantity),0) FROM stock_holds
                           WHERE company_id=%s AND product_id=%s AND warehouse_id=%s AND released=0""",
                (company_id, product_id, place))
    return here - quantity(held)


def shift(cursor, company_id, product_id, warehouse_id, change):
    """Adds change to a warehouse that is not the product's own. The caller changes the total stock;
    the product's own warehouse holds whatever is not listed elsewhere."""
    if warehouse_id is None or warehouse_id == home_of(cursor, company_id, product_id):
        return
    key = (company_id, product_id, warehouse_id)
    where = "WHERE company_id=%s AND product_id=%s AND warehouse_id=%s"
    total = quantity(_one(cursor, f"SELECT quantity FROM warehouse_stock {where}", key)) + quantity(change)
    cursor.execute(f"DELETE FROM warehouse_stock {where}", key)
    if total:
        cursor.execute("""INSERT INTO warehouse_stock(company_id, product_id, warehouse_id, quantity, created_by)
                          VALUES(%s,%s,%s,%s,%s)""", (*key, total, actor()))


# ---------- batches ----------

_BATCHES = """SELECT b.batch_id, b.batch_no, b.expiry_date, b.supplier_id, b.bill_number,
              b.quantity - COALESCE((SELECT SUM(u.quantity) FROM batch_uses u
                  WHERE u.company_id=b.company_id AND u.batch_id=b.batch_id), 0) AS remaining
              FROM product_batches b WHERE b.company_id=%s AND b.product_id=%s
              ORDER BY CASE WHEN b.expiry_date IS NULL THEN 1 ELSE 0 END, b.expiry_date, b.batch_id"""


def open_batches(company_id, product_id):
    """Batches with stock left, the earliest expiry first."""
    return [r for r in _fetch_all(_BATCHES, (company_id, product_id)) if r["remaining"] > 0]


def _batches(cursor, company_id, product_id):
    cursor.execute(_BATCHES, (company_id, product_id))
    names = ("batch_id", "batch_no", "expiry_date", "supplier_id", "bill_number", "remaining")
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _use(cursor, company_id, batch_id, product_id, kind, bill_number, amount):
    cursor.execute("""INSERT INTO batch_uses(company_id, batch_id, product_id, kind, bill_number, quantity,
                      created_by) VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                   (company_id, batch_id, product_id, kind, bill_number, amount, actor()))


def sell_batches(cursor, company_id, product_id, bill_number, amount, day, chosen=None):
    """Takes from the chosen batch, otherwise from unexpired batches with the earliest expiry first.
    Stock that was never put in a batch is sold without one."""
    left = quantity(amount)
    rows = _batches(cursor, company_id, product_id)
    if chosen:
        row = next((r for r in rows if r["batch_id"] == chosen), None)
        if row is None or quantity(row["remaining"]) < left:
            have = show_quantity(row["remaining"]) if row else 0
            raise ValueError(f"The chosen batch has only {have} left.")
        if row["expiry_date"] and str(row["expiry_date"]) < str(day):
            raise ValueError("The chosen batch has expired.")
        rows = [row]
    for row in rows:
        if row["expiry_date"] and str(row["expiry_date"]) < str(day):
            continue
        part = min(left, quantity(row["remaining"]))
        if part > 0:
            _use(cursor, company_id, row["batch_id"], product_id, "sale", bill_number, part)
            left -= part


def restore_batches(cursor, company_id, product_id, bill_number, amount):
    """A customer return puts stock back into the batches it was sold from."""
    cursor.execute("""SELECT use_id, quantity FROM batch_uses WHERE company_id=%s AND product_id=%s
                      AND kind='sale' AND bill_number=%s ORDER BY use_id DESC""",
                   (company_id, product_id, bill_number))
    left = quantity(amount)
    for use_id, used in cursor.fetchall():
        part = min(left, quantity(used))
        if part > 0:
            cursor.execute("UPDATE batch_uses SET quantity=quantity-%s WHERE company_id=%s AND use_id=%s",
                           (part, company_id, use_id))
            left -= part


def return_batches(cursor, company_id, product_id, supplier_id, bill_number, amount):
    """A return to the supplier takes stock out of that bill's batches."""
    left = quantity(amount)
    for row in _batches(cursor, company_id, product_id):
        part = min(left, quantity(row["remaining"]))
        if row["supplier_id"] == supplier_id and row["bill_number"] == bill_number and part > 0:
            _use(cursor, company_id, row["batch_id"], product_id, "purchase", bill_number, part)
            left -= part


# ---------- serial numbers ----------

def stock_serials(company_id, product_id):
    rows = _fetch_all("""SELECT serial_no FROM product_serials WHERE company_id=%s AND product_id=%s
                         AND status='In stock' ORDER BY serial_id""", (company_id, product_id))
    return [r["serial_no"] for r in rows]


def serials_needed(amount, unserialised):
    """How many serial numbers must be picked when some units may not have one."""
    return max(int(quantity(amount) - max(quantity(unserialised), 0)), 0)


def sell_serials(cursor, company_id, product_id, name, bill_number, amount, stock_before, serials):
    cursor.execute("SELECT track_serial FROM products WHERE company_id=%s AND product_id=%s",
                   (company_id, product_id))
    tracked = cursor.fetchone()[0]
    have = _one(cursor, """SELECT COUNT(*) FROM product_serials WHERE company_id=%s AND product_id=%s
                           AND status='In stock'""", (company_id, product_id))
    required = serials_needed(amount, quantity(stock_before) - have) if tracked else 0
    if not required <= len(serials) <= quantity(amount):
        raise ValueError(f"Choose {required} to {show_quantity(amount)} serial numbers for {name}.")
    for number in serials:
        cursor.execute("""UPDATE product_serials SET status='Sold', sale_bill=%s, updated_by=%s
                          WHERE company_id=%s AND product_id=%s AND serial_no=%s AND status='In stock'""",
                       (bill_number, actor(), company_id, product_id, number))
        if cursor.rowcount != 1:
            raise ValueError(f"Serial number {number} is no longer in stock.")


def receive_serials(cursor, company_id, product_id, supplier_id, bill_number, serials):
    for number in serials:
        if _one(cursor, """SELECT serial_id FROM product_serials
                           WHERE company_id=%s AND product_id=%s AND serial_no=%s""",
                (company_id, product_id, number)):
            raise ValueError(f"Serial number {number} is already saved.")
        cursor.execute("""INSERT INTO product_serials(company_id, product_id, serial_no, status, supplier_id,
                          bill_number, created_by) VALUES(%s,%s,%s,'In stock',%s,%s,%s)""",
                       (company_id, product_id, number, supplier_id, bill_number, actor()))


def bill_serials(company_id, kind, supplier_id, product_id, bill_number):
    """Serial numbers that can still be returned on this bill."""
    if kind == "sale":
        rows = _fetch_all("""SELECT serial_no FROM product_serials WHERE company_id=%s AND product_id=%s
                             AND sale_bill=%s AND status='Sold' ORDER BY serial_id""",
                          (company_id, product_id, bill_number))
    else:
        rows = _fetch_all("""SELECT serial_no FROM product_serials WHERE company_id=%s AND product_id=%s
                             AND supplier_id=%s AND bill_number=%s AND status='In stock' ORDER BY serial_id""",
                          (company_id, product_id, supplier_id, bill_number))
    return [r["serial_no"] for r in rows]


def return_serials(cursor, company_id, kind, supplier_id, product_id, bill_number, count, left, serials, reason):
    """left is what could still be returned from the bill before this return."""
    if kind == "sale":
        query = """SELECT serial_no, status FROM product_serials WHERE company_id=%s AND product_id=%s
                   AND sale_bill=%s AND status='Sold'"""
        cursor.execute(query, (company_id, product_id, bill_number))
        status = "Damaged" if reason in ("Damaged", "Expired") else "In stock"
    else:
        query = """SELECT serial_no, status FROM product_serials WHERE company_id=%s AND product_id=%s
                   AND supplier_id=%s AND bill_number=%s AND status<>'Returned'"""
        cursor.execute(query, (company_id, product_id, supplier_id, bill_number))
        status = "Returned"
    rows = cursor.fetchall()
    usable = {n for n, state in rows if state == ("Sold" if kind == "sale" else "In stock")}
    required = min(serials_needed(count, quantity(left) - len(rows)), len(usable))
    if not required <= len(serials) <= count or not set(serials) <= usable:
        raise ValueError(f"Choose {required} to {show_quantity(count)} serial numbers from this bill.")
    for number in serials:
        cursor.execute("""UPDATE product_serials SET status=%s, updated_by=%s
                          WHERE company_id=%s AND product_id=%s AND serial_no=%s""",
                       (status, actor(), company_id, product_id, number))


# ========== product_details_db ==========
# Product links with suppliers.

def get_bought_pairs(company_id):
    query = """SELECT supplier_id, product_id FROM purchases WHERE company_id=%s
               UNION SELECT supplier_id, product_id FROM supplier_prices WHERE company_id=%s"""
    return {(row["supplier_id"], row["product_id"]) for row in _fetch_all(query, (company_id, company_id))}