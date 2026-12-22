/**
 * Adjusting a timer's time by hand, as the tracker page's Adjust time panel needs it: what
 * can be adjusted, what the typed amount means, and what the timer would read afterwards.
 * Pure functions; the server applies the same rules (backend rules.adjust_delta, store.adjust).
 *
 * A Daily log is adjusted a day at a time: its open day, or a day already saved to History.
 * A Running total has no days: only its totals are adjusted, and the days it saved before it
 * became one are read-only. A timer never goes below zero (the adjustment is refused, never
 * cut down to fit) and has no upper limit; one adjustment is at most 999 h 59 m.
 */
import { dateLabel, dur, timeParts } from './format.ts';
import { isTotal } from './kinds.ts';
import { elapsedAt } from './views.ts';
import { momentLabel } from './zones.ts';
import type { Adjustment, HistoryResponse, Tracker } from './types.ts';

export const MINUTE_MS = 60000;
export const MAX_HOURS = 999;
/** The most one adjustment adds or takes off (backend rules.MAX_ADJUST_MS). */
export const MAX_ADJUST_MS = (MAX_HOURS * 60 + 59) * MINUTE_MS;
/** How many adjustments the tracker's own answer lists (backend store.ADJUSTMENTS_SHOWN). */
export const ADJUSTMENTS_SHOWN = 20;

export type Sign = 'add' | 'subtract';

export type AdjustTimer = { id: number; label: string; /** Its time on that day, now. */ ms: number; running: boolean };

export type AdjustDay = {
  /** The day's date, which the API names it by; null for a Running total, which has none. */
  date: string | null;
  label: string;
  /** Its times are the tracker page's own (the open day, or the totals), not History's. */
  open: boolean;
  timers: AdjustTimer[];
  /** Latest first. */
  adjustments: Adjustment[];
};

/**
 * Everything the panel can adjust, the default choice first: a Running total's totals; or a
 * Daily log's open day, then its saved days, latest first (`history` is null until loaded).
 * A saved day lists the timers that have a time on it, removed ones included.
 */
export function adjustDays(tracker: Tracker, history: HistoryResponse | null, nowMs: number): AdjustDay[] {
  const current = (at: number): AdjustTimer[] =>
    tracker.timers.map((t, i) => ({ id: t.id, label: t.name || `Timer ${i + 1}`, ms: elapsedAt(t, at), running: t.running_since_ms !== null }));
  const shown = tracker.adjustments ?? [];
  if (isTotal(tracker)) return [{ date: null, label: 'Totals', open: true, timers: current(nowMs), adjustments: shown }];
  const days: AdjustDay[] = [];
  const open = tracker.open_day;
  if (open) {
    days.push({ date: open.date, label: `Open day · ${dateLabel(open.date, true)}`, open: true, timers: current(Math.min(nowMs, open.day_end_ms)), adjustments: shown });
  }
  const saved = [...(history?.days ?? [])].sort((a, b) => (a.date < b.date ? 1 : -1));
  for (const d of saved) {
    if (d.date === open?.date) continue;
    days.push({
      date: d.date,
      label: dateLabel(d.date, true),
      open: false,
      timers: (history?.timers ?? [])
        .filter((t) => d.values[String(t.id)] !== undefined)
        .map((t) => ({
          id: t.id,
          label: `${t.name || (t.number ? `Timer ${t.number}` : 'Timer')}${t.removed_on ? ' (removed)' : ''}`,
          ms: d.values[String(t.id)],
          running: false,
        })),
      adjustments: (history?.adjustments ?? []).filter((a) => a.date === d.date),
    });
  }
  return days;
}

/**
 * The day and timer the form is on. A choice of null is the default, the first one there is;
 * a day or timer already chosen that is not there any more is null, never another one.
 */
export function targetOf(days: AdjustDay[], dayKey: string | null, timerId: number | null): { day: AdjustDay | null; timer: AdjustTimer | null } {
  const day = (dayKey === null ? days[0] : days.find((d) => (d.date ?? '') === dayKey)) ?? null;
  const timer = (timerId === null ? day?.timers[0] : day?.timers.find((t) => t.id === timerId)) ?? null;
  return { day, timer };
}

/**
 * The Hours and Minutes fields as whole minutes. Blank counts as 0; with nothing entered (or
 * 0 and 0) there is no amount yet and nothing wrong, so `minutes` and `error` are both null.
 */
export function parseAmount(hours: string, minutes: string): { minutes: number | null; error: string | null } {
  const h = hours.trim();
  const m = minutes.trim();
  if (!/^\d*$/.test(h) || Number(h) > MAX_HOURS) return { minutes: null, error: `Hours are a whole number from 0 to ${MAX_HOURS}.` };
  if (!/^\d*$/.test(m) || Number(m) > 59) return { minutes: null, error: 'Minutes are a whole number from 0 to 59.' };
  const total = Number(h) * 60 + Number(m);
  return { minutes: total || null, error: null };
}

export type Preview = { deltaMs: number; afterMs: number; /** False when it would go below zero. */ ok: boolean };

/** What a timer at `beforeMs` reads after `minutes` are added to it or taken off it. */
export function previewOf(beforeMs: number, sign: Sign, minutes: number): Preview {
  const deltaMs = (sign === 'add' ? 1 : -1) * minutes * MINUTE_MS;
  const afterMs = beforeMs + deltaMs;
  return { deltaMs, afterMs, ok: afterMs >= 0 };
}

/** A timer's time as its card reads, to the second: "01:20:35". */
export const clockLabel = (ms: number): string => timeParts(ms).main;

/** "+1 h 00 m" or "−15 m": an adjustment's amount, signed. */
export function amountLabel(deltaMs: number): string {
  return `${deltaMs < 0 ? '−' : '+'}${dur(Math.abs(deltaMs) / MINUTE_MS)}`;
}

/** Why an amount cannot come off, in the server's own words (backend trackers._below_zero). */
export function belowZeroNote(label: string, beforeMs: number, minutes: number): string {
  return `${label} has ${clockLabel(beforeMs)}, so ${dur(minutes)} cannot be taken off it.`;
}

/** What the panel says once an adjustment went through. */
export function doneNote(label: string, deltaMs: number): string {
  const amount = dur(Math.abs(deltaMs) / MINUTE_MS);
  return deltaMs < 0 ? `Took ${amount} off ${label}.` : `Added ${amount} to ${label}.`;
}

/** What the panel says when no answer came back: the change may have been made, and an amount applied again counts twice. */
export const NO_ANSWER_NOTE =
  'No answer from Time Track, so that change may have gone through. Check the timer’s time and the list below before trying again.';

/** When an adjustment was made, on this browser's clock and calendar: "10:14 am Tue 22 Dec". */
export const whenLabel = (ms: number, tz: string): string => momentLabel(ms, tz);
