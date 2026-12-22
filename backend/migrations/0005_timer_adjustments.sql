-- The signed-in owner can add time to one timer, or take time off it, by hand. The amount is
-- applied to the timer's own stored time (open_day_timers.acc_ms for an open day or a Running
-- total, history_values.ms for a saved day), so everything that reads those times shows the
-- adjusted value with no change of its own.
--
-- This table is the list of those adjustments, kept so each can be shown and undone. A row is
-- deleted when its adjustment is undone, or when the time it changed is thrown away (the timer
-- is cleared or removed, the day is discarded, the tracker is deleted).
--
-- Additive: one new table and its two indexes (and, for AUTOINCREMENT, SQLite's own
-- sqlite_sequence bookkeeping table if the database has none yet). No existing table, column
-- or row is touched, so the Worker deployed before this migration keeps working against it (it
-- never reads the table). Dropping the table loses the list and the undo, not the adjusted
-- times.
--
--   day_date,          which day the adjustment belongs to: the date and started_at_ms of the
--   day_started_at_ms  tracker's row in open_days (an open day, or a Running total's holder
--                      row), both of which a day keeps in history_days once it is saved. A
--                      tracker has one open day and one saved day per date, so these name one
--                      day at most, open or saved.
--   delta_ms           the amount, a whole number of minutes: above zero adds, below takes off.
--   undoing            0 at rest. Set to 1 only inside the transaction that undoes the row, to
--                      mark it as claimed by that request; the same transaction deletes it.
--
-- AUTOINCREMENT: an id is never given twice, so an Undo sent from a page that still lists an
-- adjustment already undone can never reach a newer one.
CREATE TABLE timer_adjustments (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  tracker_id        INTEGER NOT NULL REFERENCES trackers(id) ON DELETE CASCADE,
  timer_id          INTEGER NOT NULL REFERENCES timers(id) ON DELETE CASCADE,
  day_date          TEXT    NOT NULL,
  day_started_at_ms INTEGER NOT NULL,
  delta_ms          INTEGER NOT NULL CHECK (delta_ms <> 0),
  created_at_ms     INTEGER NOT NULL,
  undoing           INTEGER NOT NULL DEFAULT 0 CHECK (undoing IN (0, 1))
);
CREATE INDEX timer_adjustments_by_day ON timer_adjustments (tracker_id, day_date, day_started_at_ms);
CREATE INDEX timer_adjustments_by_timer ON timer_adjustments (timer_id);
