# 003. The signed-in owner adds time to one timer, or takes time off it, by hand

- **Status:** Accepted
- **Date:** 2026-12-22
- **Milestone:** none (the repository has no milestones)
- **Tickets:** none (the repository has no issues)
- **Record:** parent record of this feature

## Context

A timer's time could only come from pressing Start and Stop. When a timer was left running by
mistake, or the wrong one was pressed, the only way to put it right was to edit the database
by hand. That happened twice on the live site: on 2026-12-20, on the Day tracker, one hour was
taken off "bath" and one hour added to "timepass"; on 2026-12-21 fifteen minutes were added to
"washroom" and fifteen taken off "sleep".

The owner asked for the app to do this itself, in these words:

> acha this manual manipulation of timers naa, please tell that time track needs to support this feature. naturally for a signed in user only.

To the reading that this might be moving time from one timer to another, the owner said:

> no it isnt moving, i can just add or subtract time from a particular timer. tell me since i have forgotten, does the code enforce any 24h sum total constraint? ideally it shouldn't, unless i dont know something else satisfies, but yeah go ahead.

Asked whether one adjustment should have a largest size, the owner said:

> yes cap it.

Three things about the existing app shaped the build:

- A timer's time lives in two places. For a Daily log's open day, and for a Running total,
  it is `open_day_timers.acc_ms` plus the run in progress (`running_since_ms`), and a running
  timer's tick writes nothing: its time is computed from the clock. For a day already saved to
  History it is one number, `history_values.ms`.
- Every write is SQL in `store.py`, and a D1 batch is one transaction in which no statement
  can branch on what an earlier one read. Each timer write therefore carries its own guard in
  its `WHERE` clause.
- Every route answers 401 before it is matched when the request carries no identity from
  Cloudflare Access (`api.handle`), and refuses a change sent from another site.

### Does anything cap a day at 24 hours?

No. This was checked by reading the code, before and after tracker kinds were added (ADR 002):

- `DAY_MS` (24 hours) is only the length of an open day's window: when it closes.
- Nothing sums a day's timers against a limit. **Start all** runs every timer at once, so a
  day of 15 timers can already save 360 hours with no adjustment at all.
- Charts add a day's timers up (`sumOf`), fit the scale to whatever comes (`hoursToFit`) and
  take medians; none of them assumes a bound.
- One timer above 24 hours could not happen in a Daily log before this record, only because a
  day lasts 24 hours and a timer cannot run twice at once. No code relied on it: a Running
  total's timer already passes 24 hours, and its card shows `72:00:00`.

So this record adds no such cap, and nothing breaks without one.

## Options considered

**How an adjustment is stored**

1. Change the stored time itself, and keep a list of the adjustments beside it.
2. Leave the stored time alone and add the adjustments up at every read.
3. Change the stored time and keep no list.

**What happens when an amount would take a timer below zero**

1. Refuse the whole adjustment.
2. Clamp: take the timer to zero and drop the rest.

**Which times can be adjusted**

1. Only the open day.
2. The open day and every day saved to History.
3. Those, and the days a Running total saved before it became one.

**A running timer**

1. Refuse until it is stopped.
2. Apply the amount and leave it running.
3. Stop it, then apply.

## Decision

On a tracker's page the signed-in owner picks one timer, chooses **Add** or **Subtract**,
types hours and minutes, sees the timer's time before and after, and presses **Apply**. Two
corrections are two adjustments: nothing moves time between timers.

- **Signed in only.** The control is drawn only by the tracker page, which is behind sign-in;
  the signed-out page (ten browser-only timers) has no such control and gains nothing. The two
  new routes sit under the app's own `/time-track/api` and are refused without the owner's
  Access identity by the same check every other owner-only write passes (401 before routing,
  403 from another site, 404 for anyone else's tracker). Nothing changes in Access or
  Cloudflare.
- **Stored directly, with a list.** The amount goes straight into `open_day_timers.acc_ms` or
  `history_values.ms`, so the cards, the day's close, History, Charts and the previous 7-day
  median all show the adjusted time with no change of their own. A new table,
  `timer_adjustments`, lists each adjustment so it can be shown and undone.
- **Below zero: refuse.** An adjustment that would take a timer below zero is refused whole
  (409 `below_zero`) and changes nothing. The page says so before sending (Apply is off, with
  the reason) and the server refuses it too. Undo obeys the same rule.
- **No cap on a timer or a day**, as found above.
- **One adjustment is at most 999 h 59 m, in whole minutes.** This is the owner's decision
  ("yes cap it."), not a default. It bounds a single entry, so a slip of the hand cannot add
  a million hours; a timer's own time stays unbounded, and several adjustments add up.
- **Tracker kinds.** A Running total has no days: the amount goes on a timer's total, and the
  request names no day. A Daily log names the day by its date: its open day, or a day saved
  to History. The days a Running total saved before it became one are **read-only**: they
  are not offered on the page and the API refuses them (409 `no_days`).

Three points are defaults chosen while building. The owner has not ruled on them and can
redirect any:

1. **Past days too.** A Daily log's saved days can be adjusted as well as its open day, and
   Charts and the previous 7-day median draw a saved day as adjusted.
2. **A running timer can be adjusted.** The amount applies to its counted time and it keeps
   running.
3. **A list with Undo.** Under the form, the chosen day's adjustments are listed (timer,
   amount, when), each with an Undo that takes its amount back out.

### How one adjustment is applied

`POST /trackers/<slug>/timers/<id>/adjust` with `delta_ms` and, for a Daily log, `date`.
`DELETE /trackers/<slug>/adjustments/<id>` undoes one. Each is **one D1 batch, one
transaction**, which also holds the reads the reply is built from:

- The row for the list is inserted first and the time is changed second, both under the same
  guard: the tracker is the caller's, the timer has a time on that day, the day can still take
  it, and the time plus the amount is not below zero. The insert does not touch the time, so
  both statements read the same state: both act or neither does. Whether it happened is read
  from the table's highest id before and after, inside the batch.
- Start, Stop, Clear, the day's close and other adjustments are whole statements or whole
  batches of their own, so none can land between those two statements. There is no step where
  a value is read by the Worker and written back later.
- A running timer's current run is folded into its counted time and the run restarts at that
  instant (`acc_ms = acc_ms + run so far + amount`, `running_since_ms = now`), so the stored
  time never goes negative and a later Stop counts from the adjustment on.
- The batch closes an ended day first, as every read does, and a Daily log's day is named by
  date. An adjustment sent just as the day ends therefore lands on that same day, by then in
  History, and never on the next one.
- Undo marks the row (`undoing = 1`) under the same guard, changes the time where a marked
  row says so, then deletes the marked row, all in that one transaction. Two devices undoing
  one adjustment undo it once.

An adjustment belongs to a day by that day's date and start time, which an open day carries
into History when it is saved. Whatever throws a time away drops its adjustments in the same
batch: **Clear**, **Clear all**, **Remove**, **Discard last day**, and deleting the tracker.

### The migration

`backend/migrations/0005_timer_adjustments.sql` creates the table `timer_adjustments` and two
indexes (SQLite also creates its own `sqlite_sequence` bookkeeping table for the
never-reused ids, if the database has none). It touches no existing table, column or row.
CI applies it before the Worker is deployed; the Worker of the previous release never reads
the table, so it keeps working if the second step fails. It is reversible by dropping the
table, which loses the list and the Undo of adjustments already made, not the adjusted times.

## Rejected options and why

Each was rejected by the implementer while building; the owner has not ruled on them and can
reopen any.

- **Adding the adjustments up at every read.** Every reader of a time would need the sum: the
  cards, the day's close, History, each chart and the median. One reader missed is a wrong
  number shown with no error. Storing the result means there is one number, the one already
  read everywhere.
- **No list.** Then a wrong adjustment could only be corrected by guessing its opposite, and
  nothing would show that a day's times were changed by hand.
- **Clamping at zero.** It records an amount the owner did not type: asking for an hour off a
  timer with twenty minutes would take twenty. The typed hour was most likely aimed at
  another timer or another day, and a silent partial change hides that. It also leaves Undo
  with two possible meanings.
- **Only the open day.** Both corrections made by hand so far were noticed after the fact; a
  day that has closed is the likely case, not the rare one.
- **Adjusting the days a Running total saved before it became one.** Those days are a record
  of an earlier arrangement, shown apart on its Charts page; a Running total names no day
  anywhere else, and offering a day picker only for them would add a second way of working to
  a kind that has none.
- **Refusing or stopping a running timer.** Stopping changes more than was asked, and
  refusing makes the owner stop a timer that should be running in order to correct it.
- **A moving action (take from one timer, give to another).** The owner's words: "no it isnt
  moving".

## Consequences

- A timer on a Daily log can now read more than 24 hours, and a day's total can be anything.
  Cards and charts already draw that; a card was checked with `1000:00:00` at phone width.
- A saved day's values are no longer only what the timers counted. The list of adjustments is
  the record of what was changed; an adjustment that was undone leaves no trace.
- The tracker page's answer carries the latest 20 adjustments of the open day or the Running
  total, so a Running total that never resets does not grow every poll. Older ones stay in
  the table, and a Daily log's are all listed once its day is saved; a Running total's older
  ones cannot be undone from the page.
- Clearing a timer forgets its adjustments, since the time they changed is gone.
- Undo is refused when later changes have left the timer with less than the adjustment
  added; the page gives the reason.
- Not built here: moving time between timers in one action, bulk edits, any change for
  signed-out visitors, and any change to how Charts look.

## Evidence

- `backend/test/test_adjust.py`: the signed-out refusal of both routes with nothing written,
  the cross-site and other-user refusals, add and subtract, the below-zero refusal on an open
  day, a saved day and an undo, a running timer that keeps running, saved days through
  `/history`, a day that ends under an adjustment, each tracker kind including a Running
  total's read-only older days, the amount's bounds, a day's total and a timer above 24 hours,
  what Clear, Clear all, Remove, Discard and deleting the tracker do to the list, two devices
  at once, the number of database round trips, and the migration over a seeded database.
- `frontend/lib/lib.test.ts`: the amount fields, the before and after preview, the days and
  timers offered for each kind, and Charts with the previous 7-day median over adjusted days.
- `frontend/views.test.mjs`, in a real browser at desktop and phone widths: no control on the
  signed-out page; on a signed-in tracker a past day adjusted and its Charts readouts and
  previous 7-day median before and after, the open day, the below-zero refusal from the page
  and from the server, Undo, a running timer, a Running total, and a signed-out write turned
  away; and the form keeping its chosen day and timer, a reply that never came, and saved days
  that did not load.
- The migration applied with `wrangler d1 migrations apply --local` to a D1 seeded with
  synthetic trackers; quoted in the pull request that added this record.
