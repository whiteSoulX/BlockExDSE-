"""B-14a: when each market takes orders.

Off by default, so the practice system can be shown at any time. TRADING_HOURS=1 turns it on.
  DSE: Sunday to Thursday, 10:00 to 14:20, Dhaka time (no daylight saving).
  LSE: Monday to Friday, 08:00 to 16:30, London time.
Only the continuous session is modelled: no auctions and no post-closing session. Holidays are listed by date in
holidays.json next to this file; the exchanges publish them every year and they change, so fill them in yourself.
"""
import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ENFORCED = os.getenv("TRADING_HOURS") == "1"
HOLIDAYS_FILE = Path(__file__).with_name("holidays.json")

# weekdays as Python counts them: Monday 0 ... Sunday 6; times are minutes after local midnight
SESSIONS = {"DSE": {"days": (6, 0, 1, 2, 3), "open": 10 * 60, "close": 14 * 60 + 20},
            "LSE": {"days": (0, 1, 2, 3, 4), "open": 8 * 60, "close": 16 * 60 + 30}}


def load_holidays(path=HOLIDAYS_FILE) -> dict:
    """{"DSE": {date, ...}, ...}. A date that cannot be read stops the start, so a typing mistake is not ignored."""
    if not Path(path).exists():
        return {}
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return {m: {date.fromisoformat(d) for d in days} for m, days in raw.items() if m in SESSIONS}


HOLIDAYS = load_holidays()


def _last_sunday(year, month):                     # March and October both have 31 days
    d = date(year, month, 31)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def local_time(market: str, now: datetime) -> datetime:
    """Exchange time. Worked out here so that no time zone package is needed (Windows has none built in)."""
    now = now.astimezone(timezone.utc)
    if market == "DSE":
        return now + timedelta(hours=6)
    start = datetime.combine(_last_sunday(now.year, 3), datetime.min.time(), timezone.utc) + timedelta(hours=1)
    end = datetime.combine(_last_sunday(now.year, 10), datetime.min.time(), timezone.utc) + timedelta(hours=1)
    return now + timedelta(hours=1 if start <= now < end else 0)


def state(market: str, now: datetime = None, holidays: dict = None):
    """(is the session open, reason when it is not). Ignores ENFORCED, so it can be tested."""
    s = SESSIONS.get(market)
    if not s:                                      # the hidden benchmark market
        return True, ""
    t = local_time(market, now or datetime.now(timezone.utc))
    if t.date() in (HOLIDAYS if holidays is None else holidays).get(market, ()):
        return False, f"the {market} market is closed today for a holiday"
    if t.weekday() not in s["days"] or not s["open"] <= t.hour * 60 + t.minute < s["close"]:
        hhmm = lambda m: f"{m // 60:02d}:{m % 60:02d}"
        days = "Sunday to Thursday" if market == "DSE" else "Monday to Friday"
        return False, f"the {market} market is closed (open {days}, {hhmm(s['open'])} to {hhmm(s['close'])} local time)"
    return True, ""


def check(market: str):
    """What the validators and the gateway use: always open unless TRADING_HOURS=1."""
    return state(market) if ENFORCED else (True, "")
