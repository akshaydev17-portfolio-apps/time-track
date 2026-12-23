# 001. Previous-week median line on every chart, behind per-chart and global toggles

- **Status:** Accepted; superseded in part on 2026-12-23 by [004 Last 7 day median window](../004-last-7-day-median-window/004-last-7-day-median-window.md): the window (option 1 chosen, option 3 rejected) and the line's wording. The rest stands.
- **Date:** 2026-12-14 (the owner confirmed the meaning of the line on 2026-12-12)
- **Milestone:** none (the repository has no milestones)
- **Tickets:** none (the repository has no issues)
- **Record:** parent record of this feature

## Context

The Charts page draws a Total graph and one graph per timer, minutes per saved day, and the
signed-out public demo draws ten sample graphs. All of them are drawn by `GraphRow`
(`frontend/app/components/parts.tsx`) from numbers built in `frontend/lib/charts.ts`. Each
graph already has a dashed line at the median of the days in view and a median card beside it.

The owner asked for one more line, in these words:

> i want this feature to be built.
>
> a yellow-ish line (or u r free to choose the color, yellow is just a soft suggestion from my side) to represent the previous 7 day window's median quantity for each chart.
>
> this feature needs to be hid behind a toggle for each chart and a global toggle.
> natural position of per chart toggle and global toggle off.
> toggle should adhere with themes.

and, asked what the line means, confirmed on 2026-12-12:

> sliding line hai na boss. w.r.t. each day, look into the past 7 days ka window, take median, plot that against current day. that is the one yellow point. advance to the next day, do the same, that is the next day's yellow point. u have understood it correctly boss

The app takes its colours from the shared site themes, Classic Light and Classic Dark, chosen
with the site's theme picker (System, Classic Light, Classic Dark).

## Options considered

**What the line is**

1. A sliding line: on each date, the median of the 7 days before it. *(chosen)*
2. One flat line at the median of the latest 7 days.
3. A sliding window that includes the date itself (the date and the 6 days before it).
4. A window of the 7 most recent saved days, however far back they lie, instead of 7 calendar days.

**Which days a window counts**

5. Exactly the days the existing median counts: saved days only; for a timer, only from its
   first saved day to its last one. *(chosen)*
6. Also the zeros a late timer is drawn with before it existed.

**Where the line is drawn**

7. Only on dates where the graph itself has a point and the window holds a counted day; the
   line breaks elsewhere, as the graph's own line does. *(chosen)*
8. Joined straight across dates with no saved day.

**The scale**

9. While a graph's line is on, its scale grows to hold the line as well as the points. *(chosen)*
10. Keep the scale the points give and let the line run out of the plot, or cut it off.

**Toggles**

11. One toggle per graph and one global toggle that sets every graph's toggle. *(chosen)*
12. A global toggle only, or per-graph toggles only.
13. A global toggle that is its own switch, the line showing when the global or the graph's own is on.
14. Remembering the toggles between visits.
15. The control: a switch inside a button sized and typeset like the range control. *(chosen)*
16. The control: one more `.rseg` segmented button or `.btn` button with `aria-pressed`.

**Colour and shape**

17. A colour of the app's own, set per theme: `#A67C00` on light, `#F2C94C` on dark. *(chosen)*
18. Bright yellow on both themes.
19. One colour for both themes.
20. The shared `--warn` token.
21. A solid line. *(chosen)*
22. A dashed or dotted line.

## Decision

**The line.** For each date *d* on a graph, the value is the median of that graph's counted
values on the 7 calendar days before it, *d* − 7 to *d* − 1; *d* itself is left out. It uses the
same `median()` as the dashed line, so an even number of days averages the middle two.

- A day counts exactly as it does for the existing median: only saved days, and for a timer
  only the saved days from its first to its last (the zeros drawn before a late timer existed
  are never counted). The Total graph counts the sum of each saved day.
- A date gets a point only if the graph itself draws a counted point there and its window
  holds at least one counted day. Otherwise the line breaks. A point with no neighbour on
  either side is drawn as a small dot so it is not lost.
- The window reads the whole history, not the dates in view, so the first dates of a 30 or 90
  day view use the saved days before the view starts.
- The computation is one pure function, `previousWeekMedian(values, axis)` in
  `frontend/lib/charts.ts`, used by the Charts page (through `charts()`, as `Graph.previous`)
  and by the public demo (`SAMPLE_PREVIOUS` in `frontend/lib/sample.ts`, from the same sample
  days the demo already draws).
- While a graph's line is on, its scale is the whole hour that holds both its points and its
  line (`hoursToFit`). With the line off the graph is drawn exactly as before.

**Toggles.** Every graph has its own toggle on its header row, to the right of its title. One
global toggle sits beside the 30 / 90 / All range control on the Charts page and on the
heading row of the demo's graph section. All start off.

- A graph's line shows exactly when that graph's own toggle is on.
- The global toggle holds no state of its own. It reads on exactly when every graph's toggle
  is on. Pressed while not every graph is on, it turns all on; pressed while all are on, it
  turns all off. After either, each graph's toggle is still free to flip.
- The state is a set of graph keys held by the page (`toggleOne`, `toggleAll` in
  `frontend/lib/charts.ts`). It is kept when the range changes and is gone on reload, like the
  range itself. Nothing is stored.
- Each toggle is a `<button aria-pressed>` holding a small switch: class `.ptog`, the same
  font, padding, border, radius and 36 px minimum height as the range control, the shared
  `:focus-visible` ring, colours from the theme tokens. The side the thumb sits on says on or
  off; the line's colour on the track repeats it.
- While a graph's line is on, its median card carries a swatch of the line and the words
  "Median of the previous 7 days". If no date in view has a saved day in the 7 days before it,
  the card says so instead of leaving the reader with nothing drawn.

**Colour and shape.** The line is solid, 2 px, in `--prev7`, a token of the app's own set in
`frontend/app/globals.css` beside `--on-solid` and `--scrim`: `#A67C00` by default (Classic
Light) and `#F2C94C` under `[data-theme="classic-dark"]`. The existing dashed median and the
median card's number are unchanged.

## Rejected options and why

| Option | Rejected by | Reason |
| --- | --- | --- |
| 2. One flat line for the latest 7 days | The owner (2026-12-12) | The owner confirmed a sliding line: "advance to the next day, do the same, that is the next day's yellow point". A flat line also says nothing the dashed median does not already say for a 7-day view. |
| 3. A window that includes the date itself | The owner's wording, as read by the implementer; the owner confirmed the reading on 2026-12-12 | The request says "previous 7 day window" and "look into the past 7 days ka window ... plot that against current day". A window holding the date would move toward the very point it is compared with, so a day far from its recent norm would look less unusual than it is. |
| 4. The 7 most recent saved days, however old | The build specification for this change (not the owner), on the owner's words "7 day window" | A window is a span of days. After a long break the line would compare a day with saved days weeks or months old and still call it the previous 7 days. With a calendar window, a break longer than 7 days simply has no line until there is a saved day within 7 days again. |
| 6. Counting a late timer's drawn zeros | The build specification (not the owner) | The existing median already leaves them out: they are placeholders that keep the graphs lined up, not days the timer was used for 0 minutes. Counting them would pull a new timer's line to zero for its first week. |
| 8. Joining the line across unsaved dates | The build specification (not the owner) | The graph's own line breaks on a date with no saved day. A line drawn through such a date would show a value for a day that has none. |
| 10. Keeping the scale and letting the line leave the plot, or cutting it off | The implementer | On a 30 or 90 day view the line's first points come from days before the view and can stand above every point shown (in the walk, Writing's points ran to 65 minutes on a 2 hour scale while its line started at 180.5 minutes). Drawn on the old scale it would run over the graph's header; cut off, the toggle would show a line that is not the value. The cost is that a graph's scale can change when its toggle is flipped. |
| 12. A global toggle only, or per-graph toggles only | The owner | The request asks for both: "a toggle for each chart and a global toggle". |
| 13. A global switch OR-ed with the per-graph ones | The build specification (not the owner) | With the global on, no single graph could be turned off, and two switches could disagree about one line. Making the global toggle a "set all" command keeps one fact per graph: its own toggle. |
| 14. Remembering the toggles between visits | The build specification (not the owner); left open for the owner | The request says the toggles start off and does not ask for memory. The range selector, the nearest existing control, also resets on reload. Storing it would add browser storage this page does not use today. It can be added later without changing anything decided here. |
| 16. A plain `.rseg` or `.btn` button with `aria-pressed` | The implementer, against the build specification's suggestion to reuse those two looks | `.btn` has no pressed look in this app, so on and off would look the same. The `.rseg` pressed look is a solid inverted block, right for one chosen range but heavy when repeated on every graph (six on the walk's page, eleven on the demo), and it reads as "selected", not as "on". A switch says on or off at a glance, and still uses the range control's size, type, border and focus ring, with no new component and no library. |
| 18. Bright yellow on both themes | The implementer, on measurement | `#F2C94C` on the light theme's white card is about 1.6:1, far under the 3:1 a graphic needs. On light, a yellow has to be as dark as a gold to be seen at all. |
| 19. One colour for both themes | The implementer | `#A67C00` would pass on dark too (about 4.2:1 on the dark card, by calculation, not measured in the browser), but there it is a dull brown-gold beside the theme's bright accent line. The app already sets its own tokens per theme, so a truer yellow on dark (10.19:1) costs one more value. |
| 20. The shared `--warn` token | The implementer | It passes for contrast, but it means caution: the app already uses it for the "Sample" tags and the warning pill, and on light it is `#8A5A00`, a brown further from the yellow the owner suggested. A line that is not a warning should not borrow the warning colour, and the demo would put it beside "Sample" tags of the same colour. |
| 22. A dashed or dotted line | The build specification (not the owner) | The existing median is dashed. A solid line differs from it by shape as well as colour, which matters for anyone who does not see the colour difference. |

The site-themes repository was not changed: the colour is this app's own, like `--on-solid`.

## Consequences

- `GraphRow` takes three more props (`previous`, `showPrevious`, `onTogglePrevious`); both
  callers pass them. No backend, API or database change: the line is computed in the browser
  from the history the page already loads.
- A theme added to the shared site themes needs its own `--prev7` entry in `globals.css`, or
  it takes the light value, which would be too dark on a dark theme. The comment beside the
  token says so.
- Turning a graph's line on can change that graph's scale and its hour labels, when the line
  stands above every point in view.
- The line is in pieces wherever saved days are not consecutive, and has nothing on a graph's
  first saved day or after a break longer than 7 days. A timer added later has no line on the
  dates before it existed, although the graph draws zeros there.
- The toggles are forgotten on reload. Whether to remember them is the owner's to decide.
- Hovering or tapping a day still reads only that day's own value; the line's value at that
  day is not in the readout.
- `.ptog` is one more control style to keep in step with the range control.

## Evidence

Checked on 2026-12-14 on the static export served by `worker.js` with the real site-shell and
`backend/local_server.py`, in Chrome driven through chrome-devtools-axi. The screenshots, logs
and scripts are kept with the task's records, outside this repository.

**Tests.** `npm run test:lib` 39 of 39 (9 of them new, for `previousWeekMedian`, the scale
and the toggles), `npm run test:worker` 8 of 8, `npm run build`, `npm run test:export` 2 of 2,
`npm run test:views` 2 of 2 (it now clicks the toggles on the demo and on the Charts page).

**Values, by hand.** A tracker was seeded with 62 saved days over 80 dates: "Writing" from the
start with a high stretch just before the 30-day view, "Late timer" added inside the 30-day
view, "Old standups" removed, "Reading" with zero days. For "Writing" on the 30-day view the
medians were worked out by hand from the raw minutes and compared with the SVG the page drew,
converted with the chart's own scale (top of scale 240 minutes over 108 px):

| Date | Counted days in the 7 before it | Median | Drawn at | Reads back as |
| --- | --- | --- | --- | --- |
| Wed 11 Nov, first date of the view | 166, 185, 204, 176 (6, 7, 8, 10 Nov, all before the view) | 180.5 | y 32.775 | 180.50 |
| Sat 14 Nov | 185, 204, 176, 29 | 180.5 | y 32.8 | 180.44 |
| Sun 15 Nov | 204, 176, 29, 62 | 119 | y 60.4 | 119.11 |
| Sat 21 Nov, seven saved days in a row | 62, 27, 38, 49, 60, 25, 36 | 38 | y 96.9 | 38.00 |
| Thu 10 Dec, last date | 52, 63, 28, 39, 61 | 52 | y 90.6 | 52.00 |

Coordinates are printed to 0.1 px, which is 0.11 minutes on that scale. A script independent
of the app's code repeated the comparison for every drawn point of all five graphs: 100
points on the 30-day view, 248 on 90 days and 248 on All, all matching; and for the demo's ten
sample graphs, 239 points, all matching. "Late timer" had no point on the dates before it
existed or on its first day; "Old standups" had none after its last saved day.

**Toggles.** On the Charts page and on the demo: all off at first; a graph's own toggle shows
the line on that graph only; the global toggle pressed while some are off turns all on;
pressed while all are on turns all off; turning one graph off makes the global toggle read
off; turning the last one on makes it read on; the choices survive 30 / 90 / All and are gone
after a reload. Space and Enter work on a focused toggle, and the focus ring shows.

**Colour, measured from the colours the browser resolved** (WCAG 2.x contrast ratio):

| | Classic Light | Classic Dark |
| --- | --- | --- |
| Line colour | `#A67C00` | `#F2C94C` |
| Line on a timer's card | 3.82:1 | 10.19:1 |
| Line on the Total graph's tinted card | 3.38:1 | 9.05:1 |
| Toggle, on: track on the page (the global toggle) | 3.37:1 | 11.74:1 |
| Toggle, on: thumb on its track | 3.82:1 | 10.19:1 |
| Toggle, off: track on a timer's card / Total card / page | 3.46 / 3.07 / 3.06:1 | 3.68 / 3.27 / 4.24:1 |
| Toggle, off: thumb on its track | 3.46:1 | 3.68:1 |
| Toggle label, lowest of on and off, on any background | 12.97:1 | 10.14:1 |
| Hover: track on a timer's card | 5.67:1 | 5.54:1 |
| Focus ring, lowest on any background | 16.47:1 | 12.70:1 |

Every one is at or above the 3:1 a graphic or a control's part needs (4.5:1 for the label).
Against its neighbours on the chart the line is told apart by hue and by being solid, not by
lightness: against the graph line it is 1.73:1 on light and 1.60:1 on dark, and against the
dashed median 1.83:1 and 1.33:1.

**Not covered.** The deployed pages (the signed-in one sits behind Cloudflare Access);
browsers other than Chrome; a real touch screen (a 390 px viewport was emulated); the picker's
System choice on a machine set to dark (System followed light here; Classic Light and Classic
Dark were each chosen in the picker). On the demo, four of the ten graphs' own toggles were
pressed one by one; the other six were only set through the global toggle. The note for a
graph with nothing to draw was seen only in `npm run test:views`.
