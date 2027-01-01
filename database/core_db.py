"""core_db: shared query and transaction helpers."""
import logging
import queue
import mysql.connector
from contextlib import contextmanager
from decimal import Decimal
from database.connection_db import connect_db, open_connection


# ========== utils_db ==========
# Shared query helpers, transactions and error handling.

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


# Opening a connection is slow, so a few finished ones are kept for the next query.
_idle = queue.LifoQueue(maxsize=8)


def _take():
    """A kept connection if there is one, otherwise a new one."""
    try:
        return _idle.get_nowait()
    except queue.Empty:
        return open_connection()


def _cursor(conn, dictionary):
    """(connection, cursor). Making a cursor also checks that the connection is alive. The server
    closes connections that have been quiet, so a dead one is replaced here, before any query runs."""
    try:
        return conn, conn.cursor(dictionary=dictionary, buffered=True)
    except mysql.connector.Error:
        _close(conn)
    conn = open_connection()
    if conn is None:
        raise DatabaseError("Cannot connect to the database.")
    try:
        return conn, conn.cursor(dictionary=dictionary, buffered=True)
    except mysql.connector.Error as error:
        _close(conn)
        raise _error(error) from error


def _close(conn):
    try:
        conn.close()
    except mysql.connector.Error:
        log.warning("Could not close a database connection")


def _give_back(conn, clean):
    if clean:
        try:
            _idle.put_nowait(conn)
            return
        except queue.Full:
            pass
    _close(conn)


@contextmanager
def transaction(dictionary=False, write=True):
    """All statements are saved together, or none of them. write=False is for a single read."""
    conn = _take()
    if conn is None:
        raise DatabaseError("Cannot connect to the database.")
    conn, cursor = _cursor(conn, dictionary)
    clean = False
    try:
        if write:
            conn.start_transaction()
        yield cursor
        if write:
            conn.commit()
        clean = True
    except mysql.connector.Error as error:
        clean = _rollback(conn)
        raise _error(error) from error
    except BaseException:
        clean = _rollback(conn)
        raise
    finally:
        cursor.close()
        _give_back(conn, clean)


def _rollback(conn):
    try:
        conn.rollback()
        return True
    except mysql.connector.Error:
        return False


def _fetch_all(query, params=()):
    with transaction(dictionary=True, write=False) as cursor:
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


def product_label(t):
    """SQL for a product's shown name, like biscuit (60 kg). t is the products table or its alias."""
    return (f"CASE WHEN {t}.unit_quantity>0 THEN CONCAT({t}.product_name, ' (', "
            f"TRIM(TRAILING '.' FROM TRIM(TRAILING '0' FROM CAST({t}.unit_quantity AS CHAR))), ' ', "
            f"COALESCE(NULLIF({t}.unit_measure, ''), {t}.packaging_type, ''), ')') ELSE {t}.product_name END")