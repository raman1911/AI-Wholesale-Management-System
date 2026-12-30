"""Bill charges and purchase prices of each company."""
from .utils_db import _fetch_all
from .returns_db import return_totals

_EXTRA = "COALESCE(delivery,0)+COALESCE(gst,0)-COALESCE(discount,0)"


def get_charges(company_id, kind):
    """{(party_id, bill_number): row} where row['extra'] is added to the items total."""
    rows = _fetch_all(f"""SELECT party_id, bill_number, delivery, gst, discount, {_EXTRA} AS extra
                          FROM bill_charges WHERE company_id=%s AND kind=%s""", (company_id, kind))
    charges = {(r["party_id"], r["bill_number"]): r for r in rows}
    for key, amount in return_totals(company_id, kind).items():
        row = charges.setdefault(key, {"extra": 0})
        row["extra"] = float(row["extra"] or 0) - amount
        row["returned"] = amount
    return charges