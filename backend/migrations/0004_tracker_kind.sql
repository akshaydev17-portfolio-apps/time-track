-- Every tracker now has a kind, chosen when it is created and fixed from then on:
--
--   daily_log      what every tracker was until now: Start today opens a day of 24 hours that
--                  closes itself, saves to History and puts the timers back at zero.
--   running_total  no day: its timers keep adding up until they are cleared by hand. Nothing
--                  ever closes, saves or resets it.
--
-- Additive: one new column, and no table, column or row of any other kind is removed, so the
-- Worker deployed before this migration keeps working against it (it never reads the column,
-- and a tracker it creates gets the default, daily_log, which is how it treats every tracker).
--
-- Which existing tracker gets which kind, per user:
--
--   * A user who has a tracker named "Day" (in any letter case): every tracker of theirs with
--     that name stays a daily_log, however many there are, and every other tracker of theirs
--     becomes a running_total.
--   * A user with no tracker named "Day": nothing of theirs changes; every tracker stays a
--     daily_log. With no "Day" to tell the one daily log from the rest, converting them all
--     would be a guess, and a tracker's kind cannot be changed afterwards.
--
-- A running_total keeps its timers' times where an open day keeps them (open_days and
-- open_day_timers), so nothing is moved: the open day of a tracker that becomes one simply
-- stops being a day, its times are the totals it starts from, and a timer running in it keeps
-- running with all its time. The new Worker makes those rows for a running_total that has
-- none, the first time a timer in it is pressed. Saved days in History are not touched and
-- stay readable on the Charts page.
ALTER TABLE trackers ADD COLUMN kind TEXT NOT NULL DEFAULT 'daily_log' CHECK (kind IN ('daily_log', 'running_total'));

UPDATE trackers SET kind = 'running_total'
 WHERE lower(name) <> 'day'
   AND user_id IN (SELECT user_id FROM trackers WHERE lower(name) = 'day');

-- A day already past its end has closed and saved itself, even though no request has come to
-- say so yet (the Worker closes it on the tracker's next request, which a running_total never
-- gets a close from again). So each such day of a tracker that is now a running_total is
-- closed here exactly as the Worker would have closed it (store.close_ended_days): every
-- running timer stops at the day's end, the day goes into History, and the tracker starts its
-- running total from zero. Only a day still inside its 24 hours carries over as the total.
--
-- Only the first statement reads the clock. The three after it act on the days that statement
-- saved (an open day with a History day of the same tracker, date and start), so a day whose
-- end falls between two statements is never deleted without having been saved.
INSERT INTO history_days (tracker_id, date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms, saved_at_ms)
SELECT d.tracker_id, d.date, d.tz, d.tz_label, d.day_start_ms, d.day_end_ms, d.started_at_ms, d.day_end_ms
  FROM open_days d
  JOIN trackers tr ON tr.id = d.tracker_id AND tr.kind = 'running_total'
 WHERE d.day_end_ms <= CAST(strftime('%s', 'now') AS INTEGER) * 1000
   AND NOT EXISTS (SELECT 1 FROM history_days h WHERE h.tracker_id = d.tracker_id AND h.date = d.date);

INSERT INTO history_values (day_id, timer_id, ms)
SELECT h.id, o.timer_id,
       o.acc_ms + CASE WHEN o.running_since_ms IS NULL THEN 0
                       ELSE MAX(0, d.day_end_ms - o.running_since_ms) END
  FROM open_days d
  JOIN trackers tr ON tr.id = d.tracker_id AND tr.kind = 'running_total'
  JOIN open_day_timers o ON o.tracker_id = d.tracker_id
  JOIN history_days h ON h.tracker_id = d.tracker_id AND h.date = d.date AND h.started_at_ms = d.started_at_ms
  JOIN timers t ON t.id = o.timer_id AND t.removed_on IS NULL;

UPDATE trackers SET last_outcome = 'saved'
 WHERE kind = 'running_total'
   AND id IN (SELECT d.tracker_id FROM open_days d
                JOIN history_days h ON h.tracker_id = d.tracker_id AND h.date = d.date AND h.started_at_ms = d.started_at_ms);

DELETE FROM open_days
 WHERE tracker_id IN (SELECT id FROM trackers WHERE kind = 'running_total')
   AND EXISTS (SELECT 1 FROM history_days h
                WHERE h.tracker_id = open_days.tracker_id AND h.date = open_days.date AND h.started_at_ms = open_days.started_at_ms);
