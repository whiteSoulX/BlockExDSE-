"""B-14a: the trading calendar. Needs no running system."""
import sys
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "edge"))
import hours

ok, n = True, 0


def check(name, cond):
    global ok, n
    ok, n = ok and bool(cond), n + 1
    print(("PASS " if cond else "FAIL ") + name)


def is_open(market, y, mo, d, h, mi, holidays=None):
    return hours.state(market, datetime(y, mo, d, h, mi, tzinfo=timezone.utc), holidays or {})[0]


# 27 December 2026 is a Sunday; Dhaka is UTC+6, so 10:00 there is 04:00 UTC
check("DSE opens at 10:00 on Sunday", is_open("DSE", 2026, 12, 27, 4, 0))
check("DSE is closed one minute before", not is_open("DSE", 2026, 12, 27, 3, 59))
check("DSE is open at 14:19", is_open("DSE", 2026, 12, 27, 8, 19))
check("DSE closes at 14:20", not is_open("DSE", 2026, 12, 27, 8, 20))
check("DSE is closed on Friday and Saturday", not is_open("DSE", 2026, 12, 25, 5, 0) and not is_open("DSE", 2026, 12, 26, 5, 0))
check("a listed holiday closes it", not is_open("DSE", 2026, 12, 27, 5, 0, {"DSE": {date(2026, 12, 27)}}))
check("LSE opens at 08:00 UTC in winter", is_open("LSE", 2026, 12, 28, 8, 0) and not is_open("LSE", 2026, 12, 28, 7, 59))
check("LSE opens at 07:00 UTC in summer", is_open("LSE", 2026, 7, 6, 7, 0) and not is_open("LSE", 2026, 7, 6, 15, 30))
check("LSE is closed on Sunday", not is_open("LSE", 2026, 12, 27, 10, 0))
check("the benchmark market never closes", is_open("BNC", 2026, 12, 26, 0, 0))
check("the holiday file can be read", isinstance(hours.load_holidays(), dict))
print(f"ALL {n} PASSED" if ok else "SOME FAILED")
raise SystemExit(0 if ok else 1)
