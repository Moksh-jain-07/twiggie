import math
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from app.config import ENFORCE_HOURS

IST = ZoneInfo("Asia/Kolkata")


def haversine_km(lat1, lng1, lat2, lng2):
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def eta_minutes(prep_minutes, km):
    return prep_minutes + km / 25 * 60


def parse_hours(s):
    start, end = s.split("-")
    def to_min(t):
        h, m = t.split(":")
        return int(h) * 60 + int(m)
    return to_min(start), to_min(end)


def is_open_now(is_open, open_hours, now=None):
    if not is_open:
        return False
    if not ENFORCE_HOURS:
        return True
    if now is None:
        now = datetime.now(IST)
    else:
        if now.tzinfo is None:
            now = now.replace(tzinfo=IST)
        else:
            now = now.astimezone(IST)
    mins = now.hour * 60 + now.minute
    start, end = parse_hours(open_hours)
    if start < end:
        return start <= mins < end
    # crosses midnight
    return mins >= start or mins < end
