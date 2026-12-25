"""History of each product's purchase price and selling price."""
from .utils_db import _execute_commit, _fetch_all

TABLE = """CREATE TABLE IF NOT EXISTS price_history(
    history_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    product_id INT NOT NULL,
    purchase_price DECIMAL(10,2),
    selling_price DECIMAL(10,2),
    changed_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"""


def record_prices(company_id):
    """Add a row for every product whose price differs from its last saved row."""
    if not _execute_commit(TABLE):
        return False

    query = """INSERT INTO price_history(company_id, product_id, purchase_price, selling_price)
               SELECT p.company_id, p.product_id, p.purchase_price, p.selling_price
               FROM products p
               LEFT JOIN price_history h ON h.history_id =
                    (SELECT MAX(history_id) FROM price_history WHERE product_id = p.product_id)
               WHERE p.company_id=%s AND (h.history_id IS NULL
                     OR COALESCE(h.purchase_price, -1) <> COALESCE(p.purchase_price, -1)
                     OR COALESCE(h.selling_price, -1) <> COALESCE(p.selling_price, -1))"""
    return _execute_commit(query, (company_id,))


def get_price_history(company_id, product_id):
    query = """SELECT purchase_price, selling_price, changed_date FROM price_history
               WHERE company_id=%s AND product_id=%s ORDER BY history_id DESC"""
    return _fetch_all(query, (company_id, product_id))