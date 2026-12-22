"""A tracker's kind: Daily log or Running total, chosen when the tracker is created and fixed
from then on. A Daily log is what every tracker was before kinds (the rest of the suite is its
test). A Running total has no day: no Start today, no 24-hour window, and nothing ever closes,
saves or resets it. Then migration 0004, which gives every existing tracker its kind."""

import asyncio
import sqlite3
import time

from helpers import API, HOUR, MIGRATIONS, MINUTE, OTHER, OWNER, PUNE, SITE, Client, at, elapsed, stamp
from test_timers import Counting

from time_track.api import handle
from time_track.sqlite_binding import SqliteD1

DAY = 24 * HOUR
DAILY, TOTAL = "daily_log", "running_total"


def new(c: Client, kind, name: str = "Lifetime", timers: int = 3) -> str:
    return c.ok("POST", "/trackers", {"name": name, "timers": timers, "kind": kind})["tracker"]["slug"]


def total(timers: int = 3, name: str = "Lifetime"):
    c = Client()
    slug = new(c, TOTAL, name, timers)
    return c, slug, c.timer_ids(slug)


def rows(c: Client, table: str) -> int:
    return c.db.prepare(f"SELECT COUNT(*) AS n FROM {table}").bind()._execute()[0]["n"]


def query(db, sql: str, *params) -> list[dict]:
    return db.prepare(sql).bind(*params)._execute()


# ── creating a tracker with a kind ───────────────────────────────────────────

def test_a_tracker_is_created_with_either_kind_and_says_which():
    c = Client()
    for kind in (DAILY, TOTAL):
        t = c.ok("POST", "/trackers", {"name": kind, "timers": 2, "kind": kind})["tracker"]
        assert t["kind"] == kind
        assert c.tracker(t["slug"])["kind"] == kind
        assert c.history(t["slug"])["kind"] == kind
    assert [(r["name"], r["kind"]) for r in c.ok("GET", "/trackers")["trackers"]] == [(DAILY, DAILY), (TOTAL, TOTAL)]


def test_a_request_that_names_no_kind_makes_a_daily_log():
    c = Client()
    assert c.ok("POST", "/trackers", {"name": "Workday", "timers": 2})["tracker"]["kind"] == DAILY
    assert c.ok("POST", "/trackers", {"name": "Workday", "timers": 2, "kind": None})["tracker"]["kind"] == DAILY


def test_a_kind_outside_the_allowed_list_is_refused_and_nothing_is_created():
    c = Client()
    for bad in ("weekly", "Daily log", "Running total", "DAILY_LOG", " running_total", "", 1, True, ["running_total"], {"kind": TOTAL}):
        status, body = c.call("POST", "/trackers", {"name": "x", "timers": 2, "kind": bad})
        assert (status, body["code"]) == (422, "kind_invalid"), bad
        assert body["error"] == "A tracker's kind is daily_log (Daily log) or running_total (Running total)."
    assert c.ok("GET", "/trackers")["trackers"] == []
    assert rows(c, "trackers") == 0


def test_the_database_itself_holds_only_the_two_kinds():
    c = Client()
    new(c, TOTAL)
    try:
        c.db.executescript("UPDATE trackers SET kind = 'weekly'")
    except sqlite3.IntegrityError as error:
        assert "CHECK constraint failed" in str(error)
    else:
        raise AssertionError("a kind outside the list was stored")


# ── the kind is fixed once the tracker exists ────────────────────────────────

def test_changing_a_trackers_kind_is_refused_whichever_kind_is_asked_for():
    c = Client()
    for was in (DAILY, TOTAL):
        slug = new(c, was, was)
        for asked in (DAILY, TOTAL, "weekly", None):
            status, body = c.call("PATCH", f"/trackers/{slug}", {"kind": asked})
            assert (status, body) == (409, {"error": "A tracker's kind is fixed when it is created.", "code": "kind_fixed"}), (was, asked)
        assert c.tracker(slug)["kind"] == was


def test_no_other_request_changes_the_kind_either():
    c = Client()
    slug = new(c, DAILY, "Workday")
    assert c.call("PATCH", f"/trackers/{slug}", {})[0] == 422
    assert c.call("PATCH", f"/trackers/{slug}", {"name": "Renamed"})[0] == 422
    assert c.call("PUT", f"/trackers/{slug}", {"kind": TOTAL})[0] == 405
    assert c.call("POST", f"/trackers/{slug}", {"kind": TOTAL})[0] == 405
    # a kind slipped into the requests that do exist is not read
    assert c.call("POST", f"/trackers/{slug}/start-today", {**stamp(PUNE, "2026-11-15"), "kind": TOTAL})[0] == 200
    ids = c.timer_ids(slug)
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start", {"kind": TOTAL})
    c.ok("PATCH", f"/trackers/{slug}/timers/{ids[0]}", {"name": "Deep work", "kind": TOTAL})
    c.ok("POST", f"/trackers/{slug}/stop-all", {"kind": TOTAL})
    t = c.tracker(slug)
    assert t["kind"] == DAILY and t["name"] == "Workday" and t["open_day"]["date"] == "2026-11-15"
    # creating another tracker of the same name makes a second one, never a changed first
    assert new(c, TOTAL, "Workday") == "workday-2"
    assert c.tracker(slug)["kind"] == DAILY


def test_another_users_tracker_is_not_found_before_its_kind_is_spoken_of():
    c = Client()
    slug = new(c, TOTAL)
    assert c.as_user(OTHER).call("PATCH", f"/trackers/{slug}", {"kind": DAILY}) == (404, {"error": "No such tracker."})


# ── a Running total: no day, timers work at once ─────────────────────────────

def test_a_new_running_total_is_live_at_zero_with_no_day():
    c, slug, ids = total()
    t = c.tracker(slug)
    assert (t["kind"], t["phase"], t["open_day"], t["saved_day"], t["last_outcome"]) == (TOTAL, "live", None, None, None)
    assert [(x["acc_ms"], x["running_since_ms"]) for x in t["timers"]] == [(0, None)] * 3


def test_its_timers_start_without_start_today_and_keep_what_they_count():
    c, slug, ids = total()
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    c.advance(45 * MINUTE)
    t = c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/stop")["tracker"]
    assert t["timers"][0] == {"id": ids[0], "name": "", "acc_ms": 45 * MINUTE, "running_since_ms": None}
    c.advance(HOUR)
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")  # Resume adds to it
    c.advance(15 * MINUTE)
    assert elapsed(c.tracker(slug)["timers"][0], c.now) == HOUR


def test_start_today_and_discard_last_day_are_refused_it_has_no_days():
    c, slug, ids = total()
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    c.advance(HOUR)
    refusal = (409, {"error": "This tracker is a Running total: it has no days. Its timers keep adding up.", "code": "no_days"})
    assert c.start_today(slug) == refusal
    assert c.call("POST", f"/trackers/{slug}/start-today", {"date": "not a stamp"}) == refusal
    assert c.call("POST", f"/trackers/{slug}/discard-day") == refusal
    t = c.tracker(slug)
    assert t["open_day"] is None and elapsed(t["timers"][0], c.now) == HOUR
    assert c.history(slug)["days"] == []


def test_nothing_ever_closes_saves_or_resets_it_whatever_asks_and_however_long_after():
    reads = (
        lambda c, slug, ids: c.ok("GET", "/trackers"),
        lambda c, slug, ids: c.ok("GET", f"/trackers/{slug}"),
        lambda c, slug, ids: c.ok("GET", f"/trackers/{slug}/history"),
        lambda c, slug, ids: c.ok("POST", f"/trackers/{slug}/timers/{ids[2]}/start"),
        lambda c, slug, ids: c.ok("PATCH", f"/trackers/{slug}/timers/{ids[2]}", {"name": "x"}),
        lambda c, slug, ids: c.ok("POST", f"/trackers/{slug}/timers"),
        lambda c, slug, ids: c.call("POST", f"/trackers/{slug}/start-today", stamp(PUNE, "2026-11-15")),
        lambda c, slug, ids: c.call("POST", f"/trackers/{slug}/discard-day"),
    )
    for read in reads:
        c, slug, ids = total()
        c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
        c.advance(20 * MINUTE)
        c.ok("POST", f"/trackers/{slug}/timers/{ids[1]}/start")
        c.advance(10 * MINUTE)
        c.ok("POST", f"/trackers/{slug}/timers/{ids[1]}/stop")
        for later in (DAY - 30 * MINUTE, 1, 2 * DAY, 400 * DAY):  # to the 24th hour, past it, and long past
            c.advance(later)
            read(c, slug, ids)
            t = c.tracker(slug)
            assert t["phase"] == "live" and t["open_day"] is None and t["saved_day"] is None
            assert elapsed(t["timers"][0], c.now) == c.now - at(PUNE, "2026-11-15T09:02"), "the running timer counts every hour"
            assert (t["timers"][1]["acc_ms"], t["timers"][1]["running_since_ms"]) == (10 * MINUTE, None), "the stopped one keeps its time"
            assert rows(c, "history_days") == rows(c, "history_values") == 0
            assert c.history(slug)["days"] == []


def test_a_stop_counts_all_the_time_there_is_no_end_to_stop_at():
    c, slug, ids = total()
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    c.advance(100 * HOUR)
    assert c.ok("POST", f"/trackers/{slug}/stop-all")["tracker"]["timers"][0]["acc_ms"] == 100 * HOUR
    c.ok("POST", f"/trackers/{slug}/timers/{ids[1]}/start")
    c.advance(30 * HOUR)
    assert c.ok("POST", f"/trackers/{slug}/timers/{ids[1]}/stop")["tracker"]["timers"][1]["acc_ms"] == 30 * HOUR


def test_start_all_relaunch_clear_and_clear_all_work_as_on_an_open_day():
    c, slug, ids = total()
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    c.advance(MINUTE)
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/stop")
    c.ok("POST", f"/trackers/{slug}/start-all")  # only the timers at zero
    assert [x["running_since_ms"] is not None for x in c.tracker(slug)["timers"]] == [False, True, True]
    assert c.call("POST", f"/trackers/{slug}/clear-all")[1]["code"] == "timers_running"
    assert c.call("POST", f"/trackers/{slug}/timers/{ids[1]}/clear")[1]["code"] == "timer_running"
    c.advance(2 * DAY)
    c.ok("POST", f"/trackers/{slug}/stop-all")
    c.ok("POST", f"/trackers/{slug}/relaunch")  # every stopped timer with time
    assert all(x["running_since_ms"] is not None for x in c.tracker(slug)["timers"])
    c.ok("POST", f"/trackers/{slug}/stop-all")
    t = c.ok("POST", f"/trackers/{slug}/timers/{ids[1]}/clear")["tracker"]  # cleared by hand, and only so
    assert [x["acc_ms"] for x in t["timers"]] == [MINUTE, 0, 2 * DAY]
    t = c.ok("POST", f"/trackers/{slug}/clear-all")["tracker"]
    assert [x["acc_ms"] for x in t["timers"]] == [0, 0, 0] and t["phase"] == "live"


def test_timers_are_renamed_added_and_removed_without_a_day():
    c, slug, ids = total(2)
    assert c.ok("PATCH", f"/trackers/{slug}/timers/{ids[0]}", {"name": " Reading "})["tracker"]["timers"][0]["name"] == "Reading"
    t = c.ok("POST", f"/trackers/{slug}/timers")["tracker"]  # before any timer was ever pressed
    assert len(t["timers"]) == 3
    added = t["timers"][-1]["id"]
    c.ok("POST", f"/trackers/{slug}/timers/{added}/start")
    c.advance(MINUTE)
    assert elapsed(c.tracker(slug)["timers"][-1], c.now) == MINUTE
    t = c.ok("DELETE", f"/trackers/{slug}/timers/{added}")["tracker"]
    assert [x["id"] for x in t["timers"]] == ids
    c.ok("DELETE", f"/trackers/{slug}/timers/{ids[1]}")
    assert c.call("DELETE", f"/trackers/{slug}/timers/{ids[0]}")[1]["code"] == "last_timer"
    assert rows(c, "timers") == 1  # a removed timer with no saved days is deleted outright


def test_fifteen_timer_cap_holds_for_a_running_total():
    c, slug, ids = total(14)
    assert len(c.ok("POST", f"/trackers/{slug}/timers")["tracker"]["timers"]) == 15
    assert c.call("POST", f"/trackers/{slug}/timers")[1]["code"] == "timer_cap"


def test_the_first_press_is_stamped_at_its_press_time_like_any_other():
    c, slug, ids = total()
    c.advance(MINUTE)
    t = c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start", {"pressed_at_ms": c.now - 400})["tracker"]
    assert t["timers"][0]["running_since_ms"] == c.now - 400
    c.advance(MINUTE)
    t = c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/stop", {"pressed_at_ms": c.now - 300})["tracker"]
    assert t["timers"][0]["acc_ms"] == MINUTE + 100


def test_a_press_is_still_two_round_trips():
    c, slug, ids = total()
    db = Counting(c.db)
    for action in ("start", "stop"):
        db.trips = 0
        status, body = asyncio.run(handle(db, "POST", f"{API}/trackers/{slug}/timers/{ids[1]}/{action}", None, OWNER, c.now, SITE, SITE))
        assert (status, db.trips) == (200, 2), (action, db.trips)
        assert body == c.ok("GET", f"/trackers/{slug}")
        c.advance(MINUTE)


def test_the_list_row_says_running_total_and_how_many_timers_run():
    c, slug, ids = total()
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    c.ok("POST", f"/trackers/{slug}/timers/{ids[1]}/start")
    c.advance(3 * DAY)
    assert c.ok("GET", "/trackers")["trackers"] == [{
        "slug": slug, "name": "Lifetime", "kind": TOTAL, "timer_count": 3, "running": 2,
        "open_day": None, "last_outcome": None, "saved_date": None,
    }]


def test_delete_wipes_a_running_total_and_per_user_isolation_holds():
    c, slug, ids = total()
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    other = c.as_user(OTHER)
    assert other.call("POST", f"/trackers/{slug}/timers/{ids[0]}/stop")[0] == 404
    assert other.call("POST", f"/trackers/{slug}/stop-all")[0] == 404
    assert c.tracker(slug)["timers"][0]["running_since_ms"] is not None
    assert c.ok("DELETE", f"/trackers/{slug}") is None
    for table in ("trackers", "timers", "open_days", "open_day_timers"):
        assert rows(c, table) == 0, table


def test_a_running_total_that_lost_its_rows_gets_them_back_on_the_next_press():
    # The Worker from before kinds knows only days: its Discard last day, or its close of a
    # day past its end, takes a tracker's open_days row away. A Running total without that row
    # shows every timer at zero and works again from the next press.
    c, slug, ids = total()
    c.ok("POST", f"/trackers/{slug}/timers/{ids[0]}/start")
    c.db.executescript("DELETE FROM open_days")
    assert rows(c, "open_day_timers") == 0
    t = c.tracker(slug)
    assert t["phase"] == "live" and all((x["acc_ms"], x["running_since_ms"]) == (0, None) for x in t["timers"])
    c.advance(MINUTE)
    c.ok("POST", f"/trackers/{slug}/start-all")
    c.advance(MINUTE)
    assert [elapsed(x, c.now) for x in c.tracker(slug)["timers"]] == [MINUTE] * 3


def test_the_rows_a_running_total_gets_are_never_made_for_a_daily_log():
    c = Client()
    slug = new(c, DAILY, "Workday")
    ids = c.timer_ids(slug)
    assert c.call("POST", f"/trackers/{slug}/timers/{ids[0]}/start")[1]["code"] == "no_day"
    assert c.call("POST", f"/trackers/{slug}/start-all")[1]["code"] == "no_day"
    assert c.call("POST", f"/trackers/{slug}/timers")[1]["code"] == "no_day"
    assert rows(c, "open_days") == rows(c, "open_day_timers") == 0


def test_a_daily_log_beside_a_running_total_still_closes_itself_at_its_end():
    c = Client()
    log, tot = new(c, DAILY, "Day"), new(c, TOTAL, "Lifetime")
    assert c.start_today(log)[0] == 200
    for slug in (log, tot):
        c.ok("POST", f"/trackers/{slug}/timers/{c.timer_ids(slug)[0]}/start")
    c.advance(DAY + HOUR)
    by_slug = {r["slug"]: r for r in c.ok("GET", "/trackers")["trackers"]}  # the list closes every ended day
    assert by_slug[log]["last_outcome"] == "saved" and by_slug[log]["open_day"] is None and by_slug[log]["running"] == 0
    assert by_slug[tot]["running"] == 1
    assert list(c.history(log)["days"][0]["values"].values())[0] == DAY
    assert c.history(tot)["days"] == []
    assert elapsed(c.tracker(tot)["timers"][0], c.now) == DAY + HOUR
    assert all(x["acc_ms"] == 0 and x["running_since_ms"] is None for x in c.tracker(log)["timers"])


# ── migration 0004: the kind of every tracker that already exists ────────────
#
# The migration reads the real clock to tell a day past its end from one still open, so the
# trackers below are placed around the real now.

NOW = int(time.time() * 1000)


def db_before_0004() -> SqliteD1:
    db = SqliteD1(sqlite3.connect(":memory:"))
    for migration in sorted(MIGRATIONS.glob("*.sql")):
        if migration.name < "0004":
            db.executescript(migration.read_text())
    return db


def migrate(db: SqliteD1) -> None:
    for migration in sorted(MIGRATIONS.glob("*.sql")):
        if migration.name >= "0004":
            db.executescript(migration.read_text())


class Seed:
    """Trackers as the Worker before kinds left them, written straight into the tables."""

    def __init__(self, db: SqliteD1):
        self.db = db
        self.users: dict[str, int] = {}

    def tracker(self, email: str, name: str, timers: int = 2, last_outcome: str | None = None) -> tuple[int, list[int]]:
        if email not in self.users:
            query(self.db, "INSERT INTO users (email, created_at_ms) VALUES (?, 0)", email)
            self.users[email] = query(self.db, "SELECT id FROM users WHERE email = ?", email)[0]["id"]
        slug = name.lower().replace(" ", "-")
        taken = {r["slug"] for r in query(self.db, "SELECT slug FROM trackers WHERE user_id = ?", self.users[email])}
        while slug in taken:
            slug += "-2"
        query(self.db, "INSERT INTO trackers (user_id, slug, name, last_outcome, created_at_ms) VALUES (?, ?, ?, ?, ?)",
              self.users[email], slug, name, last_outcome, NOW - 40 * DAY)
        tracker_id = query(self.db, "SELECT id FROM trackers WHERE user_id = ? AND slug = ?", self.users[email], slug)[0]["id"]
        for position in range(1, timers + 1):
            query(self.db, "INSERT INTO timers (tracker_id, position, name) VALUES (?, ?, ?)", tracker_id, position, f"T{position}")
        ids = [r["id"] for r in query(self.db, "SELECT id FROM timers WHERE tracker_id = ? ORDER BY position", tracker_id)]
        return tracker_id, ids

    def open_day(self, tracker_id: int, started: int, date: str, times: dict[int, tuple[int, int | None]]) -> None:
        """An open day that began at ``started``: {timer: (acc_ms, running_since_ms)}."""
        query(self.db, "INSERT INTO open_days (tracker_id, date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms) "
                       "VALUES (?, ?, ?, 'Pune (IST)', ?, ?, ?)", tracker_id, date, PUNE, started, started + DAY, started)
        for timer_id, (acc, since) in times.items():
            query(self.db, "INSERT INTO open_day_timers (timer_id, tracker_id, acc_ms, running_since_ms, changed_at_ms) VALUES (?, ?, ?, ?, ?)",
                  timer_id, tracker_id, acc, since, started)

    def saved_day(self, tracker_id: int, date: str, started: int, values: dict[int, int]) -> None:
        query(self.db, "INSERT INTO history_days (tracker_id, date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms, saved_at_ms) "
                       "VALUES (?, ?, ?, 'Pune (IST)', ?, ?, ?, ?)", tracker_id, date, PUNE, started, started + DAY, started, started + DAY)
        day_id = query(self.db, "SELECT id FROM history_days WHERE tracker_id = ? AND date = ?", tracker_id, date)[0]["id"]
        for timer_id, ms in values.items():
            query(self.db, "INSERT INTO history_values (day_id, timer_id, ms) VALUES (?, ?, ?)", day_id, timer_id, ms)


TABLES = ("users", "timers", "open_days", "open_day_timers", "history_days", "history_values")


def snapshot(db, tracker_id: int | None = None) -> dict[str, list[dict]]:
    """Every row of every table but trackers, or only one tracker's."""
    where = {
        "users": "", "timers": "WHERE tracker_id = ?", "open_days": "WHERE tracker_id = ?", "open_day_timers": "WHERE tracker_id = ?",
        "history_days": "WHERE tracker_id = ?", "history_values": "WHERE day_id IN (SELECT id FROM history_days WHERE tracker_id = ?)",
    }
    if tracker_id is None:
        return {table: query(db, f"SELECT * FROM {table} ORDER BY 1, 2") for table in TABLES}
    return {table: query(db, f"SELECT * FROM {table} {where[table]} ORDER BY 1, 2", *([tracker_id] if where[table] else [])) for table in TABLES}


def kinds(db) -> dict[str, str]:
    return {f"{r['email']}:{r['slug']}": r["kind"] for r in query(
        db, "SELECT u.email, tr.slug, tr.kind FROM trackers tr JOIN users u ON u.id = tr.user_id")}


def the_owners_trackers():
    """The owner's trackers as the migration may find them: Day in the middle of its day with a
    timer running; Reading with an open day (a timer running) and saved days; Guitar with saved
    days only; Empty, never started; Thesis, whose last day was discarded; and Stale, whose day
    ended two days ago with a timer running and no request since."""
    db = db_before_0004()
    seed = Seed(db)
    t = {}
    t["day"], day = seed.tracker(OWNER, "Day", 3)
    seed.open_day(t["day"], NOW - 5 * HOUR, "2026-12-01", {day[0]: (90 * MINUTE, None), day[1]: (10 * MINUTE, NOW - HOUR), day[2]: (0, None)})
    seed.saved_day(t["day"], "2026-11-30", NOW - 29 * HOUR, {day[0]: 4 * HOUR, day[1]: HOUR, day[2]: 0})
    t["reading"], reading = seed.tracker(OWNER, "Reading", 2, "saved")
    seed.open_day(t["reading"], NOW - 3 * HOUR, "2026-12-01", {reading[0]: (25 * MINUTE, NOW - 2 * HOUR), reading[1]: (40 * MINUTE, None)})
    seed.saved_day(t["reading"], "2026-11-28", NOW - 4 * DAY, {reading[0]: 30 * MINUTE, reading[1]: 0})
    seed.saved_day(t["reading"], "2026-11-29", NOW - 3 * DAY, {reading[0]: 50 * MINUTE, reading[1]: 20 * MINUTE})
    t["guitar"], guitar = seed.tracker(OWNER, "Guitar", 2, "saved")
    seed.saved_day(t["guitar"], "2026-11-20", NOW - 12 * DAY, {guitar[0]: 35 * MINUTE, guitar[1]: 5 * MINUTE})
    t["empty"], empty = seed.tracker(OWNER, "Empty", 1)
    t["thesis"], thesis = seed.tracker(OWNER, "Thesis", 2, "discarded")
    t["stale"], stale = seed.tracker(OWNER, "Stale", 2)
    seed.open_day(t["stale"], NOW - 3 * DAY, "2026-11-28", {stale[0]: (HOUR, NOW - 3 * DAY + 20 * HOUR), stale[1]: (15 * MINUTE, None)})
    ids = {"day": day, "reading": reading, "guitar": guitar, "empty": empty, "thesis": thesis, "stale": stale}
    return db, seed, t, ids


def test_migration_day_stays_a_daily_log_and_every_other_tracker_of_its_owner_becomes_a_running_total():
    db, seed, t, ids = the_owners_trackers()
    migrate(db)
    assert kinds(db) == {
        f"{OWNER}:day": DAILY, f"{OWNER}:reading": TOTAL, f"{OWNER}:guitar": TOTAL,
        f"{OWNER}:empty": TOTAL, f"{OWNER}:thesis": TOTAL, f"{OWNER}:stale": TOTAL,
    }


def test_migration_leaves_day_in_the_middle_of_its_day_exactly_as_it_was():
    db, seed, t, ids = the_owners_trackers()
    before = snapshot(db, t["day"])
    row = query(db, "SELECT user_id, slug, name, last_outcome, created_at_ms FROM trackers WHERE id = ?", t["day"])
    migrate(db)
    assert snapshot(db, t["day"]) == before
    assert query(db, "SELECT user_id, slug, name, last_outcome, created_at_ms FROM trackers WHERE id = ?", t["day"]) == row
    # and it goes on as a day: live now, its running timer running, closing itself at its end
    c = Client(db, now_ms=NOW)
    day = c.tracker("day")
    assert (day["kind"], day["phase"], day["open_day"]["day_end_ms"]) == (DAILY, "live", NOW + 19 * HOUR)
    assert [elapsed(x, c.now) for x in day["timers"]] == [90 * MINUTE, 70 * MINUTE, 0]
    c.advance(19 * HOUR)
    day = c.tracker("day")
    assert day["open_day"] is None and day["last_outcome"] == "saved" and all(x["acc_ms"] == 0 for x in day["timers"])
    saved = c.history("day")["days"]
    assert [d["date"] for d in saved] == ["2026-11-30", "2026-12-01"]
    assert saved[1]["values"] == {str(ids["day"][0]): 90 * MINUTE, str(ids["day"][1]): 10 * MINUTE + 20 * HOUR, str(ids["day"][2]): 0}
    assert c.start_today("day", "2026-11-16")[1]["code"] == "date_not_today"  # Start today is still its to press


def test_migration_turns_an_open_day_into_the_total_it_starts_from_with_its_timer_still_running():
    db, seed, t, ids = the_owners_trackers()
    before = snapshot(db, t["reading"])
    migrate(db)
    assert snapshot(db, t["reading"]) == before, "not one row of it is moved, changed or deleted"
    c = Client(db, now_ms=NOW)
    reading = c.tracker("reading")
    assert (reading["kind"], reading["phase"], reading["open_day"], reading["last_outcome"]) == (TOTAL, "live", None, None)
    assert reading["timers"] == [
        {"id": ids["reading"][0], "name": "T1", "acc_ms": 25 * MINUTE, "running_since_ms": NOW - 2 * HOUR},
        {"id": ids["reading"][1], "name": "T2", "acc_ms": 40 * MINUTE, "running_since_ms": None},
    ]
    # past what was its day's end: nothing closes, the timer has counted all of it
    c.advance(3 * DAY)
    reading = c.tracker("reading")
    assert elapsed(reading["timers"][0], c.now) == 25 * MINUTE + 2 * HOUR + 3 * DAY
    assert reading["timers"][1]["acc_ms"] == 40 * MINUTE
    assert c.ok("POST", "/trackers/reading/stop-all")["tracker"]["timers"][0]["acc_ms"] == 25 * MINUTE + 2 * HOUR + 3 * DAY
    # the days it saved before are all still there
    assert c.history("reading")["days"] == [
        {"date": "2026-11-28", "tz_label": "Pune (IST)", "values": {str(ids["reading"][0]): 30 * MINUTE, str(ids["reading"][1]): 0}},
        {"date": "2026-11-29", "tz_label": "Pune (IST)", "values": {str(ids["reading"][0]): 50 * MINUTE, str(ids["reading"][1]): 20 * MINUTE}},
    ]


def test_migration_starts_a_tracker_with_no_open_day_at_zero_and_keeps_its_saved_days():
    db, seed, t, ids = the_owners_trackers()
    before = {name: snapshot(db, t[name]) for name in ("guitar", "empty", "thesis")}
    migrate(db)
    c = Client(db, now_ms=NOW)
    for name in ("guitar", "empty", "thesis"):
        assert snapshot(db, t[name]) == before[name], name
        tracker = c.tracker(name)
        assert (tracker["kind"], tracker["phase"], tracker["open_day"], tracker["saved_day"], tracker["last_outcome"]) == (TOTAL, "live", None, None, None)
        assert all((x["acc_ms"], x["running_since_ms"]) == (0, None) for x in tracker["timers"]), name
        c.ok("POST", f"/trackers/{name}/timers/{ids[name][0]}/start")  # no Start today needed
    c.advance(2 * DAY)
    for name in ("guitar", "empty", "thesis"):
        assert elapsed(c.tracker(name)["timers"][0], c.now) == 2 * DAY, name
    assert c.history("guitar")["days"] == [
        {"date": "2026-11-20", "tz_label": "Pune (IST)", "values": {str(ids["guitar"][0]): 35 * MINUTE, str(ids["guitar"][1]): 5 * MINUTE}},
    ]
    assert c.history("empty")["days"] == c.history("thesis")["days"] == []


def test_migration_closes_a_day_already_past_its_end_as_the_worker_would_have():
    # Stale's day ended two days ago with T1 running since four hours before the end: on its
    # next request the Worker would have stopped T1 at the end and saved the day. The migration
    # does that, so the running total starts at zero and no hour past the end is counted.
    db, seed, t, ids = the_owners_trackers()
    migrate(db)
    assert query(db, "SELECT * FROM open_days WHERE tracker_id = ?", t["stale"]) == []
    assert query(db, "SELECT * FROM open_day_timers WHERE tracker_id = ?", t["stale"]) == []
    assert query(db, "SELECT date, day_start_ms, day_end_ms, started_at_ms, saved_at_ms FROM history_days WHERE tracker_id = ?", t["stale"]) == [
        {"date": "2026-11-28", "day_start_ms": NOW - 3 * DAY, "day_end_ms": NOW - 2 * DAY, "started_at_ms": NOW - 3 * DAY, "saved_at_ms": NOW - 2 * DAY},
    ]
    c = Client(db, now_ms=NOW)
    assert c.history("stale")["days"] == [
        {"date": "2026-11-28", "tz_label": "Pune (IST)", "values": {str(ids["stale"][0]): 5 * HOUR, str(ids["stale"][1]): 15 * MINUTE}},
    ]
    stale = c.tracker("stale")
    assert stale["kind"] == TOTAL and all((x["acc_ms"], x["running_since_ms"]) == (0, None) for x in stale["timers"])


def test_migration_loses_no_row():
    db, seed, t, ids = the_owners_trackers()
    before = snapshot(db)
    trackers = query(db, "SELECT id, user_id, slug, name, created_at_ms FROM trackers ORDER BY id")
    migrate(db)
    after = snapshot(db)
    assert query(db, "SELECT id, user_id, slug, name, created_at_ms FROM trackers ORDER BY id") == trackers
    assert after["users"] == before["users"] and after["timers"] == before["timers"]
    # every saved day and value is still there, and Stale's ended day joined them
    for table in ("history_days", "history_values"):
        assert all(row in after[table] for row in before[table]), table
    assert len(after["history_days"]) == len(before["history_days"]) + 1
    assert len(after["history_values"]) == len(before["history_values"]) + 2
    # every open day is still there but Stale's, which is in History now
    gone = [row for row in before["open_days"] if row not in after["open_days"]]
    assert [row["tracker_id"] for row in gone] == [t["stale"]]
    assert [row for row in before["open_day_timers"] if row not in after["open_day_timers"]] == [
        row for row in before["open_day_timers"] if row["tracker_id"] == t["stale"]]
    assert after["open_days"] == [row for row in before["open_days"] if row["tracker_id"] != t["stale"]]


def test_migration_changes_nothing_for_a_user_with_no_tracker_named_day():
    db, seed, t, ids = the_owners_trackers()
    workday, w = seed.tracker(OTHER, "Workday", 2, "saved")
    seed.open_day(workday, NOW - 2 * HOUR, "2026-12-01", {w[0]: (0, NOW - HOUR), w[1]: (0, None)})
    old, o = seed.tracker(OTHER, "My day", 1)  # not named Day
    seed.open_day(old, NOW - 2 * DAY, "2026-11-29", {o[0]: (0, NOW - 2 * DAY)})
    before = {tracker_id: snapshot(db, tracker_id) for tracker_id in (workday, old)}
    migrate(db)
    assert {k: v for k, v in kinds(db).items() if k.startswith(OTHER)} == {f"{OTHER}:workday": DAILY, f"{OTHER}:my-day": DAILY}
    for tracker_id in (workday, old):
        assert snapshot(db, tracker_id) == before[tracker_id]
    # their days go on as days: the one past its end closes on its next request, as before
    c = Client(db, email=OTHER, now_ms=NOW)
    assert c.tracker("workday")["phase"] == "live"
    assert c.tracker("my-day")["last_outcome"] == "saved"
    assert list(c.history("my-day")["days"][0]["values"].values()) == [DAY]


def test_migration_keeps_every_tracker_named_day_a_daily_log_when_there_are_several():
    db = db_before_0004()
    seed = Seed(db)
    for name in ("Day", "day", "DAY", "Days", "Day 2", "Workday"):
        seed.tracker(OWNER, name, 1)
    migrate(db)
    assert kinds(db) == {
        f"{OWNER}:day": DAILY, f"{OWNER}:day-2": DAILY, f"{OWNER}:day-2-2": DAILY,
        f"{OWNER}:days": TOTAL, f"{OWNER}:day-2-2-2": TOTAL, f"{OWNER}:workday": TOTAL,
    }
    assert [r["name"] for r in query(db, "SELECT name FROM trackers WHERE kind = 'daily_log' ORDER BY id")] == ["Day", "day", "DAY"]


def test_migration_on_an_empty_database_and_a_tracker_made_after_it():
    db = db_before_0004()
    migrate(db)
    assert kinds(db) == {}
    c = Client(db)
    assert c.tracker(c.new_tracker("Workday"))["kind"] == DAILY


def test_the_worker_from_before_kinds_still_reads_and_writes_the_migrated_tables():
    # Between the migration and the new Worker's deploy, and for as long as that deploy fails,
    # the old Worker runs on the new schema. Its statements name no kind: a tracker it creates
    # is a Daily log, which is how it treats every tracker.
    db, seed, t, ids = the_owners_trackers()
    migrate(db)
    query(db, "INSERT INTO trackers (user_id, slug, name, created_at_ms) VALUES (?, 'made-by-the-old-worker', 'Late', ?)", seed.users[OWNER], NOW)
    assert query(db, "SELECT kind FROM trackers WHERE slug = 'made-by-the-old-worker'") == [{"kind": DAILY}]
    assert query(db, "SELECT id, user_id, slug, name, last_outcome FROM trackers WHERE user_id = ? AND slug = 'day'", seed.users[OWNER])[0]["name"] == "Day"
