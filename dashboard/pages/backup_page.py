"""Backup Page."""
import pandas as pd
import streamlit as st

from utils.dashboard_charts import header, kpi_cards, short_money
from database.utils_db import _fetch_all
import logging
from datetime import datetime
from pathlib import Path
from database.backup import backup, verify

FOLDER = Path(__file__).resolve().parents[2] / "backups"


def backup_page(company_id):
    header(company_id, "Backup & Restore", "Create database backups and see earlier ones.")
    if st.session_state.user["role"] != "Admin":
        st.error("Only the owner can open this page.")
        return
    if st.button("Create backup", type="primary"):
        try:
            FOLDER.mkdir(exist_ok=True)
            path = backup(str(FOLDER / f"backup_{datetime.now():%Y%m%d_%H%M%S}.jsonl.gz"))
            verify(path)
            st.success(f"Backup created: {Path(path).name}")
        except Exception:
            logging.getLogger("backup").exception("Backup failed")
            st.error("The backup could not be created. See the terminal for details.")
    files = sorted(FOLDER.glob("*.jsonl.gz"), reverse=True)
    size = sum(f.stat().st_size for f in files) / 1e6
    kpi_cards([("Last backup", f"{datetime.fromtimestamp(files[0].stat().st_mtime):%d %b %H:%M}" if files else "Never"),
               ("Available backups", len(files)), ("Storage used", f"{size:.1f} MB")])
    st.dataframe(pd.DataFrame([{"file": f.name, "KB": round(f.stat().st_size / 1000, 1)} for f in files]),
                 hide_index=True)
    st.warning("A backup holds the whole database. Restore it only from the command line, into a new "
               "database, as your README describes. Scheduling is not available yet.")