"""Builds sessions and suspicious sign-ins from the login history rows (oldest first)."""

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