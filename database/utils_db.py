import mysql.connector
from mysql.connector import errorcode
from .connection_db import connect_db


def _fetch_all(query, params=()):
    conn = connect_db()
    if conn is None:
        return []

    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute(query, params or ())
        return cursor.fetchall() or []

    except mysql.connector.Error as error:
        print("Database Fetch Error:", error)
        return []

    finally:
        cursor.close()
        conn.close()


def _fetch_one(query, params=()):
    conn = connect_db()
    if conn is None:
        return None

    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute(query, params or ())
        return cursor.fetchone()

    except mysql.connector.Error as error:
        print("Database Fetch Error:", error)
        return None

    finally:
        cursor.close()
        conn.close()


def _execute_commit(query, params=(), fetch_lastrow=False):
    conn = connect_db()
    if conn is None:
        return None

    cursor = conn.cursor()

    try:
        cursor.execute(query, params or ())
        conn.commit()
        return cursor.lastrowid if fetch_lastrow else True

    except mysql.connector.Error as error:
        conn.rollback()

        # Give a clear reason for the two most common failures
        if error.errno == errorcode.ER_DUP_ENTRY:
            print("Database Commit Error: duplicate value ->", error)
        elif error.errno in (errorcode.ER_ROW_IS_REFERENCED_2,
                             errorcode.ER_NO_REFERENCED_ROW_2):
            print("Database Commit Error: linked to other records ->", error)
        else:
            print("Database Commit Error:", error)

        return None

    finally:
        cursor.close()
        conn.close()