# time-track

Time Track: multi-timer day tracker at akshayprabhakant.com/time-track (Cloudflare Worker + D1, Access sign-in).

- A **Tracker** holds 1 to 15 **Timers** and has a **kind**, chosen from a dropdown when it
  is created: **Daily log** or **Running total**. It is fixed after that: no page and no API
  route changes it. The kind shows as a pill beside the tracker's name on its page, on its
  Charts page and on the Trackers list.
- **Running total**: no days. Its timers keep adding up until you clear them; there is no
  Start today, and nothing stops, saves or resets them. Its Charts page shows each timer's
  total, and below that any days it saved before it became a Running total.
- **Daily log**: **Start today** opens a **Day** for today's date, stamped with the date and
  time zone where it was pressed; one day per date. The next two points are about it.
- That **Open day** lasts exactly 24 hours from the moment it started, whatever the clock
  read then (start at 11:59 pm, and it ends at 11:59 pm the next day). At its end it closes
  itself: every running timer stops at the end, the day is saved into **History** and onto
  the **Charts page**, and the timers go back to zero until the next Start today (which is
  never pressed for you). Before its end, **Discard last day** deletes it for good.
- The close happens on the server, on the first request for that tracker after the end, so
  it holds with no tab open and the laptop shut, and counts no time past the end.
- Signed in, times live on the server as start and stop timestamps, so every tab, browser
  and device shows the same values, and they keep running with the laptop shut.
- Signed in, **Adjust time** on a tracker's page adds time to one timer or takes time off it,
  in whole minutes (up to 999 h 59 m at a time), showing the timer before and after first. A
  Daily log picks the day, open or already saved, and Charts show a saved day as adjusted; a
  Running total's amount goes on the timer's total. A timer never goes below zero (the
  adjustment is refused) and has no upper limit, nor has a day's total. Each adjustment is
  listed and can be undone.
- Visitors who never signed in get ten browser-only timers and sample graphs, and no way to
  adjust a time.

## Layout

- `backend/` — Python Worker (`time_track/`), D1 migrations, pytest via uv,
  `local_server.py` for development.
- `frontend/` — Next.js static export (basePath `/time-track`) served by `worker.js`,
  composed with the site's theme and site row by site-shell.
- `.github/workflows/` — `ci.yml`: tests, then on a merge to `main` a deploy to pre-prod
  (preprod.akshayprabhakant.com/time-track, behind sign-in) and nowhere else. `deploy.yml`:
  the deploy itself, for one environment. `release.yml`: started by hand, promotes the commit
  pre-prod is running to the live site. The shared checks are the `portfolio-app` tool's
  actions. `.github/scripts/`: `smoke.py`, the smoke check; `access_check.py`, this repo's
  own sign-in rules for the live host; `quiet_d1.py`, which runs the tool's database commands
  and keeps every row count out of the public log.
- `preprod/contact-columns.json` — which columns store a person's email address
  (`users.email`). In pre-prod's copy of the live data the tool replaces every such address
  but the owner's with a placeholder.

Setup, the Access split, pre-prod, releases and local development: [docs/deploy.md](docs/deploy.md).
Decisions, with the options rejected: [docs/adr](docs/adr/README.md).

## Tests

```sh
cd backend && uv run python -B -m unittest discover -s ../.github/scripts -p 'test_*.py'
cd backend && uv run pytest -q
cd frontend && npm run test:config && npm run test:lib && npm run test:worker && npm run build && npm run test:export
cd frontend && SITE_THEMES_DIR=/path/to/site-themes npm run test:views
```
