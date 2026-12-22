"""Every SQL statement the app runs, over a D1 binding (or ``SqliteD1`` in tests).

Reads return plain dicts. Writes that must land together come back as statement lists for
one ``db.batch`` (one transaction). Every tracker read is scoped by ``user_id``. Each D1 call
is a round trip to the database, so the tracker page's state is read in one batch
(``read_state``), together with the write a timer button makes.

Every read of a tracker closes its day if the day's window has ended (``close_ended_days``),
in the same batch, so no request ever sees a day past its end: what the day saved does not
depend on any tab being open when it ended.

That holds for a Daily log (``trackers.kind``). A Running total has no day: nothing here ever
closes, saves or resets it. Its timers' times sit in the same two tables as an open day's
(``open_days`` holds one row for it, saying since when it has been adding up, and
``open_day_timers`` each timer's time), so every timer write below serves both kinds; the row's
date, zone and end mean nothing for it and are never read. That row is made the first time it
is needed (``ensure_total_statements``).
"""

from __future__ import annotations

from .rules import DAY_MS, utc_date

_TRACKER = "SELECT id, user_id, slug, name, kind, last_outcome FROM trackers"


def is_unique_violation(error: BaseException) -> bool:
    """A write lost a race to a UNIQUE or PRIMARY KEY row another request just wrote
    (``sqlite3.IntegrityError`` and D1's error both say so in their message)."""
    return "UNIQUE constraint failed" in str(error)


async def upsert_user(db, email: str, now_ms: int) -> int:
    """The user's id, created on first sight. One read once the user exists."""
    row = await db.prepare("SELECT id FROM users WHERE email = ?").bind(email).first()
    if row is not None:
        return row["id"]
    await db.prepare(
        "INSERT INTO users (email, created_at_ms) VALUES (?, ?) ON CONFLICT(email) DO NOTHING"
    ).bind(email, now_ms).run()
    row = await db.prepare("SELECT id FROM users WHERE email = ?").bind(email).first()
    return row["id"]


async def tracker_summaries(db, user_id: int, now_ms: int) -> list[dict]:
    """One row per tracker, oldest first, with what its list row shows, after closing every
    one of the user's days that has ended."""
    results = await db.batch([*close_ended_days(db, _USER_TRACKERS, (user_id,), now_ms), db.prepare(
        """SELECT tr.id, tr.slug, tr.name, tr.kind, tr.last_outcome,
                  (SELECT COUNT(*) FROM timers t WHERE t.tracker_id = tr.id AND t.removed_on IS NULL) AS timer_count,
                  od.date AS open_date, od.tz AS open_tz, od.day_end_ms AS open_end_ms,
                  (SELECT COUNT(*) FROM open_day_timers o
                     WHERE o.tracker_id = tr.id AND o.running_since_ms IS NOT NULL) AS running,
                  (SELECT h.date FROM history_days h WHERE h.tracker_id = tr.id
                     ORDER BY h.saved_at_ms DESC, h.id DESC LIMIT 1) AS saved_date
             FROM trackers tr LEFT JOIN open_days od ON od.tracker_id = tr.id
            WHERE tr.user_id = ?
            ORDER BY tr.created_at_ms, tr.id"""
    ).bind(user_id)])
    return _rows(list(results)[-1])


async def taken_slugs(db, user_id: int) -> set[str]:
    rows = (await db.prepare("SELECT slug FROM trackers WHERE user_id = ?").bind(user_id).all()).results
    return {r["slug"] for r in rows}


async def create_tracker(db, user_id: int, slug: str, name: str, kind: str, count: int, now_ms: int) -> None:
    await db.batch([
        db.prepare(
            "INSERT INTO trackers (user_id, slug, name, kind, created_at_ms) VALUES (?, ?, ?, ?, ?)"
        ).bind(user_id, slug, name, kind, now_ms),
        *[
            db.prepare(
                "INSERT INTO timers (tracker_id, position, name) "
                "SELECT id, ?, '' FROM trackers WHERE user_id = ? AND slug = ?"
            ).bind(position, user_id, slug)
            for position in range(1, count + 1)
        ],
    ])


async def find_tracker(db, user_id: int, slug: str) -> dict | None:
    return await db.prepare(f"{_TRACKER} WHERE user_id = ? AND slug = ?").bind(user_id, slug).first()


async def delete_tracker(db, tracker_id: int) -> None:
    """Everything in it goes with it (every child table cascades from trackers)."""
    await db.prepare("DELETE FROM trackers WHERE id = ?").bind(tracker_id).run()


_ID = "(SELECT id FROM trackers WHERE user_id = ? AND slug = ?)"
_USER_TRACKERS = "(SELECT id FROM trackers WHERE user_id = ?)"
_DAILY_LOGS = "(SELECT id FROM trackers WHERE kind = 'daily_log')"
_LATEST_SAVED = f"(SELECT id FROM history_days WHERE tracker_id = {_ID} ORDER BY saved_at_ms DESC, id DESC LIMIT 1)"


def _state_reads(db, user_id: int, slug: str) -> list:
    """What the tracker page shows, by (user, slug): the tracker, its open day, its current
    timers in order with their open-day time, and its latest saved day with that day's values."""
    return [
        db.prepare(f"{_TRACKER} WHERE user_id = ? AND slug = ?").bind(user_id, slug),
        db.prepare(
            f"SELECT date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms FROM open_days WHERE tracker_id = {_ID}"
        ).bind(user_id, slug),
        db.prepare(
            f"""SELECT t.id, t.name, o.acc_ms, o.running_since_ms
                  FROM timers t LEFT JOIN open_day_timers o ON o.timer_id = t.id
                 WHERE t.tracker_id = {_ID} AND t.removed_on IS NULL
                 ORDER BY t.position, t.id"""
        ).bind(user_id, slug),
        db.prepare(
            f"""SELECT id, date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms, saved_at_ms
                  FROM history_days WHERE id = {_LATEST_SAVED}"""
        ).bind(user_id, slug),
        db.prepare(f"SELECT timer_id, ms FROM history_values WHERE day_id = {_LATEST_SAVED}").bind(user_id, slug),
    ]


def _rows(result) -> list[dict]:
    """A batch result's rows (D1 answers each statement with an object holding ``results``)."""
    return list(result.results or [])


async def read_state(db, user_id: int, slug: str, now_ms: int, writes: list = ()) -> dict | None:
    """The tracker's state after ``writes``, then closing its day if that has ended, in one
    round trip: all of it and the reads run as one batch (one transaction), so what is read is
    exactly what the writes and the close left: a Stop pressed before the end but heard after
    it counts up to its press, not to the end; every other write needs the day live at now.
    ``None`` when the user has no such tracker (the writes, scoped the same way, then touched
    nothing)."""
    writes = [*writes, *close_ended_days(db, _ID, (user_id, slug), now_ms)]
    results = await db.batch([*writes, *_state_reads(db, user_id, slug)])
    tracker, day, timers, saved, values = (_rows(r) for r in list(results)[len(writes):])
    if not tracker:
        return None
    saved_day = {**saved[0], "values": {v["timer_id"]: v["ms"] for v in values}} if saved else None
    return {"tracker": tracker[0], "open_day": day[0] if day else None, "timers": timers, "saved_day": saved_day}


async def has_saved_date(db, tracker_id: int, date: str) -> bool:
    row = await db.prepare("SELECT 1 AS hit FROM history_days WHERE tracker_id = ? AND date = ?").bind(tracker_id, date).first()
    return row is not None


async def close_ended_day(db, user_id: int, slug: str, now_ms: int) -> None:
    """Close the tracker's day if it has ended (``close_ended_days``), on its own."""
    await db.batch(close_ended_days(db, _ID, (user_id, slug), now_ms))


async def history(db, tracker_id: int) -> tuple[list[dict], list[dict], list[dict]]:
    """(timers, days, values) for the Charts page: current timers in order, then removed
    timers that have saved days; every saved day by date; every saved value."""
    timers = (await db.prepare(
        """SELECT t.id, t.name, t.removed_on FROM timers t
            WHERE t.tracker_id = ?
              AND (t.removed_on IS NULL OR EXISTS (SELECT 1 FROM history_values v WHERE v.timer_id = t.id))
            ORDER BY t.removed_on IS NOT NULL, t.position, t.id"""
    ).bind(tracker_id).all()).results
    days = (await db.prepare(
        "SELECT id, date, tz_label FROM history_days WHERE tracker_id = ? ORDER BY date"
    ).bind(tracker_id).all()).results
    values = (await db.prepare(
        """SELECT v.day_id, v.timer_id, v.ms FROM history_values v
             JOIN history_days h ON h.id = v.day_id WHERE h.tracker_id = ?"""
    ).bind(tracker_id).all()).results
    return timers, days, values


# ── day writes, as statement lists for one batch ─────────────────────────────

def close_ended_days(db, trackers: str, params: tuple, now_ms: int) -> list:
    """Close every open day of ``trackers`` (an SQL list of tracker ids over ``params``) whose
    window has ended by ``now_ms``, exactly as it stood at its end: each running timer is
    stopped at ``day_end_ms`` (no time counts past it), the day and every current timer's time
    go into History (saved at ``day_end_ms``), and the open day is deleted, so the tracker
    shows every timer at zero until the next Start today.

    Only a Daily log has a day to close: every statement leaves a Running total alone, whatever
    its row in ``open_days`` holds.

    Every statement is guarded by the day having ended, and the batch is one transaction, so
    this is idempotent: a request that arrives after another closed the day changes nothing.
    One saved day per date: a date already in History is never saved twice (Start today refuses
    such a date, so only a race could open one), and that day's values are matched by its
    start too, so they can never land on another day of the same date.
    """
    ended = f"d.tracker_id IN {trackers} AND d.day_end_ms <= ? AND d.tracker_id IN {_DAILY_LOGS}"
    return [
        db.prepare(
            f"""INSERT INTO history_days (tracker_id, date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms, saved_at_ms)
                SELECT d.tracker_id, d.date, d.tz, d.tz_label, d.day_start_ms, d.day_end_ms, d.started_at_ms, d.day_end_ms
                  FROM open_days d
                 WHERE {ended}
                   AND NOT EXISTS (SELECT 1 FROM history_days h WHERE h.tracker_id = d.tracker_id AND h.date = d.date)"""
        ).bind(*params, now_ms),
        db.prepare(
            f"""INSERT INTO history_values (day_id, timer_id, ms)
                SELECT h.id, o.timer_id,
                       o.acc_ms + CASE WHEN o.running_since_ms IS NULL THEN 0
                                       ELSE MAX(0, d.day_end_ms - o.running_since_ms) END
                  FROM open_days d
                  JOIN open_day_timers o ON o.tracker_id = d.tracker_id
                  JOIN history_days h ON h.tracker_id = d.tracker_id AND h.date = d.date AND h.started_at_ms = d.started_at_ms
                  JOIN timers t ON t.id = o.timer_id AND t.removed_on IS NULL
                 WHERE {ended}"""
        ).bind(*params, now_ms),
        db.prepare(
            f"UPDATE trackers SET last_outcome = 'saved' WHERE id IN (SELECT d.tracker_id FROM open_days d WHERE {ended})"
        ).bind(*params, now_ms),
        db.prepare(
            f"DELETE FROM open_days WHERE tracker_id IN {trackers} AND day_end_ms <= ? AND tracker_id IN {_DAILY_LOGS}"
        ).bind(*params, now_ms),
    ]


def discard_day_statements(db, tracker_id: int, started_at_ms: int) -> list:
    """Delete the open day that started at ``started_at_ms`` completely: its times never reach
    History. When another request has already closed or replaced that day, nothing changes."""
    return [
        db.prepare(
            "UPDATE trackers SET last_outcome = 'discarded' WHERE id = ? "
            "AND EXISTS (SELECT 1 FROM open_days WHERE tracker_id = ? AND started_at_ms = ?)"
        ).bind(tracker_id, tracker_id, started_at_ms),
        db.prepare("DELETE FROM open_days WHERE tracker_id = ? AND started_at_ms = ?").bind(tracker_id, started_at_ms),
    ]


def start_day_statements(db, tracker_id: int, stamp: dict, now_ms: int) -> list:
    """Open today's day, for the window ``stamp`` carries, with every current timer at zero."""
    return [
        db.prepare(
            """INSERT INTO open_days (tracker_id, date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms)
               VALUES (?, ?, ?, ?, ?, ?, ?)"""
        ).bind(tracker_id, stamp["date"], stamp["tz"], stamp["tz_label"], stamp["day_start_ms"], stamp["day_end_ms"], now_ms),
        db.prepare(
            "INSERT INTO open_day_timers (timer_id, tracker_id, changed_at_ms) "
            "SELECT id, ?, ? FROM timers WHERE tracker_id = ? AND removed_on IS NULL"
        ).bind(tracker_id, now_ms, tracker_id),
        db.prepare("UPDATE trackers SET last_outcome = NULL WHERE id = ?").bind(tracker_id),
    ]


def ensure_total_statements(db, user_id: int, slug: str, now_ms: int) -> list:
    """Give a Running total the rows its timers' times live in, where it lacks them: its one
    ``open_days`` row and an ``open_day_timers`` row at zero for each current timer. They change
    nothing for a Daily log, and nothing for a Running total that already has them, so they go
    in front of every timer write and cost no round trip of their own.

    The ``open_days`` row is stamped with the UTC date and a 24-hour window from now, a
    well-formed day, though none of that is read for a Running total. A new timer row's last
    change is the tracker's creation, so the press that follows is stamped at its own time."""
    return [
        db.prepare(
            "INSERT INTO open_days (tracker_id, date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms) "
            "SELECT tr.id, ?, 'UTC', 'UTC', ?, ?, ? FROM trackers tr "
            "WHERE tr.user_id = ? AND tr.slug = ? AND tr.kind = 'running_total' "
            "AND NOT EXISTS (SELECT 1 FROM open_days d WHERE d.tracker_id = tr.id)"
        ).bind(utc_date(now_ms), now_ms, now_ms + DAY_MS, now_ms, user_id, slug),
        db.prepare(
            "INSERT INTO open_day_timers (timer_id, tracker_id, changed_at_ms) "
            "SELECT t.id, t.tracker_id, tr.created_at_ms FROM timers t JOIN trackers tr ON tr.id = t.tracker_id "
            "WHERE tr.user_id = ? AND tr.slug = ? AND tr.kind = 'running_total' AND t.removed_on IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM open_day_timers o WHERE o.timer_id = t.id)"
        ).bind(user_id, slug),
    ]


# ── timer writes, one statement each for ``read_state`` ─────────────────────
#
# Each is scoped by (user, slug) and guarded in SQL, so it changes nothing unless the rule
# holds at the moment it runs: a Daily log's timer starts only while its day is live (its
# window has not ended); a Running total's always may. Each is stamped with ``at``, the press
# time (``rules.press_time``), on every timer whose last change (``changed_at_ms``) is not
# later than it, and with the server's clock on any other; a Daily log's Stop never counts
# past the day's end, and a Running total has no end to stop at.

_LIVE_DAY = (
    "EXISTS (SELECT 1 FROM open_days d JOIN trackers k ON k.id = d.tracker_id "
    "WHERE d.tracker_id = open_day_timers.tracker_id AND (k.kind = 'running_total' OR ? < d.day_end_ms))"
)
_AT = "(CASE WHEN changed_at_ms <= ? THEN ? ELSE ? END)"
_START = f"running_since_ms = {_AT}, changed_at_ms = {_AT}"
#: The latest moment a Stop may count to: the day's end, or for a Running total no moment at all.
_NO_END = 9223372036854775807
_DAY_END = (
    f"(SELECT CASE WHEN k.kind = 'running_total' THEN {_NO_END} ELSE d.day_end_ms END "
    "FROM open_days d JOIN trackers k ON k.id = d.tracker_id WHERE d.tracker_id = open_day_timers.tracker_id)"
)
_STOP = (
    f"acc_ms = acc_ms + MAX(0, MIN({_AT}, {_DAY_END}) - running_since_ms), running_since_ms = NULL, changed_at_ms = {_AT}"
)
_CLEAR = f"acc_ms = 0, changed_at_ms = {_AT}"


def _at(at: int, now_ms: int) -> tuple:
    """The bindings of one ``_AT``."""
    return (at, at, now_ms)


def start_timer(db, user_id: int, slug: str, timer_id: int, at: int, now_ms: int):
    return db.prepare(
        f"UPDATE open_day_timers SET {_START} WHERE tracker_id = {_ID} AND timer_id = ? "
        f"AND running_since_ms IS NULL AND {_LIVE_DAY}"
    ).bind(*_at(at, now_ms), *_at(at, now_ms), user_id, slug, timer_id, now_ms)


def stop_timer(db, user_id: int, slug: str, timer_id: int, at: int, now_ms: int):
    return db.prepare(
        f"UPDATE open_day_timers SET {_STOP} WHERE tracker_id = {_ID} AND timer_id = ? AND running_since_ms IS NOT NULL"
    ).bind(*_at(at, now_ms), *_at(at, now_ms), user_id, slug, timer_id)


def clear_timer(db, user_id: int, slug: str, timer_id: int, at: int, now_ms: int):
    return db.prepare(
        f"UPDATE open_day_timers SET {_CLEAR} WHERE tracker_id = {_ID} AND timer_id = ? "
        f"AND running_since_ms IS NULL AND {_LIVE_DAY}"
    ).bind(*_at(at, now_ms), user_id, slug, timer_id, now_ms)


def start_all(db, user_id: int, slug: str, at: int, now_ms: int):
    """Start every timer at zero; one with time is left as it is."""
    return db.prepare(
        f"UPDATE open_day_timers SET {_START} WHERE tracker_id = {_ID} "
        f"AND running_since_ms IS NULL AND acc_ms = 0 AND {_LIVE_DAY}"
    ).bind(*_at(at, now_ms), *_at(at, now_ms), user_id, slug, now_ms)


def stop_all(db, user_id: int, slug: str, at: int, now_ms: int):
    return db.prepare(
        f"UPDATE open_day_timers SET {_STOP} WHERE tracker_id = {_ID} AND running_since_ms IS NOT NULL"
    ).bind(*_at(at, now_ms), *_at(at, now_ms), user_id, slug)


def relaunch(db, user_id: int, slug: str, at: int, now_ms: int):
    """Resume every stopped timer that has time; none is reset."""
    return db.prepare(
        f"UPDATE open_day_timers SET {_START} WHERE tracker_id = {_ID} "
        f"AND running_since_ms IS NULL AND acc_ms > 0 AND {_LIVE_DAY}"
    ).bind(*_at(at, now_ms), *_at(at, now_ms), user_id, slug, now_ms)


def clear_all(db, user_id: int, slug: str, at: int, now_ms: int):
    """Zero every timer, only while none of them runs."""
    return db.prepare(
        f"UPDATE open_day_timers SET {_CLEAR} WHERE tracker_id = {_ID} AND {_LIVE_DAY} AND NOT EXISTS "
        "(SELECT 1 FROM open_day_timers r WHERE r.tracker_id = open_day_timers.tracker_id AND r.running_since_ms IS NOT NULL)"
    ).bind(*_at(at, now_ms), user_id, slug, now_ms)


async def rename_timer(db, tracker_id: int, timer_id: int, name: str) -> None:
    await db.prepare(
        "UPDATE timers SET name = ? WHERE tracker_id = ? AND id = ? AND removed_on IS NULL"
    ).bind(name, tracker_id, timer_id).run()


_CURRENT_COUNT = "(SELECT COUNT(*) FROM timers c WHERE c.tracker_id = ? AND c.removed_on IS NULL)"


async def add_timer(db, tracker_id: int, cap: int, now_ms: int) -> bool:
    """Add a timer at zero to the open day (or to a Running total, whose rows
    ``ensure_total_statements`` has made). False, with nothing written, when the tracker
    already holds ``cap``: the new timer gets no position and the batch fails."""
    try:
        await db.batch([
            db.prepare(
                "INSERT INTO timers (tracker_id, position, name) VALUES (?, CASE WHEN "
                f"{_CURRENT_COUNT} < ? THEN (SELECT COALESCE(MAX(position), 0) + 1 FROM timers WHERE tracker_id = ?) END, '')"
            ).bind(tracker_id, tracker_id, cap, tracker_id),
            db.prepare(
                "INSERT INTO open_day_timers (timer_id, tracker_id, changed_at_ms) "
                "SELECT t.id, ?, ? FROM timers t WHERE t.tracker_id = ? AND t.removed_on IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM open_day_timers o WHERE o.timer_id = t.id)"
            ).bind(tracker_id, now_ms, tracker_id),
        ])
    except Exception as error:
        if "NOT NULL constraint failed: timers.position" in str(error):
            return False
        raise
    return True


async def remove_timer(db, tracker_id: int, timer_id: int, removed_on: str) -> None:
    """Drop the timer and its unsaved time (the open day's, or a Running total's). One with
    saved days stays, marked removed, so its graph stays on the Charts page; one without is
    deleted. The last timer always stays."""
    await db.batch([
        db.prepare(
            f"DELETE FROM open_day_timers WHERE tracker_id = ? AND timer_id = ? AND {_CURRENT_COUNT} > 1"
        ).bind(tracker_id, timer_id, tracker_id),
        db.prepare(
            "UPDATE timers SET removed_on = ? WHERE tracker_id = ? AND id = ? "
            f"AND EXISTS (SELECT 1 FROM history_values v WHERE v.timer_id = timers.id) AND {_CURRENT_COUNT} > 1"
        ).bind(removed_on, tracker_id, timer_id, tracker_id),
        db.prepare(
            f"DELETE FROM timers WHERE tracker_id = ? AND id = ? AND removed_on IS NULL AND {_CURRENT_COUNT} > 1"
        ).bind(tracker_id, timer_id, tracker_id),
    ])
