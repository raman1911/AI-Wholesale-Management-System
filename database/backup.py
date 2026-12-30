"""Complete backup and restore of the app's database (structure, rows, photos and saved PDFs)."""
import base64
import gzip
import json
import os
from datetime import date, datetime
from decimal import Decimal

import mysql.connector
from dotenv import load_dotenv

load_dotenv()


def _connect(database=None):
    return mysql.connector.connect(
        host=os.getenv("DB_HOST"), user=os.getenv("DB_USER"), password=os.getenv("DB_PASSWORD"),
        database=database or os.getenv("DB_NAME"), port=int(os.getenv("DB_PORT", "3306")), use_pure=True)


def encode(value):
    if isinstance(value, Decimal):
        return {"decimal": str(value)}
    if isinstance(value, datetime):
        return {"datetime": value.isoformat()}
    if isinstance(value, date):
        return {"date": value.isoformat()}
    if isinstance(value, (bytes, bytearray)):
        return {"bytes": base64.b64encode(value).decode()}
    return value


def decode(value):
    if not isinstance(value, dict):
        return value
    (kind, text), = value.items()
    return {"decimal": Decimal, "datetime": datetime.fromisoformat, "date": date.fromisoformat,
            "bytes": base64.b64decode}[kind](text)


def backup(path=None):
    """Writes a .jsonl.gz file and returns its path."""
    if not path:
        os.makedirs("backups", exist_ok=True)
        path = os.path.join("backups", f"backup_{datetime.now():%Y%m%d_%H%M%S}.jsonl.gz")
    conn = _connect()
    cursor = conn.cursor()
    partial = path + ".part"
    try:
        cursor.execute("SET time_zone='+00:00'")
        cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")     # one moment in time
        cursor.execute("SHOW FULL TABLES WHERE Table_type='BASE TABLE'")
        tables = [r[0] for r in cursor.fetchall()]
        counts = {}
        with gzip.open(partial, "wt", encoding="utf-8") as out:
            for name in tables:
                cursor.execute(f"SHOW CREATE TABLE `{name}`")
                create = cursor.fetchone()[1]
                cursor.execute(f"SELECT * FROM `{name}`")
                out.write(json.dumps({"table": name, "create": create,
                                      "columns": [c[0] for c in cursor.description]}) + "\n")
                counts[name] = 0
                while rows := cursor.fetchmany(200):
                    for row in rows:
                        out.write(json.dumps({"row": [encode(v) for v in row]}) + "\n")
                    counts[name] += len(rows)
            out.write(json.dumps({"end": counts}) + "\n")     # proves the file is complete
        os.replace(partial, path)
        return path
    finally:
        cursor.close()
        conn.close()


def verify(path):
    """Reads the whole file. Returns {table: rows}, or raises ValueError."""
    counts, current, end = {}, None, None
    with gzip.open(path, "rt", encoding="utf-8") as source:
        for line in source:
            record = json.loads(line)
            if "table" in record:
                current = record["table"]
                counts[current] = 0
            elif "row" in record:
                counts[current] += 1
            else:
                end = record["end"]
    if end != counts:
        raise ValueError("The backup file is incomplete or damaged.")
    return counts


def restore(path, database):
    """Restores into an EMPTY database, so existing data can never be overwritten.
    Only restore files that you made yourself."""
    counts = verify(path)
    conn = _connect(database)
    cursor = conn.cursor()
    try:
        cursor.execute("SHOW TABLES")
        if cursor.fetchall():
            raise ValueError(f"Database '{database}' is not empty. Create a new empty database.")
        cursor.execute("SET time_zone='+00:00'")
        cursor.execute("SET FOREIGN_KEY_CHECKS=0")
        insert = None
        with gzip.open(path, "rt", encoding="utf-8") as source:
            for line in source:
                record = json.loads(line)
                if "table" in record:
                    if not record["create"].startswith("CREATE TABLE"):
                        raise ValueError("Unexpected statement in the backup file.")
                    cursor.execute(record["create"])
                    columns = ", ".join(f"`{c}`" for c in record["columns"])
                    places = ", ".join(["%s"] * len(record["columns"]))
                    insert = f"INSERT INTO `{record['table']}`({columns}) VALUES({places})"
                elif "row" in record:
                    cursor.execute(insert, [decode(v) for v in record["row"]])
        conn.commit()
        cursor.execute("SET FOREIGN_KEY_CHECKS=1")
        return counts
    finally:
        cursor.close()
        conn.close()