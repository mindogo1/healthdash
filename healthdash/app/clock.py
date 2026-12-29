"""Days are local calendar days; everything else is stored as UTC epoch seconds."""
import os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

try:
    TZ = ZoneInfo(os.environ.get("TZ") or "UTC")
except Exception:  # unknown zone name
    TZ = timezone.utc


def set_zone(name):
    global TZ
    TZ = ZoneInfo(name)


def today():
    return datetime.now(TZ).date().isoformat()


def day_of(ts):
    return datetime.fromtimestamp(ts, TZ).date().isoformat()


def shift(day, n):
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def days(d0, d1):
    a, b = date.fromisoformat(d0), date.fromisoformat(d1)
    return [(a + timedelta(days=i)).isoformat() for i in range((b - a).days + 1)]


def weekday(day):
    return date.fromisoformat(day).weekday()


def monday(day):
    return shift(day, -weekday(day))


def parse(text):
    """ISO-8601 to an aware datetime; a time without an offset is local time."""
    dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=TZ)
