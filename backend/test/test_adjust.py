"""Adding time to one timer, or taking time off it, by hand: for the signed-in owner only.

On a Daily log's open day and on its days already saved to History; on a Running total's
totals. A timer never goes below zero (the adjustment is refused, never cut down), a timer's
time and a day's total have no upper limit, and one adjustment is at most 999 h 59 m. Each one
is listed and can be undone. Then the races, and migration 0005."""

import asyncio

from helpers import API, HOUR, MIGRATIONS, MINUTE, OTHER, OWNER, PUNE, SITE, Client, at, elapsed
from test_kinds import TOTAL, new, query, rows
from test_races import race
from test_timers import Counting

from time_track import rules
from time_track.api import handle
from time_track.sqlite_binding import SqliteD1

DAY = 24 * HOUR
TODAY = "2026-11-15"
BELOW = "below_zero"


def live(timers: int = 3, name: str = "Day"):
    """A Daily log with today's day open, at 9:02 am."""
    c = Client()
    slug = c.new_tracker(name, timers)
    assert c.start_today(slug)[0] == 200
    return c, slug, c.timer_ids(slug)


def run_for(c: Client, slug: str, timer_id: int, ms: int) -> None:
    """Start the timer, let ``ms`` pass, stop it."""
    c.ok("POST", f"/trackers/{slug}/timers/{timer_id}/start")
    c.advance(ms)
    c.ok("POST", f"/trackers/{slug}/timers/{timer_id}/stop")


def adjust(c: Client, slug: str, timer_id: int, delta_ms: int, date: str | None = TODAY):
    body = {"delta_ms": delta_ms} if date is None else {"delta_ms": delta_ms, "date": date}
    return c.call("POST", f"/trackers/{slug}/timers/{timer_id}/adjust", body)


def adjusted(c: Client, slug: str, timer_id: int, delta_ms: int, date: str | None = TODAY) -> dict:
    status, body = adjust(c, slug, timer_id, delta_ms, date)
    assert status == 200, (status, body)
    return body["tracker"]


def times(c: Client, slug: str) -> list[int]:
    return [elapsed(t, c.now) for t in c.tracker(slug)["timers"]]


def listed(c: Client, slug: str) -> list[tuple[int, int]]:
    """The tracker page's list: (timer, amount), latest first."""
    return [(a["timer_id"], a["delta_ms"]) for a in c.tracker(slug)["adjustments"]]


def saved_day(c: Client, slug: str, ids: list[int]) -> None:
    """Close today's day: Sun 15 Nov, saved to History as it stood."""
    c.advance(DAY)
    assert c.tracker(slug)["last_outcome"] == "saved"


# ── signed in only ───────────────────────────────────────────────────────────

def test_a_signed_out_request_is_refused_and_changes_nothing():
    c, slug, ids = live()
    run_for(c, slug, ids[0], 30 * MINUTE)
    kept = adjusted(c, slug, ids[0], 5 * MINUTE)["adjustments"][0]["id"]
    visitor = c.as_user(None)
    assert adjust(visitor, slug, ids[0], 10 * MINUTE) == (401, {"error": "not signed in"})
    assert adjust(visitor, slug, ids[0], -10 * MINUTE) == (401, {"error": "not signed in"})
    assert visitor.call("DELETE", f"/trackers/{slug}/adjustments/{kept}") == (401, {"error": "not signed in"})
    assert times(c, slug)[0] == 35 * MINUTE and listed(c, slug) == [(ids[0], 5 * MINUTE)]


def test_the_api_refuses_an_adjustment_without_the_owners_access_identity_whatever_headers_it_carries():
    """The Worker's identity is what Access resolved (``auth.access_identity``); with none the
    router answers 401 before any route, exactly as for every other owner-only write."""
    c, slug, ids = live()
    path = f"{API}/trackers/{slug}/timers/{ids[0]}/adjust"
    for origin in (SITE, None, "https://evil.example"):
        assert asyncio.run(handle(c.db, "POST", path, {"delta_ms": HOUR, "date": TODAY}, None, c.now, origin, SITE))[0] == 401
    assert rows(c, "timer_adjustments") == 0 and times(c, slug)[0] == 0


def test_a_change_from_another_site_is_refused():
    c, slug, ids = live()
    c.origin = "https://evil.example"
    assert adjust(c, slug, ids[0], HOUR) == (403, {"error": "cross-site request refused"})
    c.origin = SITE
    assert times(c, slug)[0] == 0


def test_another_users_tracker_timer_and_adjustment_are_not_found():
    c, slug, ids = live()
    kept = adjusted(c, slug, ids[0], HOUR)["adjustments"][0]["id"]
    other = c.as_user(OTHER)
    assert adjust(other, slug, ids[0], HOUR)[0] == 404
    assert other.call("DELETE", f"/trackers/{slug}/adjustments/{kept}")[0] == 404
    # their own tracker of the same name cannot reach my timer or my adjustment either
    theirs = other.new_tracker("Day", 1)
    other.start_today(theirs)
    assert adjust(other, theirs, ids[0], HOUR)[0] == 404
    assert other.call("DELETE", f"/trackers/{theirs}/adjustments/{kept}")[0] == 404
    assert times(c, slug)[0] == HOUR and listed(c, slug) == [(ids[0], HOUR)]


# ── add and subtract on the open day ─────────────────────────────────────────

def test_add_and_subtract_change_one_timer_and_are_listed_latest_first():
    c, slug, ids = live()
    run_for(c, slug, ids[0], 80 * MINUTE)
    run_for(c, slug, ids[1], 10 * MINUTE)
    t = adjusted(c, slug, ids[0], -HOUR)
    assert [x["acc_ms"] for x in t["timers"]] == [20 * MINUTE, 10 * MINUTE, 0]
    c.advance(MINUTE)
    t = adjusted(c, slug, ids[1], 15 * MINUTE)
    assert [x["acc_ms"] for x in t["timers"]] == [20 * MINUTE, 25 * MINUTE, 0]
    assert [(a["timer_id"], a["delta_ms"], a["created_at_ms"]) for a in t["adjustments"]] == [
        (ids[1], 15 * MINUTE, c.now), (ids[0], -HOUR, c.now - MINUTE)]
    # two corrections are two adjustments: nothing moved from one timer to the other
    assert t == c.tracker(slug)


def test_an_adjustment_answers_the_state_it_wrote_in_one_round_trip():
    c, slug, ids = live()
    db = Counting(c.db)
    status, body = asyncio.run(handle(db, "POST", f"{API}/trackers/{slug}/timers/{ids[0]}/adjust",
                                      {"delta_ms": HOUR, "date": TODAY}, OWNER, c.now, SITE, SITE))
    # the user's id, then one batch: the guarded writes and every read of the reply
    assert (status, db.trips) == (200, 2)
    assert body == c.ok("GET", f"/trackers/{slug}")
    db.trips = 0
    undo = f"{API}/trackers/{slug}/adjustments/{body['tracker']['adjustments'][0]['id']}"
    assert (asyncio.run(handle(db, "DELETE", undo, None, OWNER, c.now, SITE, SITE))[0], db.trips) == (200, 2)


def test_a_timer_never_goes_below_zero_the_adjustment_is_refused_not_cut_down():
    c, slug, ids = live()
    run_for(c, slug, ids[0], 20 * MINUTE + 35_000)
    status, body = adjust(c, slug, ids[0], -HOUR)
    assert (status, body) == (409, {"error": "That timer has 00:20:35, so 1 h 00 m cannot be taken off it.", "code": BELOW})
    assert times(c, slug)[0] == 20 * MINUTE + 35_000 and listed(c, slug) == []
    c.ok("PATCH", f"/trackers/{slug}/timers/{ids[0]}", {"name": "Bath"})
    assert adjust(c, slug, ids[0], -21 * MINUTE)[1]["error"] == "Bath has 00:20:35, so 21 m cannot be taken off it."
    # down to the last whole minute it has is fine, and a timer at zero takes nothing off
    assert adjusted(c, slug, ids[0], -20 * MINUTE)["timers"][0]["acc_ms"] == 35_000
    assert adjust(c, slug, ids[1], -MINUTE)[1]["code"] == BELOW
    assert rows(c, "timer_adjustments") == 1


def test_a_timer_can_be_taken_to_exactly_zero():
    c, slug, ids = live()
    adjusted(c, slug, ids[0], 45 * MINUTE)
    assert adjusted(c, slug, ids[0], -45 * MINUTE)["timers"][0]["acc_ms"] == 0


def test_the_amount_is_whole_minutes_not_zero_and_at_most_999_h_59_m():
    c, slug, ids = live()
    for bad in (0, 1, 59_999, 90_000, -30_000, 1.5, "60000", None, True, [60_000]):
        status, body = adjust(c, slug, ids[0], bad)
        assert (status, body["code"]) == (422, "amount_invalid"), bad
    assert c.call("POST", f"/trackers/{slug}/timers/{ids[0]}/adjust", {"date": TODAY})[1]["code"] == "amount_invalid"
    most = rules.MAX_ADJUST_MS
    assert most == (999 * 60 + 59) * MINUTE
    for too_much in (most + MINUTE, -(most + MINUTE), 10**15 * MINUTE):
        assert adjust(c, slug, ids[0], too_much) == (422, {"error": "One adjustment is at most 999 h 59 m.", "code": "amount_too_large"})
    assert rows(c, "timer_adjustments") == 0
    assert adjusted(c, slug, ids[0], most)["timers"][0]["acc_ms"] == most
    assert adjusted(c, slug, ids[0], -most)["timers"][0]["acc_ms"] == 0


def test_nothing_caps_a_timer_or_a_days_total_at_24_hours():
    c, slug, ids = live()
    # without any adjustment a day's total already passes 24 hours: every timer may run at once
    c.ok("POST", f"/trackers/{slug}/start-all")
    c.advance(9 * HOUR)
    c.ok("POST", f"/trackers/{slug}/stop-all")
    assert sum(times(c, slug)) == 27 * HOUR
    # one timer above 24 hours, and far above; each adjustment at the limit, the timer with none
    adjusted(c, slug, ids[0], 30 * HOUR)
    for _ in range(3):
        adjusted(c, slug, ids[1], rules.MAX_ADJUST_MS)
    assert times(c, slug) == [39 * HOUR, 9 * HOUR + 3 * rules.MAX_ADJUST_MS, 9 * HOUR]
    # the day closes and saves those values as they stand
    c.advance(DAY)
    assert c.history(slug)["days"][0]["values"] == {
        str(ids[0]): 39 * HOUR, str(ids[1]): 9 * HOUR + 3 * rules.MAX_ADJUST_MS, str(ids[2]): 9 * HOUR}


def test_a_date_is_needed_and_must_name_a_day_the_tracker_has():
    c, slug, ids = live()
    assert adjust(c, slug, ids[0], HOUR, None) == (422, {"error": "date is required: the day to adjust, as YYYY-MM-DD", "code": "date_required"})
    assert adjust(c, slug, ids[0], HOUR, "15 Nov")[0] == 422
    assert adjust(c, slug, ids[0], HOUR, "2026-02-30")[0] == 422
    assert adjust(c, slug, ids[0], HOUR, "2026-11-14") == (404, {"error": "No such day: this tracker has no open or saved day on that date.", "code": "no_such_day"})
    assert adjust(c, slug, 999_999, HOUR)[0] == 404
    assert rows(c, "timer_adjustments") == 0 and times(c, slug) == [0, 0, 0]


def test_with_no_day_open_and_none_saved_there_is_nothing_to_adjust():
    c = Client()
    slug = c.new_tracker("Day", 2)
    ids = c.timer_ids(slug)
    assert adjust(c, slug, ids[0], HOUR)[1]["code"] == "no_such_day"
    c.start_today(slug)
    c.ok("POST", f"/trackers/{slug}/discard-day")
    assert adjust(c, slug, ids[0], HOUR)[1]["code"] == "no_such_day"
    assert rows(c, "timer_adjustments") == 0


def test_router_edges():
    c, slug, ids = live()
    assert c.call("GET", f"/trackers/{slug}/timers/{ids[0]}/adjust") == (405, {"error": "use POST"})
    assert c.call("POST", f"/trackers/{slug}/adjustments/1") == (405, {"error": "use DELETE"})
    assert c.call("POST", f"/trackers/{slug}/timers/{ids[0]}/adjust", [1])[0] == 422
    assert c.call("DELETE", f"/trackers/{slug}/adjustments/x")[0] == 404


# ── a running timer ──────────────────────────────────────────────────────────

def test_a_running_timer_takes_the_amount_and_keeps_running():
    c, slug, ids = live()
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    c.advance(40 * MINUTE)
    t = adjusted(c, slug, ids[0], 15 * MINUTE)["timers"][0]
    assert t["running_since_ms"] is not None and elapsed(t, c.now) == 55 * MINUTE
    c.advance(5 * MINUTE)
    assert times(c, slug)[0] == HOUR  # still counting
    t = adjusted(c, slug, ids[0], -50 * MINUTE)["timers"][0]
    assert t["running_since_ms"] is not None and elapsed(t, c.now) == 10 * MINUTE
    c.advance(MINUTE)
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/stop")
    assert c.tracker(slug)["timers"][0] == {"id": ids[0], "name": "", "acc_ms": 11 * MINUTE, "running_since_ms": None}


def test_a_running_timer_counts_its_current_run_toward_the_below_zero_rule_and_its_stored_time_never_goes_negative():
    c, slug, ids = live()
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    c.advance(HOUR)
    # nothing is stored yet (the hour is the current run), and 45 minutes still come off it
    assert c.tracker(slug)["timers"][0]["acc_ms"] == 0
    t = adjusted(c, slug, ids[0], -45 * MINUTE)["timers"][0]
    assert (t["acc_ms"], t["running_since_ms"]) == (15 * MINUTE, c.now)
    status, body = adjust(c, slug, ids[0], -16 * MINUTE)
    assert (status, body["code"]) == (409, BELOW) and "00:15:00" in body["error"]
    t = adjusted(c, slug, ids[0], -15 * MINUTE)["timers"][0]
    assert (t["acc_ms"], t["running_since_ms"]) == (0, c.now)
    c.advance(30_000)
    assert times(c, slug)[0] == 30_000


def test_a_stop_pressed_before_an_adjustment_but_heard_after_it_never_takes_the_timer_below_zero():
    c, slug, ids = live()
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    c.advance(10 * MINUTE)
    pressed = c.now - 5_000
    adjusted(c, slug, ids[0], -10 * MINUTE)  # to exactly zero, still running
    c.advance(1_000)
    t = c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/stop", {"pressed_at_ms": pressed})["tracker"]["timers"][0]
    # the press is older than the timer's last change, so it is stamped on arrival
    assert t == {"id": ids[0], "name": "", "acc_ms": 1_000, "running_since_ms": None}


def test_a_running_timer_adjusted_then_left_to_the_days_end_saves_run_plus_adjustment():
    c, slug, ids = live()
    c.advance(HOUR)
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    c.advance(HOUR)
    adjusted(c, slug, ids[0], 2 * HOUR)
    c.advance(DAY)  # past the end: it ran from 10:02 to the end, 23 hours, plus 2
    assert c.history(slug)["days"][0]["values"][str(ids[0])] == 25 * HOUR


# ── undo ─────────────────────────────────────────────────────────────────────

def undo(c: Client, slug: str, adjustment_id: int):
    return c.call("DELETE", f"/trackers/{slug}/adjustments/{adjustment_id}")


def test_undo_takes_the_amount_back_out_and_the_adjustment_off_the_list():
    c, slug, ids = live()
    run_for(c, slug, ids[0], 30 * MINUTE)
    first = adjusted(c, slug, ids[0], HOUR)["adjustments"][0]["id"]
    second = adjusted(c, slug, ids[0], -10 * MINUTE)["adjustments"][0]["id"]
    assert first != second and times(c, slug)[0] == 80 * MINUTE
    status, body = undo(c, slug, second)
    assert status == 200 and body == c.ok("GET", f"/trackers/{slug}")
    assert times(c, slug)[0] == 90 * MINUTE and listed(c, slug) == [(ids[0], HOUR)]
    assert undo(c, slug, first)[0] == 200
    assert times(c, slug)[0] == 30 * MINUTE and listed(c, slug) == [] and rows(c, "timer_adjustments") == 0


def test_undo_twice_and_undo_of_nothing_are_not_found_and_change_nothing():
    c, slug, ids = live()
    one = adjusted(c, slug, ids[0], HOUR)["adjustments"][0]["id"]
    assert undo(c, slug, one)[0] == 200
    gone = (404, {"error": "No such adjustment. It may have been undone already.", "code": "no_such_adjustment"})
    assert undo(c, slug, one) == gone and undo(c, slug, 999_999) == gone
    assert times(c, slug)[0] == 0


def test_an_undone_adjustments_id_is_never_given_again():
    c, slug, ids = live()
    one = adjusted(c, slug, ids[0], HOUR)["adjustments"][0]["id"]
    undo(c, slug, one)
    two = adjusted(c, slug, ids[0], 2 * HOUR)["adjustments"][0]["id"]
    assert two > one
    assert undo(c, slug, one)[0] == 404 and times(c, slug)[0] == 2 * HOUR  # a stale Undo misses


def test_undo_obeys_the_below_zero_rule():
    c, slug, ids = live()
    run_for(c, slug, ids[0], 20 * MINUTE)
    added = adjusted(c, slug, ids[0], HOUR)["adjustments"][0]["id"]
    adjusted(c, slug, ids[0], -70 * MINUTE)
    assert times(c, slug)[0] == 10 * MINUTE
    # taking the added hour back would leave minus 50 minutes
    status, body = undo(c, slug, added)
    assert (status, body) == (409, {"error": "That timer has 00:10:00, so 1 h 00 m cannot be taken off it.", "code": BELOW})
    assert times(c, slug)[0] == 10 * MINUTE and len(listed(c, slug)) == 2
    assert query(c.db, "SELECT COUNT(*) AS n FROM timer_adjustments WHERE undoing <> 0")[0]["n"] == 0


def test_undo_on_a_running_timer_keeps_it_running():
    c, slug, ids = live()
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    c.advance(10 * MINUTE)
    one = adjusted(c, slug, ids[0], 30 * MINUTE)["adjustments"][0]["id"]
    c.advance(10 * MINUTE)
    t = undo(c, slug, one)[1]["tracker"]["timers"][0]
    assert t["running_since_ms"] == c.now and elapsed(t, c.now) == 20 * MINUTE
    c.advance(MINUTE)
    assert times(c, slug)[0] == 21 * MINUTE


# ── past days, already saved to History ──────────────────────────────────────

def test_a_saved_days_value_is_adjusted_and_history_shows_it():
    c, slug, ids = live()
    run_for(c, slug, ids[0], 90 * MINUTE)
    run_for(c, slug, ids[1], 30 * MINUTE)
    saved_day(c, slug, ids)
    assert c.tracker(slug)["open_day"] is None
    t = adjusted(c, slug, ids[0], -HOUR)
    # the tracker page's own times are untouched: every timer is at zero with no day open
    assert all(x["acc_ms"] == 0 for x in t["timers"]) and t["adjustments"] == []
    adjusted(c, slug, ids[1], 15 * MINUTE)
    h = c.history(slug)
    assert h["days"] == [{"date": TODAY, "tz_label": "Pune (IST)", "values": {
        str(ids[0]): 30 * MINUTE, str(ids[1]): 45 * MINUTE, str(ids[2]): 0}}]
    assert [(a["date"], a["timer_id"], a["delta_ms"], a["created_at_ms"]) for a in h["adjustments"]] == [
        (TODAY, ids[1], 15 * MINUTE, c.now), (TODAY, ids[0], -HOUR, c.now)]


def test_a_saved_day_obeys_the_below_zero_rule_and_undo_puts_it_back():
    c, slug, ids = live()
    run_for(c, slug, ids[0], 20 * MINUTE)
    c.ok("PATCH", f"/trackers/{slug}/timers/{ids[0]}", {"name": "Sleep"})
    saved_day(c, slug, ids)
    assert adjust(c, slug, ids[0], -21 * MINUTE) == (409, {"error": "Sleep has 00:20:00, so 21 m cannot be taken off it.", "code": BELOW})
    assert adjust(c, slug, ids[1], -MINUTE)[1]["code"] == BELOW
    adjusted(c, slug, ids[0], -15 * MINUTE)
    one = c.history(slug)["adjustments"][0]["id"]
    assert c.history(slug)["days"][0]["values"][str(ids[0])] == 5 * MINUTE
    assert undo(c, slug, one)[0] == 200
    h = c.history(slug)
    assert h["days"][0]["values"][str(ids[0])] == 20 * MINUTE and h["adjustments"] == []
    # an added amount taken away again by a later one cannot be undone below zero
    added = adjusted(c, slug, ids[1], HOUR) and c.history(slug)["adjustments"][0]["id"]
    adjusted(c, slug, ids[1], -HOUR)
    assert undo(c, slug, added)[1]["code"] == BELOW
    assert c.history(slug)["days"][0]["values"][str(ids[1])] == 0


def test_each_saved_day_is_adjusted_on_its_own_while_another_day_is_open():
    c, slug, ids = live(2)
    run_for(c, slug, ids[0], HOUR)
    saved_day(c, slug, ids)
    assert c.start_today(slug, "2026-11-16")[0] == 200
    run_for(c, slug, ids[0], 10 * MINUTE)
    adjusted(c, slug, ids[0], 2 * HOUR, TODAY)          # yesterday, in History
    adjusted(c, slug, ids[0], 5 * MINUTE, "2026-11-16")  # today's open day
    assert times(c, slug)[0] == 15 * MINUTE and listed(c, slug) == [(ids[0], 5 * MINUTE)]
    h = c.history(slug)
    assert h["days"][0]["values"][str(ids[0])] == 3 * HOUR
    assert [(a["date"], a["delta_ms"]) for a in h["adjustments"]] == [(TODAY, 2 * HOUR)]
    # today's day closes: its adjustment goes into History with it, under its own date
    c.advance(DAY)
    h = c.history(slug)
    assert [d["values"][str(ids[0])] for d in h["days"]] == [3 * HOUR, 15 * MINUTE]
    assert sorted((a["date"], a["delta_ms"]) for a in h["adjustments"]) == [(TODAY, 2 * HOUR), ("2026-11-16", 5 * MINUTE)]
    assert listed(c, slug) == []


def test_an_adjustment_sent_as_the_day_ends_lands_on_that_day_in_history():
    c, slug, ids = live()
    run_for(c, slug, ids[0], HOUR)
    c.advance(DAY)  # no request has closed the day yet; this one closes it first
    t = adjusted(c, slug, ids[0], 30 * MINUTE)
    assert t["open_day"] is None and t["last_outcome"] == "saved"
    h = c.history(slug)
    assert h["days"][0]["values"][str(ids[0])] == 90 * MINUTE and len(h["adjustments"]) == 1


def test_an_open_days_adjustment_is_undone_after_the_day_saved_itself():
    c, slug, ids = live()
    run_for(c, slug, ids[0], HOUR)
    one = adjusted(c, slug, ids[0], -20 * MINUTE)["adjustments"][0]["id"]
    c.advance(DAY)
    assert undo(c, slug, one)[0] == 200
    h = c.history(slug)
    assert h["days"][0]["values"][str(ids[0])] == HOUR and h["adjustments"] == []


def test_an_adjustment_belongs_to_one_saved_day_even_when_two_days_share_a_start():
    """Hand-written rows can give two saved days one ``started_at_ms`` (this suite's own seeds
    do); a day is named by its date too, and a tracker saves one day per date."""
    c, slug, ids = live(1)
    c.ok("POST", f"/trackers/{slug}/discard-day")
    c.db.executescript(f"""
        INSERT INTO history_days (id, tracker_id, date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms, saved_at_ms) VALUES
          (60, 1, '2026-11-10', '{PUNE}', 'Pune (IST)', 0, 0, 0, 1), (61, 1, '2026-11-11', '{PUNE}', 'Pune (IST)', 0, 0, 0, 2);
        INSERT INTO history_values (day_id, timer_id, ms) VALUES (60, {ids[0]}, {HOUR}), (61, {ids[0]}, {HOUR});
    """)
    adjusted(c, slug, ids[0], 30 * MINUTE, "2026-11-10")
    h = c.history(slug)
    assert [d["values"][str(ids[0])] for d in h["days"]] == [90 * MINUTE, HOUR]
    assert [(a["date"], a["delta_ms"]) for a in h["adjustments"]] == [("2026-11-10", 30 * MINUTE)]
    assert undo(c, slug, h["adjustments"][0]["id"])[0] == 200
    h = c.history(slug)
    assert [d["values"][str(ids[0])] for d in h["days"]] == [HOUR, HOUR] and h["adjustments"] == []


def test_a_timer_with_no_time_on_a_saved_day_is_not_given_one():
    c, slug, ids = live(2)
    saved_day(c, slug, ids)
    c.start_today(slug, "2026-11-16")
    c.ok("POST", f"/trackers/{slug}/timers")  # added on the 16th: it did not exist on the 15th
    late = c.timer_ids(slug)[-1]
    assert adjust(c, slug, late, HOUR, TODAY) == (404, {"error": "That timer has no time on that day."})
    assert str(late) not in c.history(slug)["days"][0]["values"]
    assert adjusted(c, slug, late, HOUR, "2026-11-16")["timers"][-1]["acc_ms"] == HOUR


def test_a_removed_timers_saved_day_can_still_be_adjusted():
    c, slug, ids = live(2)
    run_for(c, slug, ids[1], HOUR)
    saved_day(c, slug, ids)
    c.start_today(slug, "2026-11-16")
    adjusted(c, slug, ids[1], 10 * MINUTE, "2026-11-16")
    c.ok("DELETE", f"/trackers/{slug}/timers/{ids[1]}")
    # its time today went with it, and so did today's adjustment; its saved day stays
    assert listed(c, slug) == [] and rows(c, "timer_adjustments") == 0
    assert adjust(c, slug, ids[1], HOUR, "2026-11-16")[0] == 404
    adjusted(c, slug, ids[1], -30 * MINUTE, TODAY)
    h = c.history(slug)
    assert h["days"][0]["values"][str(ids[1])] == 30 * MINUTE
    assert [t["removed_on"] for t in h["timers"] if t["id"] == ids[1]] == ["2026-11-16"]


# ── what throws a time away takes its adjustments with it ────────────────────

def test_clear_drops_the_timers_adjustments_and_a_refused_clear_keeps_them():
    c, slug, ids = live()
    adjusted(c, slug, ids[0], HOUR)
    adjusted(c, slug, ids[1], 30 * MINUTE)
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    assert c.call("POST", f"/trackers/{slug}/timers/{ids[0]}/clear")[1]["code"] == "timer_running"
    assert len(listed(c, slug)) == 2
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/stop")
    t = c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/clear")["tracker"]
    assert t["timers"][0]["acc_ms"] == 0 and [(a["timer_id"], a["delta_ms"]) for a in t["adjustments"]] == [(ids[1], 30 * MINUTE)]


def test_clear_all_drops_the_days_adjustments_only_when_it_clears():
    c, slug, ids = live()
    adjusted(c, slug, ids[0], HOUR)
    adjusted(c, slug, ids[1], 30 * MINUTE)
    c.ok("POST", f"/trackers/{slug}/timers/{ids[2]}/start")
    assert c.call("POST", f"/trackers/{slug}/clear-all")[1]["code"] == "timers_running"
    assert len(listed(c, slug)) == 2
    c.ok("POST", f"/trackers/{slug}/stop-all")
    t = c.ok("POST", f"/trackers/{slug}/clear-all")["tracker"]
    assert t["adjustments"] == [] and rows(c, "timer_adjustments") == 0


def test_clearing_todays_timer_leaves_its_saved_days_adjustments_alone():
    c, slug, ids = live(2)
    run_for(c, slug, ids[0], HOUR)
    saved_day(c, slug, ids)
    adjusted(c, slug, ids[0], HOUR)
    c.start_today(slug, "2026-11-16")
    adjusted(c, slug, ids[0], 5 * MINUTE, "2026-11-16")
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/clear")
    c.ok("POST", f"/trackers/{slug}/clear-all")
    h = c.history(slug)
    assert [(a["date"], a["delta_ms"]) for a in h["adjustments"]] == [(TODAY, HOUR)]
    assert h["days"][0]["values"][str(ids[0])] == 2 * HOUR


def test_discard_last_day_drops_its_adjustments_and_a_new_day_of_that_date_starts_clean():
    c, slug, ids = live()
    adjusted(c, slug, ids[0], HOUR)
    c.ok("POST", f"/trackers/{slug}/discard-day")
    assert rows(c, "timer_adjustments") == 0
    c.advance(MINUTE)
    c.start_today(slug)
    assert listed(c, slug) == [] and times(c, slug) == [0, 0, 0]


def test_deleting_the_tracker_deletes_its_adjustments():
    c, slug, ids = live()
    adjusted(c, slug, ids[0], HOUR)
    saved_day(c, slug, ids)
    adjusted(c, slug, ids[0], HOUR)
    assert rows(c, "timer_adjustments") == 2
    c.ok("DELETE", f"/trackers/{slug}")
    assert rows(c, "timer_adjustments") == 0


# ── a Running total: its totals, and no days ─────────────────────────────────

def total(timers: int = 3):
    c = Client()
    slug = new(c, TOTAL, "Lifetime", timers)
    return c, slug, c.timer_ids(slug)


def test_a_running_totals_adjustment_goes_straight_onto_the_timers_total():
    c, slug, ids = total()
    # never pressed: it has no rows for its times yet, and the adjustment makes them
    t = adjusted(c, slug, ids[0], 90 * MINUTE, None)
    assert [x["acc_ms"] for x in t["timers"]] == [90 * MINUTE, 0, 0] and t["open_day"] is None
    c.advance(3 * DAY)  # nothing closes or resets it, days later
    t = adjusted(c, slug, ids[0], -HOUR, None)
    assert t["timers"][0]["acc_ms"] == 30 * MINUTE
    assert [(a["timer_id"], a["delta_ms"]) for a in t["adjustments"]] == [(ids[0], -HOUR), (ids[0], 90 * MINUTE)]
    assert adjust(c, slug, ids[0], -31 * MINUTE, None)[1]["code"] == BELOW
    assert adjust(c, slug, 999_999, MINUTE, None)[0] == 404
    assert c.history(slug)["adjustments"] == []


def test_a_running_totals_running_timer_and_undo():
    c, slug, ids = total()
    c.ok("POST", f"/trackers/{slug}/timers/{ids[1]}/start")
    c.advance(50 * HOUR)
    t = adjusted(c, slug, ids[1], -48 * HOUR, None)
    one = t["adjustments"][0]["id"]
    assert t["timers"][1]["running_since_ms"] == c.now and elapsed(t["timers"][1], c.now) == 2 * HOUR
    c.advance(HOUR)
    assert undo(c, slug, one)[0] == 200
    assert times(c, slug)[1] == 51 * HOUR and listed(c, slug) == []


def test_a_running_total_has_no_day_to_name_and_its_saved_days_from_before_are_read_only():
    c, slug, ids = total(2)
    # a day it saved while it still had days, as migration 0004 leaves one
    c.db.executescript(f"""
        INSERT INTO history_days (id, tracker_id, date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms, saved_at_ms)
          SELECT 50, id, '2026-11-10', '{PUNE}', 'Pune (IST)', 1, 2, 1, 2 FROM trackers WHERE slug = '{slug}';
        INSERT INTO history_values (day_id, timer_id, ms) VALUES (50, {ids[0]}, {HOUR});
    """)
    refused = (409, {"error": "This tracker is a Running total: an adjustment changes a timer's total, not a day. "
                              "The days it saved before it became one are not adjusted.", "code": "no_days"})
    assert adjust(c, slug, ids[0], HOUR, "2026-11-10") == refused
    assert adjust(c, slug, ids[0], HOUR, rules.utc_date(c.now)) == refused  # nor its holder row's date
    assert c.history(slug)["days"][0]["values"] == {str(ids[0]): HOUR}
    assert times(c, slug) == [0, 0] and rows(c, "timer_adjustments") == 0


def test_a_running_totals_list_carries_the_latest_twenty():
    c, slug, ids = total(1)
    for n in range(1, 24):
        adjusted(c, slug, ids[0], n * MINUTE, None)
    shown = c.tracker(slug)["adjustments"]
    assert [a["delta_ms"] // MINUTE for a in shown] == list(range(23, 3, -1))
    assert rows(c, "timer_adjustments") == 23
    # clearing the timer starts its total, and its list, again
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/clear")
    assert c.tracker(slug)["adjustments"] == [] and rows(c, "timer_adjustments") == 0


def test_removing_a_running_totals_timer_drops_its_adjustments():
    c, slug, ids = total(2)
    adjusted(c, slug, ids[0], HOUR, None)
    adjusted(c, slug, ids[1], HOUR, None)
    c.ok("DELETE", f"/trackers/{slug}/timers/{ids[0]}", {})
    assert listed(c, slug) == [(ids[1], HOUR)] and rows(c, "timer_adjustments") == 1


# ── two devices at once ──────────────────────────────────────────────────────

def test_two_devices_taking_time_off_at_once_never_take_more_than_the_timer_has():
    c, slug, ids = live()
    run_for(c, slug, ids[0], HOUR)
    path = f"/trackers/{slug}/timers/{ids[0]}/adjust"
    body = {"delta_ms": -40 * MINUTE, "date": TODAY}
    status, answer = race(c, "POST", path, body, ("POST", path, body))
    assert (status, answer["code"]) == (409, BELOW) and "00:20:00" in answer["error"]
    assert times(c, slug)[0] == 20 * MINUTE and listed(c, slug) == [(ids[0], -40 * MINUTE)]


def test_an_adjustment_racing_a_stop_or_a_start_counts_every_second_once():
    c, slug, ids = live()
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    c.advance(30 * MINUTE)
    path = f"/trackers/{slug}/timers/{ids[0]}"
    status, answer = race(c, "POST", f"{path}/adjust", {"delta_ms": -10 * MINUTE, "date": TODAY}, ("POST", f"{path}/stop", None))
    assert status == 200 and answer["tracker"]["timers"][0] == {"id": ids[0], "name": "", "acc_ms": 20 * MINUTE, "running_since_ms": None}
    status, answer = race(c, "POST", f"{path}/adjust", {"delta_ms": 5 * MINUTE, "date": TODAY}, ("POST", f"{path}/start", None))
    t = answer["tracker"]["timers"][0]
    assert status == 200 and (t["acc_ms"], t["running_since_ms"]) == (25 * MINUTE, c.now)
    # a Clear that lands first leaves nothing to take off
    c.ok("POST", f"{path}/stop")
    status, answer = race(c, "POST", f"{path}/adjust", {"delta_ms": -5 * MINUTE, "date": TODAY}, ("POST", f"{path}/clear", None))
    assert (status, answer["code"]) == (409, BELOW) and times(c, slug)[0] == 0 and listed(c, slug) == []


def test_two_devices_undoing_one_adjustment_undo_it_once():
    c, slug, ids = live()
    one = adjusted(c, slug, ids[0], HOUR)["adjustments"][0]["id"]
    adjusted(c, slug, ids[0], HOUR)
    path = f"/trackers/{slug}/adjustments/{one}"
    status, answer = race(c, "DELETE", path, None, ("DELETE", path, None))
    assert (status, answer["code"]) == (404, "no_such_adjustment")
    assert times(c, slug)[0] == HOUR and len(listed(c, slug)) == 1


def test_an_adjustment_whose_day_ends_under_it_lands_on_the_saved_day():
    c, slug, ids = live()
    run_for(c, slug, ids[0], HOUR)
    c.advance(DAY)
    path = f"/trackers/{slug}/timers/{ids[0]}/adjust"
    # another tab's read closes the day just before this request's batch
    status, answer = race(c, "POST", path, {"delta_ms": HOUR, "date": TODAY}, ("GET", f"/trackers/{slug}", None), closing=True)
    assert status == 200 and answer["tracker"]["open_day"] is None
    assert c.history(slug)["days"][0]["values"][str(ids[0])] == 2 * HOUR


# ── migration 0005 ───────────────────────────────────────────────────────────

def _dump(db) -> dict:
    tables = [r["name"] for r in query(db, "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {t: query(db, f"SELECT * FROM {t} ORDER BY 1, 2") for t in tables}


def test_migration_0005_adds_one_table_and_changes_no_existing_row():
    db = SqliteD1(":memory:")
    files = sorted(MIGRATIONS.glob("*.sql"))
    assert [f.name for f in files][-1] == "0005_timer_adjustments.sql"
    for migration in files[:-1]:
        db.executescript(migration.read_text())
    # the live shape just before it, written as the previous Worker leaves it (the new one
    # cannot run yet: it reads the table this migration makes): a Daily log mid-day, one timer
    # running, with a saved day; and a Running total with a total
    started = at(PUNE, "2026-11-14T09:00")
    db.executescript(f"""
        INSERT INTO users (id, email, created_at_ms) VALUES (1, '{OWNER}', 0);
        INSERT INTO trackers (id, user_id, slug, name, kind, created_at_ms) VALUES
          (1, 1, 'day', 'Day', 'daily_log', 0), (2, 1, 'lifetime', 'Lifetime', 'running_total', 0);
        INSERT INTO timers (id, tracker_id, position, name) VALUES (1, 1, 1, 'Bath'), (2, 1, 2, ''), (3, 2, 1, 'Reading');
        INSERT INTO open_days (tracker_id, date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms) VALUES
          (1, '2026-11-14', '{PUNE}', 'Pune (IST)', {started}, {started + DAY}, {started}),
          (2, '2026-11-01', 'UTC', 'UTC', 7, 8, 7);
        INSERT INTO open_day_timers (timer_id, tracker_id, acc_ms, running_since_ms, changed_at_ms) VALUES
          (1, 1, 600000, {started + 5}, {started + 5}), (2, 1, 600000, NULL, {started}), (3, 2, 7200000, NULL, 7);
        INSERT INTO history_days (id, tracker_id, date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms, saved_at_ms)
          VALUES (1, 1, '2026-11-13', '{PUNE}', 'Pune (IST)', 1, 2, 1, 2);
        INSERT INTO history_values (day_id, timer_id, ms) VALUES (1, 1, 3600000), (1, 2, 3600000);
    """)
    schema_before = query(db, "SELECT type, name, sql FROM sqlite_master ORDER BY name")
    before = _dump(db)
    db.executescript(files[-1].read_text())
    after = _dump(db)
    assert after.pop("timer_adjustments") == []
    after.pop("sqlite_sequence", None)
    assert after == before
    added = [r for r in query(db, "SELECT type, name, sql FROM sqlite_master ORDER BY name") if r not in schema_before]
    assert sorted((r["type"], r["name"]) for r in added if not r["name"].startswith("sqlite_")) == [
        ("index", "timer_adjustments_by_day"), ("index", "timer_adjustments_by_timer"), ("table", "timer_adjustments")]
    # and the new Worker runs on it: the open day, the saved day and the total each take one
    c = Client(db, now_ms=at(PUNE, "2026-11-14T10:00"))
    assert adjusted(c, "day", 2, HOUR, "2026-11-14")["timers"][1]["acc_ms"] == 70 * MINUTE
    adjusted(c, "day", 2, -30 * MINUTE, "2026-11-13")
    assert c.history("day")["days"][0]["values"] == {"1": HOUR, "2": 30 * MINUTE}
    assert adjusted(c, "lifetime", 3, -HOUR, None)["timers"][0]["acc_ms"] == HOUR


def test_the_table_refuses_a_zero_amount_and_a_stray_mark():
    c, slug, ids = live()
    for delta, undoing in ((0, 0), (60_000, 2)):
        try:
            c.db.executescript(
                f"INSERT INTO timer_adjustments (tracker_id, timer_id, day_date, day_started_at_ms, delta_ms, created_at_ms, undoing) "
                f"VALUES (1, {ids[0]}, '{TODAY}', 1, {delta}, 1, {undoing})")
        except Exception as error:
            assert "CHECK constraint failed" in str(error)
        else:
            raise AssertionError("the row was accepted")
