'use client';

import { useEffect, useState } from 'react';
import { ApiError, getHistory, getMe, isSignedOut, SIGN_IN_HREF } from '../../../lib/api';
import { charts, medianNote, toggleAll, toggleOne, type Range } from '../../../lib/charts';
import { serverNow } from '../../../lib/clock';
import { dateLabel } from '../../../lib/format';
import { isTotal } from '../../../lib/kinds';
import { homeHref, slugOf, trackerHref } from '../../../lib/paths';
import type { HistoryResponse } from '../../../lib/types';
import Masthead from '../../components/Masthead';
import { GraphRow, KindBadge, RunningTotals } from '../../components/parts';
import { useTracker } from '../../components/useTracker';

const RANGES: [Range, string][] = [[30, '30 days'], [90, '90 days'], ['all', 'All']];
const GRAPHS_NOTE = 'The total of every timer comes first, then one graph per timer, all on the same dates. Each circle is a saved day; hover or tap one to read it. The dashed line is the median. Each graph’s switch adds a solid line: the median of the 7 days before each saved day.';

/**
 * The Charts page (view 11): the Total graph first (every timer's time, day by day), then one
 * graph per timer, each with its median card, over 30 / 90 / All (opening on 30, A1), all on
 * one axis from the tracker's first saved day (lib/charts.ts). A removed timer keeps its
 * graph, marked removed (A3). Discarded days were never saved, so they never show here.
 *
 * That is a Daily log's page. A Running total saves no days, so its page leads with what each
 * timer has added up to so far (live, as on the tracker page); the days it saved while it
 * still had days, if any, follow under their own heading, drawn as above.
 */
export default function ChartsPage() {
  const [slug, setSlug] = useState<string | null>(null);
  const [email, setEmail] = useState<string | null>(null);
  const [history, setHistory] = useState<HistoryResponse | null>(null);
  const [problem, setProblem] = useState<'missing' | 'expired' | string | null>(null);
  const [range, setRange] = useState<Range>(30);
  // the graphs whose previous-week line is on; every graph starts off, and a reload resets it
  const [previousOn, setPreviousOn] = useState<ReadonlySet<string>>(new Set());

  useEffect(() => {
    const s = slugOf(window.location.pathname);
    setSlug(s);
    getMe().then((me) => setEmail(me.email), () => {});
    if (!s) {
      setProblem('missing');
      return;
    }
    getHistory(s).then(setHistory, (e) => {
      if (isSignedOut(e)) setProblem('expired');
      else if (e instanceof ApiError && e.status === 404) setProblem('missing');
      else setProblem(e instanceof Error ? e.message : 'Something went wrong.');
    });
  }, []);

  const total = history !== null && isTotal(history);
  // a Running total's times are the tracker's own state, kept fresh as on the tracker page
  const live = useTracker(total ? slug : undefined);

  const name = history?.name ?? 'Tracker';
  const tail = [{ label: 'Trackers', href: homeHref() }, { label: name, href: slug ? trackerHref(slug) : undefined }, { label: 'Charts' }];
  const data = history ? charts(history, range) : null;
  const graphs = data ? [data.total, ...data.timers] : [];
  const keys = graphs.map((g) => g.key);
  const allOn = keys.length > 0 && keys.every((k) => previousOn.has(k));

  const rangeControl = (
    <div className="rseg" role="group" aria-label="Range">
      {RANGES.map(([r, label]) => (
        <button type="button" key={String(r)} aria-pressed={range === r} onClick={() => setRange(r)}>{label}</button>
      ))}
    </div>
  );
  const everyToggle = (
    <button type="button" className="ptog" aria-pressed={allOn} onClick={() => setPreviousOn((on) => toggleAll(keys, on))}>
      <span className="psw" aria-hidden="true" />Previous 7-day median on every chart
    </button>
  );
  const dayGraphs = data && graphs.map((g) => (
    <GraphRow
      key={g.key}
      title={g.title}
      points={g.points}
      tips={g.tips}
      median={g.median}
      medianNote={medianNote(g.saved, range)}
      from={data.from}
      to={data.to}
      total={g.timer === null}
      previous={g.previous}
      showPrevious={previousOn.has(g.key)}
      onTogglePrevious={() => setPreviousOn((on) => toggleOne(g.key, on))}
      removed={g.timer?.removed_on != null}
      sub={g.timer?.removed_on ? `Removed ${dateLabel(g.timer.removed_on)}. Its saved days stay.` : undefined}
    />
  ));

  return (
    <div className="pw">
      <Masthead session="signed-in" email={email} tail={tail} />
      {(problem === 'expired' || live.expired) && <div className="banner" role="alert">Your sign-in expired.<a className="linkbtn" href={SIGN_IN_HREF}>Sign in again</a></div>}
      {(problem === 'missing' || live.missing) && <div className="card empty"><p>No such tracker. <a className="inl" href={homeHref()}>Back to your trackers</a>.</p></div>}
      {problem && problem !== 'expired' && problem !== 'missing' && <div className="banner" role="alert">{problem}</div>}
      {live.error && <div className="banner" role="alert">{live.error}{live.tracker && <button type="button" className="linkbtn" onClick={live.clearError}>Dismiss</button>}</div>}
      {!problem && !history && <p className="loading">Loading…</p>}
      {history && !total && (
        <>
          <div className="thead">
            <h2>{history.name} · charts</h2>
            <KindBadge kind={history.kind} />
            <div className="right">
              {rangeControl}
              {data && everyToggle}
              <a className="btn ghost sm" href={trackerHref(history.slug)}>Back to tracker</a>
            </div>
          </div>
          <p className="gnote">{GRAPHS_NOTE}</p>
          {data ? dayGraphs : (
            <div className="card empty"><p>No saved days yet. Save a day and its times show up here, one graph per timer.</p></div>
          )}
        </>
      )}
      {history && total && !live.missing && (
        <>
          <div className="thead">
            <h2>{history.name} · charts</h2>
            <KindBadge kind={history.kind} />
            <div className="right">
              <a className="btn ghost sm" href={trackerHref(history.slug)}>Back to tracker</a>
            </div>
          </div>
          <p className="gnote">A Running total saves no days, so there is no day-by-day graph. Each timer shows what it has added up to so far; its bar compares it with the largest.</p>
          {live.tracker && <RunningTotals timers={live.tracker.timers} clock={serverNow} />}
          {!live.tracker && !live.expired && !live.error && <p className="loading">Loading…</p>}
          {data && (
            <section className="gsec before">
              <div className="ps">
                <h3>Saved days from before it was a Running total</h3>
                <span className="tag">Before the change</span>
                <div className="right">
                  {rangeControl}
                  {everyToggle}
                </div>
              </div>
              <p className="gnote">These days were saved while this tracker still had days. They are kept exactly as they were, and no new day joins them. {GRAPHS_NOTE}</p>
              {dayGraphs}
            </section>
          )}
        </>
      )}
    </div>
  );
}
