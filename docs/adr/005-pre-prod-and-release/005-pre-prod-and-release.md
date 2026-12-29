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
- This repository is public, so the log of every workflow run is public. The tool's
  `migrate` and `seed` print each table's row count, and a workflow cannot filter what an
  action prints.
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

**Other people's stored email addresses in a copy**

19. Every stored address but the owner's is replaced by a placeholder, by the tool from
    `v4.0.0` on. *(chosen; the owner's rule for every app, 2026-12-29)*
20. Kept as copied. (What this record first said, on the same day, when the tool had nothing
    for it.)
21. A rewrite of this repository's own, in `preprod/after-seed.sql`.

**Who applies a migration to the live database**

7. The release itself, as its first change to anything live. *(chosen; the design)*
8. A separate workflow run by hand before the release, as the election atlas has.

**The sign-in check before a deploy**

9. The tool's `check-access` action for both hosts, and the repo's own `access_check.py`
   deleted.
10. The tool's `check-access` for both hosts, and `access_check.py` kept beside it for the
    live host, because it refuses layouts the tool's check passes. *(chosen)*

**Checking the deployment after it**

11. Pre-prod: a smoke check from the job, with the service token. Live: nothing requested from
    the job, which says so; the same script run from another machine. *(chosen)*
12. A smoke check of the live host from the release job.
13. A `workers.dev` address on the live Workers to check instead.

**Starting a release**

14. By hand, on the owner's word, for one commit. *(chosen; the owner, 2026-12-29)*
15. Automatically when pre-prod is green (the design's first answer to call 5).

**What the two database commands print in a public log**

16. The tool's `migrate` and `seed` at the same version, run through a script of this repo
    that prints no count. *(chosen)*
17. The tool's `migrate` and `seed` actions as they are.
18. Wait for a version of the tool that prints no count.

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
  (production only); `check-env`; `check-access`; the frontend build; the API Worker's install
  and dry-run bundle, so nothing is left to download for the first time once a database is
  migrated; `seed` (pre-prod, on request); `migrate`; the API Worker; the frontend Worker;
  `verify-deploy`; the smoke check (pre-prod). A manual run offers `preprod` only.
- `release.yml`: started by hand with a commit; calls `deploy.yml` for `production`.

The tool's actions `check-env`, `check-access`, `release-gate` and `verify-deploy` are named
at one exact version on every line: `@v4.0.0` (first `@v2.0.0`; `v4.0.0` is the first version
that replaces addresses in a copy, below). `.github/dependabot.yml`
is the election atlas's: Dependabot checks the actions daily, proposes a new version of the
tool at once and alone, and groups every other action's upgrade into one pull request after
its 3-day wait. An upgrade of the tool then goes through pre-prod and a release like any
change.

**The two database commands and the public log.** `migrate` and `seed` are the same tool's,
at the version those lines name, but not run as actions: `.github/scripts/quiet_d1.py` clones
the tool at that tag, runs its command line (`action migrate`, `action seed`, the entry point
the actions themselves call) and prints its lines through a filter:

- after a copy of the live database: `counts match: yes`. The tool has compared every table
  of the copy with the export, row count by row count. If they differ: `counts match: no`,
  and the step fails;
- after a migration: the names of the tables whose row count changed, and no count;
- as the tool wrote them, the lines whose numbers are about the migration files and not the
  rows (how many are applied or pending, which is being applied), and the Time Travel
  bookmark, which is a point in the database's history to restore to;
- every other line, an error for one, with each number shown as `#`.

So a number from the tool reaches the log only in a line whose shape the script knows. The
script reads the version from `deploy.yml` and refuses when the lines there name two versions
or a moving tag, so Dependabot's upgrade moves the commands with the actions. Nothing else
this change prints is a figure about the data: the smoke check prints statuses, and the two
deploys print bundle sizes and binding names.

**Which job touches which database.** `time-track` is the live database, `time-track-preprod`
its twin.

| Workflow and trigger | Job | `time-track` (live) | `time-track-preprod` |
| --- | --- | --- | --- |
| `ci.yml`, pull request | `test` | nothing: no token, no secret; tests use local SQLite | nothing |
| `ci.yml`, manual run | `test` | nothing | nothing |
| `ci.yml`, push to `main` | `test` | nothing | nothing |
| `ci.yml`, push to `main` | `deploy-preprod` → `deploy.yml` `deploy` for `preprod` | **read only**, and only when a migration is pending: one `wrangler d1 export` | when a migration is pending: emptied, refilled from the export, then the migration applied. Otherwise read (the migrations table and the foreign-key check). Then served by the pre-prod API Worker |
| `deploy.yml`, manual run (`preprod` is the only choice) | `deploy` | read only: one export, when `refresh` is ticked or a migration is pending | as above; with `refresh`, emptied and refilled first |
| `release.yml`, manual run | `production` → `deploy.yml` `deploy` for `production` | **written**: the commit's pending migrations, after the Time Travel bookmark is printed; then served by the live API Worker | not written. The release gate reads the pre-prod Workers' versions, not the database |

So one step writes the live database, `quiet_d1.py migrate production`, and three things keep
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
- The copy is made on a GitHub runner and this repository's logs are public. The tool keeps
  the dump outside the checkout and deletes it in the same step, and prints no row; when a
  command fails it prints wrangler's error reason and never a statement. The row counts it
  would print are kept out of the log (above): the log says `counts match: yes` or `no`.
- **A copy holds nobody's stored email address but the owner's.** The owner decided this for
  every app on 2026-12-29, after this record first said addresses were kept as copied, and the
  tool does it from `v4.0.0` on. Straight after the import, before the copy is checked, it
  rewrites the columns the app declares: a row whose value is the owner's address keeps it, so
  the owner signed in on pre-prod sees their own data; every other row gets
  `user-<id>@preprod.invalid`, which no mail can reach. Then it proves it: it asks the copy for
  the values that are not their own row's placeholder, and each must be the owner's address.
  If the rewrite or the proof fails, the tool empties `time-track-preprod` again. After a
  rehearsed migration it proves the column once more, so a migration that writes an address
  into it fails the deploy.
- **The declaration** is `preprod/contact-columns.json`: for the live database `time-track`,
  the column `users.email`, with `id` as the row's key. It is the one column of the schema
  that stores an address (`backend/migrations/0001_init.sql`), `id` is the table's primary
  key, so the placeholders are distinct and `users.email` stays `UNIQUE`. The tool's
  `check-env`, in every run of the tests and before every deploy, refuses a repository with a
  database and no entry for it. A migration that adds a column for an address declares it in
  the same pull request; an entry goes only after the release that drops its column from live.
- **The owner's address** is the secret `PREPROD_OWNER_EMAIL` of the GitHub `preprod`
  environment, set by `portfolio-app bootstrap --env preprod` from the tool's config on the
  owner's machine. It is nowhere in this repository. `deploy.yml` hands it, as that
  environment variable, to the two steps that may copy (`seed` on request, and the pre-prod
  `migrate`) and to nothing else; that variable is what the `preprod-owner-email` input of the
  tool's two actions sets. The tool never prints it and puts it on no command line. Without it
  the tool refuses before anything is copied. `migrate` for `production` copies nothing, is
  not given it and does not read it.
- **What the log says about it**, as the tool wrote it:
  `contact columns: users.email: placeholders verified: yes`, and after a rehearsed migration
  `after the migration, contact columns: users.email: placeholders verified: yes`. A `no`
  fails the step.
- **What the rule does not cover.** Only the declared column is rewritten. The names of
  trackers and timers, days and times are copied as they are, and a name a person typed may
  itself hold an address. For a few seconds between the import and the rewrite the twin holds
  the copied addresses. With the secret holding the wrong address every row is replaced, the
  proof passes, and the owner finds an empty account on pre-prod: the tool cannot tell that
  from an owner with no data.
- **Who sees what in pre-prod.** The copy is reached only through the pre-prod sign-in. The
  owner, signed in, finds their own rows. Anyone else that sign-in admits finds an empty
  account: their copied rows belong to a placeholder address now, and the API makes a new
  `users` row for an address it does not know (`backend/time_track/store.py`), so their
  signing in stores their real address in pre-prod until the next copy.
- There is no `preprod/after-seed.sql`: the tables hold no key or token. No row is removed, so
  every table keeps the live row count and a migration is rehearsed on the same rows.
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

**Nothing in Time Track reaches outside the system, from pre-prod or from live.** So nothing
had to be switched off in pre-prod or pointed at the owner. The evidence:

- Both configs, as wrangler 4.152.0 resolves them for the live Workers and for `env.preprod`:
  no `send_email` binding, no cron (`env.preprod` states `"triggers": { "crons": [] }`, and the
  live Workers have none), no queue, no variable, no secret, no key-value store, bucket or
  Durable Object. The API Worker's one binding is its database. The frontend Worker's one
  binding is `SHELL`, the site's own shell Worker (`site-shell-preprod` in pre-prod).
- The API's code (`backend/time_track/`) makes no request of its own: its one handler is
  `fetch` (`entry.py`), it has no `scheduled` handler, and nothing in it opens a connection.
- The frontend Worker (`frontend/worker.js`) calls `env.SHELL.fetch`, `env.ASSETS.fetch` and,
  for a path that is not Time Track's, `fetch(req)`: the same request passed on to the same
  host.
- The pages call the API on their own origin, and `/cdn-cgi/access/logout` on their own
  origin to sign out.
- `portfolio-app check-env` passes both configs: each pre-prod Worker "shares nothing with"
  its live one.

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
  answered call 4 with (a). The owner's later rule (19) replaces other people's addresses and
  keeps the owner's own.
- **20, addresses kept as copied.** Replaced by the owner's rule of 2026-12-29, before any copy
  was made: `time-track-preprod` had never been filled.
- **21, this repository's own rewrite in `preprod/after-seed.sql`.** Rejected by the
  implementer. The file is fixed SQL in a public repository, so it could not name the address
  to keep; the tool's rewrite runs before the copy is checked, proves itself, empties the twin
  on failure, and is the same for every app.
- **8, a separate workflow for live migrations.** Rejected by the implementer, following the
  design. The election atlas has one because its release never writes its database. Here it
  would be a second hand-started step whose order someone has to remember, the trap the design
  was written to remove.
- **9, deleting `access_check.py`.** The first specification of this task asked for it, so the
  rule would live in one place. It was withdrawn on 2026-12-29, when the two checks had been
  run side by side: the tool's check passes layouts this repo's check refuses (the table under
  Consequences), and a change may not lose a refusal. It can go when the tool's check refuses
  all of them.
- **12, a smoke check of the live host from the release job.** Rejected by the implementer.
  A runner is answered 403 on the live zone, so the check could not tell a working page from a
  broken one, and a check that cannot fail for the right reason is worse than none.
- **13, a `workers.dev` address on the live Workers.** Rejected by the implementer. It would
  put the API at an address outside Cloudflare Access.
- **15, releasing automatically.** Rejected by the owner on 2026-12-29, in the words quoted
  above.
- **17, the tool's `migrate` and `seed` actions as they are.** Rejected by the task's
  specification on 2026-12-29: they print each table's row count into a public log.
- **18, waiting for the tool.** Rejected by the implementer for this change: it would hold
  time-track's pre-prod until another repository has changed. It is still the right home.
  When the tool's two commands print no count, `quiet_d1.py` and its tests are deleted and the
  two actions take their place.

## Where the design and the merged tool and repos disagree, and which was followed

The design is `pf-preprod-pattern/report.md`, approved on 2026-12-28. Where it and the merged
tool (`my-skills-package`, at `v2.0.0` and then `v4.0.0`), election-atlas or site-themes differ, the tool and the
repos were followed, except on the second point.

| The design says | The tool and the repos do | Followed |
| --- | --- | --- |
| `release.yml` runs the release gate, then calls `deploy.yml` (5.4) | the gate is a step of the job that deploys, so nothing that calls `deploy.yml` reaches live around it | the repos |
| pre-prod is refreshed before a pending migration and on request (7.3) | the election atlas copies on every pre-prod deploy | the design, as the task says; the atlas's reason is its imports |
| `deploy.yml` takes any `sha` when dispatched (5.4) | a manual run deploys pre-prod only, and only the commit it was started on | the repos |
| the smoke check is skipped, and shown as skipped, without the service token (5.4) | the Guard refuses a pre-prod deploy without the token, so the check never silently does not run | the repos |
| the smoke check runs in both environments (5.4) | site-themes requests nothing from the live zone from a runner | the repos; the release job says what it did not check |
| `check-access --env production` checks what each `access_check.py` checked (5.4, 10.1) | it passes layouts this repo's script refuses (below) | both run; a release must pass both |
| every shared step is one of the tool's actions (5.4, 12) | `migrate` and `seed` print row counts, and this repository's logs are public | the tool's two commands at the same version, through `quiet_d1.py` |
| "email pinned to the owner" (call 4 (a)) is about email an app sends; stored addresses are copied (7.6) | from `v4.0.0` the tool replaces every stored address but the owner's in the declared columns, by the owner's later rule | the tool; Time Track sends no email |
| `seed` and `migrate` take the owner's address by their actions' `preprod-owner-email` input (the tool's README) | here the two commands are not run as actions (the row above) | the same environment variable that input sets, `PREPROD_OWNER_EMAIL`, on the same two steps |
| `check-env` reads the config files (5.3) | from `v2.0.0` it also requires that the GitHub environments `preprod` and `production` take jobs from `main` only | the tool |

## Consequences

- **Merging is no longer releasing.** `main` is what pre-prod runs. What the live site runs is
  the last released commit, and Cloudflare can say which (the version's tag).
- **The merge of this change is the first real pre-prod deploy**, and with it the first copy of
  the live data into `time-track-preprod`. It deploys nothing to the live site. The live Workers
  keep their current versions, which carry no commit tag, until the first release.
- A red pre-prod blocks releases of this repository until it is fixed or reverted.
- **No refusal is lost: a release must pass two sign-in checks.** The tool's
  `check-access --env production` and this repo's `access_check.py` both run before a release
  builds or changes anything. Both were run on the same layouts, the tool's with the inputs
  `deploy.yml` gives it. They agree on the live layout and on every layout where a signed-in
  path is plainly open. What `access_check.py` verifies and the tool's check at `v2.0.0` does
  not:

  | Layout | `access_check.py` | the tool | Why they differ, from the code |
  | --- | --- | --- | --- |
  | The public page, or its code, behind sign-in | refuses | passes | the script requires a public path to resolve to an app with a Bypass policy; the tool only that some app covers it |
  | A second Bypass app on `https://HOST/time-track/api/*`, or with the host in upper case | refuses | passes | the script strips the scheme and lower-cases the host before every comparison; the tool compares a destination as written, so it does not see this one reaching `/time-track` |
  | A second Bypass app on `HOST/*/api/*` or `HOST/*/workday` | refuses | passes | the script asks whether the pattern can match anything at or under `/time-track`; the tool tries two sample paths and a prefix |
  | The Allow app holds exact paths only, no `/time-track/*` | refuses | passes | to the script an exact destination covers only itself; to the tool it also covers what is under it (its comment: seen on the live account, 2026-11-15) |
  | Two apps on `/time-track/*`, the Allow app listed first, the second one Deny only | refuses | passes | the script judges every app tied as most specific; the tool the first it finds. Listed the other way round, or with a Bypass second, both refuse |
  | The Allow app has no `type` | refuses | passes | the script counts only `self_hosted`; the tool takes a missing type for it |

  Not every row is an exposure. The first keeps the demo reachable; the fifth is a lockout;
  the fourth is the stricter of two readings of Cloudflare, and which one Cloudflare follows
  was not tested here. The second and third are a Bypass that may reach a signed-in path;
  whether Cloudflare's API ever returns a destination spelled that way was not established.
  The tool is stricter in one place: it refuses the public app when its destinations are
  written with `https://` or a trailing slash, which the script reads as the same paths.

  What the tool would need before `access_check.py` can go: a public path must resolve to an
  app with a Bypass policy; destinations normalised before every comparison; the reach test
  asked of the pattern and not of sample paths; every app tied as most specific judged; one
  stated reading of an exact destination; and an app with no type not counted as self-hosted.
- **Two things here are this repo's own and are meant to go.** `access_check.py`, when the
  tool's check refuses the layouts above. `quiet_d1.py`, when the tool's `migrate` and `seed`
  print no count.
- The signed-out public page cannot be looked at on pre-prod: everything there is behind
  sign-in. It is covered by `frontend/views.test.mjs` locally and by the live site.
- The API's behaviour for a signed-in person is not checked by any machine on pre-prod (see
  the machine token, above).
- A migration must only add in the release that introduces it. A rollback puts the Workers
  back and leaves the database, so the older code has to run on the newer schema.
- The old `ci.yml` cancelled a run on `main` when a newer push arrived, which could stop a
  deploy halfway. A merge's run on `main` now waits for the one before it. GitHub keeps one
  run waiting, so a newer merge replaces a waiting older one, whose commit it contains. A
  manual run of `ci.yml` only tests and has its own group, so it replaces no waiting merge.
- Not built here: feature switches, the rollback rehearsal on pre-prod, any page or behaviour
  change, and anything for the other apps.

## Evidence

What was run, on 2026-12-29, on the implementer's machine, with no Cloudflare token and no
write to Cloudflare or GitHub:

- **The tool's `check-env`**, `v4.0.0`, on the two configs and the declaration, reading files
  only: all three pass. Without `preprod/contact-columns.json` it refuses. (At `v2.0.0`, with
  the database placeholder still in place, it refused the API config under rule C5, and
  nothing else.)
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
- **`.github/scripts/test_workflows.py`** (47 tests): the three files parsed, and the Guard
  and the release's closing step run as bash with a runner's variables. The closing step makes
  no request and writes what was not checked to the summary. The Guard refuses `production`
  for every event but a manual dispatch, any ref but `main`, a short sha, a pre-prod deploy of
  another commit, a missing deploy secret and a pre-prod deploy without the service token. The
  rest hold the table above: who calls `deploy.yml` with what, which steps write a database
  and under which conditions, the order of the steps, the gate before any file of the commit
  runs, the deploy commands, the tool's one version on every line, the two database commands
  run through the filter, both sign-in checks given the same paths before anything is built,
  and the Dependabot file.
  Seven of them are about the copy: the declaration has the live database's name as its
  only key and `users.email` among its entries; every declared column exists after every
  migration and its placeholder is built from its table's one primary key; every column a
  migration names after mail, an address or a contact is declared (by name only, so a column
  that stores an address under another name is the author's to declare); the owner's
  address is handed to the two steps that may copy, as an environment variable, to no other
  step or job of any workflow and on no command line; and the tool is at a version that
  replaces addresses.
- **`.github/scripts/test_smoke.py`** (30 tests): the smoke check against a stand-in host. It
  passes a sound deployment of each kind and fails on each thing broken: no token, a refused
  token, Cloudflare's own 403, a page not composed, a page composed by the wrong shell, a
  missing script, an unmapped tracker address, an API that answers the machine token 200, an
  API route that does not reach the API, a path outside the app served as the app. The token is
  sent to the base URL's host only, a redirect is never followed, pre-prod mode refuses any
  host but the pre-prod one, and no body is printed.
- **`.github/scripts/test_quiet_d1.py`** (29 tests): the filter on what the tool at `v4.0.0`
  really printed (next item) and on lines of other shapes: no table count, row count or
  before-and-after count comes out; a copy that is not the export says `counts match: no` and
  fails the step even if the tool exited 0; a line of an unknown shape has its numbers hidden.
  The tool's yes line for a contact column is printed as written, on either side of the row
  counts it drops; `placeholders verified: no` fails the step even if the tool exited 0; `seed`
  and the pre-prod `migrate` refuse a tool older than `v4.0.0` before anything runs.
  Run as a process against a stand-in for the tool's command line: the tool's exit code is the
  step's, its error stream is filtered too, the token is on no command line, and the owner's
  address reaches the tool from the environment and is printed nowhere.
- **The tool's own `migrate` and `seed`, run for real on this app's schema, locally.** The
  tool's code at `v4.0.0` (and before it at `v2.0.0`) and wrangler 4.152.0, through
  `backend/wrangler.jsonc` and this repository's `preprod/contact-columns.json`, with every
  `--remote` turned into `--local` and the tool's two Cloudflare API calls (a database's name
  by its id, the bookmark) answered by the harness; made-up rows in every table, two users
  with made-up addresses, one of them given as the owner's; no tool config on the machine, as
  on a runner. Seen: without the owner's address, and with a value that is no address, the
  run refused before anything was copied (exit 1); the first pre-prod deploy (5 migrations
  pending, the twin filled from the export, `placeholders verified: yes`, nothing left to
  apply, exit 0); a second deploy (nothing to do); a refresh; a new migration rehearsed on a
  fresh copy, proved again after it, and then applied to the stand-in for the live database
  with no address given; a migration that writes another address into `users.email`
  (`placeholders verified: no`, exit 1, and the twin had no table left); a migration that
  fails (exit 1, the reason printed); without the declaration, `migrate` and `check-env` both
  refused. Read back afterwards: the twin held the owner's made-up address and
  `user-2@preprod.invalid`; the stand-in for the live database held both addresses as
  written. The local export carried the migrations table. What the tool printed in those runs
  is the text the filter's tests use.
- **`.github/scripts/test_access_check.py`** (20 tests): this repo's sign-in rules against app
  lists, six of them the layouts the tool's check passes.
- **Fifteen more deliberate breaks for the copy's rule**, one at a time, each failing at least
  one test: either copying step not given the owner's address; the live migration or the
  whole job given it; the address put on a command line; the tool's actions back at `v3.0.0`,
  or one of them at another version; the declaration empty, keyed by the twin, or building
  the placeholder from a column that is not the key; a migration adding an undeclared
  `backup_email`; the filter dropping the yes line, letting an older tool copy, not failing
  on a `no`, or letting a later yes undo a `no`.
- **Twenty-three deliberate breaks** before that, one at a time, each failing at least one test. In a
  workflow file or `smoke.py`: the Guard letting a merge reach production, `migrate` taking
  its environment from an input, `seed` not limited to pre-prod, `ci.yml` asking for
  production, a moving tag, a manual run offering production, the smoke check accepting an
  API 200, the token sent to any host, the ribbon not required, `migrate` run as the action,
  this repo's access check switched off or allowed to fail, two versions of the tool, the two
  access checks given different paths. In `quiet_d1.py`: the copy's line, each table's count
  or the before-and-after counts printed as the tool wrote them, numbers left in unknown
  lines, a copy that is not the export not noticed or not failing the step, the tool's exit
  code dropped. In `access_check.py`: a public page behind sign-in passed, the scheme not
  stripped.
- **The smoke check's live mode against the real live site**, signed out, GET requests only:
  all five checks passed. That is the live site as it is today, before this change.
- **`access_check.py` and the tool's `check-access --env production`, side by side**, the
  tool's with the inputs `deploy.yml` passes: on the 14 layouts of this repo's own fixtures 12
  are judged the same, the live layout among them; on 15 more, written to find where the two
  codes differ, 10 are judged differently. The table under Consequences is those. The tool's
  check is the same file at `v4.0.0` as at `v2.0.0`, and the 15 were run again on it with the
  same verdicts.
- The existing suites: `backend` pytest, and the frontend's library, Worker, export and views
  tests, unchanged and passing.

What none of that shows, and only the first real pre-prod deploy can:

- That GitHub runs the files as written: the called workflow's permissions and environment
  secrets, the event name a called workflow sees, the `refresh` input, and the `check-env`
  action reading the two environments with a pull request's token.
- The tool's `migrate` and `seed` against a remote D1. They ran here on local databases only.
  How a remote import runs a file, and how long the live database is held by an export, were
  not seen.
- That the remote export carries the migrations table, as the local one did, so the copy
  arrives at the live schema level and nothing is left to apply. If it does not, `migrate`
  fails on the twin and the live database is untouched.
- `quiet_d1.py` on a runner: the clone of the tool at its tag, and that the tool run this way
  finds the deploy token in the job's environment as it does when run as an action.
- **The first copy of real addresses.** That GitHub hands `PREPROD_OWNER_EMAIL` to the step
  of a called workflow, and that the secret holds the address the owner's rows are stored
  under. The first deploy's log will carry `contact columns: users.email: placeholders
  verified: yes`, or the deploy fails and the twin is emptied. That line proves that no value
  in `users.email` of the copy is anything but a placeholder or the address in the secret. It
  does not prove the secret is the right address: with a wrong one the line still reads yes
  and the owner, signed in on pre-prod, finds an empty account. So the owner seeing their own
  trackers on pre-prod is the second half of the proof, and needs a person in a browser.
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
- `check-access --env production` and `access_check.py` on the account's real answer. The old
  deploy ran `access_check.py` on every merge and it passed; the tool's check has not been
  run on this account's live layout.
- `migrate` on the live database (with nothing pending, the foreign-key check alone) and the
  first tagged versions of the live Workers.
- The live smoke check from a machine outside GitHub's runners, after the release.
