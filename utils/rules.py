"""rules: suppliers, advisor_rules, bank_match, login_report in one file."""
import json
import pandas as pd
from collections import defaultdict
from datetime import date, timedelta
from math import ceil


# ========== suppliers ==========
# Which suppliers can we buy a product from?

def clean(text):
    """Lower case with single spaces, so names compare fairly."""
    return f" {' '.join((text or '').lower().split())} "


def sellers(product, suppliers):
    """Only suppliers whose product names include this product."""
    name = clean(product["product_name"])
    return [s for s in suppliers
            if name.strip() and any(clean(n) == name
                                    for n in (s["product_names"] or "").split(","))]


def active(rows):
    """Leaves out products or suppliers marked Inactive."""
    return [row for row in rows if row.get("is_active") != 0]


def size(product):
    """Pack size like '5 kg'."""
    quantity = float(product.get("unit_quantity") or 0)
    measure = product.get("unit_measure") or product.get("unit") or ""      # a packet of 6 kg shows as 6 kg
    return f"{quantity:g} {measure}".strip() if quantity else ""


def label(product):
    pack = size(product)
    return f"{product['product_name']} ({pack})" if pack else product["product_name"]


def by_label(rows, text=label):
    """{shown text: row} for dropdowns, without IDs. Repeated texts get (2), (3)..."""
    found = {}
    for row in rows:
        shown, n = text(row), 2
        while shown in found:
            shown, n = f"{text(row)} ({n})", n + 1
        found[shown] = row
    return found


# Names always offered in Add Product. Edit this list to suit your shop.
PRODUCT_NAMES = ["Atta", "Biscuit", "Cooking Oil", "Detergent", "Noodles", "Parle-G Biscuit",
                 "Rice", "Salt", "Soap", "Sugar", "Tea"]


def product_name_choices(suppliers, products):
    """Suppliers' names first, then saved products, then the list above. No repeats."""
    names = [n for s in suppliers for n in (s.get("product_names") or "").split(",")]
    names += [p["product_name"] for p in products] + PRODUCT_NAMES
    found = {}
    for name in names:
        if name.strip():
            found.setdefault(clean(name), name.strip())
    return list(found.values())


PACKAGES = ["Packet", "Bag", "Box", "Bottle", "Carton", "Tin", "Loose"]


def measure_units(units, packages):
    """Rows of the Unit list that are measures. Older packaging entries kept there are left out."""
    usual = {n.lower() for n in PACKAGES} | {"boxes"}
    named = {x["name"].lower() for x in packages}
    return [u for u in units if u["name"].lower() not in usual
            and (u.get("symbol") or u.get("unit_type") or u["name"].lower() not in named)]


def sized_names(products):
    """{name: 'biscuit (6 kg, 60 kg)'} for lists that store only the product name."""
    found = {}
    for p in products:
        entry = found.setdefault(clean(p["product_name"]), (p["product_name"], []))
        if size(p) and size(p) not in entry[1]:
            entry[1].append(size(p))
    return {key: f"{name} ({', '.join(sizes)})" if sizes else name for key, (name, sizes) in found.items()}


def with_sizes(names, products):
    """A comma separated list of product names, each shown with its pack sizes."""
    shown = sized_names(products)
    return ", ".join(shown.get(clean(n), n.strip()) for n in (names or "").split(",") if n.strip())


def base_size(product):
    """Pack size in the smallest unit, so 1 kg and 1000 g compare as equal."""
    unit = (product.get("unit_measure") or product.get("unit") or "").strip().lower()
    quantity = float(product.get("unit_quantity") or 0) * (1000 if unit in ("kg", "l") else 1)
    return quantity, {"kg": "g", "l": "ml"}.get(unit, unit)


def kind_of(product):
    """Everything except the pack size that tells one product from another."""
    specs = json.loads(product.get("specifications") or "{}")
    return (clean(product.get("product_name")), clean(product.get("brand")),
            tuple(sorted((clean(name), clean(str(value))) for name, value in specs.items())))


def identity(product):
    """Products with the same name must differ in unit quantity (1 kg and 1000 g are the same)."""
    quantity, unit = base_size(product)
    return clean(product.get("product_name")), quantity, unit if quantity else ""


def find_duplicate(products, new, skip_id=None):
    """The saved product that matches the new one, or None."""
    wanted = identity(new)
    return next((p for p in products if p["product_id"] != skip_id and identity(p) == wanted), None)


def size_problem(products, new, purchase, selling, skip_id=None):
    """A bigger pack of the same product needs higher prices, a smaller pack lower prices."""
    mine, unit = base_size(new)
    for p in products:
        if p["product_id"] == skip_id or kind_of(p) != kind_of(new):
            continue
        other, other_unit = base_size(p)
        if not mine or not other:
            return "The same product in another size needs a pack size (edit the old one first)."
        if unit != other_unit or mine == other:
            continue
        for price, old, word in ((purchase, p["purchase_price"], "Purchase"), (selling, p["selling_price"], "Selling")):
            old = float(old or 0)
            if price and old and (price - old) * (mine - other) <= 0:
                return f"{word} price must be {'more' if mine > other else 'less'} than ₹{old:,.2f} of the {size(p)} pack."
    return None


# ========== advisor_rules ==========
# Simple, explainable business advice from the shop's own records.

DAYS = 30      # sales history used to measure how fast a product moves


def sold_recently(lines, today):
    since = str(today - timedelta(DAYS - 1))
    units = defaultdict(int)
    for x in lines:
        if str(x["sale_date"])[:10] >= since:
            units[x["product_id"]] += x["quantity"]
    return units


def restock_plan(products, units, on_order, cover):
    """What to buy so stock lasts `cover` days and stays above the minimum."""
    plan = []
    for p in products:
        daily = units.get(p["product_id"], 0) / DAYS
        stock, minimum = p["stock_quantity"], p["minimum_stock"] or 0
        need = ceil(daily * cover + minimum - stock - on_order.get(p["product_id"], 0))
        if need > 0:
            plan.append({"product": p, "daily": daily, "days_left": stock / daily if daily else None, "need": need})
    return sorted(plan, key=lambda r: (r["days_left"] is None, r["days_left"] or 0))


def credit_risk(bills, today):
    """Customers who owe money, the riskiest first."""
    owed = {}
    for b in bills:
        if b["left"] <= 0:
            continue
        row = owed.setdefault((b["customer_name"], b["customer_phone"]), {"pending": 0, "days": 0})
        row["pending"] += b["left"]
        row["days"] = max(row["days"], (today - date.fromisoformat(str(b["sale_date"])[:10])).days)
    result = []
    for (name, phone), row in owed.items():
        level = ("High" if row["days"] > 30 or row["pending"] >= 10000 else
                 "Medium" if row["days"] > 7 or row["pending"] >= 3000 else "Low")
        result.append({"name": name, "phone": phone, "level": level, **row})
    return sorted(result, key=lambda r: ({"High": 0, "Medium": 1, "Low": 2}[r["level"]], -r["pending"]))


def health_score(products, units, bills, lines):
    """Score out of 100 and the four parts that make it."""
    stocked = [p for p in products if p["stock_quantity"] > 0]
    available = sum(p["stock_quantity"] > (p["minimum_stock"] or 0) for p in products) / max(len(products), 1)
    moving = sum(p["product_id"] in units for p in stocked) / len(stocked) if stocked else 0
    total = sum(b["total"] for b in bills)
    collected = 1 - sum(max(b["left"], 0) for b in bills) / total if total else 0
    since = str(date.today() - timedelta(DAYS - 1))
    recent = [x for x in lines if str(x["sale_date"])[:10] >= since]
    cost = sum(float(x["purchase_price"] or 0) * float(x["quantity"]) for x in recent)
    revenue = sum(float(x["total_amount"]) for x in recent)
    margin = min(max((revenue - cost) / revenue / 0.15, 0), 1) if revenue else 0
    parts = {"Stock availability": round(available * 30), "Money collected": round(collected * 30),
             "Stock that sells": round(moving * 25), "Profit margin": round(margin * 15)}
    return sum(parts.values()), parts


# ========== bank_match ==========
# Reads a bank statement CSV and matches its lines with entries in the books.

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


# ========== login_report ==========
# Builds sessions and suspicious sign-ins from the login history rows (oldest first).

FAILED_LIMIT = 3     # this many wrong passwords in a row, then a login, is flagged
ENDINGS = ("Logout", "Session expired")


def sessions(events):
    """One row for every login, with how and when it ended (if that was recorded)."""
    endings = {e["session_id"]: e for e in events if e["event"] in ENDINGS and e["session_id"]}
    rows = []
    for e in events:
        if e["event"] != "Login" or not e["created_at"]:
            continue
        end = endings.get(e["session_id"]) if e["session_id"] else None
        ended_at = end["created_at"] if end else None
        rows.append({"User": e["username"] or "", "Login": e["created_at"], "Logout": ended_at,
                     "Minutes": round((ended_at - e["created_at"]).total_seconds() / 60, 1) if ended_at else None,
                     "Ended by": end["event"] if end else "Not recorded",
                     "Device": e["device"] or "", "IP": e["ip"] or ""})
    return rows


def suspicious(events):
    """Lockouts, logins after repeated wrong passwords, and logins from a new device or IP."""
    failed, devices, addresses, rows = {}, {}, {}, []
    for e in events:
        user, event = e["user_id"], e["event"]
        reasons = []
        if event == "Wrong password":
            failed[user] = failed.get(user, 0) + 1
        elif event == "Account locked":
            failed[user] = failed.get(user, 0) + 1
            reasons.append("Account locked after wrong passwords")
        elif event == "Password reset":
            failed[user] = 0
        elif event == "Login":
            if failed.get(user, 0) >= FAILED_LIMIT:
                reasons.append(f"Login after {failed[user]} failed attempts")
            failed[user] = 0
            for key, seen, label in (("device", devices, "device"), ("ip", addresses, "IP address")):
                value = e[key]
                if not value:
                    continue
                known = seen.setdefault(user, set())
                if known and value not in known:     # the first one seen is not "new"
                    reasons.append(f"New {label}")
                known.add(value)
        if reasons and e["created_at"]:
            rows.append({"Time": e["created_at"], "User": e["username"] or "", "Reason": ", ".join(reasons),
                         "Device": e["device"] or "", "IP": e["ip"] or ""})
    return rows