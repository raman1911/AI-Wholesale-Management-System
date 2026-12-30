"""Shared query helpers, transactions and error handling."""
import logging
from contextlib import contextmanager
from decimal import Decimal

import mysql.connector

from .connection_db import connect_db

log = logging.getLogger("database")

MESSAGES = {1062: "This record already exists.",
            1451: "This record is used by other records, so it cannot be removed.",
            1452: "A linked record was not found for this company.",
            1205: "The database is busy. Please try again.",
            1213: "The database is busy. Please try again.",
            1146: "The database is not set up. Run: python manage.py migrate",
            1054: "The database is out of date. Run: python manage.py migrate"}


class DatabaseError(ConnectionError):
    """A database failure with a message that is safe to show."""


def _error(error):
    log.error("Database error: %s", error)
    return DatabaseError(MESSAGES.get(getattr(error, "errno", None), "A database error occurred. Please try again."))


_actor = lambda: None


def set_actor_provider(provider):
    global _actor
    _actor = provider


def actor():
    """user_id of the logged in person, for created_by and updated_by."""
    return _actor()


def plain(row):
    """DECIMAL values for screens: money becomes float, quantities (3 places) int when whole.
    Stored values and the calculations in services stay exact."""
    if row is None:
        return None
    for key, value in row.items():
        if isinstance(value, Decimal):
            whole = value.as_tuple().exponent == -3 and value == value.to_integral_value()
            row[key] = int(value) if whole else float(value)
    return row


@contextmanager
def transaction(dictionary=False):
    """All statements are saved together, or none of them."""
    conn = connect_db()
    if conn is None:
        raise DatabaseError("Cannot connect to the database.")
    cursor = conn.cursor(dictionary=dictionary, buffered=True)
    try:
        yield cursor
        conn.commit()
    except mysql.connector.Error as error:
        conn.rollback()
        raise _error(error) from error
    except BaseException:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


def _fetch_all(query, params=()):
    with transaction(dictionary=True) as cursor:
        cursor.execute(query, params or ())
        return [plain(row) for row in cursor.fetchall()]


def _fetch_one(query, params=()):
    rows = _fetch_all(query, params)
    return rows[0] if rows else None


def _execute_commit(query, params=(), fetch_lastrow=False):
    """One write. Returns None if it failed (the reason is logged)."""
    try:
        with transaction() as cursor:
            cursor.execute(query, params or ())
            return cursor.lastrowid if fetch_lastrow else True
    except DatabaseError:
        return None