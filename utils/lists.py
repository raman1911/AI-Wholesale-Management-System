"""Search, sorting, pagination and export, the same on every list page."""
import re

import pandas as pd
import streamlit as st

from utils.exports import download_row

PAGE_SIZES = [20, 50, 100]
AS_SHOWN = "Default order"


def _sort_key(column):
    """Numbers by value, dates by date, and text so that INV-2 comes before INV-10."""
    if pd.api.types.is_numeric_dtype(column) or pd.api.types.is_datetime64_any_dtype(column):
        return column
    values = column.astype(object).where(column.notna() & ~column.isin(["", "-"]), None)
    for convert in (pd.to_numeric, lambda v: pd.to_datetime(v, format="%d-%b-%Y %H:%M")):
        try:
            return convert(values)
        except (ValueError, TypeError):
            pass
    return values.map(lambda v: None if v is None else
                      re.sub(r"\d+", lambda m: m.group().zfill(20), str(v).casefold()))


def list_controls(table, key, name, title, search=False, make_pdf=None):
    """Draws the controls and export buttons for a list.

    table has one row per record, in the page's own order. Returns (picked, start, token):
    picked are the row numbers of table to show on this page, start is how many rows come
    before them, and token changes with them (put it in the key of a selectable table).
    The export holds every matching row in the chosen order, not only this page.
    """
    table = table.reset_index(drop=True)
    term = ""
    if search:
        term = st.text_input("🔍 Search", key=f"{key}_find").strip().casefold()
    if term:
        found = table.apply(lambda row: term in " ".join(str(v) for v in row if pd.notna(v)).casefold(), axis=1)
        table = table[found]
    if table.empty:
        st.info("Nothing found.")
        return [], 0, "empty"

    one, two, three, four = st.columns([3, 2, 2, 2])
    column = one.selectbox("Sort by", [AS_SHOWN, *table.columns], key=f"{key}_sort")
    order = two.selectbox("Order", ["Ascending", "Descending"], key=f"{key}_order", disabled=column == AS_SHOWN)
    size = three.selectbox("Rows per page", PAGE_SIZES, key=f"{key}_size")
    if column != AS_SHOWN:
        table = table.sort_values(column, ascending=order == "Ascending", key=_sort_key,
                                  kind="stable", na_position="last")

    # go back to page 1 when the search, the sorting or the matching records change
    state = (term, column, order, size, tuple(sorted(table.index)), tuple(table.iloc[:, 0].astype(str).sort_values()))
    pages = (len(table) - 1) // size + 1
    if st.session_state.get(f"{key}_state") != state:
        st.session_state[f"{key}_state"] = state
        st.session_state[f"{key}_page"] = 1
    st.session_state[f"{key}_page"] = min(st.session_state.get(f"{key}_page", 1), pages)
    page = four.number_input(f"Page (of {pages})", min_value=1, max_value=pages, step=1, key=f"{key}_page")

    start = (page - 1) * size
    shown = table.iloc[start:start + size]
    st.caption(f"Showing {start + 1}-{start + len(shown)} of {len(table)}")
    download_row(table, name, title, key, make_pdf)
    token = hash(tuple(shown.astype(str).iloc[:, :3].itertuples(index=False, name=None)))
    return list(shown.index), start, token