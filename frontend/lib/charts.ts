/**
 * The Charts page's numbers. Every graph of a tracker shares one axis: one point per date
 * from the tracker's first saved day (or, for 30 / 90, the last 30 / 90 days, never before
 * it) to its last saved day, so the graphs line up for comparison.
 *
 * On a date with no saved day nothing is drawn (`null`). On a saved day a timer shows its
 * saved minutes; a timer unused that day was saved as 0 and shows 0. A timer added later than
 * the tracker's first saved day is drawn as 0 on every saved day before it existed, so its
 * line still starts where the others do, but its median counts only the days it existed. A
 * removed timer draws nothing after its last saved day. The Total graph is the sum of every
 * saved value of each day, with its median over the saved days.
 *
 * Each graph also carries the line of the last 7 day median (`last7`): see `last7DayMedian`.
 */
import { dateLabel, dateOf, dayNumber, dur, median } from './format.ts';
import type { HistoryResponse, HistoryTimer } from './types.ts';

export type Range = 30 | 90 | 'all';

export type Graph = {
  key: string;
  title: string;
  /** null for the Total graph. */
  timer: HistoryTimer | null;
  /** Minutes per axis date; null where nothing is drawn. */
  points: (number | null)[];
  /** What hovering or tapping each point says. */
  tips: string[];
  median: number | null;
  /** The saved days the median counts. */
  saved: number;
  /** The median of the 7 days ending on each axis date (`last7DayMedian`); null where nothing is drawn. */
  last7: (number | null)[];
};

export type Charts = { from: string; to: string; total: Graph; timers: Graph[] };

/** The axis: [start, end] as day numbers, ending on the last saved day. */
export function rangeDays(history: HistoryResponse, range: Range): { start: number; end: number } {
  const days = history.days.map((d) => dayNumber(d.date));
  const first = Math.min(...days);
  const end = Math.max(...days);
  return { start: range === 'all' ? first : Math.max(first, end - range + 1), end };
}

const tip = (day: number, text: string) => `${dateLabel(dateOf(day))} · ${text}`;

export function charts(history: HistoryResponse, range: Range): Charts | null {
  if (!history.days.length) return null;
  const { start, end } = rangeDays(history, range);
  const byDay = new Map(history.days.map((d) => [dayNumber(d.date), d.values]));
  const axis = Array.from({ length: end - start + 1 }, (_, i) => start + i);

  const sumOf = (values: Record<string, number>) => Object.values(values).reduce((a, b) => a + b, 0) / 60000;
  const totalPoints = axis.map((day) => {
    const values = byDay.get(day);
    return values ? sumOf(values) : null;
  });
  const total: Graph = {
    key: 'total',
    title: 'Total · every timer',
    timer: null,
    points: totalPoints,
    tips: axis.map((day, i) => tip(day, totalPoints[i] === null ? 'not saved' : dur(totalPoints[i]!))),
    ...counted(totalPoints),
    // the window reaches back past the axis, so it reads every saved day, not just the visible ones
    last7: last7DayMedian(new Map([...byDay].map(([day, values]) => [day, sumOf(values)])), axis),
  };

  const timers = history.timers.map((timer): Graph => {
    const id = String(timer.id);
    const own = history.days.filter((d) => d.values[id] !== undefined).map((d) => dayNumber(d.date));
    const firstOwn = own.length ? Math.min(...own) : Infinity;
    const lastOwn = timer.removed_on === null ? Infinity : own.length ? Math.max(...own) : -Infinity;
    // every saved day the timer existed on, whether or not it is on the axis
    const existed = new Map([...byDay].filter(([day]) => day >= firstOwn && day <= lastOwn).map(([day, values]) => [day, (values[id] ?? 0) / 60000]));
    const points: (number | null)[] = [];
    const tips: string[] = [];
    const mine: (number | null)[] = [];
    for (const day of axis) {
      const values = byDay.get(day);
      if (!values || day > lastOwn) {
        points.push(null);
        mine.push(null);
        tips.push(tip(day, values ? 'removed' : 'not saved'));
      } else if (day < firstOwn) {
        points.push(0);
        mine.push(null);
        tips.push(tip(day, dur(0)));
      } else {
        const minutes = (values[id] ?? 0) / 60000;
        points.push(minutes);
        mine.push(minutes);
        tips.push(tip(day, dur(minutes)));
      }
    }
    return {
      key: id,
      title: timer.name || (timer.number ? `Timer ${timer.number}` : 'Timer'),
      timer,
      points,
      tips,
      ...counted(mine),
      last7: last7DayMedian(existed, axis),
    };
  });

  return { from: dateLabel(dateOf(start)), to: dateLabel(dateOf(end)), total, timers };
}

/**
 * The line of the last 7 day median: for each date in `axis` (day numbers), the median of the
 * counted values on the 7 days ending on it (d - 6 to d; the date itself is counted).
 * `values` holds a graph's counted days by day number, the whole history and not only the
 * visible axis, so the first dates of a 30 or 90 day view still read the days before the
 * range. A date that is not in `values` has no point and gets null; every date that is in it
 * has a point, since its own value is counted.
 */
export function last7DayMedian(values: Map<number, number>, axis: number[]): (number | null)[] {
  return axis.map((day) => {
    if (!values.has(day)) return null;
    const week: number[] = [];
    for (let back = 0; back < 7; back++) {
      const v = values.get(day - back);
      if (v !== undefined) week.push(v);
    }
    return median(week);
  });
}

/**
 * What the readout says about the last 7 day median line on a hovered day, under the day's own
 * reading (which already carries the date): the same `dur` the day's value is written with.
 * Null where the line has no point, so the readout says nothing about it there.
 */
export function last7Tip(minutes: number | null | undefined): string | null {
  return minutes == null ? null : `Last 7 day median · ${dur(minutes)}`;
}

/**
 * The line's label on the median card. Every counted day has a point, so the line is missing
 * only from a graph with no counted day in view (a timer added since the last saved day, or a
 * removed timer whose saved days all lie before a 30 or 90 day view): the label then says why
 * nothing is drawn.
 */
export function last7Note(last7: (number | null)[]): string {
  return last7.some((v) => v !== null) ? 'Last 7 day median' : 'Last 7 day median: nothing to draw, no saved day in view';
}

/** The hours a graph's scale reaches: the whole hour at or above the largest value drawn, 1 at least. */
export function hoursToFit(minutes: (number | null)[]): number {
  return Math.max(1, Math.ceil(Math.max(0, ...minutes.filter((v): v is number => v !== null)) / 60));
}

/** One chart's toggle: its key leaves `on` if it is there, joins it if not. */
export function toggleOne(key: string, on: ReadonlySet<string>): Set<string> {
  const next = new Set(on);
  if (!next.delete(key)) next.add(key);
  return next;
}

/**
 * The global toggle: with every chart's line on it turns them all off, otherwise all on.
 * `on` holds the keys of the charts whose line is on; `keys` is every chart on the page.
 */
export function toggleAll(keys: string[], on: ReadonlySet<string>): Set<string> {
  return keys.every((k) => on.has(k)) ? new Set() : new Set(keys);
}

function counted(points: (number | null)[]): { median: number | null; saved: number } {
  const nums = points.filter((v): v is number => v !== null);
  return { median: median(nums), saved: nums.length };
}

export function rangeLabel(range: Range): string {
  return range === 'all' ? 'all saved days' : `the last ${range} days`;
}

/** The median card's line under the number. */
export function medianNote(saved: number, range: Range): string {
  return saved
    ? `a day, over ${saved} saved day${saved === 1 ? '' : 's'} in ${rangeLabel(range)}`
    : `No saved days in ${rangeLabel(range)}`;
}
