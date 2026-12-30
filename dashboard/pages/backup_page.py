"""Backup & Restore page, for the owner. Works on this company's data only."""
import logging
from datetime import datetime

import pandas as pd
import streamlit as st

from authentication.session import end_session
from database.access_db import check_password
from database.security_db import add_history
from services import company_backup as cb
from utils.dashboard_charts import header, kpi_cards

FREQUENCIES = ["Off", "Daily", "Weekly"]
log = logging.getLogger("backup")


def backup_page(company_id):
    header(company_id, "Backup & Restore", "Back up, download and restore your company's data and files.")
    user = st.session_state.user
    if user["role"] != "Admin":
        st.error("Only the owner can open this page.")
        return
    if st.button("Create backup now", type="primary"):
        try:
            path = cb.create(company_id)
            cb.prune(company_id, cb.settings(company_id)["keep_count"])
            st.success(f"Backup created: {path.name}. Download a copy and keep it somewhere safe.")
        except Exception:
            log.exception("Backup failed")
            st.error("The backup could not be created. See the terminal for details.")

    files = cb.list_backups(company_id)
    size = sum(f.stat().st_size for f in files) / 1e6
    kpi_cards([("Last backup", f"{datetime.fromtimestamp(files[0].stat().st_mtime):%d %b %H:%M}" if files else "Never"),
               ("Available backups", len(files)), ("Storage used", f"{size:.1f} MB")])

    saved, schedule, restore = st.tabs(["Backups", "Schedule & retention", "Restore"])
    with saved:
        if not files:
            st.info("No backups yet.")
        else:
            st.dataframe(pd.DataFrame([{"File": f.name, "KB": round(f.stat().st_size / 1000, 1),
                                        "Made on": f"{datetime.fromtimestamp(f.stat().st_mtime):%d %b %Y %H:%M}"}
                                       for f in files]), hide_index=True)
            chosen = st.selectbox("Backup to download", files, format_func=lambda f: f.name)
            st.download_button("⬇️ Download backup", chosen.read_bytes(), chosen.name, "application/zip",
                               on_click="ignore")
            st.caption("The file holds business data and password hashes. Do not share it or put it on GitHub.")
    with schedule:
        now = cb.settings(company_id)
        frequency = st.radio("Automatic backup", FREQUENCIES, index=FREQUENCIES.index(now["frequency"]),
                             horizontal=True)
        keep = st.number_input("Keep the newest backups (older ones are deleted)", min_value=1, max_value=100,
                               value=int(now["keep_count"]))
        st.caption("Automatic backups run while the app is running. A hosted app that goes to sleep or restarts "
                   "can lose its files, so download copies.")
        if st.button("Save settings"):
            if cb.save_settings(company_id, frequency, keep) is None:
                st.error("Could not save the settings.")
            else:
                cb.prune(company_id, keep)
                cb.run_due()
                st.success("Settings saved.")
    with restore:
        restore_box(company_id, user, files)


def restore_box(company_id, user, files):
    st.warning("Restoring replaces your company's records with the backup. Anything added after that backup "
               "is removed. A safety backup of today's data is made first.")
    source = st.radio("Restore from", ["A saved backup", "An uploaded file"], horizontal=True)
    data = None
    if source == "An uploaded file":
        upload = st.file_uploader("Company backup (.zip)", ["zip"])
        data = upload.getvalue() if upload else None
    elif files:
        data = st.selectbox("Saved backup", files, format_func=lambda f: f.name, key="restore_file").read_bytes()
    else:
        st.info("No saved backups yet.")
    if data is None:
        return
    try:
        tables, attached = cb.read(data, company_id)
    except ValueError as error:
        st.error(str(error))
        return
    st.write(f"This backup has **{sum(len(t['rows']) for t in tables)}** records and "
             f"**{len(attached)}** attached file(s).")
    password = st.text_input("Owner password", type="password", key="restore_password")
    word = st.text_input("Type RESTORE to confirm", key="restore_word")
    if not st.button("Restore now", type="primary", disabled=not (password and word == "RESTORE")):
        return
    if not check_password(user["user_id"], password):
        st.error("Password is wrong. Nothing was changed.")
        return
    try:
        with st.spinner("Restoring..."):
            cb.create(company_id)     # safety copy of today's data
            cb.restore(company_id, data)
    except ValueError as error:
        st.error(str(error))
        return
    except Exception:
        log.exception("Restore failed")
        st.error("The restore failed and nothing was changed. See the terminal for details.")
        return
    add_history(company_id, user["user_id"], user["username"], "Backup restored")
    end_session("Your data was restored. Please log in again.")