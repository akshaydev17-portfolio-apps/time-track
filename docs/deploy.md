# Deploying Time Track

A checklist, in order. A deploy refuses to run unless its host's sign-in layout from §A is in
place, so nothing under `/time-track` is ever exposed without its sign-in.

A merge to `main` deploys to pre-prod only (§E). The live site changes only in a release, which
a person starts by hand for one commit that pre-prod is running (§F).

**Status (2026-11-15): §A, §B and §C are done.** With the owner's approval they were applied
with `portfolio-app`: the Access apps `time-track (/time-track)` (Allow on `time-track/*`) and
`time-track (public)` (Bypass on exactly `time-track` and `time-track/_next/*`), the D1
database `time-track` (its id is committed in `backend/wrangler.jsonc`), and the GitHub
`production` environment with its two secrets. The steps below stay as the reference for
what each one is and how to redo it.

**Status (2026-12-29): the pre-prod twins exist.** With the owner's approval
`portfolio-app bootstrap --env preprod` created the D1 database `time-track-preprod` (its id is
committed in `env.preprod` of `backend/wrangler.jsonc`) and the GitHub `preprod` environment
with its five secrets, and set both environments to take jobs from `main` only. The two pre-prod
Workers are created by the first pre-prod deploy.

```
live (the top level of each wrangler.jsonc)
akshayprabhakant.com/time-track/api/*          → time-track-backend           (Python + D1 time-track)
akshayprabhakant.com/time-track*               → time-track-frontend          (static export)

pre-prod (env.preprod of each wrangler.jsonc)
preprod.akshayprabhakant.com/time-track/api/*  → time-track-backend-preprod   (Python + D1 time-track-preprod)
preprod.akshayprabhakant.com/time-track*       → time-track-frontend-preprod  (static export)

everything else, on either host                → unchanged
```

The routes come from the two `wrangler.jsonc` files (`backend/`, `frontend/`). The pre-prod
routes are the live paths on the other host, and nothing else. The frontend route ends in `*` because
Workers routes match the query string too, so only a trailing `*` catches `/time-track?x=1`;
it also catches paths like `/time-trackfoo`, which `worker.js` passes to the origin untouched.
No site-wide path (`/api/*`, `/_next/*`, `/vendors/*`) is claimed: the export's code lives
under `/time-track/_next/`.

Cost: Workers Free and D1's free tier. No Durable Objects or other paid feature. A visible
tracker page, or a Running total's Charts page, asks the API every 3 s (only while the tab is
visible), so one tab left open and visible all day is about 29,000 requests, against the free
plan's 100,000 a day.

## A. Cloudflare Access (done; the repo itself never changes Access)

The public page must stay reachable signed out, while every signed-in surface (the trackers
pages and the API) sits behind the same allowed-email list as the other apps. One Access app
over the whole prefix (what `portfolio-app bootstrap` makes) would hide the public page, so
the split is two applications. Cloudflare One → Access → Applications:

1. **`time-track (/time-track)`** — Add an application → Self-hosted.
   - Destination: domain `akshayprabhakant.com`, path `time-track/*`. Only this one: the bare
     `/time-track` goes to the public app below. `time-track/*` covers `/time-track/api/*`.
   - Session duration: 24 hours.
   - Login methods: One-time PIN (already enabled account-wide).
   - Policy: Action **Allow**, the same allowed-email list as the other apps. Attach the
     reusable policy that list lives in (`portfolio-app sign-in`), or Include → Emails with
     the same addresses as the Quiz Room's `Invited solvers`. Never Include "Login Methods:
     One-time PIN" alone: that lets any email in.
2. **`time-track (public)`** — Add an application → Self-hosted.
   - Destinations, both with domain `akshayprabhakant.com`: path `time-track`, and path
     `time-track/_next/*`. Nothing else.
   - One policy, `Time Track public page`: Action **Bypass**, Include → **Everyone**.
   - Leave everything else at its defaults.

Each public destination is more specific than `time-track/*`, so it wins; everything else
under `/time-track` stays signed in only. Then check (the Worker is not deployed yet, so the
public page itself is still a 404; what matters is that it is not the Access login):

```sh
curl -sI https://akshayprabhakant.com/time-track            # not a 302 to cloudflareaccess.com
curl -sI https://akshayprabhakant.com/time-track/workday    # 302 to <team>.cloudflareaccess.com
curl -sI https://akshayprabhakant.com/time-track/api/me     # 302 to <team>.cloudflareaccess.com
```

A release checks this before it builds or changes anything, twice, and must pass both:
`.github/scripts/access_check.py`, this repo's own rules, and
`portfolio-app check-access --env production`, the shared tool's. Each refuses any Bypass
application that reaches `/time-track` and holds anything beyond those two destinations, and
any signed-in path that does not resolve to an application with an Allow policy and no Bypass.
The repo's own check also refuses a public page that is behind sign-in, and a few layouts the
tool's check passes ([ADR 005](adr/005-pre-prod-and-release/005-pre-prod-and-release.md) lists
them). Adding a public page means editing the Access app, `PUBLIC_DESTINATIONS` in
`access_check.py` and the `public-path` list in `deploy.yml`; a test holds the two lists equal.

**Pre-prod has no public page.** One Access application, `preprod (all apps)`, covers the whole
of `preprod.akshayprabhakant.com` with the same allowed-email list, so `/time-track` asks for
sign-in there too. Time Track gets no Access application of its own on that host. A pre-prod
deploy checks that layout first (`portfolio-app check-access --env preprod`).

How a request is decided: the public page is static and identical for everyone; it asks
`/time-track/api/me` (signed in only), and shows the Trackers list when that answers, the demo
when Access redirects it to the login. The Worker reads identity from `ctx.access` only and
answers 401 to every API route without it.

## B. D1 (done)

Two databases: `time-track` (live) and `time-track-preprod` (its twin, made by
`portfolio-app bootstrap --env preprod`). What follows is how the live one was made.

```sh
cd frontend && npm ci && cd ../backend
../frontend/node_modules/.bin/wrangler d1 create time-track
```

Put the printed `database_id` into `backend/wrangler.jsonc` in place of
`REPLACE_AFTER_d1_create` and commit it (it is not a secret). A deploy applies
`backend/migrations/` itself, to its own environment's database.

## C. GitHub environments `production` and `preprod` (done)

Both take jobs from the `main` branch only. `preprod` was made by
`portfolio-app bootstrap --env preprod`: the same two secrets as below, plus
`CF_ACCESS_CLIENT_ID` and `CF_ACCESS_CLIENT_SECRET`, the Access service token `preprod-checks`
that lets a deploy's smoke check through the pre-prod sign-in gate, and `PREPROD_OWNER_EMAIL`,
the one stored address a copy of the live data keeps (§E). To change it:
`gh secret set PREPROD_OWNER_EMAIL --env preprod`. `production` was made by hand:

Settings → Environments → New environment `production`, with two environment secrets:

- `CLOUDFLARE_ACCOUNT_ID`
- `CLOUDFLARE_API_TOKEN`: the narrow deploy token. It needs Account · Workers Scripts · Edit,
  Zone · Workers Routes · Edit (on akshayprabhakant.com), Account · D1 · Edit, and Account ·
  Access: Apps and Policies · Read (a deploy reads the Access apps; it never edits them).

## D. site-shell

The frontend binds the `site-shell` Worker (akshaydev17-portfolio-apps/site-themes) for the theme and the
site row; it is already deployed. The pre-prod frontend binds `site-shell-preprod`, which adds
a small PRE-PROD ribbon to every page it composes. Until Time Track is added to site-themes' app list (a
separate follow-up there), site-shell leaves the row as this app draws it, which already
shows "Time Track" last and current.

## E. A merge deploys to pre-prod

Push to `main`. `ci.yml` runs the tests, then calls `deploy.yml` for `preprod` with the merge
commit. A manual run of `deploy.yml` on `main` (Actions → Deploy → Run workflow) deploys
main's head to pre-prod again. Neither can reach the live Workers or the live database.

The deploy job, in order: its Guard; `check-env` (the pre-prod environment of each
`wrangler.jsonc` shares nothing with the live Worker); `check-access` (the pre-prod hostname is
behind its one sign-in app); the frontend build; the API Worker's install and a dry-run
bundle, which uploads nothing; pending migrations on `time-track-preprod`;
the API Worker, then the frontend Worker, each tagged with the commit; `verify-deploy`
(Cloudflare says both run that commit); the smoke check on the pre-prod host
(`.github/scripts/smoke.py`).

**Pre-prod's data is a copy of the live data.** When a migration is pending, the deploy first
replaces `time-track-preprod` with a copy of `time-track`, so the migration is rehearsed on
today's rows at the live schema level. The first pre-prod deploy does this too: the twin starts
empty, so every migration is pending. Between migrations the copy is not refreshed; to refresh
it, run `deploy.yml` by hand with `refresh` ticked. Anything typed into pre-prod is lost at the
next copy. Time Track sends no email and calls no other service, from either host. The copy
passes through the GitHub runner, which keeps the dump outside the checkout and deletes it.

**A copy holds nobody's stored email address but the owner's.** Straight after the import the
shared tool rewrites `users.email`, the column `preprod/contact-columns.json` declares: the
owner's row keeps its address, so the owner signed in on pre-prod sees their own trackers, and
every other row gets `user-<id>@preprod.invalid`. It then proves it, and the log says
`contact columns: users.email: placeholders verified: yes`; if the proof fails, the copy is
emptied and the deploy fails. The owner's address is the `preprod` environment's secret
`PREPROD_OWNER_EMAIL` (§C) and is handed only to the two steps that may copy. Names of trackers
and timers, days and times are copied as they are. A migration that adds a column for an
address adds it to `preprod/contact-columns.json` in the same pull request, or the tests fail
when the column is named after mail, an address or a contact; a column that stores an address
under another name is the author's to declare. Anyone but the owner who signs in on pre-prod
finds an empty account, and their signing in stores their address there until the next copy.

**This repository's logs are public, so a deploy prints no figure about the data.** The copy
and the migrations are the shared tool's `seed` and `migrate`, run through
`.github/scripts/quiet_d1.py`: after a copy the log says `counts match: yes` (or `no`, and the
step fails); after a migration it names the tables whose row count changed. To see the counts,
run the same command against a local database on your own machine.

A red pre-prod deploy is fixed or reverted before anything else merges: until a pre-prod deploy
of a commit ends green, that commit cannot be released.

## F. A release promotes one commit to the live site

Only on the owner's word for that release. Then:

```sh
gh workflow run release.yml --ref main -f sha=<the full sha pre-prod is running>
```

`release.yml` calls `deploy.yml` for `production`. Its release gate passes only when the commit
is on `main`, GitHub's newest `preprod` deployment of it succeeded, and Cloudflare says both
pre-prod Workers are running it now. Then the same steps as §E, against the live names:
`check-access` for the split of §A, both builds, pending migrations on `time-track` (the Time
Travel bookmark to restore to is printed first), the API Worker, the frontend Worker,
`verify-deploy`.

The release job requests nothing from the live host: Cloudflare answers GitHub's runners with
403 on this zone. After a release, from any other machine, signed out:

```sh
python3 .github/scripts/smoke.py https://akshayprabhakant.com --host live
```

**Rolling back.** `portfolio-app rollback --env production --to <the last released commit>`
puts both Workers back on the versions tagged with that commit; it does not touch the database.
So a migration only adds in the release that introduces it, and old code keeps running on the
new schema. Restoring the database to the bookmark a release printed loses every write since.

## Local development

```sh
cd backend && uv sync && uv run python local_server.py      # API on 127.0.0.1:8787
cd frontend && npm ci && NEXT_PUBLIC_API_BASE=http://127.0.0.1:8787 npm run dev
```

Open http://localhost:3000/time-track. The pages call the API at `NEXT_PUBLIC_API_BASE`
(without it they would ask `next dev` itself, which has no API), and `local_server.py` takes
changes only from the pages' origin, `ALLOWED_ORIGIN` (default `http://localhost:3000`), so
open the pages at exactly that address.

`next dev` has no `worker.js`, so tracker URLs (`/time-track/<slug>`) do not resolve there and
the page has no theme or site row. For the real thing, build against the local API and run
the Worker with site-shell (`SITE_THEMES_DIR` is a checkout of akshaydev17-portfolio-apps/site-themes):

```sh
ALLOWED_ORIGIN=http://127.0.0.1:8788 uv run python local_server.py   # in backend/
NEXT_PUBLIC_API_BASE=http://127.0.0.1:8787 npm run build             # in frontend/
npx wrangler dev -c wrangler.jsonc -c "$SITE_THEMES_DIR/shell/wrangler.jsonc" --ip 127.0.0.1 --port 8788
```

Open http://127.0.0.1:8788/time-track, the `ALLOWED_ORIGIN` given above.

`local_server.py` documents its dev-only switches (signed out, moving its clock past a day's
24-hour end).
`npm run test:views` does all of this itself and clicks through every view.
