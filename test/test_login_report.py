"""Sessions and suspicious sign-ins. Needs no database. Run: python test/test_login_report.py"""
import os
import sys
from datetime import datetime, timedelta

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.login_report import sessions, suspicious

START = datetime(2026, 1, 1, 9)


def event(minute, name, session_id=None, device=None):
    return {"user_id": 1, "username": "asha", "event": name, "created_at": START + timedelta(minutes=minute),
            "session_id": session_id, "device": device, "ip": None}


events = [event(0, "Login", "a", "Laptop"), event(5, "Logout", "a"), event(6, "Wrong password"),
          event(7, "Wrong password"), event(8, "Wrong password"), event(9, "Login", "b", "Phone")]

first, second = sessions(events)
assert first["Minutes"] == 5 and first["Ended by"] == "Logout"
assert second["Logout"] is None and second["Ended by"] == "Not recorded"
alert, = suspicious(events)
assert alert["Reason"] == "Login after 3 failed attempts, New device"
assert sessions([]) == [] and suspicious([]) == []
print("All checks passed.")