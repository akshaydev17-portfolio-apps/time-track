'use client';

import { useCallback, useEffect, useId, useRef, useState } from 'react';
import * as api from '../../lib/api';
import {
  ADJUSTMENTS_SHOWN, MAX_HOURS, NO_ANSWER_NOTE, adjustDays, amountLabel, belowZeroNote, clockLabel, doneNote, parseAmount, previewOf, targetOf, whenLabel, type Sign,
} from '../../lib/adjust';
import { isTotal } from '../../lib/kinds';
import type { HistoryResponse, Tracker, TrackerResponse } from '../../lib/types';
import { browserZone } from '../../lib/zones';

type Run = (call: (at: number) => Promise<TrackerResponse>, action?: undefined, quiet?: boolean) => Promise<api.ApiError | null>;
type Note = { ok: boolean; text: string; applyBelowZero?: boolean } | null;

/**
 * Adjust time: the signed-in owner adds time to one timer or takes time off it, by hand.
 * Only the tracker page (/time-track/<slug>) draws it, and that page is behind sign-in; the
 * signed-out demo (PublicDemo) never does, and the API refuses the write without the owner's
 * identity whatever a page sends.
 *
 * A Daily log picks the day: the open one, or a day already saved to History. A Running
 * total has no days, so the amount goes on a timer's total. The line under the fields shows
 * the timer's time before and after, live, before anything is applied. A timer never goes
 * below zero: Apply is off, with the reason, when the amount is more than the timer has, and
 * the server refuses it too. Each adjustment made is listed under the form with an Undo.
 *
 * Filling the form in fixes its day and timer: if either goes away meanwhile, Apply is off
 * until another is chosen. Opening the panel with no amount typed goes back to the default.
 *
 * `now` is the page's clock (it ticks each second), so a running timer's "before" keeps up.
 */
export default function AdjustPanel({ slug, tracker, run, now }: { slug: string; tracker: Tracker; run: Run; now: number }) {
  const total = isTotal(tracker);
  const [open, setOpen] = useState(false);
  const [history, setHistory] = useState<HistoryResponse | null>(null);
  const [historyFailed, setHistoryFailed] = useState(false);
  const [dayKey, setDayKey] = useState<string | null>(null);
  const [timerId, setTimerId] = useState<number | null>(null);
  const [sign, setSign] = useState<Sign>('add');
  const [hours, setHours] = useState('');
  const [minutes, setMinutes] = useState('');
  const [note, setNote] = useState<Note>(null);
  const [busy, setBusy] = useState(false);
  const uid = useId();
  const asked = useRef(0);

  // A Daily log's saved days come from History; they change when a day is saved or opened, and
  // are asked for again each time the panel is opened, for changes made on other devices.
  const loadHistory = useCallback(() => {
    if (total) return;
    const mine = ++asked.current;
    api.getHistory(slug).then(
      (h) => {
        if (asked.current !== mine) return;
        setHistory(h);
        setHistoryFailed(false);
      },
      () => {
        if (asked.current === mine) setHistoryFailed(true);
      },
    );
  }, [slug, total]);
  const dayMark = `${tracker.open_day?.started_at_ms ?? ''}|${tracker.saved_day?.date ?? ''}|${tracker.last_outcome ?? ''}`;
  useEffect(loadHistory, [loadHistory, dayMark]);

  const days = adjustDays(tracker, history, now);
  if (days.length === 0 && !historyFailed) return null; // a Daily log with no open day and none saved: nothing to adjust

  const { day, timer } = targetOf(days, dayKey, timerId);
  const pinTarget = () => {
    if (day) setDayKey(day.date ?? '');
    if (timer) setTimerId(timer.id);
  };
  const chooseSign = (next: Sign) => {
    pinTarget();
    setSign(next);
    if (note?.applyBelowZero) setNote(null);
  };
  const releaseTarget = () => {
    setDayKey(null);
    setTimerId(null);
    setNote(null);
  };
  const gone = !day
    ? 'The day you were on is not listed now. Choose a day.'
    : !timer && timerId !== null
      ? `The timer you were on is not ${total ? 'on this tracker any more' : 'on this day'}. Choose a timer.`
      : null;
  const outdated = historyFailed && !!day && !day.open;
  const amount = parseAmount(hours, minutes);
  const preview = timer && amount.minutes !== null ? previewOf(timer.ms, sign, amount.minutes) : null;
  const blocked = gone ?? amount.error ?? (preview && !preview.ok && timer ? belowZeroNote(timer.label, timer.ms, amount.minutes!) : null);
  const label = (id: number) => day?.timers.find((t) => t.id === id)?.label ?? 'A removed timer';
  const where = total || !day ? '' : ` on ${day.open ? 'the open day' : day.label}`;

  const send = async (call: () => Promise<TrackerResponse>, done: string, applying = false) => {
    setBusy(true);
    setNote(null);
    const failed = await run(call, undefined, true);
    setBusy(false);
    if (failed?.signedOut || failed?.status === 401) return; // the page says the sign-in expired
    setNote(failed ? { ok: false, text: failed.status === 0 ? NO_ANSWER_NOTE : failed.message, applyBelowZero: applying && failed.code === 'below_zero' } : { ok: true, text: done });
    if (!failed) {
      setHours('');
      setMinutes('');
    }
    loadHistory();
  };
  const apply = () => {
    if (!day || !timer || !preview?.ok || blocked || outdated) return;
    void send(() => api.adjustTimer(slug, timer.id, day.date, preview.deltaMs), doneNote(timer.label, preview.deltaMs), true);
  };

  return (
    <section className="adj" aria-label="Adjust time">
      <div className="rn-h">
        <button
          type="button" className="adj-t" aria-expanded={open} aria-controls={`${uid}-body`}
          onClick={() => {
            if (!open) {
              loadHistory();
              if (!hours && !minutes) releaseTarget();
            }
            setOpen(!open);
          }}
        >
          Adjust time<span aria-hidden="true">{open ? '−' : '+'}</span>
        </button>
        <span className="rn-hint">Add time to one timer, or take time off it.</span>
      </div>
      {open && (
        <div className="card adj-b" id={`${uid}-body`}>
          {historyFailed && (
            <p className="why bad adj-err" role="alert">
              Could not load the saved days, so the ones here may be missing or out of date.
              <button type="button" className="linkbtn" onClick={loadHistory}>Try again</button>
            </p>
          )}
          {days.length > 0 && (
            <>
              <form
                className={`adj-f${total ? ' nodays' : ''}`}
                onSubmit={(e) => {
                  e.preventDefault();
                  apply();
                }}
              >
                {!total && (
                  <div className="fld adj-day">
                    <label htmlFor={`${uid}-day`}>Day</label>
                    <span className="sel">
                      <select
                        id={`${uid}-day`}
                        className="inp"
                        value={day?.date ?? ''}
                        onChange={(e) => {
                          setDayKey(e.target.value);
                          setNote(null);
                          loadHistory();
                        }}
                      >
                        {!day && <option value="" disabled>Choose a day</option>}
                        {days.map((d) => <option key={d.date ?? ''} value={d.date ?? ''}>{d.label}</option>)}
                      </select>
                    </span>
                  </div>
                )}
                <div className="fld adj-timer">
                  <label htmlFor={`${uid}-timer`}>Timer</label>
                  <span className="sel">
                    <select
                      id={`${uid}-timer`}
                      className="inp"
                      value={timer?.id ?? ''}
                      onChange={(e) => {
                        pinTarget();
                        setTimerId(Number(e.target.value));
                        setNote(null);
                      }}
                    >
                      {!timer && <option value="" disabled>Choose a timer</option>}
                      {day?.timers.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
                    </select>
                  </span>
                </div>
                <div className="fld adj-sign">
                  <span className="flab" id={`${uid}-sign`}>Add or subtract</span>
                  <div className="rseg" role="group" aria-labelledby={`${uid}-sign`}>
                    <button type="button" aria-pressed={sign === 'add'} onClick={() => chooseSign('add')}>+ Add</button>
                    <button type="button" aria-pressed={sign === 'subtract'} onClick={() => chooseSign('subtract')}>− Subtract</button>
                  </div>
                </div>
                <div className="fld adj-n">
                  <label htmlFor={`${uid}-h`}>Hours</label>
                  <input
                    id={`${uid}-h`} className="inp" type="text" inputMode="numeric" autoComplete="off" maxLength={3} placeholder="0"
                    value={hours} onChange={(e) => { pinTarget(); setHours(e.target.value); setNote(null); }}
                  />
                </div>
                <div className="fld adj-n">
                  <label htmlFor={`${uid}-m`}>Minutes</label>
                  <input
                    id={`${uid}-m`} className="inp" type="text" inputMode="numeric" autoComplete="off" maxLength={2} placeholder="0"
                    value={minutes} onChange={(e) => { pinTarget(); setMinutes(e.target.value); setNote(null); }}
                  />
                </div>
                <div className="adj-go">
                  <button type="submit" className="btn go" disabled={busy || !preview || !!blocked || outdated}>Apply</button>
                </div>
              </form>
              {timer && (
                <p className="adj-pv" aria-live="polite">
                  <span className="adj-who">{timer.label}{where}{timer.running ? ' · running, and it keeps running' : ''}</span>
                  <span className="adj-ba">
                    <span className="adj-k">Now</span> <b>{clockLabel(timer.ms)}</b>
                    {preview && (
                      <>
                        <span className="adj-arrow" aria-hidden="true"> → </span>
                        <span className="adj-k">After</span> <b className={preview.ok ? '' : 'bad'}>{preview.ok ? clockLabel(preview.afterMs) : 'below zero'}</b>
                        <span className="adj-amt"> ({amountLabel(preview.deltaMs)})</span>
                      </>
                    )}
                  </span>
                </p>
              )}
              {note && !(note.applyBelowZero && blocked) && (
                <p className={`why ${note.ok ? 'good' : 'bad'}`} role={note.ok ? 'status' : 'alert'}>{note.text}</p>
              )}
              {blocked && <p className="why bad" role="alert">{blocked}</p>}
              {!note && !blocked && (
                <p className="why">
                  Whole minutes, up to {MAX_HOURS} h 59 m at a time. A timer never goes below zero.
                  {total ? '' : ' Charts show a saved day as adjusted.'}
                </p>
              )}
              {day && <div className="adj-l">
                <div className="flab">{total ? 'Adjustments made' : `Adjustments made · ${day.label}`}</div>
                {day.adjustments.length === 0 ? (
                  <p className="why">None.</p>
                ) : (
                  <ul>
                    {day.adjustments.map((a) => (
                      <li key={a.id}>
                        <span className="adj-ln">{label(a.timer_id)}</span>
                        <span className={`adj-la ${a.delta_ms < 0 ? 'minus' : 'plus'}`}>{amountLabel(a.delta_ms)}</span>
                        <span className="adj-lw">{whenLabel(a.created_at_ms, browserZone())}</span>
                        <button
                          type="button" className="btn sm ghost" disabled={busy}
                          aria-label={`Undo ${amountLabel(a.delta_ms)} on ${label(a.timer_id)}`}
                          onClick={() => void send(() => api.undoAdjustment(slug, a.id), `Undone: ${label(a.timer_id)} ${amountLabel(a.delta_ms)}.`)}
                        >
                          Undo
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                {day.open && day.adjustments.length >= ADJUSTMENTS_SHOWN && <p className="why">The latest {ADJUSTMENTS_SHOWN} are listed.</p>}
              </div>}
            </>
          )}
        </div>
      )}
    </section>
  );
}
