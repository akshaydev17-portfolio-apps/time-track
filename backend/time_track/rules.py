"""The tracker rules that need no database: pure functions of their arguments.

Times are epoch milliseconds from the server's clock. A Day is stamped with the date and
time zone where Start today was pressed (the browser reads both from its own zone data and
sends them, with the server times that date starts and ends there, so the server can check
the date is today). The day itself is a window of exactly 24 hours from the moment Start
today reached the server, whatever the clock read then: [start, start + DAY_MS). When the
server clock reaches its end, the day closes itself (``store.close_ended_days``).
"""

from __future__ import annotations

import re
from datetime import date as Date, datetime, timezone

from .errors import Invalid

MAX_TIMERS = 15
NAME_MAX = 60
TZ_MAX = 64
TZ_LABEL_MAX = 80
UNTITLED = "Untitled tracker"

#: A tracker's kind, chosen when it is created and fixed from then on. A Daily log has days:
#: Start today opens a 24-hour window that closes itself, saves to History and resets the
#: timers. A Running total has none: its timers keep adding up until they are cleared by hand.
DAILY_LOG = "daily_log"
RUNNING_TOTAL = "running_total"
KINDS = (DAILY_LOG, RUNNING_TOTAL)

MINUTE_MS = 60_000
HOUR_MS = 3_600_000
#: A day's window: it ends exactly this long after it started, whatever the date or zone.
DAY_MS = 24 * HOUR_MS
#: A calendar day is 24 h, or 23 h / 25 h (and 23.5 h / 24.5 h on Lord Howe) across a DST change.
MIN_DAY_MS = 22 * HOUR_MS
MAX_DAY_MS = 26 * HOUR_MS
#: How far ahead of the server a browser's idea of the day's start may be (its clock is synced
#: to the server's, so this only absorbs the round trip).
SKEW_MS = 120_000
#: How far local time is behind and ahead of UTC at the most, over every zone in use.
ZONE_BEHIND_MS = 12 * HOUR_MS
ZONE_AHEAD_MS = 14 * HOUR_MS
#: A timer button's press time (the page's reading of the server clock at the click) is used
#: when it is at most this old when the server hears it, and at most PRESS_SKEW_MS ahead.
PRESS_MAX_AGE_MS = 10_000
PRESS_SKEW_MS = 1_000

#: The most one adjustment adds to a timer or takes off it: 999 h 59 m, the owner's limit on a
#: single adjustment. It bounds one entry, not a timer: a timer's time, and a day's total, have
#: no upper limit, and a larger correction is made as several adjustments.
MAX_ADJUST_MS = (999 * 60 + 59) * MINUTE_MS

#: First path segments the app's own pages and files use, so no tracker may take them.
RESERVED_SLUGS = frozenset({"api", "new", "signin", "tracker", "charts", "index", "404", "_next", "_site"})
SLUG_MAX = 40

LIVE = "live"

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def day_phase(open_day: dict | None, now_ms: int) -> str | None:
    """``live`` while the open day's window has not ended, else ``None``. Every read closes an
    ended day first, so an open day the store answers with is always live."""
    return LIVE if open_day is not None and now_ms < open_day["day_end_ms"] else None


def elapsed_ms(acc_ms: int, running_since_ms: int | None, now_ms: int) -> int:
    """A timer's time: its closed intervals plus the current run, never negative."""
    return acc_ms + (max(0, now_ms - running_since_ms) if running_since_ms is not None else 0)


def tracker_name(raw: object) -> str:
    if raw is None:
        return UNTITLED
    if not isinstance(raw, str):
        raise Invalid("name must be text")
    name = raw.strip()
    if len(name) > NAME_MAX:
        raise Invalid(f"A tracker name is at most {NAME_MAX} characters.")
    return name or UNTITLED


def tracker_kind(raw: object) -> str:
    """The kind a new tracker asks for: one of ``KINDS``. A request that names none gets a
    Daily log, what every tracker was before kinds existed."""
    if raw is None:
        return DAILY_LOG
    if not isinstance(raw, str) or raw not in KINDS:
        raise Invalid("A tracker's kind is daily_log (Daily log) or running_total (Running total).", "kind_invalid")
    return raw


def utc_date(now_ms: int) -> str:
    """The UTC calendar date at ``now_ms``, as YYYY-MM-DD: the date used for a Running total,
    which has no day and so no zone of its own, when no request names a local one."""
    return datetime.fromtimestamp(now_ms / 1000, timezone.utc).date().isoformat()


def timer_name(raw: object) -> str:
    if not isinstance(raw, str):
        raise Invalid("name must be text")
    name = raw.strip()
    if len(name) > NAME_MAX:
        raise Invalid(f"A timer name is at most {NAME_MAX} characters.")
    return name


def timer_count(raw: object) -> int:
    if not isinstance(raw, int) or isinstance(raw, bool) or not 1 <= raw <= MAX_TIMERS:
        raise Invalid(f"A tracker holds 1 to {MAX_TIMERS} timers.")
    return raw


def slugify(name: str) -> str:
    """``"Guitar practice"`` -> ``"guitar-practice"``; nothing usable -> ``"untitled"``."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:SLUG_MAX].strip("-")
    return slug or "untitled"


def unique_slug(name: str, taken: set[str]) -> str:
    """The name's slug, numbered (``-2``, ``-3``, ...) past reserved and taken ones."""
    base = slugify(name)
    if base not in RESERVED_SLUGS and base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def _int(body: dict, key: str) -> int:
    value = body.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise Invalid(f"{key} must be an integer")
    return value


def _text(body: dict, key: str, limit: int) -> str:
    value = body.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Invalid(f"{key} must be text of 1 to {limit} characters")
    return value.strip()


def _calendar_date(body: dict) -> str:
    """The body's ``date``, a real calendar date written YYYY-MM-DD."""
    date = body.get("date")
    if not isinstance(date, str) or not _DATE.match(date):
        raise Invalid("date must be YYYY-MM-DD")
    try:
        Date.fromisoformat(date)
    except ValueError:
        raise Invalid("date must be a real calendar date") from None
    return date


def removal_date(body: dict, now_ms: int) -> str:
    """The date a timer leaves a Running total: the body's ``date``, the browser's local
    calendar date, which must be today in some time zone; the UTC date when it names none."""
    if body.get("date") is None:
        return utc_date(now_ms)
    date = _calendar_date(body)
    if not utc_date(now_ms - ZONE_BEHIND_MS - SKEW_MS) <= date <= utc_date(now_ms + ZONE_AHEAD_MS + SKEW_MS):
        raise Invalid("That date is not today where you are. Reload the page and remove the timer again.", "date_not_today")
    return date


def adjust_delta(body: dict) -> int:
    """The amount one adjustment adds (above zero) or takes off (below zero), in milliseconds:
    a whole number of minutes, not zero, and at most ``MAX_ADJUST_MS`` either way."""
    value = body.get("delta_ms")
    if not isinstance(value, int) or isinstance(value, bool) or value == 0 or value % MINUTE_MS:
        raise Invalid("delta_ms must be a whole number of minutes, in milliseconds, and not zero", "amount_invalid")
    if abs(value) > MAX_ADJUST_MS:
        raise Invalid(f"One adjustment is at most {duration_text(MAX_ADJUST_MS)}.", "amount_too_large")
    return value


def adjust_date(body: dict) -> str | None:
    """The day an adjustment names, by its date (YYYY-MM-DD), or ``None`` when it names none,
    which is how a Running total, having no days, is adjusted."""
    return None if body.get("date") is None else _calendar_date(body)


def duration_text(ms: int) -> str:
    """Whole minutes as the pages write them: "1 h 05 m", or "38 m" under an hour."""
    hours, minutes = divmod(abs(ms) // MINUTE_MS, 60)
    return f"{hours} h {minutes:02d} m" if hours else f"{minutes} m"


def clock_text(ms: int) -> str:
    """A timer's time as its card shows it, to the second: "01:20:35"."""
    seconds = max(0, ms) // 1000
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


def day_stamp(body: dict, now_ms: int) -> dict:
    """The Start today stamp, checked against the server clock, and the day's window.

    ``date`` is the local calendar date, ``tz`` the IANA zone and ``tz_label`` how pages name
    it ("Pune (IST)"); the body's ``day_start_ms`` / ``day_end_ms`` are when that date starts
    and ends in that zone, and now must fall inside them, so a day is always today's where it
    started. The answer's ``day_start_ms`` / ``day_end_ms`` are the day's window instead:
    now, and exactly ``DAY_MS`` later.
    """
    date = _calendar_date(body)
    tz = _text(body, "tz", TZ_MAX)
    tz_label = _text(body, "tz_label", TZ_LABEL_MAX)
    start, end = _int(body, "day_start_ms"), _int(body, "day_end_ms")
    if not MIN_DAY_MS <= end - start <= MAX_DAY_MS:
        raise Invalid("day_start_ms and day_end_ms must span one calendar day")
    if not (start - SKEW_MS <= now_ms < end):
        raise Invalid("That date is not today where you are. Reload the page and press Start today again.", "date_not_today")
    return {"date": date, "tz": tz, "tz_label": tz_label, "day_start_ms": now_ms, "day_end_ms": now_ms + DAY_MS}


def press_time(body: dict, now_ms: int) -> int:
    """When a timer button was pressed: the page's ``pressed_at_ms`` (on the server's clock)
    when it lies in [now - PRESS_MAX_AGE_MS, now + PRESS_SKEW_MS], else now. The store also
    falls back to now for a timer whose last change is later than it."""
    value = body.get("pressed_at_ms")
    if isinstance(value, int) and not isinstance(value, bool) and now_ms - PRESS_MAX_AGE_MS <= value <= now_ms + PRESS_SKEW_MS:
        return value
    return now_ms
