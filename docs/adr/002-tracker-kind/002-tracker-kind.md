# 002. Every tracker has a kind, Daily log or Running total, chosen when it is created

- **Status:** Accepted
- **Date:** 2026-12-22
- **Milestone:** none (the repository has no milestones)
- **Tickets:** none (the repository has no issues)
- **Record:** parent record of this feature

## Context

Until now every tracker followed one rule. **Start today** opens a day; the day lasts 24 hours
from its start; at its end every running timer stops, the day is saved into History and onto
the Charts page, and the timers go back to zero. The server does the closing on the first
request after the end (`close_ended_days` in `backend/time_track/store.py`, which runs in
every read).

The owner asked for that rule to hold only for trackers labelled for it, in these words:

> acha do one thing, because for the "open day" case , not everytimer should be having to follow this. only a timer labelled a specific way, like "record of day" or think of some better label. and this labelling should be one of the several provisions at the time of creating a tracker. So first code needs to exist for this. and then make "Day" named tracker have this label, so that Day's functionality remains unchanged. once this much is done, the label should naturally show up in some highlighted smart UI way on both : timer chart and timer tracker views. also in the listing view where several trackers are listed, even there through some pill-based UI way the label should be shown. label is essentially a value from an allowed list of dropdowns.

Asked afterwards, the owner settled these points:

- "timer" in the first sentence meant tracker.
- A tracker without the label has no 24-hour day. To the reading that its timers keep adding
  up with no Start today, no automatic close and no reset, the owner said "Exactly!! Correct!!".
- The two values are **Daily log** (the behaviour above) and **Running total** (no day).
- The label is "Fixed for now" once the tracker exists.
- "Only the "Day" one becomes the daily log labelled tracker".

Three things about the existing app shaped the build:

- The deploy applies migrations and then deploys the Worker, as two steps
  (`.github/workflows/ci.yml`). If the second step fails, the Worker of the previous release
  serves requests against the migrated database until someone redeploys.
- A timer's time lives in `open_day_timers` (counted milliseconds, plus the instant it has
  been running since). Those rows hang off the tracker's row in `open_days`, and every timer
  write is one SQL statement guarded by "the tracker has an open day that has not ended".
- All the app's SQL is in `store.py`, and a request is two database round trips: one batch of
  writes, one batch of reads.

## Options considered

**How a Running total keeps its times**

1. In the tables an open day already uses, with the day rules switched off by kind. *(chosen)*
2. A second pair of tables for Running totals.
3. A day that never ends: an `open_days` row whose end is set to the far future.

**Which existing trackers become a Running total**

1. Every tracker not named "Day" becomes a Running total, for every user. *(chosen)*
2. The same, but only for users who have a tracker named "Day"; everyone else's trackers all
   stay Daily logs.
3. One tracker named "Day" in the whole database stays a Daily log; with more than one or
   none the migration stops.

**What a converted tracker's open day becomes**

1. A day still inside its 24 hours is carried over as it stands: its times are the tracker's
   starting totals and a running timer keeps running. A day already past its end is closed
   into History first, as the Worker would have done. *(chosen)*
2. Every open day is closed into History and every Running total starts at zero.
3. Every open day is carried over, ended or not.

**What the Charts page shows for a Running total**

1. One card of totals, a row per timer with a bar, and below it any days the tracker saved
   while it still had days, under their own heading. *(chosen)*
2. The same day graphs as a Daily log, which would stay empty or stop growing.
3. No Charts page.

**The kind a new tracker gets when nothing is chosen**

1. Daily log. *(chosen)*
2. Running total.
3. No default: the form refuses until one is picked.

## Decision

**The kind.** `trackers.kind` is `daily_log` or `running_total`, shown as "Daily log" and
"Running total". The column is `NOT NULL DEFAULT 'daily_log'` with a `CHECK` on the two
values. `POST /trackers` takes `kind`; a value outside the list is refused with 422
`kind_invalid` and nothing is created; a request with no `kind` creates a Daily log. The list
lives in `backend/time_track/rules.py` and `frontend/lib/kinds.ts`.

**Fixed after creation.** No page has a control that changes it and no route changes it: a
method the tracker's path does not support, `PATCH` among them, answers 405, and a `kind` sent
to any route but `POST /trackers` is ignored.

**Daily log** is the behaviour from before this record, unchanged.

**Running total.** Its timers start, stop, clear, relaunch, get added, renamed and removed at
any time. It has no Start today, no day, no end, nothing saved and nothing reset:

- `start-today` and `discard-day` answer 409 `no_days`.
- `close_ended_days` acts on Daily logs only, so no read, write or list request closes it.
- Stop counts all the time since Start, however long ago that was.
- Clear and Clear all stay, as the only way a total goes back to zero, and only when pressed.

Its times are kept in `open_day_timers` under one `open_days` row per tracker. For a Running
total that row is only a holder: its date, zone and end are never read. The row and a row per
timer are created when first needed by `ensure_total_statements`, which goes in front of every
timer write in the same batch and does nothing for a Daily log or when the rows exist. The API
never shows the holder: a Running total answers `phase: "live"`, `open_day: null`,
`saved_day: null`, `last_outcome: null`.

**Migration `0004_tracker_kind.sql`.** One file, additive:

1. Adds the column; every existing tracker is a Daily log at that instant.
2. Every tracker, of every user, whose name is not "Day" becomes a Running total. The name is
   compared with surrounding spaces and letter case set aside, so "day" and " Day " count as
   "Day". This is the owner's rule, "Only the "Day" one becomes the daily log labelled tracker".
   If several trackers are named "Day", they all stay Daily logs. If none is, every existing
   tracker becomes a Running total.
3. For trackers that just became a Running total, an open day already past its end is closed
   into History exactly as the Worker closes one (a running timer counts up to the day's end
   and no further), so that old time is not carried into the total. Days still inside their
   24 hours are not touched.

Nothing is deleted except the `open_days` rows of step 3, after their values are in History.
No History row is changed.

**Showing it.** A pill with an icon and the kind's name: beside the tracker's name on the
tracker page, beside the title of its Charts page, and on every row of the Trackers list. A
Daily log's pill is solid accent and a Running total's is an accent outline, so the two differ
in shape of icon, words and weight, not in colour alone. The New tracker form has a Kind
dropdown, opening on Daily log, with a line on each kind and a line saying the kind is fixed.

**Charts for a Running total.** The Charts page shows one card: the sum of every timer, then a
row per timer with its total, a "Running" tag while it runs, and a bar comparing it with the
largest. It reads the same live values as the tracker page. Days the tracker saved while it
still had days stay readable below, under "Saved days from before it was a Running total",
tagged "Before the change", with the same graphs and controls as a Daily log. This is a
default the owner can change.

**Signed out.** The browser-only demo is unchanged. Its ten timers already add up with no day,
there is no tracker for a kind to belong to, and a kind there would be a label on something
that cannot be created, listed or charted.

## Rejected options and why

The first below was ruled out by the owner's rule. Each of the others was weighed and rejected
by the implementer while building; the owner has not ruled on them and can reopen any.

- **Convert only for users who have a "Day" tracker.** The owner's rule is that only the "Day"
  one is a Daily log. It makes no exception for a user who has none.
- **A second pair of tables.** Every timer statement, the read of a tracker and the list
  would each need a second form, and the migration would have to move live values between
  tables. Moving them is where a running timer's time could be lost.
- **A day that never ends.** The Worker of the previous release would still close such a day
  only if its end had passed, so this looks safe, but the row's date would occupy a date in
  History's one-day-per-date rule for ever, and the API would have to hide a date, a zone and
  an end that mean nothing. Reading the kind says what is meant.
- **Stop the migration when "Day" is not unique.** A migration that fails stops the whole
  deploy; the rule above has an answer for each case instead.
- **Close every open day at migration.** A timer running at that moment would be stopped and
  its time moved into a day, which is the opposite of "keeps adding up".
- **Carry over days already past their end.** Those hours belong to a day that had ended;
  the Worker would have saved them on the next request, so the migration does the same.
- **Day graphs, or no Charts page, for a Running total.** The first shows an empty page for a
  tracker that has hours in it; the second hides days it saved earlier.
- **Running total as the form's default, or no default.** Daily log is what every tracker was
  until now, and a client that sends no kind (an open tab from before the release) keeps
  getting what it got.

## Consequences

- A Daily log behaves as every tracker did before. The tests written for that behaviour pass
  unchanged, apart from one that builds a database from migration files: it now applies 0004 as
  well, and names its trackers "Day" so that they stay Daily logs.
- At the release, a tracker named "Day" keeps its day, its running timers and its History.
  Every other tracker, of every user, becomes a Running total: one with a day open keeps those
  times as its starting totals and a running timer keeps running; one with no day open starts
  at zero; all of them keep their saved days, readable on the Charts page under the "before"
  heading.
- The kind of a tracker cannot be changed. A wrong choice means creating another tracker.
  Changing it later needs its own decision about what happens to an open day and to History.
- **Putting back a tracker the migration converted wrongly** takes a follow-up migration that
  sets its `kind` back to `daily_log`. Its saved days stay throughout. The times added
  meanwhile sit in its holder row, which the Daily log rules then treat as an open day, under
  the holder's date and with the holder's end: the end of the day that was carried over, or 24
  hours after the holder was made. Before that end the tracker shows an open day with those
  times. Once it has passed, the next request closes it and saves the times as one day, with a
  timer still running counted only up to that end. So what can be lost is a running timer's
  time past the end, and all the times added meanwhile if the holder's date is already a saved
  day, because the holder is then dropped without being saved. A follow-up migration that must
  keep those has to stop the timers and copy the times out of `open_day_timers` first.
- A Running total's timers never stop by themselves. One left running for a month reads a
  month.
- A timer removed from a Running total keeps its saved days, if it has any, and is marked with
  the date of the removal: the browser sends its local calendar date, the server refuses one
  that is malformed or is not today in any time zone, and uses the UTC date when none is sent.
  The Charts page uses that date only as a flag and a label ("Removed" and the date); the
  timer's graph ends at its last saved day, whatever the date is. A Daily log marks a removed
  timer with its open day's date, and its graph ends the same way.
- **If the Worker deploy fails after the migration.** The previous Worker never reads `kind`
  and its statements still fit the tables, so the app keeps working and behaves as before the
  release for every tracker, including the ones marked Running total: their open days close
  at their end and are saved. Nothing is lost; when the new Worker arrives those trackers are
  Running totals, at zero if their day closed meanwhile, with that day in their saved days.
  Trackers created meanwhile are Daily logs.
- **Between the Worker deploy and the frontend deploy**, and in a tab left open across the
  release, the old pages show a Running total as "no day open" with a Start today that the
  API refuses. A reload fixes it.
- **Rollback.** Redeploy the previous Worker and frontend; the column is ignored, so that
  alone brings the old behaviour back for every tracker, and the column can then be dropped
  with `ALTER TABLE trackers DROP COLUMN kind` (tried on a local D1: it succeeds and no row is
  lost). Rolled back before any Running total has been used, nothing is lost: the open days
  the migration carried over are ordinary open days again and close at their own end. Rolled
  back after Running totals have been in use, their totals do not survive as totals. The old
  Worker reads each holder row as an open day that began when the holder was made: once 24
  hours have passed since then it saves the total as one day under the holder's date, counts a
  running timer only up to that 24th hour, and, if the tracker already has a saved day on
  that date, drops the holder without saving it. So a rollback after use should first copy
  the totals out of `open_day_timers`. The days closed by step 3 of the migration stay in
  History either way, which is where the old Worker would have put them.
- The migration reads the clock once, to tell an ended day from a live one. The statements
  after it act on what that one wrote, so a day ending while the migration runs is treated the
  same way by all of them.

## Evidence

- `backend/test/test_kinds.py`: creation with each kind and with invalid values, that no
  route changes a kind, a Running total across every route and up to 400 days, the date a
  removed timer is marked with, and the migration over a seeded database (Day mid-day, a
  tracker with an open day and History, History only, empty, a discarded day, a day past its
  end, a user with no "Day", no "Day" at all, several "Day"s, a converted tracker put back, an
  empty database, and the previous Worker's statements on the migrated tables).
- `frontend/lib/lib.test.ts` and `frontend/views.test.mjs`: the kinds list, the views of each
  kind, the form's dropdown, the pill in the three places, a Running total left for three days
  in a real browser, its Charts page when the totals cannot be read or the tracker is gone, and
  the delete warning of each kind.
- The migration applied with `wrangler d1 migrations apply --local` to a D1 seeded with
  synthetic trackers, and the previous release's test suite run against the migrated schema;
  both are quoted in the pull request that added this record.
