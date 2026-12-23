# 004. The median line counts the day itself: the last 7 day median

- **Status:** Accepted
- **Date:** 2026-12-23
- **Milestone:** none (the repository has no milestones)
- **Tickets:** none (the repository has no issues)
- **Record:** parent record. It replaces one decision of
  [001 Previous-week median line](../001-previous-week-median-line/001-previous-week-median-line.md),
  "what the line is" (its option 1, chosen, and its option 3, rejected), and the wording that
  followed from it in 001 and in
  [001.1 Median line markers and readout](../001-previous-week-median-line/001.1-median-line-markers-and-readout.md).
  Everything else in both records stands.

## Context

Record 001 gave every graph a solid line: on each date *d*, the median of the graph's counted
values on the 7 calendar days before it, *d* − 7 to *d* − 1, with *d* itself left out. It
recorded a window that includes the date (its option 3) as rejected, on the implementer's
reading of the owner's words "previous 7 day window" and "look into the past 7 days ka window
... plot that against current day", a reading the owner confirmed on 2026-12-12.

On 2026-12-23 the owner suspected a mathematical issue in the line. The arithmetic was checked
and is right: the app's function matched an independent calculation of the 001 rule at every
point of the history it was checked against. What differed from what the owner meant was the
window. Once that was found, the owner said what the rule is, in these words:

> 22's last 7 day median means: 22,21,20,19,18,17,16

and, so that the example is not read as the whole rule:

> u know this isnt just about the 22dec, right?

The owner calls the line the "last 7 day median".

## Options considered

1. The window for date *d* is *d* − 6 to *d*: the date itself and the 6 calendar days before
   it. *(chosen)*
2. Keep *d* − 7 to *d* − 1, as record 001 decided.
3. Apply the new window only from 2026-12-23 on, leaving earlier points where they were.
4. Offer both windows, behind a second switch.

**Wording**

5. "Last 7 day median" everywhere a reader sees the line named. *(chosen)*
6. Keep "Previous 7-day median" and "Median of the previous 7 days".

## Decision

**The window.** For each date *d* on a graph, the line's value is the median of that graph's
counted values on the 7 calendar days ending on it, *d* − 6 to *d*; *d* itself is counted. This
holds for every date, every timer's graph, the Total graph, the public demo's sample graphs,
both tracker kinds (a Running total draws the days it saved before it became one with the same
function) and every range, 30, 90 and All.

Nothing else about which days count has changed:

- only saved days count; a timer unused on a saved day counts as 0;
- for a timer, only the saved days from its first to its last: nothing before it existed (the
  zeros drawn there are not counted) and nothing after it was removed;
- the Total graph counts the sum of each saved day;
- an even number of counted days averages the middle two (the same `median()`);
- the window reads the whole history, not the dates in view, so the first dates of a 30 or 90
  day view count the saved days before the view starts.

The computation is still one pure function in `frontend/lib/charts.ts`, now named
`last7DayMedian(values, axis)`; a graph carries its result as `Graph.last7`, and the demo as
`SAMPLE_LAST7`. The names that said "previous" were changed with it (`last7Tip`, the
`GraphRow` props `last7`, `showLast7`, `onToggleLast7`, the colour token `--last7`, the class
`.gtip-last7`), because under this rule they would mislead. The colours, the toggles, the
markers, the scale rule and the readout's placement are as records 001 and 001.1 left them.

**Wording.** The reader sees "Last 7 day median" on each graph's switch and on the median
card, "Last 7 day median on every chart" on the global switch, and
`Last 7 day median · <value>` as the readout's second line. The note above the graphs says the
line counts each saved day and the 6 days before it.

**A graph with nothing to draw.** Under 001 a date had no point when none of the 7 days before
it was counted, so a tracker with one saved day had no line at all, and the card said so.
Every counted date now has a point. The only graph left without one is a graph with no counted
day in view: a timer added since the last saved day, or a removed timer whose saved days all
lie before a 30 or 90 day view. Its card already says "No saved days in" the range shown; the
line's label there now reads "Last 7 day median: nothing to draw, no saved day in view"
(`last7Note`). The old text, "no day here has a
saved day in the 7 days before it", is gone: it described a case that can no longer happen.

## What changes for points already drawn

- **Every point moves to include its own day.** A date's value was the median of the 7 days
  before it; it is now the median of that date and the 6 before it. The day 7 back leaves the
  window and the date itself enters. A point keeps its old value only where those two medians
  happen to be equal.
- **First days gain a point.** A graph's first counted day, a timer's first saved day after it
  was added, and the first saved day after a break longer than the window used to have no
  point. Each now has one, equal to that day's own value, so its circle lies exactly under the
  day's own circle (the line is drawn underneath).
- **Fewer breaks.** After a gap, the line resumes on the first saved day instead of the second.
- **A day's own value now pulls its point.** An unusual day shifts the median on that same
  date, where under 001 it first showed on the next. This is the cost record 001 named when it
  rejected the window; the owner has chosen it.
- Nothing stored changes. The line is computed in the browser from the history the page
  already loads, so the new values appear for every past date as soon as the page is served.

## Rejected options and why

| Option | Rejected by | Reason |
| --- | --- | --- |
| 2. Keep *d* − 7 to *d* − 1 | The owner (2026-12-23) | "22's last 7 day median means: 22,21,20,19,18,17,16". The 2026-12-12 confirmation recorded in 001 was of the implementer's reading; the owner's own statement of the rule is this one. |
| 3. The new window only from 2026-12-23 on | The owner (2026-12-23) | "u know this isnt just about the 22dec, right?" The rule is for every date. Two rules on one line would also make its past points mean something else than its new ones. |
| 4. Both windows behind a second switch | The build specification for this change (not the owner) | The owner asked for a correction, not a choice. A second switch on every graph would show a line the owner has said is not what the words mean. |
| 6. Keep the "previous" wording | The owner (2026-12-23), who calls it "last 7 day median" | "Previous 7 days" says the day is left out, which is no longer true. |

## Consequences

- Records 001 and 001.1 stay as written, each marked with a link to this record. Their worked
  tables of values, and 001's sentences that the line "has nothing on a graph's first saved
  day" and that "*d* itself is left out", describe the old window.
- Record 003 and its tests speak of the "previous 7-day median"; the record is left as
  written. The tests it added were updated to the new window and wording.
- `GraphRow`'s props are renamed, not added to; both callers were changed. No backend, API,
  database, Access or route change.
- A theme added to the shared site themes now needs its own `--last7` entry in
  `frontend/app/globals.css` (it was `--prev7`).
- The labels are shorter than the ones they replace ("Last 7 day median" is 17 characters,
  "Previous 7-day median" was 21), so the switches take less room than before.

## Evidence

Checked on 2026-12-23. All values in the tests are made up.

**Tests.** `python3 -B .github/scripts/test_access_check.py` 14 of 14, `uv run pytest -q` 157
passed, `npm run test:lib` 58 of 58, `npm run test:worker` 8 of 8, `npm run build`,
`npm run test:export` 2 of 2, `npm run test:views` 5 of 5.

**The window, in `npm run test:lib`.**

- A window where counting the day changes the median: days 15 to 22 hold 0, 10, 20, 30, 40,
  50, 60, 200. The 22nd counts 16 to 22, median 40; the old window, 15 to 21, gave 30. The test
  asserts 40 and that it is not the old window's 30.
- A first saved day has a point equal to its own value, and so does the first saved day after
  a break longer than the window.
- A made-up history of 100 dates with every 9th unsaved, three timers (one throughout, one
  added on the 20th date, one removed after the 60th) and the Total, as a Daily log and as a
  Running total, on 30, 90 and All: every point of every graph is compared with the rule
  worked out in the test without the app's function, and the first-day and removal edges are
  asserted one by one. More than half of the points differ from what the old window gave.
- The demo's ten sample lines, every point.
- A removed timer with no saved day in a 30 day view has no line and the card's label says
  why; on All its saved day has its point.

**In the browser, in `npm run test:views`** (the static export behind `worker.js` with the real
site-shell and `backend/local_server.py`, headless Chrome): a tracker with one saved day shows
a median circle on every graph, and the readout's second line on that day equals the day's own
value; with two saved days both have a circle and a reading; a seeded tracker of eight days of
10 to 80 minutes reads `Last 7 day median · 30 m` on the fifth day and `50 m` on the eighth,
and `20 m` and `40 m` after the fifth day is adjusted from 50 to 20 minutes; the days a
Running total saved before it became one draw the line under the same switches.

**Phone width.** `npm run test:views` looks at each view at 1280 px and at 390 px, in Classic
Light and Classic Dark. At each it asserts that the page has no sideways scroll and, new with
this change, that every median switch holds its whole label (`scrollWidth` no larger than
`clientWidth`) and lies inside the window. That covers, with the switches on, the public demo,
the Charts page of a Daily log, the Charts page after an adjustment and a Running total's
saved days. The 390 px screenshots of those four views were also read by eye: no label is
cut off or wrapped, and the card's "Last 7 day median" sits on one line.

**Not covered.** The deployed pages and the owner's real history (checked after deploy, outside
this change); browsers other than Chrome; a real touch screen (a 390 px viewport was
emulated); a screen reader.
