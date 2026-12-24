from datetime import datetime
from zoneinfo import ZoneInfo
from app.services.eta import eta_minutes, is_open_now, haversine_km

def test_eta():
    assert eta_minutes(10, 25) == 10 + 60
    assert round(haversine_km(0,0,0,0),3) == 0.0

def test_hours():
    IST = ZoneInfo("Asia/Kolkata")
    # range 10:00-23:00
    assert is_open_now(True, "10:00-23:00", datetime(2026,1,1,9,59,tzinfo=IST)) is False
    assert is_open_now(True, "10:00-23:00", datetime(2026,1,1,10,0,tzinfo=IST)) is True
    assert is_open_now(True, "10:00-23:00", datetime(2026,1,1,23,0,tzinfo=IST)) is False
    # range 18:00-02:00 crossing midnight
    assert is_open_now(True, "18:00-02:00", datetime(2026,1,1,1,0,tzinfo=IST)) is True
    assert is_open_now(True, "18:00-02:00", datetime(2026,1,1,2,0,tzinfo=IST)) is False
    # is_open false
    assert is_open_now(False, "10:00-23:00", datetime(2026,1,1,12,0,tzinfo=IST)) is False
