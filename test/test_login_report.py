"""Sessions and suspicious sign-ins. No database needed."""
from datetime import datetime, timedelta

from utils.rules import sessions, suspicious

START = datetime(2026, 1, 1, 9)


def event(minute, name, session_id=None, device=None):
    return {"user_id": 1, "username": "asha", "event": name, "created_at": START + timedelta(minutes=minute),
            "session_id": session_id, "device": device, "ip": None}


def test_sessions_and_alerts():
    events = [event(0, "Login", "a", "Laptop"), event(5, "Logout", "a"), event(6, "Wrong password"),
              event(7, "Wrong password"), event(8, "Wrong password"), event(9, "Login", "b", "Phone")]

    first, second = sessions(events)
    assert first["Minutes"] == 5 and first["Ended by"] == "Logout"
    assert second["Logout"] is None and second["Ended by"] == "Not recorded"
    alert, = suspicious(events)
    assert alert["Reason"] == "Login after 3 failed attempts, New device"
    assert sessions([]) == [] and suspicious([]) == []