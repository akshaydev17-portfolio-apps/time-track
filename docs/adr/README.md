# Architecture decision records

Every decision about Time Track is recorded here, one folder per decision, in Nygard form
(context, decision, consequences) with the options that were rejected, who rejected each and
why. A folder holds the parent record and, later, any child records that refine it.

Numbers are given in order and never reused. A record is not edited once accepted, except to
mark it superseded and link the record that replaces it.

## By feature

| Feature | Record | Status | Date |
| --- | --- | --- | --- |
| Charts: previous 7-day median line and its toggles | [001 Previous-week median line](001-previous-week-median-line/001-previous-week-median-line.md) | Accepted; superseded in part by 004 | 2026-12-14 |
| Charts: markers and a hover readout for the previous 7-day median line | [001.1 Median line markers and readout](001-previous-week-median-line/001.1-median-line-markers-and-readout.md) | Accepted; superseded in part by 004 | 2026-12-21 |
| Trackers: a kind, Daily log or Running total, chosen at creation | [002 Tracker kind](002-tracker-kind/002-tracker-kind.md) | Accepted | 2026-12-22 |
| Timers: the signed-in owner adds time to one timer or takes time off it, with undo | [003 Adjust a timer's time](003-adjust-timer-time/003-adjust-timer-time.md) | Accepted | 2026-12-22 |
| Charts: the median line counts the day itself (the last 7 day median, *d* − 6 to *d*) | [004 Last 7 day median window](004-last-7-day-median-window/004-last-7-day-median-window.md) | Accepted | 2026-12-23 |
| Delivery: a merge deploys to pre-prod only; a release, started by hand, promotes the commit to the live site | [005 Pre-prod and release](005-pre-prod-and-release/005-pre-prod-and-release.md) | Accepted | 2026-12-29 |

## By milestone

The repository has no milestones yet. Records made outside a milestone are listed here.

| Milestone | Records |
| --- | --- |
| none | [001](001-previous-week-median-line/001-previous-week-median-line.md), [001.1](001-previous-week-median-line/001.1-median-line-markers-and-readout.md), [002](002-tracker-kind/002-tracker-kind.md), [003](003-adjust-timer-time/003-adjust-timer-time.md), [004](004-last-7-day-median-window/004-last-7-day-median-window.md), [005](005-pre-prod-and-release/005-pre-prod-and-release.md) |
