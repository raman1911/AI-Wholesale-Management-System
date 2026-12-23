import sys
import os
from datetime import date

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database.purchases_db as purchases_db


def test_add_purchase_allows_new_entries_even_if_bill_number_was_seen_before(monkeypatch):
    class FakeCursor:
        def __init__(self):
            self.lastrowid = 99
            self._product_exists = True

        def execute(self, query, params=None):
            return None

        def fetchone(self):
            if self._product_exists:
                self._product_exists = False
                return {"product_id": 2}
            return {"dealer_id": 5}

        def close(self):
            return None

    class FakeConn:
        def cursor(self):
            return FakeCursor()

        def commit(self):
            return None

        def rollback(self):
            return None

        def close(self):
            return None

    monkeypatch.setattr(purchases_db, "connect_db", lambda: FakeConn())

    result = purchases_db.add_purchase(1, 5, 2, "INV-0001", 3, 120.0, date.today())

    assert result == 99