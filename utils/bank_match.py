"""Reads a bank statement CSV and matches its lines with entries in the books."""
import pandas as pd

DAYS_APART = 3      # a bank can take a few days to show a payment


def read_statement(file):
    """DataFrame of day and signed amount. Money in is positive."""
    try:
        frame = pd.read_csv(file, encoding="utf-8-sig", dtype=str)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as error:
        raise ValueError("This file could not be read as a CSV.") from error
    columns = {c.strip().lower(): c for c in frame.columns}
    number = lambda name: pd.to_numeric(frame[columns[name]].str.replace(",", "").str.strip(),
                                        errors="coerce").fillna(0)
    if "date" not in columns:
        raise ValueError("The file needs a Date column.")
    if "amount" in columns:
        amount = number("amount")
    elif "debit" in columns and "credit" in columns:
        amount = number("credit") - number("debit")
    else:
        raise ValueError("The file needs an Amount column, or Debit and Credit columns.")
    # 2026-12-30 style first, otherwise day-month-year as used by Indian banks
    text = frame[columns["date"]].str.strip()
    day = pd.to_datetime(text, format="%Y-%m-%d", errors="coerce")
    day = day.fillna(pd.to_datetime(text, dayfirst=True, errors="coerce", format="mixed"))
    note = columns.get("description") or columns.get("narration")
    lines = pd.DataFrame({"day": day.dt.date, "amount": amount.round(2),
                          "description": frame[note].fillna("") if note else ""})
    lines = lines[day.notna() & (lines.amount != 0)]
    if lines.empty:
        raise ValueError("No usable lines were found in the file.")
    return lines


def match(lines, entries):
    """Same amount and a close date. Each book entry is used once. Returns (matched, unmatched lines)."""
    used, found, missing = set(), [], []
    for line in lines.sort_values("day").itertuples(index=False):
        near = [e for e in entries.itertuples(index=False)
                if e.entry_key not in used and round(float(e.amount), 2) == line.amount
                and abs((e.day - line.day).days) <= DAYS_APART]
        if not near:
            missing.append(line._asdict())
            continue
        best = min(near, key=lambda e: abs((e.day - line.day).days))
        used.add(best.entry_key)
        found.append({"entry_key": best.entry_key, "Statement date": line.day, "Book date": best.day,
                      "Amount": line.amount, "Book entry": f"{best.category} {best.reference or ''}".strip()})
    return found, pd.DataFrame(missing, columns=["day", "amount", "description"])