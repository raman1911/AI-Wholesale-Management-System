"""Capital entries: contributions, withdrawals, adjustments and reversals."""
from datetime import date

from .utils_db import DatabaseError, _execute_commit, _fetch_all, actor, transaction

REVERSAL = "Reversal of #"     # a reversal is a new entry with the opposite amount; nothing is deleted


def add_capital(data):
    data = {**data, "created_by": actor()}
    columns, places = ", ".join(data), ", ".join(["%s"] * len(data))
    return _execute_commit(f"INSERT INTO capital_entries({columns}) VALUES({places})", tuple(data.values()),
                           fetch_lastrow=True)


def get_capital(company_id):
    return _fetch_all("""SELECT c.*, u.username AS entered_by FROM capital_entries c
                         LEFT JOIN users u ON u.user_id=c.created_by AND u.company_id=c.company_id
                         WHERE c.company_id=%s ORDER BY c.entry_date DESC, c.entry_id DESC""", (company_id,))


def reverse_capital(company_id, entry_id, reason):
    """Cancels an entry once. Returns (saved, message)."""
    try:
        with transaction(dictionary=True) as cursor:
            cursor.execute("""SELECT * FROM capital_entries WHERE company_id=%s AND entry_id=%s FOR UPDATE""",
                           (company_id, entry_id))
            row = cursor.fetchone()
            if not row or (row["note"] or "").startswith(REVERSAL):
                return False, "This entry cannot be reversed."
            cursor.execute("SELECT COUNT(*) AS n FROM capital_entries WHERE company_id=%s AND note LIKE %s",
                           (company_id, f"{REVERSAL}{entry_id}:%"))
            if cursor.fetchone()["n"]:
                return False, "This entry is already reversed."
            cursor.execute("""INSERT INTO capital_entries(company_id, kind, person, amount, mode, note, entry_date,
                              created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                           (company_id, row["kind"], row["person"], -row["amount"], row["mode"],
                            f"{REVERSAL}{entry_id}: {reason}"[:300], date.today(), actor()))
        return True, "Entry reversed."
    except DatabaseError as error:
        return False, str(error)