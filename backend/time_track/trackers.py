"""What each request does to a user's trackers: the rules (``rules``) over the SQL (``store``).

Every function takes the database, the caller's ``user_id`` and the server's ``now_ms``,
and returns the JSON the router sends. A tracker that is not the caller's is ``NotFound``,
the same as one that does not exist.
"""

from __future__ import annotations

from . import rules, store
from .errors import Conflict, Invalid, NotFound

DAY_OPEN = "This day is still open. The next one starts once it ends, 24 hours after it began."
ONE_DAY_PER_DATE = "One day per date:"
TIMER_CAP = f"{rules.MAX_TIMERS} of {rules.MAX_TIMERS}: the most a tracker holds."
LAST_TIMER = "A tracker keeps at least one timer."
NO_DAYS = "This tracker is a Running total: it has no days. Its timers keep adding up."
NO_DAY_TO_ADJUST = (
    "This tracker is a Running total: an adjustment changes a timer's total, not a day. "
    "The days it saved before it became one are not adjusted."
)


def _is_total(tracker: dict) -> bool:
    return tracker["kind"] == rules.RUNNING_TOTAL


# ── reads ────────────────────────────────────────────────────────────────────

def _summary(row: dict) -> dict:
    """A list row. A Running total has no day, so no open day and no last outcome; ``running``
    counts its running timers, as it does a Daily log's."""
    total = _is_total(row)
    open_day = None
    if row["open_date"] is not None and not total:
        open_day = {"date": row["open_date"], "tz": row["open_tz"], "day_end_ms": row["open_end_ms"], "running": row["running"]}
    return {
        "slug": row["slug"],
        "name": row["name"],
        "kind": row["kind"],
        "timer_count": row["timer_count"],
        "running": row["running"],
        "open_day": open_day,
        "last_outcome": None if total else row["last_outcome"],
        "saved_date": row["saved_date"],
    }


async def list_trackers(db, user_id: int, now_ms: int) -> dict:
    return {"now_ms": now_ms, "trackers": [_summary(r) for r in await store.tracker_summaries(db, user_id, now_ms)]}


async def _tracker(db, user_id: int, slug: str) -> dict:
    tracker = await store.find_tracker(db, user_id, slug) if isinstance(slug, str) else None
    if tracker is None:
        raise NotFound("No such tracker.")
    return tracker


def _day(day: dict) -> dict:
    keys = ("date", "tz", "tz_label", "day_start_ms", "day_end_ms", "started_at_ms")
    return {k: day[k] for k in keys}


async def _read(db, user_id: int, slug: str, now_ms: int, writes: list = ()) -> dict:
    """``store.read_state`` (after ``writes`` and closing an ended day, in the same batch), or
    ``NotFound``."""
    raw = await store.read_state(db, user_id, slug, now_ms, writes) if isinstance(slug, str) else None
    if raw is None:
        raise NotFound("No such tracker.")
    return raw


def tracker_state(raw: dict, now_ms: int) -> dict:
    """The tracker page's whole state. A Daily log's timers show the open day's times, and zero
    with no day open; after a day saved itself, ``saved_day`` says which one. A Running total
    is always live and has no day to show: its timers show what they have added up to.
    ``adjustments`` lists the latest changes made by hand to the times shown (the open day's,
    or the Running total's), latest first; with no day open there are none."""
    tracker, day = raw["tracker"], raw["open_day"]
    total = _is_total(tracker)
    saved = raw["saved_day"] if day is None and tracker["last_outcome"] == "saved" and not total else None
    return {
        "now_ms": now_ms,
        "tracker": {
            "slug": tracker["slug"],
            "name": tracker["name"],
            "kind": tracker["kind"],
            "last_outcome": None if total else tracker["last_outcome"],
            "phase": rules.LIVE if total else rules.day_phase(day, now_ms),
            "open_day": _day(day) if day and not total else None,
            "saved_day": {**_day(saved), "saved_at_ms": saved["saved_at_ms"]} if saved else None,
            "timers": [
                {
                    "id": t["id"],
                    "name": t["name"],
                    "acc_ms": (t["acc_ms"] or 0) if day else 0,
                    "running_since_ms": t["running_since_ms"] if day else None,
                }
                for t in raw["timers"]
            ],
            "adjustments": raw["adjustments"],
        },
    }


async def get_tracker(db, user_id: int, slug: str, now_ms: int) -> dict:
    return tracker_state(await _read(db, user_id, slug, now_ms), now_ms)


async def get_history(db, user_id: int, slug: str, now_ms: int) -> dict:
    tracker = await _tracker(db, user_id, slug)
    await store.close_ended_day(db, user_id, slug, now_ms)
    timers, days, values, adjustments = await store.history(db, tracker["id"])
    by_day: dict[int, dict[str, int]] = {d["id"]: {} for d in days}
    for v in values:
        by_day[v["day_id"]][str(v["timer_id"])] = v["ms"]
    number = 0
    out = []
    for t in timers:
        if t["removed_on"] is None:
            number += 1
        out.append({"id": t["id"], "name": t["name"], "number": number if t["removed_on"] is None else None,
                    "removed_on": t["removed_on"]})
    return {
        "now_ms": now_ms,
        "name": tracker["name"],
        "slug": tracker["slug"],
        "kind": tracker["kind"],
        "timers": out,
        "days": [{"date": d["date"], "tz_label": d["tz_label"], "values": by_day[d["id"]]} for d in days],
        # every change made by hand to a saved day's times, latest first, by the day's date
        "adjustments": adjustments,
    }


# ── trackers ─────────────────────────────────────────────────────────────────

async def create_tracker(db, user_id: int, body: dict, now_ms: int) -> dict:
    name = rules.tracker_name(body.get("name"))
    kind = rules.tracker_kind(body.get("kind"))
    count = rules.timer_count(body.get("timers"))
    for _ in range(2):
        slug = rules.unique_slug(name, await store.taken_slugs(db, user_id))
        try:
            await store.create_tracker(db, user_id, slug, name, kind, count, now_ms)
        except Exception as error:
            if not store.is_unique_violation(error):
                raise
            continue
        return await get_tracker(db, user_id, slug, now_ms)
    raise Conflict("Another tracker took that name just now. Try again.", "slug_taken")


async def delete_tracker(db, user_id: int, slug: str) -> None:
    await store.delete_tracker(db, (await _tracker(db, user_id, slug))["id"])


# ── days ─────────────────────────────────────────────────────────────────────

def _check_has_days(tracker: dict) -> None:
    if _is_total(tracker):
        raise Conflict(NO_DAYS, "no_days")


def _any_running(state: dict) -> int:
    return sum(1 for t in state["tracker"]["timers"] if t["running_since_ms"] is not None)


async def start_today(db, user_id: int, slug: str, body: dict, now_ms: int) -> dict:
    """Open today's day with every timer at zero, for exactly 24 hours from now.

    Refused while a day is open (its window has not ended: one that has is closed and saved by
    the read first), and when this date is already saved: one day per date.
    """
    raw = await _read(db, user_id, slug, now_ms)
    tracker = raw["tracker"]
    _check_has_days(tracker)
    stamp = rules.day_stamp(body, now_ms)
    if raw["open_day"] is not None:
        raise Conflict(DAY_OPEN, "day_open")
    if await store.has_saved_date(db, tracker["id"], stamp["date"]):
        raise Conflict(f"{ONE_DAY_PER_DATE} {stamp['date']} is already saved.", "date_taken")
    try:
        await db.batch(store.start_day_statements(db, tracker["id"], stamp, now_ms))
    except Exception as error:
        if store.is_unique_violation(error):
            raise Conflict(DAY_OPEN, "day_open") from error
        raise
    return await get_tracker(db, user_id, slug, now_ms)


async def discard_day(db, user_id: int, slug: str, now_ms: int) -> dict:
    """Discard last day: the open day, before its end, deleted for good, never in History or
    on the Charts page."""
    raw = await _read(db, user_id, slug, now_ms)
    _check_has_days(raw["tracker"])
    day = raw["open_day"]
    if day is None:
        raise Conflict("Nothing to discard.", "no_day")
    await db.batch(store.discard_day_statements(db, raw["tracker"]["id"], day["started_at_ms"]))
    return await get_tracker(db, user_id, slug, now_ms)


# ── timers ───────────────────────────────────────────────────────────────────

def _check_live(state: dict) -> None:
    """Refuse unless a day is open (one past its end was closed by the read). A Running total
    is always live."""
    if state["tracker"]["phase"] == rules.LIVE:
        return
    if state["tracker"]["last_outcome"] == "saved":
        raise Conflict("This day has ended and saved itself. Press Start today for the next one.", "day_ended")
    raise Conflict("Press Start today first.", "no_day")


async def _live(db, user_id: int, slug: str, now_ms: int) -> tuple[dict, dict]:
    """The tracker and its state, refusing unless its day is open."""
    raw = await _read(db, user_id, slug, now_ms)
    state = tracker_state(raw, now_ms)
    _check_live(state)
    return raw["tracker"], state


def _timer(state: dict, timer_id: object) -> dict:
    for t in state["tracker"]["timers"]:
        if t["id"] == timer_id:
            return t
    raise NotFound("No such timer.")


_TIMER_WRITES = {"start": store.start_timer, "stop": store.stop_timer, "clear": store.clear_timer}
_TRACKER_WRITES = {"start-all": store.start_all, "stop-all": store.stop_all, "relaunch": store.relaunch, "clear-all": store.clear_all}


async def timer_action(db, user_id: int, slug: str, timer_id: int, action: str, body: dict, now_ms: int) -> dict:
    """Start, Stop or Clear one timer in one round trip: the write, guarded in SQL by the same
    rules checked here, runs in one batch with the reads of the state it leaves. A refused
    write changed nothing, so the state read with it says why. Stamped with the press time
    (``rules.press_time``), so a press queued behind another one is not stamped late."""
    write = _TIMER_WRITES[action](db, user_id, slug, timer_id, rules.press_time(body, now_ms), now_ms)
    forget = [store.forget_cleared_timer(db, user_id, slug, timer_id, now_ms)] if action == "clear" else []
    writes = [*store.ensure_total_statements(db, user_id, slug, now_ms), *forget, write]
    state = tracker_state(await _read(db, user_id, slug, now_ms, writes), now_ms)
    if action != "stop":  # a Stop that finds the day already closed has nothing left to do
        _check_live(state)
    timer = _timer(state, timer_id)
    if action == "clear" and timer["running_since_ms"] is not None:
        raise Conflict("Stop the timer before clearing it.", "timer_running")
    return state


async def tracker_action(db, user_id: int, slug: str, action: str, body: dict, now_ms: int) -> dict:
    """Start all, Stop all, Relaunch or Clear all, in one round trip like ``timer_action``."""
    write = _TRACKER_WRITES[action](db, user_id, slug, rules.press_time(body, now_ms), now_ms)
    forget = [store.forget_cleared_all(db, user_id, slug, now_ms)] if action == "clear-all" else []
    writes = [*store.ensure_total_statements(db, user_id, slug, now_ms), *forget, write]
    state = tracker_state(await _read(db, user_id, slug, now_ms, writes), now_ms)
    if action != "stop-all":
        _check_live(state)
    if action == "clear-all" and _any_running(state):
        raise Conflict("Clear all waits until every timer is stopped.", "timers_running")
    return state


# ── adjusting a timer's time by hand ─────────────────────────────────────────

def _below_zero(name: str | None, has_ms: int, delta_ms: int) -> Conflict:
    """A timer never goes below zero: the adjustment is refused whole, never cut down to fit."""
    return Conflict(
        f"{name or 'That timer'} has {rules.clock_text(has_ms)}, so {rules.duration_text(delta_ms)} cannot be taken off it.",
        "below_zero",
    )


async def adjust_timer(db, user_id: int, slug: str, timer_id: int, body: dict, now_ms: int) -> dict:
    """Add time to one timer, or take time off it: ``delta_ms``, whole minutes, up to
    ``rules.MAX_ADJUST_MS`` either way. A timer's time has no upper limit and never goes below
    zero; an adjustment that would take it there is refused and changes nothing.

    A Daily log names the day by ``date``: its open day, or a day already saved to History. A
    Running total has no days and names none: the amount goes on the timer's total. A running
    timer keeps running. One batch does it all (``store.adjust``); when it changed nothing,
    what it read says why."""
    delta = rules.adjust_delta(body)
    date = rules.adjust_date(body)
    raw, was = await store.adjust(db, user_id, slug, timer_id, date, delta, now_ms) if isinstance(slug, str) else (None, {})
    if raw is None:
        raise NotFound("No such tracker.")
    if was["applied"]:
        return tracker_state(raw, now_ms)
    on_open, saved = was["open"], was["saved"]
    if _is_total(raw["tracker"]):
        if date is not None:
            raise Conflict(NO_DAY_TO_ADJUST, "no_days")
        if on_open is None:
            raise NotFound("No such timer.")
    else:
        if date is None:
            raise Invalid("date is required: the day to adjust, as YYYY-MM-DD", "date_required")
        open_day = raw["open_day"]
        if open_day is None or open_day["date"] != date:
            if saved is None:
                raise NotFound("No such day: this tracker has no open or saved day on that date.", "no_such_day")
            if saved["ms"] is None:
                raise NotFound("That timer has no time on that day.")
            raise _below_zero(saved["name"], saved["ms"], delta)
        if on_open is None:
            raise NotFound("No such timer.")
    raise _below_zero(on_open["name"], rules.elapsed_ms(on_open["acc_ms"], on_open["running_since_ms"], now_ms), delta)


async def undo_adjustment(db, user_id: int, slug: str, adjustment_id: int, now_ms: int) -> dict:
    """Undo one adjustment: its amount comes back out of the timer's time and it leaves the
    list. Refused, with nothing changed, when that would take the timer below zero."""
    raw, was = await store.undo_adjustment(db, user_id, slug, adjustment_id, now_ms) if isinstance(slug, str) else (None, {})
    if raw is None:
        raise NotFound("No such tracker.")
    if was["applied"]:
        return tracker_state(raw, now_ms)
    adjustment = was["before"]
    if adjustment is None:
        raise NotFound("No such adjustment. It may have been undone already.", "no_such_adjustment")
    has_ms = adjustment["open_ms"] if adjustment["open_ms"] is not None else adjustment["saved_ms"]
    if has_ms is None:
        raise NotFound("That adjustment's day is gone.", "no_such_day")
    raise _below_zero(adjustment["name"], has_ms, adjustment["delta_ms"])


async def rename_timer(db, user_id: int, slug: str, timer_id: int, body: dict, now_ms: int) -> dict:
    tracker, state = await _live(db, user_id, slug, now_ms)
    timer = _timer(state, timer_id)
    await store.rename_timer(db, tracker["id"], timer["id"], rules.timer_name(body.get("name")))
    return await get_tracker(db, user_id, slug, now_ms)


async def add_timer(db, user_id: int, slug: str, now_ms: int) -> dict:
    tracker, state = await _live(db, user_id, slug, now_ms)
    if len(state["tracker"]["timers"]) >= rules.MAX_TIMERS:
        raise Conflict(TIMER_CAP, "timer_cap")
    if _is_total(tracker):  # the new timer's time needs the tracker's own row to hang from
        await db.batch(store.ensure_total_statements(db, user_id, slug, now_ms))
    if not await store.add_timer(db, tracker["id"], rules.MAX_TIMERS, now_ms):
        raise Conflict(TIMER_CAP, "timer_cap")
    return await get_tracker(db, user_id, slug, now_ms)


async def remove_timer(db, user_id: int, slug: str, timer_id: int, body: dict, now_ms: int) -> dict:
    """Remove a timer, marked with the date it went: a Daily log's open day's date, or for a
    Running total, which has no day, the local date the request names (``rules.removal_date``)."""
    tracker, state = await _live(db, user_id, slug, now_ms)
    timer = _timer(state, timer_id)
    if len(state["tracker"]["timers"]) <= 1:
        raise Conflict(LAST_TIMER, "last_timer")
    removed_on = rules.removal_date(body, now_ms) if _is_total(tracker) else state["tracker"]["open_day"]["date"]
    await store.remove_timer(db, tracker["id"], timer["id"], removed_on)
    after = await get_tracker(db, user_id, slug, now_ms)
    if any(t["id"] == timer["id"] for t in after["tracker"]["timers"]):
        raise Conflict(LAST_TIMER, "last_timer")
    return after
