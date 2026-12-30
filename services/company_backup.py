"""Backup, download and restore of ONE company: its rows and its attached files.

The whole-database backup (python manage.py backup) holds every company, so it is never offered
in the app. A company backup is a .zip that contains only that company's data.
"""
import json
import logging
import re
import threading
import time
import zipfile
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path

from database.backup import _connect, decode, encode
from database.utils_db import _execute_commit, _fetch_all, _fetch_one

ROOT = Path(__file__).resolve().parents[1]
BACKUPS, FILES = ROOT / "backups", ROOT / "attachments"
FORMAT = "swm-company-1"
SKIPPED = {"schema_migrations", "auth_codes"}
KEPT = {"login_history", "backup_settings"}     # saved in the backup, but a restore leaves today's rows
LOGIN_FIELDS = ("username", "password", "session_version", "failed_logins", "locked_until", "lockouts",
                "email_verified", "is_active")
MAX_BYTES = 500 * 1024 * 1024
NAME = re.compile(r"company_backup_\d{8}_\d{6}(_\d+)?\.zip")
log = logging.getLogger("backup")


def folder(company_id):
    return BACKUPS / f"company_{int(company_id)}"


def list_backups(company_id):
    return sorted(folder(company_id).glob("company_backup_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)


def _schema(cursor):
    """{table: [columns]} for tables that belong to companies."""
    cursor.execute("""SELECT c.table_name, c.column_name FROM information_schema.columns c
        JOIN information_schema.tables t ON t.table_schema=c.table_schema AND t.table_name=c.table_name
        WHERE c.table_schema=DATABASE() AND t.table_type='BASE TABLE' ORDER BY c.table_name, c.ordinal_position""")
    tables = {}
    for table, column in cursor.fetchall():
        tables.setdefault(str(table), []).append(str(column))
    return {t: c for t, c in tables.items() if "company_id" in c and t not in SKIPPED}


def _parents_first(cursor, tables):
    cursor.execute("""SELECT table_name, referenced_table_name FROM information_schema.key_column_usage
        WHERE table_schema=DATABASE() AND referenced_table_name IS NOT NULL""")
    needs = {t: set() for t in tables}
    for child, parent in cursor.fetchall():
        if child in needs and parent in needs and child != parent:
            needs[child].add(parent)
    order = []
    while needs:
        ready = sorted(t for t, parents in needs.items() if not parents - set(order))
        if not ready:
            raise ValueError("The table links form a loop.")
        order += ready
        for t in ready:
            del needs[t]
    return order


def create(company_id):
    """Writes a new backup file and returns its path."""
    target = folder(company_id)
    target.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
    path, number = target / f"company_backup_{stamp}.zip", 1
    while path.exists():
        path, number = target / f"company_backup_{stamp}_{number}.zip", number + 1
    partial = path.with_suffix(".part")
    conn = _connect()
    cursor = conn.cursor()
    try:
        cursor.execute("SET time_zone='+00:00'")
        cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
        lines = [json.dumps({"format": FORMAT, "company_id": company_id})]
        for table, columns in _schema(cursor).items():
            cursor.execute(f"SELECT {', '.join(f'`{c}`' for c in columns)} FROM `{table}` WHERE company_id=%s",
                           (company_id,))
            rows = [[encode(v) for v in row] for row in cursor.fetchall()]
            lines.append(json.dumps({"table": table, "columns": columns, "rows": rows}))
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as out:
            out.writestr("data.jsonl", "\n".join(lines))
            own = FILES / str(company_id)
            for file in own.rglob("*"):
                if file.is_file() and not file.is_symlink():
                    out.write(file, f"attachments/{file.relative_to(own).as_posix()}")
        partial.replace(path)
        return path
    finally:
        partial.unlink(missing_ok=True)
        cursor.close()
        conn.close()


def read(data, company_id):
    """Checks an uploaded or saved backup. Returns (tables, attached files)."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as source:
            if sum(i.file_size for i in source.infolist()) > MAX_BYTES:
                raise ValueError("The backup file is too large.")
            lines = source.read("data.jsonl").decode("utf-8").split("\n")
            head = json.loads(lines[0])
            if head.get("format") != FORMAT:
                raise ValueError("This is not a company backup made by this app.")
            if head.get("company_id") != company_id:
                raise ValueError("This backup belongs to another company.")
            tables = [json.loads(line) for line in lines[1:]]
            files = {n[len("attachments/"):]: source.read(n) for n in source.namelist()
                     if n.startswith("attachments/") and not n.endswith("/")}
        return tables, files
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError, UnicodeDecodeError, AttributeError) as error:
        raise ValueError("The backup file is damaged or not a backup.") from error


def restore(company_id, data):
    """Replaces this company's records with the backup, in one transaction.
    Other companies are never touched. Today's passwords and login history are kept."""
    tables, files = read(data, company_id)
    conn = _connect()
    cursor = conn.cursor(buffered=True)
    try:
        schema = _schema(cursor)
        saved = {}
        for item in tables:
            table, columns = item.get("table"), item.get("columns")
            if table not in schema or not set(columns) <= set(schema[table]):
                raise ValueError(f"The backup does not fit this database ({table}). Run the migration first.")
            rows = [dict(zip(columns, (decode(v) for v in row))) for row in item["rows"]]
            if any(row.get("company_id") != company_id for row in rows):
                raise ValueError("The backup holds data of another company.")
            saved[table] = rows
        if len(saved.get("companies", [])) != 1:
            raise ValueError("The company record is missing from the backup.")
        order = [t for t in _parents_first(cursor, schema) if t in saved and t != "companies" and t not in KEPT]
        cursor.execute("SELECT * FROM users WHERE company_id=%s", (company_id,))
        names = [c[0] for c in cursor.description]
        logins = {r["user_id"]: r for r in (dict(zip(names, row)) for row in cursor.fetchall())}

        cursor.execute("SET time_zone='+00:00'")
        for table in reversed(order):
            cursor.execute(f"DELETE FROM `{table}` WHERE company_id=%s", (company_id,))
        company = {k: v for k, v in saved["companies"][0].items()
                   if k not in ("company_id", "is_active", "login_email")}
        cursor.execute(f"UPDATE companies SET {', '.join(f'`{c}`=%s' for c in company)} WHERE company_id=%s",
                       (*company.values(), company_id))
        for table in order:
            for row in saved[table]:
                if table == "users" and row["user_id"] in logins:
                    row.update({f: logins[row["user_id"]][f] for f in LOGIN_FIELDS if f in row})
                cursor.execute(f"INSERT INTO `{table}`({', '.join(f'`{c}`' for c in row)}) "
                               f"VALUES({', '.join(['%s'] * len(row))})", tuple(row.values()))
        # the owner must never be locked out by an old file
        cursor.execute("SELECT COUNT(*) FROM users WHERE company_id=%s AND role='Admin'", (company_id,))
        if not cursor.fetchone()[0]:
            raise ValueError("The backup has no owner account, so it was not restored.")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()

    own = (FILES / str(company_id)).resolve()
    for name, content in files.items():
        target = (own / name).resolve()
        if own in target.parents:      # ignores names such as ../../app.py
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)


# ---------- schedule and retention ----------

def settings(company_id):
    return _fetch_one("SELECT frequency, keep_count, last_run FROM backup_settings WHERE company_id=%s",
                      (company_id,)) or {"frequency": "Off", "keep_count": 7, "last_run": None}


def save_settings(company_id, frequency, keep):
    return _execute_commit("""INSERT INTO backup_settings(company_id, frequency, keep_count) VALUES(%s,%s,%s)
        ON DUPLICATE KEY UPDATE frequency=VALUES(frequency), keep_count=VALUES(keep_count)""",
                           (company_id, frequency, keep))


def prune(company_id, keep):
    for old in list_backups(company_id)[max(int(keep), 1):]:
        old.unlink(missing_ok=True)


def run_due():
    """Makes every scheduled backup that is due. Returns how many were made."""
    made, now = 0, datetime.now().replace(microsecond=0)
    for row in _fetch_all("SELECT company_id, frequency, keep_count, last_run FROM backup_settings "
                          "WHERE frequency IN ('Daily','Weekly')"):
        gap = timedelta(days=1 if row["frequency"] == "Daily" else 7)
        if row["last_run"] and now - row["last_run"] < gap:
            continue
        try:
            create(row["company_id"])
            _execute_commit("UPDATE backup_settings SET last_run=%s WHERE company_id=%s", (now, row["company_id"]))
            prune(row["company_id"], row["keep_count"])
            made += 1
        except Exception:
            log.exception("Scheduled backup failed")
    return made


def start_scheduler():
    """Checks once an hour while the app is running."""
    def loop():
        while True:
            try:
                run_due()
            except Exception:
                log.exception("Backup schedule check failed")
            time.sleep(3600)

    thread = threading.Thread(target=loop, daemon=True, name="backup-schedule")
    thread.start()
    return thread