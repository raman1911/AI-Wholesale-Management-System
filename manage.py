"""Database commands. Run from the project folder.

    python manage.py status
    python manage.py backup
    python manage.py backup-due       (scheduled company backups; can be run by Windows Task Scheduler)
    python manage.py verify  backups/FILE.jsonl.gz
    python manage.py restore backups/FILE.jsonl.gz EMPTY_DATABASE_NAME
    python manage.py migrate          (takes a backup first)
"""
import sys

from database.backup import backup, restore, verify
from database.migrations import migrate, pending


def main(args):
    command = args[0] if args else ""
    if command == "status":
        steps = pending()
        print("Cannot connect to the database." if steps is None else
              "Up to date." if not steps else "\n".join(f"Waiting: {v} {title}" for v, title in steps))
    elif command == "backup":
        print("Saved", backup())
    elif command == "backup-due":
        from services.company_backup import run_due
        print("Backups made:", run_due())
    elif command == "verify" and len(args) == 2:
        print(verify(args[1]))
    elif command == "restore" and len(args) == 3:
        print("Restored", restore(args[1], args[2]))
    elif command == "migrate":
        if pending():
            print("Backup saved:", backup())
        migrate()
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])