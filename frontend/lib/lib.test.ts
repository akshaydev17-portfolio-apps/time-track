import { test } from 'node:test';
import assert from 'node:assert/strict';
import { dateLabel, dateOf, dayNumber, displayPieces, dur, median, timeParts, untilLabel } from './format.ts';
import { clockTime, dayStamp, localDate, momentLabel, zoneLabel, zoneMidnight } from './zones.ts';
import { cardClock, cardMode, dayPanel, deleteWarning, listPill, runningTotals, settled, totalPanel, trackerView } from './views.ts';
import { DEFAULT_KIND, KINDS, isTotal, kindInfo, parseKind } from './kinds.ts';
import { charts, hoursToFit, last7DayMedian, last7Note, last7Tip, medianNote, rangeDays, toggleAll, toggleOne } from './charts.ts';
import { freshDemo, parseDemo } from './demo.ts';
import { applyTimers } from './timers.ts';
import { SAMPLE_DAYS, SAMPLE_LAST7 } from './sample.ts';
import { slugOf } from './paths.ts';
import { better, sampleOf } from './clock.ts';
import { ApiError } from './api.ts';
import { LOADING, changeFailed, changed, dismissed, pollFailed, polled, pressed, reachedEnd } from './load.ts';
import {
  MAX_ADJUST_MS, adjustDays, amountLabel, belowZeroNote, clockLabel, doneNote, parseAmount, previewOf, targetOf,
} from './adjust.ts';
import type { HistoryResponse, Timer, Tracker } from './types.ts';

const PUNE = 'Asia/Kolkata';
/** Wording with its no-break spaces read as plain ones. */
const plain = <T,>(v: T): T => JSON.parse(JSON.stringify(v).replace(/\u00a0/g, ' '));
const dayPanelPlain: typeof dayPanel = (...a) => plain(dayPanel(...a));
const listPillPlain: typeof listPill = (...a) => plain(listPill(...a));
const at = (iso: string, offset = '+05:30') => Date.parse(`${iso}${offset}`);
const H = 3600000;
const M = 60000;

// ── format ───────────────────────────────────────────────────────────────────

test('display keeps tenths and dims leading zeros like the reference card', () => {
  assert.deepEqual(timeParts(((1 * 60 + 48) * 60 + 12) * 1000 + 300), { main: '01:48:12', tenths: 3 });
  assert.deepEqual(displayPieces(0), { dim: '00:00:00', rest: '', tenths: '.0', zero: true });
  assert.deepEqual(displayPieces(38 * M + 5100), { dim: '00:', rest: '38:05', tenths: '.1', zero: false });
  assert.deepEqual(displayPieces(4200), { dim: '00:00:0', rest: '4', tenths: '.2', zero: false });
  assert.deepEqual(displayPieces(41 * H + 46 * M + 44600), { dim: '', rest: '41:46:44', tenths: '.6', zero: false });
});

test('durations, countdown and median', () => {
  assert.equal(dur(65), '1 h 05 m');
  assert.equal(dur(38), '38 m');
  assert.equal(untilLabel(at('2026-11-16T00:00'), at('2026-11-15T14:14')), '9 h 46 m');
  assert.equal(untilLabel(1000, 999), '1 m');
  assert.equal(median([]), null);
  assert.equal(median([3, 1, 2]), 2);
  assert.equal(median([4, 1, 3, 2]), 2.5);
});

test('date labels read like the board', () => {
  assert.equal(dateLabel('2026-11-15'), 'Sun 15 Nov');
  assert.equal(dateLabel('2026-11-13', true), 'Fri 13 Nov 2026');
});

// ── zones: the Start today stamp ─────────────────────────────────────────────

test('day stamp: Pune date, its midnights and label', () => {
  const s = dayStamp(at('2026-11-15T14:14'), PUNE);
  assert.equal(s.date, '2026-11-15');
  assert.equal(s.day_start_ms, at('2026-11-15T00:00'));
  assert.equal(s.day_end_ms, at('2026-11-16T00:00'));
  assert.equal(s.tz_label, 'Kolkata (IST)');
  assert.equal(zoneLabel('Asia/Calcutta', at('2026-11-15T14:14')), 'Kolkata (IST)');
  assert.equal(clockTime(at('2026-11-15T09:02'), PUNE), '9:02 am');
  assert.equal(momentLabel(at('2026-11-16T23:59'), PUNE), '11:59 pm Mon 16 Nov');
});

test('day stamp: the date is local, Auckland is a day ahead of San Francisco', () => {
  const now = Date.parse('2026-11-15T20:00:00Z');
  assert.equal(localDate(now, 'Pacific/Auckland'), '2026-11-16');
  assert.equal(localDate(now, 'America/Los_Angeles'), '2026-11-15');
  assert.match(zoneLabel('America/Los_Angeles', now), /^Los Angeles \(PST\)$/);
  assert.match(zoneLabel('Pacific/Auckland', now), /^Auckland \(NZDT\)$/);
});

test('day stamp across DST: 23 h and 25 h days, and a skipped midnight', () => {
  const spring = dayStamp(Date.parse('2027-03-28T12:00:00Z'), 'Europe/London');
  assert.equal(spring.day_end_ms - spring.day_start_ms, 23 * H);
  const fall = dayStamp(Date.parse('2026-10-25T12:00:00Z'), 'Europe/London');
  assert.equal(fall.day_end_ms - fall.day_start_ms, 25 * H);
  // Santiago skips 00:00 on 2026-09-06: the day starts when the clock jumps to 01:00
  const start = zoneMidnight('2026-09-06', 'America/Santiago');
  assert.equal(localDate(start, 'America/Santiago'), '2026-09-06');
  assert.equal(localDate(start - 1, 'America/Santiago'), '2026-09-05');
});

// ── views: the board's states and wording ────────────────────────────────────

const timer = (id: number, name: string, acc = 0, since: number | null = null): Timer => ({ id, name, acc_ms: acc, running_since_ms: since });
/** An open day as the server answers it: 24 hours from its start. */
const day = (date: string, started: string) => {
  const start = at(`${date}T${started}`);
  return { date, tz: PUNE, tz_label: 'Pune (IST)', day_start_ms: start, day_end_ms: start + 24 * H, started_at_ms: start };
};
const tracker = (over: Partial<Tracker>): Tracker => ({
  slug: 'x', name: 'X', last_outcome: null, phase: null, open_day: null, saved_day: null, timers: [timer(1, 'Writing')], adjustments: [], ...over,
});
const NOW = at('2026-11-15T14:14');

test('view 4: brand-new and after discard', () => {
  const fresh = tracker({});
  assert.equal(trackerView(fresh, NOW), 'v4');
  assert.equal(cardMode('v4'), 'grey');
  const p = dayPanelPlain(fresh, NOW);
  assert.equal(p.pill.text, 'New tracker · not started yet');
  assert.equal(p.start.why, 'Opens a day of 24 hours from now, every timer at zero.');
  assert.deepEqual([p.start.on, p.save.on, p.discard.on], [true, false, false]);
  assert.equal(dayPanelPlain(tracker({ last_outcome: 'discarded' }), NOW).explain, 'The last day was discarded. Press Start today to begin a new day.');
});

test('view 7: the open day shows its end, 24 hours after its start, and saves itself then', () => {
  const t = tracker({ phase: 'live', open_day: day('2026-11-15', '09:02'), timers: [timer(1, 'Deep work', 0, NOW - M), timer(2, 'Email')] });
  assert.equal(trackerView(t, NOW), 'v7');
  assert.equal(cardMode('v7'), 'live');
  const p = dayPanelPlain(t, NOW);
  assert.equal(p.pill.tone, 'live');
  assert.equal(p.pill.text, 'Open day · Sun 15 Nov 2026 · 9:02 am to 9:02 am Mon 16 Nov · Pune (IST) · 1 running');
  assert.equal(p.explain, 'Times are kept on the server as they run, so every device shows the same. At 9:02 am Mon 16 Nov, 24 hours after it started, every timer stops, the day saves itself to History and the Charts page, and the timers go back to zero.');
  assert.equal(p.start.why, 'Opens the next day once this one ends, in 18 h 48 m.');
  assert.equal(p.save.why, 'Saves itself at 9:02 am Mon 16 Nov, in 18 h 48 m.');
  assert.equal(p.discard.why, 'Deletes this day for good.');
  assert.deepEqual([p.start.on, p.save.on, p.discard.on], [false, false, true]);
});

test('view 7: a day opened at 11:59 pm is still open after midnight, until 11:59 pm the next day', () => {
  const t = tracker({ phase: 'live', open_day: day('2026-11-15', '23:59') });
  const p = dayPanelPlain(t, at('2026-11-16T00:30'));
  assert.equal(p.pill.text, 'Open day · Sun 15 Nov 2026 · 11:59 pm to 11:59 pm Mon 16 Nov · Pune (IST)');
  assert.equal(p.save.why, 'Saves itself at 11:59 pm Mon 16 Nov, in 23 h 29 m.');
  assert.equal(trackerView(t, at('2026-11-16T23:58')), 'v7');
});

test('at the end: the day shows saved, every timer at zero, without waiting for the server', () => {
  const open = day('2026-11-15', '23:59');
  const t = tracker({ phase: 'live', open_day: open, timers: [timer(1, 'Deep work', 0, open.day_end_ms - H), timer(2, 'Email', 20 * M)] });
  assert.equal(settled(t, open.day_end_ms - 1), t);
  const s = settled(t, open.day_end_ms);
  assert.deepEqual(s, {
    ...t, phase: null, open_day: null, last_outcome: 'saved', saved_day: { ...open, saved_at_ms: open.day_end_ms },
    timers: [timer(1, 'Deep work'), timer(2, 'Email')],
  });
  assert.equal(trackerView(t, open.day_end_ms), 'v10');
  const p = dayPanelPlain(t, open.day_end_ms + 5 * H);
  assert.equal(p.pill.text, 'Saved · Sun 15 Nov 2026');
  assert.equal(p.explain, 'Ended at 11:59 pm Mon 16 Nov and saved to History and the Charts page. Every timer is back at zero: press Start today to begin the next day.');
  assert.deepEqual([p.start.on, p.save.on, p.discard.on], [true, false, false]);
  // a card never reads past the end, even before the page re-renders
  let now = open.day_end_ms + 700;
  assert.equal(cardClock(t, () => now)(), open.day_end_ms);
  now = open.day_end_ms - 700;
  assert.equal(cardClock(t, () => now)(), now);
  assert.equal(cardClock(s, () => now)(), now);
});

test('view 10: a day the server already saved', () => {
  const t = tracker({ last_outcome: 'saved', saved_day: { ...day('2026-11-14', '18:30'), saved_at_ms: NOW } });
  assert.equal(trackerView(t, NOW), 'v10');
  assert.equal(dayPanelPlain(t, NOW).pill.text, 'Saved · Sat 14 Nov 2026');
});

test('Trackers list pills', () => {
  const base = { slug: 'x', name: 'X', timer_count: 3, last_outcome: null, saved_date: null, open_day: null } as const;
  const open = { date: '2026-11-15', tz: PUNE, day_end_ms: at('2026-11-16T09:02'), running: 2 };
  assert.deepEqual(listPillPlain({ ...base, open_day: open }, NOW), { tone: 'live', text: 'Open day · until 9:02 am Mon 16 Nov · 2 running' });
  assert.deepEqual(listPillPlain({ ...base, open_day: { ...open, running: 0 } }, NOW), { tone: 'ok', text: 'Open day · until 9:02 am Mon 16 Nov' });
  assert.deepEqual(listPillPlain({ ...base, open_day: open }, open.day_end_ms), { tone: 'ok', text: 'Saved · Sun 15 Nov' });
  assert.deepEqual(listPillPlain({ ...base, last_outcome: 'saved', saved_date: '2026-11-14' }, NOW), { tone: 'ok', text: 'Saved · Sat 14 Nov' });
  assert.deepEqual(listPillPlain(base, NOW), { tone: '', text: 'New · not started yet' });
  assert.deepEqual(listPillPlain({ ...base, last_outcome: 'discarded' }, NOW), { tone: '', text: 'No open day' });
});

// ── kinds: Daily log and Running total ───────────────────────────────────────

test('kinds: the two a tracker may be, as every page names them', () => {
  assert.deepEqual(KINDS.map((k) => [k.value, k.label]), [['daily_log', 'Daily log'], ['running_total', 'Running total']]);
  assert.equal(DEFAULT_KIND, 'daily_log');
  assert.equal(kindInfo('running_total').label, 'Running total');
  assert.equal(kindInfo('daily_log').label, 'Daily log');
  assert.equal(kindInfo(undefined).label, 'Daily log', 'an answer with no kind is a Daily log, what every tracker was');
  assert.equal(parseKind('running_total'), 'running_total');
  assert.equal(parseKind('daily_log'), 'daily_log');
  for (const other of ['', 'Running total', 'weekly', null, undefined]) assert.equal(parseKind(other), 'daily_log');
  assert.equal(isTotal({ kind: 'running_total' }), true);
  assert.equal(isTotal({ kind: 'daily_log' }), false);
  assert.equal(isTotal({}), false);
});

test('a Daily log reads exactly as a tracker did before kinds', () => {
  const open = day('2026-11-15', '09:02');
  for (const t of [tracker({}), tracker({ last_outcome: 'discarded' }), tracker({ phase: 'live', open_day: open }),
    tracker({ last_outcome: 'saved', saved_day: { ...day('2026-11-14', '18:30'), saved_at_ms: NOW } })]) {
    const daily = { ...t, kind: 'daily_log' as const };
    assert.equal(trackerView(daily, NOW), trackerView(t, NOW));
    assert.deepEqual(dayPanel(daily, NOW), dayPanel(t, NOW));
    assert.deepEqual(settled(daily, open.day_end_ms), { ...settled(t, open.day_end_ms), kind: 'daily_log' });
  }
});

test('a Running total has one view: live, with no day, whatever the clock reads', () => {
  const t = tracker({ kind: 'running_total', phase: 'live', timers: [timer(1, 'Reading', 2 * H, NOW - M), timer(2, '', 30 * M)] });
  for (const now of [NOW, NOW + 24 * H, NOW + 400 * 24 * H]) {
    assert.equal(trackerView(t, now), 'total');
    assert.equal(settled(t, now), t, 'nothing closes or resets it');
    assert.equal(cardClock(t, () => now)(), now, 'its cards read the clock, with no end to stop at');
  }
  assert.equal(cardMode('total'), 'live');
  const p = totalPanel(t);
  assert.deepEqual(p.pill, { tone: 'live', text: 'Running total · 1 running' });
  assert.equal(p.explain, 'These timers keep adding up, on the server, so every device shows the same. There is no Start today and no 24-hour day: nothing stops, saves or resets them for you. Clear a timer to start its total again.');
  assert.deepEqual(totalPanel(tracker({ kind: 'running_total', phase: 'live' })).pill, { tone: 'ok', text: 'Running total · nothing running' });
  // even were it handed a day past its end, it would not be settled into a saved one
  const withDay = { ...t, open_day: day('2026-11-10', '09:00') };
  assert.equal(settled(withDay, NOW), withDay);
  assert.equal(trackerView(withDay, NOW), 'total');
});

test('Trackers list pills: a Running total says how many timers run, never a day', () => {
  const base = { slug: 'x', name: 'X', kind: 'running_total', timer_count: 3, running: 0, last_outcome: null, saved_date: null, open_day: null } as const;
  assert.deepEqual(listPill(base, NOW), { tone: '', text: 'Nothing running' });
  assert.deepEqual(listPill({ ...base, running: 2 }, NOW), { tone: 'live', text: '2 running' });
  assert.deepEqual(listPill({ ...base, running: 1, saved_date: '2026-11-14' }, NOW), { tone: 'live', text: '1 running' }, 'the days it saved before are not its state');
  // a Daily log's row is as it was
  assert.deepEqual(listPillPlain({ ...base, kind: 'daily_log' }, NOW), { tone: '', text: 'New · not started yet' });
});

test('deleting a tracker: the warning names what its kind loses', () => {
  const base = { slug: 'reading', name: 'Reading', timer_count: 3, running: 0, last_outcome: null, saved_date: null, open_day: null } as const;
  assert.equal(deleteWarning({ ...base, kind: 'daily_log' }), 'Reading and every day in it are deleted for good.');
  assert.equal(deleteWarning({ ...base, kind: 'running_total' }), 'Reading and the totals its timers have added up to are deleted for good, with any days it saved before.');
});

test('running totals: each timer\'s time now, its share of the largest, and the sum', () => {
  const ts = [timer(1, 'Reading', 2 * H), timer(2, '', 30 * M, NOW - 30 * M), timer(3, 'Idle')];
  assert.deepEqual(runningTotals(ts, NOW), {
    sum: 3 * H,
    rows: [
      { id: 1, title: 'Reading', ms: 2 * H, running: false, share: 1 },
      { id: 2, title: 'Timer 2', ms: H, running: true, share: 0.5 },
      { id: 3, title: 'Idle', ms: 0, running: false, share: 0 },
    ],
  });
  assert.equal(runningTotals(ts, NOW + 3 * H).rows[1].share, 1, 'a running timer overtakes as it counts');
  assert.deepEqual(runningTotals([timer(1, '')], NOW), { sum: 0, rows: [{ id: 1, title: 'Timer 1', ms: 0, running: false, share: 0 }] });
});

// ── charts ───────────────────────────────────────────────────────────────────

const history: HistoryResponse = {
  now_ms: NOW, name: 'Workday', slug: 'workday',
  timers: [{ id: 1, name: 'Deep work', number: 1, removed_on: null }, { id: 2, name: '', number: 2, removed_on: null }, { id: 9, name: 'Standups', number: null, removed_on: '2026-11-03' }],
  days: [
    { date: '2026-11-10', tz_label: 'Pune (IST)', values: { '1': 120 * M, '2': 0, '9': 15 * M } },
    { date: '2026-11-14', tz_label: 'Pune (IST)', values: { '1': 60 * M, '2': 30 * M } },
  ],
  adjustments: [],
};

test('charts: the axis runs from the first saved day to the last; 30 / 90 never start before it', () => {
  const all = rangeDays(history, 'all');
  assert.equal(all.end - all.start + 1, 5); // 10 Nov .. 14 Nov
  assert.deepEqual(rangeDays(history, 30), all);
  const c = charts(history, 30)!;
  assert.equal(c.from, 'Tue 10 Nov');
  assert.equal(c.to, 'Sat 14 Nov');
  // every graph has one point per axis date, so they line up
  for (const g of [c.total, ...c.timers]) assert.equal(g.points.length, 5);
  assert.equal(charts({ ...history, days: [] }, 30), null);
});

test('charts: a saved zero is drawn as 0 and counts; a date with no saved day draws nothing', () => {
  const [deep, two] = charts(history, 'all')!.timers;
  assert.deepEqual(deep.points, [120, null, null, null, 60]);
  assert.equal(deep.median, 90);
  assert.equal(two.title, 'Timer 2');
  assert.deepEqual(two.points, [0, null, null, null, 30]);
  assert.equal(two.median, 15); // the saved zero counts
  assert.equal(two.tips[0], 'Tue 10 Nov · 0 m');
  assert.equal(two.tips[1], 'Wed 11 Nov · not saved');
});

test('charts: a timer added later is drawn as 0 before it existed, and its median counts only its own days', () => {
  // four timers since 1 Nov, the fifth added 10 Nov (the owner's example)
  const days = Array.from({ length: 14 }, (_, i) => {
    const date = `2026-11-${String(i + 1).padStart(2, '0')}`;
    const values: Record<string, number> = { '1': 60 * M, '2': 30 * M, '3': 0, '4': 10 * M };
    if (i + 1 >= 10) values['5'] = 45 * M;
    return { date, tz_label: 'Pune (IST)', values };
  });
  const timers = [1, 2, 3, 4, 5].map((id) => ({ id, name: `T${id}`, number: id, removed_on: null }));
  const c = charts({ now_ms: NOW, name: 'Day', slug: 'day', timers, days }, 'all')!;
  const fifth = c.timers[4];
  assert.equal(c.from, 'Sun 1 Nov');
  assert.deepEqual(fifth.points, [0, 0, 0, 0, 0, 0, 0, 0, 0, 45, 45, 45, 45, 45]);
  assert.equal(fifth.tips[0], 'Sun 1 Nov · 0 m');
  assert.equal(fifth.median, 45);
  assert.equal(fifth.saved, 5);
});

test('charts: the Total graph leads with the sum of every saved value, median over saved days', () => {
  const c = charts(history, 'all')!;
  assert.equal(c.total.timer, null);
  assert.equal(c.total.title, 'Total · every timer');
  assert.deepEqual(c.total.points, [135, null, null, null, 90]); // 120 + 0 + 15 (a removed timer's saved day counts), 60 + 30
  assert.equal(c.total.median, 112.5);
  assert.equal(c.total.saved, 2);
  assert.equal(c.total.tips[0], 'Tue 10 Nov · 2 h 15 m');
});

test('charts: a removed timer draws nothing after its last saved day', () => {
  const removed = charts(history, 'all')!.timers[2];
  assert.deepEqual(removed.points, [15, null, null, null, null]);
  assert.equal(removed.tips[4], 'Sat 14 Nov · removed');
  assert.equal(removed.saved, 1);
  assert.equal(medianNote(2, 30), 'a day, over 2 saved days in the last 30 days');
  assert.equal(medianNote(0, 'all'), 'No saved days in all saved days');
});

// ── the last 7 day median line ───────────────────────────────────────────────

/** The rule this line had before 2026-12-23: the 7 days before a date, the date left out. */
const dayLeftOut = (values: Map<number, number>, day: number): number | null =>
  median([1, 2, 3, 4, 5, 6, 7].flatMap((back) => (values.has(day - back) ? [values.get(day - back)!] : [])));

test('last 7 day median: a date and the 6 days before it; the day 7 back is left out', () => {
  // days 1..9 hold 10, 20, ..., 90
  const values = new Map(Array.from({ length: 9 }, (_, i) => [i + 1, (i + 1) * 10]));
  // 1st: itself = 10. 2nd: 10, 20 → 15. 8th: days 2..8 = 20..80 → 50; day 1 is 7 days back and
  // stays out (with it the median of 10..80 would be 45). 9th: days 3..9 = 30..90 → 60
  assert.deepEqual(last7DayMedian(values, [1, 2, 8, 9]), [10, 15, 50, 60]);
});

test('last 7 day median: the day itself is counted, so the window is d - 6 to d and not d - 7 to d - 1', () => {
  // days 15..22 hold 0, 10, 20, 30, 40, 50, 60, 200
  const values = new Map([[15, 0], [16, 10], [17, 20], [18, 30], [19, 40], [20, 50], [21, 60], [22, 200]]);
  // the 22nd counts 22, 21, 20, 19, 18, 17, 16 = 200, 60, 50, 40, 30, 20, 10 → 40
  const [on22] = last7DayMedian(values, [22]);
  assert.equal(on22, 40);
  // the window that left the day out read 15..21 = 0, 10, 20, 30, 40, 50, 60 → 30
  assert.equal(dayLeftOut(values, 22), 30);
  assert.notEqual(on22, dayLeftOut(values, 22));
});

test('last 7 day median: a first saved day has a point, its own value', () => {
  assert.deepEqual(last7DayMedian(new Map([[5, 42]]), [4, 5, 6]), [null, 42, null]);
  // and so does the first saved day after a break longer than the window
  assert.deepEqual(last7DayMedian(new Map([[1, 10], [20, 70]]), [1, 20]), [10, 70]);
});

test('last 7 day median: an unsaved day is not counted, nor drawn', () => {
  // saved: 1st=10, 2nd=30, 4th=50, 5th=7 (the 3rd was not saved)
  const values = new Map([[1, 10], [2, 30], [4, 50], [5, 7]]);
  // 2nd: 10, 30 → 20; 4th: 10, 30, 50 → 30; 5th: 10, 30, 50, 7 → (10 + 30) / 2
  assert.deepEqual(last7DayMedian(values, [1, 2, 3, 4, 5]), [10, 20, null, 30, 20]);
});

test('last 7 day median: an even number of days averages the middle two; one day is its own median', () => {
  const values = new Map([[1, 10], [2, 20], [3, 40], [4, 100], [5, 0]]);
  // 4th: 10, 20, 40, 100 → (20 + 40) / 2; 5th: 0, 10, 20, 40, 100 → 20
  assert.deepEqual(last7DayMedian(values, [1, 4, 5]), [10, 30, 20]);
});

test('last 7 day median: the window reaches before the range start', () => {
  const values = new Map([[1, 60], [3, 120], [5, 30], [10, 90]]);
  // axis starts on the 10th: its window is days 4..10 = 30 and 90; the 3rd is 7 days back
  assert.deepEqual(last7DayMedian(values, [10]), [60]);
});

test('last 7 day median: the charts line on a 30 day view reads the saved days before the view starts', () => {
  // saved every 2nd day from 1 Nov to 5 Dec: 18 days, 10 + n minutes on the nth
  const days: HistoryResponse['days'] = [];
  for (let n = 0; n < 18; n++) {
    const date = dateOf(dayNumber('2026-11-01') + 2 * n);
    days.push({ date, tz_label: 'Pune (IST)', values: { '1': (10 + n) * M } });
  }
  const h: HistoryResponse = { now_ms: NOW, name: 'Day', slug: 'day', kind: 'daily_log', timers: [{ id: 1, name: 'T', number: 1, removed_on: null }], days, adjustments: [] };
  // last saved day: 1 Nov + 34 = 5 Dec; the 30 day view starts 6 Nov, which is not a saved day; its first saved day is 7 Nov (n = 3)
  const c = charts(h, 30)!;
  const first = c.timers[0].points.findIndex((v) => v !== null);
  assert.equal(c.timers[0].points[first], 13); // n = 3, 7 Nov
  // 7 Nov counts 1..7 Nov: saved days 1, 3, 5, 7 Nov = 10, 11, 12, 13 → 11.5, three of them before the view starts
  assert.equal(c.timers[0].last7[first], 11.5);
  assert.equal(c.timers[0].last7.length, 30);
  // on a date with no saved day nothing is drawn
  assert.equal(c.timers[0].last7[first - 1], null);
  // the total reads the same days here
  assert.equal(c.total.last7[first], 11.5);
});

test('last 7 day median: a timer added mid-history counts only the days it existed, a removed timer stops drawing', () => {
  // timer 1 since the 1st; timer 2 added on the 4th; timer 3 removed after the 5th
  const days = [1, 2, 3, 4, 5, 6, 7].map((d) => ({
    date: `2026-11-0${d}`, tz_label: 'Pune (IST)',
    values: { '1': 10 * d * M, ...(d >= 4 ? { '2': 5 * M * (d - 3) } : {}), ...(d <= 5 ? { '3': 30 * M } : {}) } as Record<string, number>,
  }));
  const timers = [
    { id: 1, name: 'A', number: 1, removed_on: null },
    { id: 2, name: 'B', number: 2, removed_on: null },
    { id: 3, name: 'C', number: null, removed_on: '2026-11-06' },
  ];
  const c = charts({ now_ms: NOW, name: 'Day', slug: 'day', kind: 'daily_log', timers, days, adjustments: [] }, 'all')!;
  // A: 10, 20, ..., 70; its first day is its own value
  assert.deepEqual(c.timers[0].last7, [10, 15, 20, 25, 30, 35, 40]);
  // B: drawn as 0 on the 1st..3rd, but those days do not count and have no line; the 4th, its
  // first day, is its own 5; the 5th counts 5, 10; the 6th 5, 10, 15; the 7th 5, 10, 15, 20
  assert.deepEqual(c.timers[1].points, [0, 0, 0, 5, 10, 15, 20]);
  assert.deepEqual(c.timers[1].last7, [null, null, null, 5, 7.5, 10, 12.5]);
  // C: 30 on the 1st..5th, nothing after
  assert.deepEqual(c.timers[2].last7, [30, 30, 30, 30, 30, null, null]);
  // Total: the sums 40, 50, 60, 75, 90, 75, 90 (the removed timer's days count while saved)
  assert.deepEqual(c.total.points, [40, 50, 60, 75, 90, 75, 90]);
  // 2nd: 40, 50 → 45; 4th: 40, 50, 60, 75 → 55; 6th: 40, 50, 60, 75, 75, 90 → 67.5; 7th: all seven → 75
  assert.deepEqual(c.total.last7, [40, 45, 50, 55, 60, 67.5, 75]);
});

test('last 7 day median: every date, timer, Total, tracker kind and range keeps the d - 6 to d window', () => {
  // 100 dates from 1 Aug 2026 with every 9th left unsaved. "Steady" runs throughout; "Late" is
  // added on the 20th date; "Gone" is removed after the 60th. Made-up minutes.
  const day0 = dayNumber('2026-08-01');
  const savedOn = (n: number) => n % 9 !== 4;
  const minutes: Record<string, (n: number) => number | undefined> = {
    '1': (n) => (n * 37) % 91,
    '2': (n) => (n >= 19 ? (n * 53) % 67 : undefined),
    '3': (n) => (n <= 59 ? (n * 29) % 43 : undefined),
  };
  const days: HistoryResponse['days'] = [];
  for (let n = 0; n < 100; n++) {
    if (!savedOn(n)) continue;
    const values: Record<string, number> = {};
    for (const [id, of] of Object.entries(minutes)) if (of(n) !== undefined) values[id] = of(n)! * M;
    days.push({ date: dateOf(day0 + n), tz_label: 'Pune (IST)', values });
  }
  const timers = [
    { id: 1, name: 'Steady', number: 1, removed_on: null },
    { id: 2, name: 'Late', number: 2, removed_on: null },
    { id: 3, name: 'Gone', number: null, removed_on: dateOf(day0 + 60) },
  ];
  // the rule, worked out here without the app's function: a graph's counted minutes by date index
  const countedBy: Record<string, (n: number) => number | undefined> = {
    ...Object.fromEntries(Object.entries(minutes).map(([id, of]) => [id, (n: number) => (n >= 0 && savedOn(n) ? of(n) : undefined)])),
    total: (n) => (n >= 0 && n < 100 && savedOn(n) ? Object.values(minutes).reduce((sum, of) => sum + (of(n) ?? 0), 0) : undefined),
  };
  const middle = (nums: number[]) => {
    const s = [...nums].sort((a, b) => a - b);
    return s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2;
  };
  const windowOf = (key: string, n: number, backs: number[]) => backs.flatMap((back) => countedBy[key](n - back) ?? []);
  const last = 99; // 99 % 9 = 0, a saved date
  let points = 0;
  let moved = 0;
  for (const kind of ['daily_log', 'running_total'] as const) {
    for (const range of [30, 90, 'all'] as const) {
      const c = charts({ now_ms: NOW, name: 'T', slug: 't', kind, timers, days, adjustments: [] }, range)!;
      const start = range === 'all' ? 0 : last - range + 1;
      const graphs = [c.total, ...c.timers];
      assert.deepEqual(graphs.map((g) => g.key), ['total', '1', '2', '3']);
      for (const g of graphs) {
        assert.equal(g.last7.length, last - start + 1);
        g.last7.forEach((got, i) => {
          const n = start + i;
          const where = `${kind} ${String(range)} ${g.title} date ${n}`;
          if (countedBy[g.key](n) === undefined) return assert.equal(got, null, where);
          assert.equal(got, middle(windowOf(g.key, n, [0, 1, 2, 3, 4, 5, 6])), where);
          points++;
          const before = windowOf(g.key, n, [1, 2, 3, 4, 5, 6, 7]);
          if (!before.length || middle(before) !== got) moved++;
        });
      }
      const at = (n: number) => n - start;
      // first days: each graph's first counted date has a point, its own value
      if (range === 'all') {
        assert.equal(c.total.last7[at(0)], 0 + 0); // Steady 0, Gone 0
        assert.equal(c.timers[0].last7[at(0)], 0);
      }
      if (start <= 19) {
        assert.equal(c.timers[1].last7[at(18)], null); // drawn as 0, not counted
        assert.equal(c.timers[1].points[at(18)], 0);
        assert.equal(c.timers[1].last7[at(19)], (19 * 53) % 67); // Late's first day
      }
      // removal: Gone's last saved day counts its own week; nothing after it
      if (start <= 59) {
        assert.equal(c.timers[2].last7[at(59)], middle([53, 54, 55, 56, 57, 59].map((n) => (n * 29) % 43))); // 58 is unsaved
        assert.equal(c.timers[2].last7[at(60)], null);
        assert.equal(c.timers[2].last7[at(last)], null);
      }
      // the last date of every view, by hand: Steady on 93..99 with 94 unsaved
      assert.equal(c.timers[0].last7[at(last)], middle([93, 95, 96, 97, 98, 99].map((n) => (n * 37) % 91)));
    }
  }
  assert.equal(points > 1000, true, `${points} points compared`);
  assert.equal(moved > points / 2, true, `${moved} of ${points} points differ from the window that left the day out`);
});

test('last 7 day median: a removed timer with no saved day in view has no line, and its card says why', () => {
  // "Old" was saved on 1 Sep only and then removed; "Kept" is saved again on 1..3 Dec
  const days = [
    { date: '2026-09-01', tz_label: 'Pune (IST)', values: { '1': 20 * M, '2': 45 * M } },
    ...['2026-12-01', '2026-12-02', '2026-12-03'].map((date) => ({ date, tz_label: 'Pune (IST)', values: { '1': 30 * M } })),
  ];
  const timers = [{ id: 1, name: 'Kept', number: 1, removed_on: null }, { id: 2, name: 'Old', number: null, removed_on: '2026-09-02' }];
  const h: HistoryResponse = { now_ms: NOW, name: 'Day', slug: 'day', kind: 'daily_log', timers, days, adjustments: [] };
  const month = charts(h, 30)!;
  assert.equal(month.timers[1].last7.every((v) => v === null), true);
  assert.equal(last7Note(month.timers[1].last7), 'Last 7 day median: nothing to draw, no saved day in view');
  assert.equal(last7Note(month.timers[0].last7), 'Last 7 day median');
  // on All its one saved day is in view and has its point
  const all = charts(h, 'all')!;
  assert.equal(all.timers[1].last7[0], 45);
  assert.equal(last7Note(all.timers[1].last7), 'Last 7 day median');
  assert.equal(last7Note(all.total.last7), 'Last 7 day median');
});

test('last 7 day median: the demo sample days feed the same function by day index', () => {
  assert.equal(SAMPLE_LAST7.length, SAMPLE_DAYS.length);
  SAMPLE_DAYS.forEach((sample, t) => {
    sample.forEach((own, i) => {
      if (own === null) return assert.equal(SAMPLE_LAST7[t][i], null);
      const window = sample.slice(Math.max(0, i - 6), i + 1).filter((x): x is number => x !== null);
      assert.equal(SAMPLE_LAST7[t][i], median(window));
    });
  });
});

test('last 7 day median: the scale grows to hold a line that stands above every point shown', () => {
  // a 30 day view whose days run 20 to 50 minutes fits in 1 hour
  assert.equal(hoursToFit([20, null, 50, 35]), 1);
  assert.equal(hoursToFit([60]), 1);
  assert.equal(hoursToFit([61]), 2);
  assert.equal(hoursToFit([null, null]), 1);
  // the days before the view ran to 150 minutes, so the line starts at 150: 3 hours hold it
  assert.equal(hoursToFit([20, null, 50, 35, 150, null, 95, 40]), 3);
});

test('last 7 day median: the readout line gives the value as a day is written, and nothing where the line has no point', () => {
  assert.equal(last7Tip(38), 'Last 7 day median · 38 m');
  assert.equal(last7Tip(0), 'Last 7 day median · 0 m');
  // a half minute rounds as a day's own value does
  assert.equal(last7Tip(180.5), 'Last 7 day median · 3 h 01 m');
  assert.equal(last7Tip(null), null);
  // a day past the end of the line
  assert.equal(last7Tip(undefined), null);
});

test('the global toggle: all on turns all off, anything else turns all on', () => {
  const keys = ['total', '1', '2'];
  assert.deepEqual([...toggleAll(keys, new Set())], keys);
  assert.deepEqual([...toggleAll(keys, new Set(['1']))], keys);
  assert.deepEqual([...toggleAll(keys, new Set(keys))], []);
  assert.deepEqual([...toggleAll(keys, new Set([...keys, 'gone']))], []);
  // one chart's own toggle stays free after that
  assert.deepEqual([...toggleOne('1', new Set(keys))], ['total', '2']);
  assert.deepEqual([...toggleOne('1', new Set())], ['1']);
});

// ── the public demo ──────────────────────────────────────────────────────────

test('demo: Start all only zeros, Relaunch only stopped with time, Clear all waits', () => {
  let ts = freshDemo();
  ts = applyTimers(ts, { kind: 'start', id: 1 }, 0);
  ts = applyTimers(ts, { kind: 'stop', id: 1 }, 5000);
  ts = applyTimers(ts, { kind: 'start-all' }, 6000);
  assert.equal(ts[0].running_since_ms, null);
  assert.equal(ts[0].acc_ms, 5000);
  assert.ok(ts.slice(1).every((t) => t.running_since_ms === 6000));
  assert.deepEqual(applyTimers(ts, { kind: 'clear-all' }, 7000), ts);
  ts = applyTimers(ts, { kind: 'stop-all' }, 7000);
  ts = applyTimers(ts, { kind: 'clear', id: 2 }, 7000);
  ts = applyTimers(ts, { kind: 'relaunch' }, 8000);
  assert.equal(ts[0].running_since_ms, 8000);
  assert.equal(ts[1].running_since_ms, null);
  ts = applyTimers(ts, { kind: 'rename', id: 3, name: 'Reading' }, 0);
  assert.equal(ts[2].name, 'Reading');
  assert.ok(applyTimers(ts, { kind: 'delete-names' }, 0).every((t) => t.name === ''));
  assert.deepEqual(parseDemo(JSON.stringify(ts)), ts);
  assert.deepEqual(parseDemo('nope'), freshDemo());
});

test('sample data is fixed: ten timers, thirty days', () => {
  assert.equal(SAMPLE_DAYS.length, 10);
  assert.ok(SAMPLE_DAYS.every((row) => row.length === 30));
  // the board's seeded generator: the same numbers on every load
  assert.deepEqual(SAMPLE_DAYS[0].slice(0, 6), [81, 149, 92, 141, 90, 120]);
  assert.equal(SAMPLE_DAYS.flat().filter((v) => v === null).length, 51);
});

// ── what a tracker page knows, answer by answer ──────────────────────────────

const OFFLINE = new TypeError('Failed to fetch');
const GONE = new ApiError(404, 'No such tracker.');
const SIGNED_OUT = new ApiError(401, 'Not signed in.', '', true);

test('load: the first answer ends loading; a 404 is a missing tracker', () => {
  const t = tracker({});
  assert.deepEqual(LOADING, { tracker: null, base: null, pending: [], missing: false, expired: false, error: null, pollError: null });
  assert.deepEqual(polled(LOADING, t), { ...LOADING, tracker: t, base: t });
  assert.deepEqual(pollFailed(LOADING, GONE), { ...LOADING, missing: true });
});

test('load: a failed poll keeps the tracker and its message goes with the next good poll', () => {
  const t = tracker({});
  const asleep = pollFailed(polled(LOADING, t), OFFLINE);
  assert.deepEqual(asleep, { ...LOADING, tracker: t, base: t, pollError: 'Failed to fetch' });
  const later = tracker({ name: 'Renamed elsewhere' });
  assert.deepEqual(polled(asleep, later), { ...LOADING, tracker: later, base: later });
  // a first load that failed recovers the same way
  assert.deepEqual(polled(pollFailed(LOADING, OFFLINE), t), { ...LOADING, tracker: t, base: t });
  assert.deepEqual(dismissed(asleep), { ...LOADING, tracker: t, base: t });
});

test('load: a tracker deleted on another device is dropped by the poll that finds it gone', () => {
  const shown = changeFailed(polled(LOADING, tracker({})), 1, new ApiError(409, '15 of 15: the most a tracker holds.', 'timer_cap'));
  assert.deepEqual(pollFailed(shown, GONE), { ...LOADING, missing: true });
});

test('load: an expired sign-in keeps the tracker and ends with the next answer', () => {
  const t = tracker({});
  const expired = pollFailed(polled(LOADING, t), SIGNED_OUT);
  assert.deepEqual(expired, { ...LOADING, tracker: t, base: t, expired: true });
  assert.deepEqual(polled(expired, t), { ...LOADING, tracker: t, base: t });
  assert.deepEqual(changeFailed(polled(LOADING, t), 1, new ApiError(401, 'not signed in')), expired);
  assert.deepEqual(changed(polled(LOADING, t), 1, t), { ...LOADING, tracker: t, base: t });
});

test('load: a refused change stays through polls until dismissed or a change goes through', () => {
  const t = tracker({});
  const refused = changeFailed(polled(LOADING, t), 1, new ApiError(409, '15 of 15: the most a tracker holds.', 'timer_cap'));
  assert.equal(refused.error, '15 of 15: the most a tracker holds.');
  assert.equal(refused.tracker, t);
  assert.equal(polled(refused, t).error, '15 of 15: the most a tracker holds.');
  assert.equal(pollFailed(refused, OFFLINE).error, '15 of 15: the most a tracker holds.');
  assert.equal(dismissed(refused).error, null);
  assert.equal(changed(refused, 2, t).error, null);
  assert.equal(changeFailed(polled(LOADING, t), 1, OFFLINE).error, 'Could not reach Time Track, so that change did not go through. Try again.');
});

const idle = (): Tracker =>
  tracker({ timers: [{ id: 1, name: 'A', acc_ms: 5000, running_since_ms: null }, { id: 2, name: 'B', acc_ms: 0, running_since_ms: 1000 }] });

test('load: a press shows at once from the server clock, and the answer replaces it', () => {
  const t = idle();
  // stop timer 2 and start timer 1: both show before any answer
  let s = pressed(polled(LOADING, t), { id: 1, action: { kind: 'stop', id: 2 }, at: 4000 });
  s = pressed(s, { id: 2, action: { kind: 'start', id: 1 }, at: 4100 });
  assert.deepEqual(s.tracker!.timers, [
    { id: 1, name: 'A', acc_ms: 5000, running_since_ms: 4100 },
    { id: 2, name: 'B', acc_ms: 3000, running_since_ms: null },
  ]);
  assert.equal(s.base, t, 'nothing confirmed yet');
  // the first answer (the server's own clock) arrives: the second press stays on top of it
  const afterStop = tracker({ timers: [{ id: 1, name: 'A', acc_ms: 5000, running_since_ms: null }, { id: 2, name: 'B', acc_ms: 3200, running_since_ms: null }] });
  s = changed(s, 1, afterStop);
  assert.deepEqual(s.tracker!.timers.map((x) => [x.acc_ms, x.running_since_ms]), [[5000, 4100], [3200, null]]);
  assert.equal(s.pending.length, 1);
  // the second answer: nothing pending, the server's state as it is
  const afterStart = tracker({ timers: [{ id: 1, name: 'A', acc_ms: 5000, running_since_ms: 4300 }, afterStop.timers[1]] });
  s = changed(s, 2, afterStart);
  assert.deepEqual(s, { ...LOADING, tracker: afterStart, base: afterStart });
});

test('load: stop one timer then start another, the first answer slow: the start stays at its click time', () => {
  const t = tracker({ timers: [{ id: 1, name: 'A', acc_ms: 0, running_since_ms: 1000 }, { id: 2, name: 'B', acc_ms: 0, running_since_ms: null }] });
  let s = pressed(polled(LOADING, t), { id: 1, action: { kind: 'stop', id: 1 }, at: 61000 });
  s = pressed(s, { id: 2, action: { kind: 'start', id: 2 }, at: 61100 });
  const shown = (x: typeof s) => x.tracker!.timers.map((y) => [y.acc_ms, y.running_since_ms]);
  assert.deepEqual(shown(s), [[60000, null], [0, 61100]]);
  // 1.5 s later the stop's answer, stamped at its press: the start, still waiting, stays on top
  s = changed(s, 1, tracker({ timers: [{ ...t.timers[0], acc_ms: 60000, running_since_ms: null }, t.timers[1]] }));
  assert.deepEqual(shown(s), [[60000, null], [0, 61100]]);
  // then the start's answer, stamped at its click: nothing moves
  s = changed(s, 2, tracker({ timers: [{ ...t.timers[0], acc_ms: 60000, running_since_ms: null }, { ...t.timers[1], running_since_ms: 61100 }] }));
  assert.deepEqual(shown(s), [[60000, null], [0, 61100]]);
  assert.deepEqual(s.pending, []);
});

test('load: a refused press snaps back with the reason; a later press stays', () => {
  const t = idle();
  let s = pressed(polled(LOADING, t), { id: 1, action: { kind: 'start', id: 1 }, at: 4000 });
  s = pressed(s, { id: 2, action: { kind: 'stop', id: 2 }, at: 4100 });
  s = changeFailed(s, 1, new ApiError(409, 'This day has ended and saved itself. Press Start today for the next one.', 'day_ended'));
  assert.equal(s.error, 'This day has ended and saved itself. Press Start today for the next one.');
  assert.deepEqual(s.tracker!.timers.map((x) => [x.acc_ms, x.running_since_ms]), [[5000, null], [3100, null]]);
  // a press that never arrived snaps back too
  s = changeFailed(s, 2, OFFLINE);
  assert.deepEqual(s.tracker, t);
  assert.equal(s.error, 'Could not reach Time Track, so that change did not go through. Try again.');
});

// ── paths and the clock ──────────────────────────────────────────────────────

test('load: at the open day\'s end the page shows it saved at once and drops presses still on their way', () => {
  const open = day('2026-11-15', '09:02');
  const t = tracker({ phase: 'live', open_day: open, timers: [timer(1, 'Writing', 0, open.day_end_ms - H)] });
  const s = pressed(polled(LOADING, t), { id: 1, action: { kind: 'stop', id: 1 }, at: open.day_end_ms - 10 });
  assert.equal(reachedEnd(s, open.day_end_ms - 1), s);
  const e = reachedEnd(s, open.day_end_ms);
  assert.deepEqual(e.pending, []);
  assert.equal(e.tracker!.open_day, null);
  assert.equal(e.tracker!.last_outcome, 'saved');
  assert.deepEqual(e.tracker!.timers, [timer(1, 'Writing')]);
  assert.equal(reachedEnd(LOADING, open.day_end_ms), LOADING);
});

test('load: a quiet change that is refused leaves the banner alone; an expired sign-in still shows', () => {
  const t = tracker({});
  const refused = changeFailed(polled(LOADING, t), 1, new ApiError(409, 'Bath has 00:20:35, so 1 h 00 m cannot be taken off it.', 'below_zero'), true);
  assert.equal(refused.error, null);
  assert.equal(refused.tracker, t);
  assert.equal(changeFailed(polled(LOADING, t), 1, OFFLINE, true).error, null);
  assert.equal(changeFailed(polled(LOADING, t), 1, new ApiError(401, 'not signed in'), true).expired, true);
});

// ── adjusting a timer's time by hand ─────────────────────────────────────────

test('adjust: hours and minutes are whole numbers, blank counts as zero, and nothing typed is no amount yet', () => {
  assert.deepEqual(parseAmount('', ''), { minutes: null, error: null });
  assert.deepEqual(parseAmount('0', '00'), { minutes: null, error: null });
  assert.deepEqual(parseAmount('1', ''), { minutes: 60, error: null });
  assert.deepEqual(parseAmount('', '15'), { minutes: 15, error: null });
  assert.deepEqual(parseAmount(' 2 ', ' 05 '), { minutes: 125, error: null });
  assert.deepEqual(parseAmount('999', '59'), { minutes: 59999, error: null });
  assert.equal(59999 * M, MAX_ADJUST_MS);
  for (const hours of ['1000', '-1', '1.5', 'a', '1e2', '+1']) assert.equal(parseAmount(hours, '0').error, 'Hours are a whole number from 0 to 999.', hours);
  for (const minutes of ['60', '-5', '0.5', 'x', '1 5']) assert.equal(parseAmount('1', minutes).error, 'Minutes are a whole number from 0 to 59.', minutes);
});

test('adjust: the preview shows the time after, and that an amount larger than the timer has is refused', () => {
  const has = 80 * M + 35000; // 01:20:35
  assert.deepEqual(previewOf(has, 'subtract', 60), { deltaMs: -H, afterMs: 20 * M + 35000, ok: true });
  assert.deepEqual(previewOf(has, 'add', 15), { deltaMs: 15 * M, afterMs: 95 * M + 35000, ok: true });
  assert.equal(previewOf(has, 'subtract', 80).ok, true);
  assert.equal(previewOf(has, 'subtract', 81).ok, false);
  assert.equal(previewOf(0, 'subtract', 1).ok, false);
  assert.deepEqual(previewOf(H, 'subtract', 60), { deltaMs: -H, afterMs: 0, ok: true });
  // no upper limit on a timer: far past 24 hours is fine, three-digit hours and all
  const big = previewOf(23 * H, 'add', 59999);
  assert.equal(big.ok, true);
  assert.equal(clockLabel(big.afterMs), '1022:59:00');
});

test('adjust: amounts, clocks and notes read as the tracker page writes them', () => {
  assert.equal(amountLabel(H), '+1 h 00 m');
  assert.equal(amountLabel(-15 * M), '−15 m');
  assert.equal(amountLabel(MAX_ADJUST_MS), '+999 h 59 m');
  assert.equal(clockLabel(20 * M + 35999), '00:20:35');
  // the same words the server answers with when it refuses
  assert.equal(belowZeroNote('Bath', 20 * M + 35000, 60), 'Bath has 00:20:35, so 1 h 00 m cannot be taken off it.');
  assert.equal(doneNote('Bath', -H), 'Took 1 h 00 m off Bath.');
  assert.equal(doneNote('Timepass', 15 * M), 'Added 15 m to Timepass.');
});

const adjHistory: HistoryResponse = {
  now_ms: NOW, name: 'Day', slug: 'day',
  timers: [{ id: 1, name: 'Bath', number: 1, removed_on: null }, { id: 2, name: '', number: 2, removed_on: null }, { id: 9, name: 'Gym', number: null, removed_on: '2026-11-13' }],
  days: [
    { date: '2026-11-12', tz_label: 'Pune (IST)', values: { '1': 60 * M, '9': 30 * M } },
    { date: '2026-11-14', tz_label: 'Pune (IST)', values: { '1': 20 * M, '2': 0 } },
  ],
  adjustments: [
    { id: 7, timer_id: 1, delta_ms: -H, created_at_ms: NOW - 1000, date: '2026-11-14' },
    { id: 5, timer_id: 9, delta_ms: 15 * M, created_at_ms: NOW - 2000, date: '2026-11-12' },
  ],
};

test('adjust: a Daily log offers its open day first, then its saved days, latest first, each with its own timers and list', () => {
  const open = day('2026-11-15', '09:02');
  const made = [{ id: 8, timer_id: 2, delta_ms: 5 * M, created_at_ms: NOW }];
  const t = tracker({
    kind: 'daily_log', phase: 'live', open_day: open, adjustments: made,
    timers: [{ id: 1, name: 'Bath', acc_ms: 10 * M, running_since_ms: null }, { id: 2, name: '', acc_ms: 0, running_since_ms: NOW - 30 * M }],
  });
  const days = adjustDays(t, adjHistory, NOW);
  assert.deepEqual(days.map((d) => [d.date, d.label, d.open]), [
    ['2026-11-15', 'Open day · Sun 15 Nov 2026', true], ['2026-11-14', 'Sat 14 Nov 2026', false], ['2026-11-12', 'Thu 12 Nov 2026', false],
  ]);
  // the open day: the page's own timers, a running one counted up to now
  assert.deepEqual(days[0].timers, [{ id: 1, label: 'Bath', ms: 10 * M, running: false }, { id: 2, label: 'Timer 2', ms: 30 * M, running: true }]);
  assert.deepEqual(days[0].adjustments, made);
  // a saved day: the timers with a value on it, a removed one marked, and only its own adjustments
  assert.deepEqual(days[1].timers, [{ id: 1, label: 'Bath', ms: 20 * M, running: false }, { id: 2, label: 'Timer 2', ms: 0, running: false }]);
  assert.deepEqual(days[1].adjustments.map((a) => a.id), [7]);
  assert.deepEqual(days[2].timers, [{ id: 1, label: 'Bath', ms: 60 * M, running: false }, { id: 9, label: 'Gym (removed)', ms: 30 * M, running: false }]);
  assert.deepEqual(days[2].adjustments.map((a) => a.id), [5]);
  // before History has loaded only the open day is offered; with no day at all, nothing is
  assert.deepEqual(adjustDays(t, null, NOW).map((d) => d.date), ['2026-11-15']);
  assert.deepEqual(adjustDays(tracker({ kind: 'daily_log' }), null, NOW), []);
  assert.deepEqual(adjustDays(tracker({ kind: 'daily_log' }), { ...adjHistory, days: [], adjustments: [] }, NOW), []);
  // with no day open, the saved days alone
  assert.deepEqual(adjustDays(tracker({ kind: 'daily_log' }), adjHistory, NOW).map((d) => d.date), ['2026-11-14', '2026-11-12']);
});

test('adjust: the form keeps to the day and timer it was filled in for, and never moves to another', () => {
  const saved = tracker({ kind: 'daily_log' });
  const opened = tracker({ kind: 'daily_log', phase: 'live', open_day: day('2026-11-15', '09:02'), timers: [timer(1, 'Bath'), timer(2, '')] });
  const at = (days: ReturnType<typeof adjustDays>, dayKey: string | null, timerId: number | null) => {
    const t = targetOf(days, dayKey, timerId);
    return [t.day?.date ?? null, t.timer?.id ?? null];
  };
  // nothing chosen yet: the first day and its first timer
  assert.deepEqual(at(adjustDays(saved, adjHistory, NOW), null, null), ['2026-11-14', 1]);
  // a day opens while the form is on a saved one: it stays there
  assert.deepEqual(at(adjustDays(opened, adjHistory, NOW), '2026-11-14', 1), ['2026-11-14', 1]);
  // the open day ends before History has it: no day, rather than the one before; then it is back
  assert.deepEqual(at(adjustDays(saved, adjHistory, NOW), '2026-11-15', 1), [null, null]);
  const reloaded = { ...adjHistory, days: [...adjHistory.days, { date: '2026-11-15', tz_label: 'Pune (IST)', values: { '1': H } }] };
  assert.deepEqual(at(adjustDays(saved, reloaded, NOW), '2026-11-15', 1), ['2026-11-15', 1]);
  // a timer that is not on that day, or was removed: no timer, rather than the first
  assert.deepEqual(at(adjustDays(opened, adjHistory, NOW), '2026-11-14', 9), ['2026-11-14', null]);
  assert.deepEqual(at(adjustDays(opened, adjHistory, NOW), '2026-11-15', 9), ['2026-11-15', null]);
  assert.deepEqual(at([], null, null), [null, null]);
});

test('adjust: a Running total offers its totals and no day, whatever it saved before it became one', () => {
  const t = tracker({
    kind: 'running_total', phase: 'live',
    timers: [{ id: 1, name: 'Reading', acc_ms: 50 * H, running_since_ms: NOW - H }],
    adjustments: [{ id: 3, timer_id: 1, delta_ms: 2 * H, created_at_ms: NOW }],
  });
  const days = adjustDays(t, adjHistory, NOW);
  assert.equal(days.length, 1);
  assert.deepEqual(days[0], {
    date: null, label: 'Totals', open: true, timers: [{ id: 1, label: 'Reading', ms: 51 * H, running: true }],
    adjustments: [{ id: 3, timer_id: 1, delta_ms: 2 * H, created_at_ms: NOW }],
  });
});

test('adjust: Charts and the last 7 day median draw a saved day as adjusted', () => {
  // eight saved days in a row, 60 minutes each; then the fifth has an hour taken off and fifteen minutes put on another timer
  const days: HistoryResponse['days'] = [];
  for (let n = 0; n < 8; n++) days.push({ date: dateOf(dayNumber('2026-11-01') + n), tz_label: 'Pune (IST)', values: { '1': 60 * M, '2': 0 } });
  const timers = [{ id: 1, name: 'Bath', number: 1, removed_on: null }, { id: 2, name: 'Timepass', number: 2, removed_on: null }];
  const before = charts({ now_ms: NOW, name: 'Day', slug: 'day', timers, days, adjustments: [] }, 'all')!;
  assert.deepEqual(before.timers[0].points, [60, 60, 60, 60, 60, 60, 60, 60]);
  assert.equal(before.timers[0].last7[7], 60);
  const adjusted = days.map((d, n) => (n === 4 ? { ...d, values: { '1': 0, '2': 15 * M } } : d));
  const after = charts({ now_ms: NOW, name: 'Day', slug: 'day', timers, days: adjusted, adjustments: [] }, 'all')!;
  assert.deepEqual(after.timers[0].points, [60, 60, 60, 60, 0, 60, 60, 60]);
  assert.equal(after.timers[0].tips[4], 'Thu 5 Nov · 0 m');
  assert.deepEqual(after.timers[1].points, [0, 0, 0, 0, 15, 0, 0, 0]);
  assert.deepEqual(after.total.points, [60, 60, 60, 60, 15, 60, 60, 60]);
  // the adjusted day counts itself with the four before it: 60, 60, 60, 60, 0 → still 60
  assert.equal(after.timers[0].last7[4], 60);
  // on the Total that day is 15 among four 60s
  assert.equal(after.total.last7[4], 60);
  // with four of a day's seven adjusted to zero, the median falls
  const more = days.map((d, n) => (n >= 1 && n <= 4 ? { ...d, values: { '1': 0, '2': 0 } } : d));
  const fell = charts({ now_ms: NOW, name: 'Day', slug: 'day', timers, days: more, adjustments: [] }, 'all')!;
  assert.equal(fell.timers[0].last7[7], 0); // day 8 counts days 2..8: 0, 0, 0, 0, 60, 60, 60 → 0
  assert.equal(fell.timers[0].median, 30); // of all eight: four 0s and four 60s
});

test('tracker slugs from URLs', () => {
  assert.equal(slugOf('/time-track/workday'), 'workday');
  assert.equal(slugOf('/time-track/workday/charts'), 'workday');
  assert.equal(slugOf('/time-track/new'), null);
  assert.equal(slugOf('/time-track'), null);
  assert.equal(slugOf('/time-track/Bad_Slug'), null);
});

test('server clock offset keeps the sample with the shortest round trip', () => {
  const a = sampleOf(10_000, 1_000, 1_200);
  assert.deepEqual(a, { offset: 8_900, rtt: 200 });
  const worse = sampleOf(11_400, 2_000, 3_000);
  assert.deepEqual(better(a, worse), { offset: 8_900, rtt: 210 });
  const closer = sampleOf(11_960, 3_000, 3_020);
  assert.deepEqual(better(a, closer), closer);
  // this device's clock jumped an hour: the new offset wins at once, round trip or not
  const jumped = sampleOf(40_000 + 3_600_000, 4_000, 4_900);
  assert.deepEqual(better(a, jumped), jumped);
  // an odd sent + received sum still gives whole milliseconds: the server takes only an
  // integer pressed_at_ms, so a .5 offset would make every press stamped on arrival
  assert.ok(Number.isInteger(sampleOf(10_000, 1_000, 1_201).offset));
});
