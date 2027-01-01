"""Versioned migrations. Each step checks before it changes, so it is safe to run again.

No step deletes a table, a column or a row. Never edit a released step: add a new one.
"""
from .core_db import connect_db
from .setup_db import TABLES, UNIQUE_KEYS, INDEXES, FOREIGN_KEYS, create_sql

RENAMED_TABLES = {"company": "companies", "record_log": "record_logs", "employee_log": "employee_logs"}
NOT_COLUMNS = ("PRIMARY", "UNIQUE", "KEY", "CONSTRAINT")


def _rows(cursor, query, params=()):
    cursor.execute(query, params)
    return cursor.fetchall()


def _tables(cursor):
    return {r[0].lower() for r in _rows(cursor, "SELECT table_name FROM information_schema.tables "
                                                "WHERE table_schema=DATABASE()")}


def _columns(cursor, name):
    """{column: (type, is_nullable)}"""
    rows = _rows(cursor, "SELECT column_name, column_type, is_nullable FROM information_schema.columns "
                         "WHERE table_schema=DATABASE() AND table_name=%s", (name,))
    text = lambda v: v.decode() if isinstance(v, (bytes, bytearray)) else v
    return {text(r[0]).lower(): (text(r[1]).lower(), text(r[2])) for r in rows}


def _column_lines(name):
    return [(line.split()[0], line) for line in TABLES[name] if line.split()[0] not in NOT_COLUMNS]


def rename_old_names(cursor):
    have = _tables(cursor)
    for old, new in RENAMED_TABLES.items():
        if old in have and new in have:
            raise RuntimeError(f"Both '{old}' and '{new}' exist. Check which one holds your data.")
        if old in have:
            cursor.execute(f"RENAME TABLE `{old}` TO `{new}`")
    for name in _tables(cursor) & set(TABLES):
        columns = _columns(cursor, name)
        if "created_date" in columns and "created_at" not in columns:
            cursor.execute(f"ALTER TABLE `{name}` CHANGE created_date created_at "
                           "timestamp NULL DEFAULT CURRENT_TIMESTAMP")


def rename_unit_to_packaging_type(cursor):
    """The units table and the products' unit column are now called packaging type. Data is kept."""
    tables = _tables(cursor)
    if "units" in tables and "packaging_types" not in tables:
        cursor.execute("RENAME TABLE `units` TO `packaging_types`")
    for table, old, new in (("packaging_types", "unit_id", "packaging_type_id"),
                            ("packaging_types", "unit_type", "type_group"),
                            ("products", "unit", "packaging_type"),
                            ("purchase_order_items", "unit", "packaging_type")):
        columns = _columns(cursor, table)
        if old in columns and new not in columns:
            cursor.execute(f"ALTER TABLE `{table}` RENAME COLUMN `{old}` TO `{new}`")


def create_missing(cursor):
    """New tables, then columns that older tables do not have."""
    rename_unit_to_packaging_type(cursor)     # first, or empty new ones would be made beside the old
    existing = _tables(cursor)
    for name in TABLES:
        # TiDB checks foreign keys even for IF NOT EXISTS, so skip tables that are already there
        if name not in existing:
            cursor.execute(create_sql(name))
        have = _columns(cursor, name)
        for column, line in _column_lines(name):
            if column.lower() in have:
                continue
            if column == "created_at":      # old rows stay empty, not stamped with today's date
                cursor.execute(f"ALTER TABLE `{name}` ADD COLUMN created_at timestamp NULL DEFAULT NULL")
                cursor.execute(f"ALTER TABLE `{name}` MODIFY created_at timestamp NULL DEFAULT CURRENT_TIMESTAMP")
            else:
                cursor.execute(f"ALTER TABLE `{name}` ADD COLUMN {line.replace(' NOT NULL', '')}")


def use_decimals(cursor):
    for name in TABLES:
        have = _columns(cursor, name)
        for column, line in _column_lines(name):
            wanted = line.split()[1].lower()
            if wanted.startswith("decimal") and have[column.lower()][0] != wanted:
                cursor.execute(f"ALTER TABLE `{name}` MODIFY {line}")


def fill_item_company(cursor):
    cursor.execute("""UPDATE purchase_order_items i JOIN purchase_orders o ON o.order_id=i.order_id
                      SET i.company_id=o.company_id WHERE i.company_id IS NULL""")


def find_bad_links(cursor):
    """Rows that would break a foreign key, or have no company. Returns readable problems."""
    problems = []
    for child, columns, parent, parent_columns in FOREIGN_KEYS:
        pairs = list(zip(columns.split(", "), parent_columns.split(", ")))
        join = " AND ".join(f"c.`{a}`=p.`{b}`" for a, b in pairs)
        filled = " AND ".join(f"c.`{a}` IS NOT NULL" for a, _ in pairs)
        count = _rows(cursor, f"SELECT COUNT(*) FROM `{child}` c LEFT JOIN `{parent}` p ON {join} "
                              f"WHERE {filled} AND p.`{pairs[0][1]}` IS NULL")[0][0]
        if count:
            problems.append(f"{child}: {count} row(s) point to a missing {parent} row ({columns})")
    for name in TABLES:
        if "company_id int NOT NULL" in TABLES[name]:
            count = _rows(cursor, f"SELECT COUNT(*) FROM `{name}` WHERE company_id IS NULL")[0][0]
            if count:
                problems.append(f"{name}: {count} row(s) have no company_id")
    return problems


def add_keys_and_links(cursor):
    problems = find_bad_links(cursor)
    if problems:
        raise RuntimeError("Fix these rows first, then run migrate again:\n  " + "\n  ".join(problems))

    for name in TABLES:
        if "company_id int NOT NULL" in TABLES[name] and _columns(cursor, name)["company_id"][1] == "YES":
            cursor.execute(f"ALTER TABLE `{name}` MODIFY company_id int NOT NULL")

    have = {(r[0].lower(), r[1].lower()) for r in _rows(
        cursor, "SELECT table_name, index_name FROM information_schema.statistics WHERE table_schema=DATABASE()")}
    wanted = [(t, c, "UNIQUE INDEX", "uq_") for t, c in UNIQUE_KEYS]
    wanted += [(t, c, "INDEX", "ix_") for t, columns in INDEXES.items() for c in columns]
    for name, columns, kind, prefix in wanted:
        index = f"{prefix}{name}_{columns.replace(', ', '_')}"[:64]
        if (name, index.lower()) not in have:
            cursor.execute(f"ALTER TABLE `{name}` ADD {kind} `{index}` ({columns})")

    # older links deleted sales when a product was deleted: remove those rules (the rows stay)
    for name, link in _rows(cursor, "SELECT table_name, constraint_name FROM information_schema."
                                    "referential_constraints WHERE constraint_schema=DATABASE() "
                                    "AND delete_rule='CASCADE'"):
        if name.lower() in TABLES:
            cursor.execute(f"ALTER TABLE `{name}` DROP FOREIGN KEY `{link}`")

    links = {r[0].lower() for r in _rows(
        cursor, "SELECT constraint_name FROM information_schema.referential_constraints "
                "WHERE constraint_schema=DATABASE()")}
    for child, columns, parent, parent_columns in FOREIGN_KEYS:
        link = f"fk_{child}_{parent}"[:64]
        if link.lower() not in links:
            cursor.execute(f"ALTER TABLE `{child}` ADD CONSTRAINT `{link}` FOREIGN KEY ({columns}) "
                           f"REFERENCES `{parent}` ({parent_columns})")


def add_login_security(cursor):
    """Login history, email codes and the new account columns."""
    create_missing(cursor)
    add_keys_and_links(cursor)


def add_receiving_tables(cursor):
    """Purchase-order approvals, and batch and expiry records."""
    cursor.execute("""CREATE TABLE IF NOT EXISTS purchase_approvals(
        order_id INT PRIMARY KEY, company_id INT NOT NULL, approved_by INT,
        approved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS product_batches(
        batch_id INT AUTO_INCREMENT PRIMARY KEY, company_id INT NOT NULL, product_id INT NOT NULL,
        supplier_id INT NOT NULL, bill_number VARCHAR(100) NOT NULL, batch_no VARCHAR(100),
        expiry_date DATE, quantity DECIMAL(14,3) NOT NULL, created_by INT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")


def add_return_slips(cursor):
    """Supplier return slips. Stock changes only when a slip is received."""
    cursor.execute("""CREATE TABLE IF NOT EXISTS purchase_return_slips(
        slip_id INT AUTO_INCREMENT PRIMARY KEY, company_id INT NOT NULL, supplier_id INT NOT NULL,
        bill_number VARCHAR(100) NOT NULL, slip_date DATE NOT NULL, status VARCHAR(20) NOT NULL DEFAULT 'Waiting',
        credit_note VARCHAR(50), received_date DATE, created_by INT, updated_by INT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, INDEX (company_id, status))""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS purchase_return_items(
        item_id INT AUTO_INCREMENT PRIMARY KEY, company_id INT NOT NULL, slip_id INT NOT NULL,
        product_id INT NOT NULL, product_name VARCHAR(200) NOT NULL, quantity DECIMAL(14,3) NOT NULL,
        received_quantity DECIMAL(14,3), reason VARCHAR(200), INDEX (company_id, slip_id))""")


from .finance_db import create_tables

def add_sale_cost(cursor):
    """Adds sales.cost_price. Old lines get the last price paid on or before the sale: an estimate."""
    create_missing(cursor)
    cursor.execute("""SELECT company_id, product_id, purchase_date, purchase_price FROM purchases
                      WHERE purchase_price > 0 ORDER BY purchase_date, purchase_id""")
    bought = {}
    for company, product, day, price in cursor.fetchall():
        bought.setdefault((company, product), []).append((day, price))
    cursor.execute("SELECT company_id, product_id, purchase_price FROM products")
    current = {(company, product): price for company, product, price in cursor.fetchall()}
    cursor.execute("SELECT sale_id, company_id, product_id, sale_date FROM sales WHERE cost_price IS NULL")
    updates = []
    for sale, company, product, day in cursor.fetchall():
        history = bought.get((company, product), [])
        earlier = [price for when, price in history if when <= day]
        price = earlier[-1] if earlier else (history[0][1] if history else current.get((company, product)))
        updates.append((price, sale))
    if updates:
        cursor.executemany("UPDATE sales SET cost_price=%s WHERE sale_id=%s", updates)

def add_product_setup(cursor):
    """Category codes, unit symbols and types, and the page's new permission name."""
    create_missing(cursor)
    cursor.execute("""UPDATE users SET permissions=REPLACE(permissions, 'Categories & Units', 'Product Setup')
                      WHERE permissions IS NOT NULL""")
    for name, symbol, kind in (("pieces", "pcs", "Count"), ("boxes", "box", "Count"), ("kg", "kg", "Weight"),
                               ("grams", "g", "Weight"), ("litres", "L", "Volume"), ("metres", "m", "Length")):
        cursor.execute("UPDATE packaging_types SET symbol=%s, type_group=%s WHERE LOWER(name)=%s AND symbol IS NULL",
                       (symbol, kind, name))


def split_subcategories(cursor):
    """Copies subcategories into their own table. The old rows stay in categories and are no longer read."""
    create_missing(cursor)
    # a subcategory whose main category is missing gets it back first
    cursor.execute("""INSERT INTO categories(company_id, name, parent, is_active)
                      SELECT DISTINCT s.company_id, s.parent, '', 1 FROM categories s
                      WHERE s.parent<>'' AND NOT EXISTS (SELECT 1 FROM categories m
                      WHERE m.company_id=s.company_id AND m.parent='' AND m.name=s.parent)""")
    cursor.execute("""INSERT INTO subcategories(company_id, category_id, name, code, description, is_active,
                                                created_at, created_by)
                      SELECT s.company_id, m.category_id, s.name, s.code, s.description, s.is_active,
                             s.created_at, s.created_by
                      FROM categories s JOIN categories m
                        ON m.company_id=s.company_id AND m.parent='' AND m.name=s.parent
                      WHERE s.parent<>'' AND NOT EXISTS (SELECT 1 FROM subcategories x
                        WHERE x.company_id=s.company_id AND x.category_id=m.category_id AND x.name=s.name)""")


# version 19 is already used in existing databases, so the next new step is 20
MIGRATIONS = [(1, "rename old tables and columns", rename_old_names),
              (2, "create missing tables and columns", create_missing),
              (3, "decimal money and quantities", use_decimals),
              (4, "company on order items", fill_item_company),
              (5, "indexes and foreign keys", add_keys_and_links),
              (6, "login security", add_login_security),
              (7, "order approval and batches", add_receiving_tables),
              (8, "warehouses, categories, units and product tracking", create_missing),
              (9, "customer records", add_login_security),
              (10, "packaging types", create_missing),
              (11, "cancelled bills and delivery date", create_missing),
              (12, "GST on lines, order rates, batch and serial links, payment methods", add_login_security),
              (13, "cash and bank accounts", create_tables),
              (14, "HSN and SAC codes", create_missing),
              (15, "login session, device and IP", create_missing),
              (16, "historical sale cost and festival calendar", add_sale_cost),
              (17, "attendance, leave, payroll, notifications, reconciliation and backup settings",
               add_login_security),
              (18, "rack code and floor", create_missing),
              (20, "product setup", add_product_setup),
              (21, "separate subcategories table", split_subcategories),
              (22, "supplier return slips", add_return_slips),
              (23, "measure of the unit quantity", create_missing),
              (24, "opening order slips", create_missing),
              (25, "unit renamed to packaging type", create_missing),
              (26, "units list", create_missing),
              (27, "a rack for each warehouse of a product", create_missing),
              (28, "company holidays", create_missing)]


def _applied(cursor):
    if "schema_migrations" not in _tables(cursor):
        return set()
    return {r[0] for r in _rows(cursor, "SELECT version FROM schema_migrations")}


def pending():
    """Steps not yet applied. Read only. None means the database cannot be reached."""
    conn = connect_db()
    if conn is None:
        return None
    cursor = conn.cursor()
    try:
        done = _applied(cursor)
        return [(v, title) for v, title, _ in MIGRATIONS if v not in done]
    finally:
        cursor.close()
        conn.close()


def migrate(report=print):
    conn = connect_db()
    if conn is None:
        raise RuntimeError("Cannot connect to the database. Check MySQL and your .env file.")
    cursor = conn.cursor()
    try:
        if _rows(cursor, "SELECT GET_LOCK('swm_migrate', 10)")[0][0] != 1:
            raise RuntimeError("Another migration is running.")
        cursor.execute("""CREATE TABLE IF NOT EXISTS schema_migrations(
            version int PRIMARY KEY, title varchar(100) NOT NULL, applied_at timestamp DEFAULT CURRENT_TIMESTAMP)""")
        done = _applied(cursor)
        for version, title, step in MIGRATIONS:
            if version in done:
                continue
            report(f"Applying {version}: {title}")
            step(cursor)
            cursor.execute("INSERT INTO schema_migrations(version, title) VALUES(%s,%s)", (version, title))
            conn.commit()
        report("Database is up to date.")
    finally:
        try:
            _rows(cursor, "SELECT RELEASE_LOCK('swm_migrate')")
        finally:
            cursor.close()
            conn.close()