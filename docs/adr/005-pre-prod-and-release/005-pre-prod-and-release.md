# 005. A merge deploys to pre-prod only; a release, started by hand, promotes the commit to the live site

- **Status:** Accepted
- **Date:** 2026-12-29
- **Milestone:** none (the repository has no milestones)
- **Tickets:** none (the repository has no issues)
- **Record:** parent record. It changes how code and data reach the live site, and no page.

## Context

Until now a merge to `main` was a release: `ci.yml` ran the tests and then deployed the API
Worker and the frontend Worker to the live site, applying any new migration to the live
database on the way. Nothing ran on Cloudflare before it ran live.

On 2026-12-28 the owner approved one pre-prod design for every app on akshayprabhakant.com:
one hostname, `preprod.akshayprabhakant.com`, with the same paths as the live site, behind one
sign-in for the whole host; twin Workers and a twin database for every app; the shared steps
taken from the `portfolio-app` tool's actions. The owner's words, answering the design's seven
calls:

> for the 7 calls: 1. i approve 2. yes 3. (f) renewed monthly 4. (a) 5. (a) 6. (a) 7. yes, the
> same list of admin emails

Call 4 (a) is: copy the live data into pre-prod, automatically. On 2026-12-29 the owner
replaced call 5:

> i guess the preprod to prod wont be automatic, i.e. i will tell u because isnt that why
> preprod to prod exists in the first place.

So a merge deploys to pre-prod only, and a release to live happens only on the owner's word for
that release. The site shell (site-themes) and the election atlas are already on pre-prod. Time
Track is next: the plainest app with two Workers, one of them a Python Worker, and the first
one that holds a person's own data.

Facts that shaped the change:

- Wrangler copies `routes`, `workers_dev`, `preview_urls` and `triggers` from the top level of
  a config into an environment that does not state them, and copies no binding. An
  `env.preprod` that says nothing would deploy a Worker that takes the live routes.
- The tool's release gate reads GitHub's newest `preprod` deployment record for a commit, and
  GitHub makes such a record for every job that names that environment.
- Cloudflare's bot protection answers GitHub's runners with 403 on the live zone (site-themes
  records this in its deploy workflow), and neither Time Track Worker has a `workers.dev`
  address.
- The twins were created on 2026-12-29 with the owner's standing approval (call 6 (a)), by
  `portfolio-app bootstrap --env preprod`: the database `time-track-preprod`, the GitHub
  environment `preprod` with the deploy token and the Access service token, and both
  environments restricted to jobs from `main`. This change created nothing on Cloudflare or in
  GitHub's settings.

## Options considered

**The deploy job**

1. One job deploys both Workers. *(chosen)*
2. One job per Worker, as `ci.yml` had.

**When pre-prod's database is replaced by a copy of the live one**

3. Before a pending migration runs, and when a person asks for it on a manual run. *(chosen;
   the design, sections 7.2 and 7.3)*
4. On every pre-prod deploy, as the election atlas does.
5. Never: made-up rows (the design's call 4 (c)).
6. A copy with people's addresses cleared (the design's call 4 (b)).

**Who applies a migration to the live database**

7. The release itself, as its first change to anything live. *(chosen; the design)*
8. A separate workflow run by hand before the release, as the election atlas has.

**The sign-in check before a deploy**

9. The tool's `check-access` action for both hosts, and the repo's own `access_check.py`
   deleted. *(chosen)*
10. Keep `access_check.py` beside it for the one case the tool does not refuse.

**Checking the deployment after it**

11. Pre-prod: a smoke check from the job, with the service token. Live: nothing requested from
    the job, which says so; the same script run from another machine. *(chosen)*
12. A smoke check of the live host from the release job.
13. A `workers.dev` address on the live Workers to check instead.

**Starting a release**

14. By hand, on the owner's word, for one commit. *(chosen; the owner, 2026-12-29)*
15. Automatically when pre-prod is green (the design's first answer to call 5).

## Decision

**Names.** Derived, never chosen: the Workers `time-track-backend-preprod` and
`time-track-frontend-preprod` (wrangler appends the environment's name), the database
`time-track-preprod`, the shell binding `site-shell-preprod`, the GitHub environment `preprod`.

**Paths.** On either host Time Track claims `/time-track*` (frontend) and `/time-track/api/*`
(API) and nothing else. `env.preprod` in each `wrangler.jsonc` states the live path on the
pre-prod host and no other route, no `workers.dev` address, no preview address and no cron. No
site-wide route exists and no other app's route is named.

**Three workflows.**

- `ci.yml`: the tests, on every pull request and push. On a push to `main` that passes them it
  calls `deploy.yml` for `preprod` with the merge commit.
- `deploy.yml`: one job, for one environment. Its steps, in order: Guard; the release gate
  (production only); `check-env`; `check-access`; the frontend build; `seed` (pre-prod, on
  request); `migrate`; the API Worker; the frontend Worker; `verify-deploy`; the smoke check
  (pre-prod). A manual run offers `preprod` only.
- `release.yml`: started by hand with a commit; calls `deploy.yml` for `production`.

The tool's actions are named at exactly `@v2.0.0` on every line. `.github/dependabot.yml` is
the election atlas's: Dependabot checks the actions daily, proposes a new version of the tool
at once and alone, and groups every other action's upgrade into one pull request after its
3-day wait. An upgrade of the tool then goes through pre-prod and a release like any change.

**Which job touches which database.** `time-track` is the live database, `time-track-preprod`
its twin.

| Workflow and trigger | Job | `time-track` (live) | `time-track-preprod` |
| --- | --- | --- | --- |
| `ci.yml`, pull request | `test` | nothing: no token, no secret; tests use local SQLite | nothing |
| `ci.yml`, manual run | `test` | nothing | nothing |
| `ci.yml`, push to `main` | `test` | nothing | nothing |
| `ci.yml`, push to `main` | `deploy-preprod` → `deploy.yml` `deploy` for `preprod` | **read only**, and only when a migration is pending: one `wrangler d1 export` | when a migration is pending: emptied, refilled from the export, then the migration applied. Otherwise read (the foreign-key check). Then served by the pre-prod API Worker |
| `deploy.yml`, manual run (`preprod` is the only choice) | `deploy` | read only: one export, when `refresh` is ticked or a migration is pending | as above; with `refresh`, emptied and refilled first |
| `release.yml`, manual run | `production` → `deploy.yml` `deploy` for `production` | **written**: the commit's pending migrations, after the Time Travel bookmark is printed; then served by the live API Worker | not written. The release gate reads the pre-prod Workers' versions, not the database |

So one step writes the live database, `migrate` with `env: production`, and three things keep
a merge away from it, each inside the workflow:

1. `ci.yml` passes the word `preprod`, written out, and a manual run of `deploy.yml` offers no
   other choice.
2. The Guard refuses `production` unless the event that started the run is
   `workflow_dispatch`. A merge is a `push`.
3. The step's own `if` repeats both, and the release gate runs before it.

A merge does read the live database when it carries a migration. D1's documentation says a
running export blocks other requests to the database, so the live app waits for the length of
that export. The database is small; how long the wait is has not been measured.

**The copy of the live data (call 4 (a)), and what this change makes happen.** Time Track's
rows are a person's own: their email address, their trackers' and timers' names, their days and
times. The design's answer is followed as written:

- The first pre-prod deploy copies all of it. The twin starts empty, so every migration is
  pending, and `migrate` first replaces `time-track-preprod` with a copy of `time-track`.
- After that the copy is made again before each new migration is rehearsed, and when a person
  runs `deploy.yml` by hand with `refresh` ticked. Never on a schedule, and not on a merge
  that carries no migration.
- The copy is made on a GitHub runner and this repository's logs are public. The tool prints
  table names and row counts and no row, keeps the dump outside the checkout, and deletes it in
  the same step; when a command fails it prints wrangler's error reason and never a statement.
  The row counts are public: anyone can read how many users and trackers there are.
- No address is cleared and no row is removed from the copy (that was call 4 (b), which the
  owner did not choose). There is no `preprod/after-seed.sql`: the tables hold no key, token or
  address to send anything to, and the app sends no email.
- The copy is reached only through the pre-prod sign-in, which admits the same people as the
  live one, and each of them sees only their own rows, as on the live site.
- Anything typed into pre-prod is lost at the next copy.

**What a request made with the pre-prod machine token looks like to the API.** The service
token `preprod-checks` passes the sign-in gate. The API then does its own check, in
`backend/time_track/`:

- `entry.py` asks `auth.access_identity(ctx, path)` for an email on every request. That reads
  `ctx.access.getIdentity()` and takes its `email`. It reads no request header: not
  `Cf-Access-Authenticated-User-Email`, not the Access token, and not the service token's two
  headers, because a client can write those itself.
- If `ctx.access` is missing, if the lookup throws, or if the identity has no email (tried
  twice, 0.1 s apart), the answer is `None`.
- `api.handle` answers `401 {"error": "not signed in"}` to every path under
  `/time-track/api` when the email is `None`, before any route runs and before any statement
  reaches the database (`upsert_user` is called only after that).

A service token stands for a machine and has no email, so by the code every API route answers
it 401 and it can neither read nor write a row. The smoke check asserts exactly that, on two
routes, and fails if either answers 200. Two things are not shown by the code: whether
Cloudflare sets `ctx.access` at all for a service-token request, and what `getIdentity()`
returns for one. The 401 is the same either way; the Worker's log line
(`access_identity_missing`, with `access-missing`, `no-email` or `identity-threw`) will say
which on the first pre-prod deploy.

The cost: no automatic check on pre-prod exercises anything a signed-in person does. That part
is checked by a person signed in, in a browser, and by the local suites.

## Rejected options and why

- **2, one job per Worker.** Rejected by the implementer. The release gate reads the newest
  `preprod` record of a commit, and each job with that environment makes one; `verify-deploy`
  and the gate judge both Workers together. With two jobs, a merge deployed between them would
  leave a release with the API on one commit and the pages refused. One job makes one record,
  which ends in success only when both Workers are deployed, confirmed and smoke-checked.
- **4, copy on every pre-prod deploy.** Rejected by the implementer, following the approved
  design. The election atlas does it because its live database changes through imports that
  pre-prod must show. Here it would block the live database for an export on every merge and
  wipe whatever was typed into pre-prod each time, for nothing.
- **5 and 6, made-up rows, or a copy with addresses cleared.** Not chosen by the owner, who
  answered call 4 with (a).
- **8, a separate workflow for live migrations.** Rejected by the implementer, following the
  design. The election atlas has one because its release never writes its database. Here it
  would be a second hand-started step whose order someone has to remember, the trap the design
  was written to remove.
- **10, keeping `access_check.py`.** Rejected by the task's specification: the tool's actions
  replace each repo's own copy, so the rule lives in one place. It costs one refusal; see
  Consequences.
- **12, a smoke check of the live host from the release job.** Rejected by the implementer.
  A runner is answered 403 on the live zone, so the check could not tell a working page from a
  broken one, and a check that cannot fail for the right reason is worse than none.
- **13, a `workers.dev` address on the live Workers.** Rejected by the implementer. It would
  put the API at an address outside Cloudflare Access.
- **15, releasing automatically.** Rejected by the owner on 2026-12-29, in the words quoted
  above.

## Where the design and the merged tool and repos disagree, and which was followed

The design is `pf-preprod-pattern/report.md`, approved on 2026-12-28. Where it and the merged
tool (`my-skills-package` at `v2.0.0`), election-atlas or site-themes differ, the tool and the
repos were followed, except on the second point.

| The design says | The tool and the repos do | Followed |
| --- | --- | --- |
| `release.yml` runs the release gate, then calls `deploy.yml` (5.4) | the gate is a step of the job that deploys, so nothing that calls `deploy.yml` reaches live around it | the repos |
| pre-prod is refreshed before a pending migration and on request (7.3) | the election atlas copies on every pre-prod deploy | the design, as the task says; the atlas's reason is its imports |
| `deploy.yml` takes any `sha` when dispatched (5.4) | a manual run deploys pre-prod only, and only the commit it was started on | the repos |
| the smoke check is skipped, and shown as skipped, without the service token (5.4) | the Guard refuses a pre-prod deploy without the token, so the check never silently does not run | the repos |
| the smoke check runs in both environments (5.4) | site-themes requests nothing from the live zone from a runner | the repos; the release job says what it did not check |
| `check-access --env production` checks what each `access_check.py` checked (5.4, 10.1) | it differs from this repo's script in two cases (below) | the tool |
| `check-env` reads the config files (5.3) | from `v2.0.0` it also requires that the GitHub environments `preprod` and `production` take jobs from `main` only | the tool |

## Consequences

- **Merging is no longer releasing.** `main` is what pre-prod runs. What the live site runs is
  the last released commit, and Cloudflare can say which (the version's tag).
- **The merge of this change is the first real pre-prod deploy**, and with it the first copy of
  the live data into `time-track-preprod`. It deploys nothing to the live site. The live Workers
  keep their current versions, which carry no commit tag, until the first release.
- A red pre-prod blocks releases of this repository until it is fixed or reverted.
- **One refusal is lost.** `access_check.py` refused a deploy when the public page was behind
  sign-in (one Allow app over the whole prefix, which is what `portfolio-app bootstrap` makes
  by default). The tool's check passes that layout: it requires only that a public path resolves
  to some app. Nothing private is exposed by it; the signed-out demo would stop loading and no
  deploy would say so. The fix belongs in the tool (a `--public-path` that must resolve to an
  app with a Bypass policy) and is not part of this change.
- **One layout is refused that was passed before.** The tool compares destinations as
  Cloudflare returns them. `access_check.py` first removed `https://`, lower-cased the host and
  dropped a trailing slash. A destination written `…/time-track/` is a different path to Access
  and the tool refuses it. The live layout, as the account returns it today, passes both.
- The signed-out public page cannot be looked at on pre-prod: everything there is behind
  sign-in. It is covered by `frontend/views.test.mjs` locally and by the live site.
- The API's behaviour for a signed-in person is not checked by any machine on pre-prod (see
  the machine token, above).
- A migration must only add in the release that introduces it. A rollback puts the Workers
  back and leaves the database, so the older code has to run on the newer schema.
- The old `ci.yml` cancelled a run on `main` when a newer push arrived, which could stop a
  deploy halfway. Runs on `main` now queue.
- Not built here: feature switches, the rollback rehearsal on pre-prod, any page or behaviour
  change, and anything for the other apps.

## Evidence

What was run, on 2026-12-29, on the implementer's machine, with no Cloudflare token and no
write to Cloudflare or GitHub:

- **The tool's `check-env`**, `v2.0.0`, on the two configs, reading files only: both pass. With
  the placeholder still in place it refused the API config under rule C5, and nothing else.
- **`frontend/config.test.mjs`** (6 tests): both configs as wrangler 4.152.0's own reader
  resolves them. Each pre-prod Worker has one route, on the pre-prod host, at the app's own
  path; no `workers.dev` or preview address; no cron; the database `time-track-preprod` under an
  id that is not the live one; the shell `site-shell-preprod`. Each live Worker's resolved
  routes, addresses and bindings are pinned. Separately, each live Worker's whole resolved
  config was compared with `main`'s (commit `0ba468d`) and is identical, 46 and 48 keys, with
  the path-valued keys `main` and `assets` left out.
- **Dry runs**, nothing uploaded: `pywrangler deploy --dry-run --env preprod` bundles the Python
  Worker and lists the binding `env.DB (time-track-preprod)`; without `--env` it lists
  `time-track`. `wrangler deploy --dry-run --env preprod` lists `env.SHELL
  (site-shell-preprod)`; without `--env`, `site-shell`. `--tag` and `--message` are accepted
  through pywrangler. `ci.yml` repeats the four dry runs on every pull request.
- **`.github/scripts/test_workflows.py`** (38 tests): the three files parsed, and the Guard run
  as bash with a runner's variables. It refuses `production` for every event but a manual
  dispatch, any ref but `main`, a short sha, a pre-prod deploy of another commit, a missing
  deploy secret and a pre-prod deploy without the service token. The rest hold the table above:
  who calls `deploy.yml` with what, which steps write a database and under which conditions,
  the order of the steps, the gate before any file of the commit runs, the deploy commands, the
  tool's version on every line, and the Dependabot file.
- **`.github/scripts/test_smoke.py`** (30 tests): the smoke check against a stand-in host. It
  passes a sound deployment of each kind and fails on each thing broken: no token, a refused
  token, Cloudflare's own 403, a page not composed, a page composed by the wrong shell, a
  missing script, an unmapped tracker address, an API that answers the machine token 200, an
  API route that does not reach the API, a path outside the app served as the app. The token is
  sent to the base URL's host only, a redirect is never followed, pre-prod mode refuses any
  host but the pre-prod one, and no body is printed.
- **Nine deliberate breaks**, one at a time, in a workflow file or in `smoke.py` (the Guard
  letting a merge reach production, `migrate` taking its environment from an input, `seed`
  not limited to pre-prod, `ci.yml` asking for production, a moving tag, a manual run offering
  production, the smoke check accepting an API 200, the token sent to any host, the ribbon not
  required): each failed at least one test.
- **The smoke check's live mode against the real live site**, signed out, GET requests only:
  all five checks passed. That is the live site as it is today, before this change.
- **`access_check.py` and the tool's `check-access --env production` on the 14 layouts of this
  repo's own fixtures**, with the inputs `deploy.yml` passes: 12 are judged the same, the live
  layout among them; the two that differ are the two under Consequences.
- The existing suites: `backend` pytest, and the frontend's library, Worker, export and views
  tests, unchanged and passing.

What none of that shows, and only the first real pre-prod deploy can:

- That GitHub runs the files as written: the called workflow's permissions and environment
  secrets, the event name a called workflow sees, the `refresh` input, and the `check-env`
  action reading the two environments with a pull request's token.
- The tool's `migrate` and `seed` against a remote D1 through a Python Worker's config. The old
  deploy ran `wrangler d1 migrations apply` on this config with the same wrangler version, at
  the top level; `--env preprod`, the export and the import of the copy were never run here.
- That the remote export carries the migrations table, so the copy arrives at the live schema
  level and nothing is left to apply. If it does not, `migrate` fails on the twin and the live
  database is untouched.
- `pywrangler deploy --env preprod` for real: the Worker created, its route attached on a
  hostname another Worker holds as a Custom Domain, and the API's route winning over the
  frontend's there as it does live.
- That the service token passes the gate for these paths from a runner, that
  `site-shell-preprod` composes this app's pages with the ribbon, and that the API answers the
  token 401.
- `verify-deploy` and the release gate over two Workers.
- That the API recognises the owner on the pre-prod host (`ctx.access` behind a whole-host
  Access app). That needs a person signed in, in a browser.

And only the first release can show:

- The gate passing for a real commit, and refusing one pre-prod is not running.
- `check-access --env production` on the account's real answer.
- `migrate` on the live database (with nothing pending, the foreign-key check alone) and the
  first tagged versions of the live Workers.
- The live smoke check from a machine outside GitHub's runners, after the release.
