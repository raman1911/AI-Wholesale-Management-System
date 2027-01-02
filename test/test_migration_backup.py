"""Migration, full backup/restore and one-company restore on real temporary databases."""
from datetime import date

import pytest

from database import migrations

pytestmark = pytest.mark.db


def query(sql, params=(), name=None):
    from database.backup import _connect
    conn = _connect(name)
    cursor = conn.cursor()
    try:
        cursor.execute(sql, params)
        rows = cursor.fetchall() if cursor.with_rows else []
        conn.commit()
        return rows
    finally:
        cursor.close()
        conn.close()


def snapshot(name):
    """{table: every row}, to compare two databases exactly."""
    tables = [r[0] for r in query("SHOW TABLES", name=name)]
    return {t: sorted(query(f"SELECT * FROM `{t}`", name=name), key=repr) for t in tables}


def shop(tag):
    """A company with a product, a sale, Hindi text and a binary photo."""
    from database.core_db import _fetch_one
    from database.products_db import save_product
    from database.users_db import register_company
    from services.sales_service import complete_sale

    saved, message = register_company(f"Shop {tag}", "Owner", "Wholesale", "", "9000000000", "", "Address",
                                      "City", "Punjab", "143001", f"owner_{tag}", "Test@12345")
    assert saved, message
    company = _fetch_one("SELECT company_id FROM users WHERE username=%s", (f"owner_{tag}",))["company_id"]
    product = save_product(company, None, {"product_name": "चाय Tea", "purchase_price": 80.25, "selling_price": 100.5, "stock_quantity": 10, "minimum_stock": 2}, [], date.today())
    item = {"product_id": product, "product_name": "Tea", "quantity": 2.5, "selling_price": 100.5}
    result = complete_sale(company, "Asha", "9111111111", date.today(), [item],
                           {"customer_type": "Shopkeeper", "shop_name": "S", "address": "R", "gstin": ""},
                           payments={"Cash": 50})
    assert result["status"] == "SUCCESS", result
    query("UPDATE users SET photo=%s WHERE company_id=%s", (bytes(range(256)), company))
    return company


def test_versions_are_unique_and_in_order():
    versions = [version for version, _, _ in migrations.MIGRATIONS]
    assert versions == sorted(set(versions))


def test_fresh_install_and_second_run(database):
    migrations.migrate(report=lambda _: None)
    assert migrations.pending() == []
    before = snapshot(database)
    migrations.migrate(report=lambda _: None)
    assert snapshot(database) == before


def test_database_left_at_version_16_is_completed(database):
    """The state left by the old duplicate version number: 16 recorded, later tables maybe missing."""
    migrations.migrate(report=lambda _: None)
    company = shop("a")
    query("DELETE FROM schema_migrations WHERE version=17")
    query("DROP TABLE attendance")
    sales = query("SELECT * FROM sales")
    migrations.migrate(report=lambda _: None)
    assert query("SELECT COUNT(*) FROM attendance") == [(0,)]
    assert query("SELECT * FROM sales") == sales and company


def test_full_backup_restores_exactly(database, make_database, tmp_path):
    from database.backup import backup, restore, verify

    migrations.migrate(report=lambda _: None)
    shop("a")
    path = backup(str(tmp_path / "full.jsonl.gz"))
    target = make_database()
    assert restore(path, target) == verify(path)
    assert snapshot(target) == snapshot(database)
    with pytest.raises(ValueError, match="not empty"):
        restore(path, target)


def test_damaged_full_backup_is_refused(database, make_database, tmp_path):
    import gzip
    from database.backup import backup, restore

    migrations.migrate(report=lambda _: None)
    path = backup(str(tmp_path / "full.jsonl.gz"))
    with gzip.open(path, "rt", encoding="utf-8") as source:
        lines = source.readlines()
    with gzip.open(path, "wt", encoding="utf-8") as out:
        out.writelines(lines[:-1])          # the closing line is missing
    target = make_database()
    with pytest.raises(ValueError):
        restore(path, target)
    assert query("SHOW TABLES", name=target) == []


def test_company_restore_leaves_other_companies_alone(database, tmp_path, monkeypatch):
    from services import company_backup

    monkeypatch.setattr(company_backup, "BACKUPS", tmp_path / "backups")
    monkeypatch.setattr(company_backup, "FILES", tmp_path / "files")
    migrations.migrate(report=lambda _: None)
    first, second = shop("a"), shop("b")
    attached = tmp_path / "files" / str(first) / "bill.txt"
    attached.parent.mkdir(parents=True)
    attached.write_text("original")
    data = company_backup.create(first).read_bytes()

    def rows(table, company):
        return query(f"SELECT * FROM `{table}` WHERE company_id=%s", (company,))

    tables = ("products", "sales", "sale_payments", "customers", "users")
    before = {t: rows(t, first) for t in tables}
    others = {t: rows(t, second) for t in tables}
    query("UPDATE products SET product_name='Changed' WHERE company_id=%s", (first,))
    query("DELETE FROM sale_payments WHERE company_id=%s", (first,))
    attached.write_text("changed")

    company_backup.restore(first, data)
    assert {t: rows(t, first) for t in tables} == before
    assert {t: rows(t, second) for t in tables} == others
    assert attached.read_text() == "original"
    with pytest.raises(ValueError, match="another company"):
        company_backup.restore(second, data)