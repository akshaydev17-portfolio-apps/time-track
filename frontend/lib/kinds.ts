/**
 * A tracker's kind (backend rules.KINDS): chosen in the New tracker form and fixed from then
 * on. A Daily log has days: Start today opens a day of 24 hours that closes and saves itself.
 * A Running total has none: its timers keep adding up. The words here are what every page
 * calls each kind; a tracker with no kind in its answer is a Daily log, what every tracker was
 * before kinds.
 */
import type { Kind } from './types.ts';

export type KindInfo = { value: Kind; label: string; about: string };

export const KINDS: KindInfo[] = [
  {
    value: 'daily_log',
    label: 'Daily log',
    about: 'Start today opens a day of 24 hours. At its end the day saves itself to History and the Charts page, and the timers go back to zero.',
  },
  {
    value: 'running_total',
    label: 'Running total',
    about: 'No days. The timers keep adding up until you clear them: nothing stops, saves or resets them for you.',
  },
];

/** What the New tracker form opens on: what every tracker was before kinds. */
export const DEFAULT_KIND: Kind = 'daily_log';

export const kindInfo = (kind: Kind | undefined): KindInfo => KINDS.find((k) => k.value === kind) ?? KINDS[0];

export const isTotal = (t: { kind?: Kind }): boolean => t.kind === 'running_total';

/** A form field's value as a kind; anything else is the form's default. */
export const parseKind = (raw: string | null | undefined): Kind => KINDS.find((k) => k.value === raw)?.value ?? DEFAULT_KIND;
