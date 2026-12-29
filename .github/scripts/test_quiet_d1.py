"""What quiet_d1.py lets into a public log, and what it keeps out.

Run:
    python3 -B .github/scripts/test_quiet_d1.py -v

The tool's lines below are what the portfolio-app tool at v2.0.0 really printed, recorded
on 2026-12-29 by running its `migrate` and `seed` over local D1 databases with this app's
schema and made-up rows (docs/adr/005-pre-prod-and-release/005-pre-prod-and-release.md says
how). The last class runs quiet_d1.py as a process against a stand-in for the tool's
command line, so the exit code, the environment handed on and the command line are the real
ones; it needs `node` on the PATH, as the deploy job has.
"""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import quiet_d1  # noqa: E402

SCRIPT = Path(quiet_d1.__file__)
BOOKMARK = '  Time Travel bookmark before the migration (restore point): 00000085-0000024c-00004c6d-8e61117bf38d7adb71b934ebbf891683'

# The first pre-prod deploy: the twin is empty, so every migration is pending.
FIRST_DEPLOY = '''"time-track-preprod": 5 migration(s) pending — refreshing it from prod first, so they run on today's data
seeded "time-track-preprod" from a copy of prod: 9 table(s), 20 row(s); every table had the export's row count, 0 foreign-key violations
  d1_migrations: 5
  history_days: 1
  history_values: 2
  open_day_timers: 1
  open_days: 1
  timer_adjustments: 1
  timers: 4
  trackers: 3
  users: 2
"time-track-preprod": prod already has every migration — nothing left to apply
preprod: 0 migration(s) applied'''

NOTHING_PENDING = '''"time-track": all 5 migration(s) are applied, 0 foreign-key violations — nothing to do
production: 0 migration(s) applied'''

REFRESH = '''seeded "time-track-preprod" from a copy of prod: 9 table(s), 20 row(s); every table had the export's row count, 0 foreign-key violations
  d1_migrations: 5
  history_days: 1
  history_values: 2
  open_day_timers: 1
  open_days: 1
  timer_adjustments: 1
  timers: 4
  trackers: 3
  users: 2'''

# A release that applies one migration to the live database.
RELEASE_WITH_A_MIGRATION = f'''"time-track": applying 0006_made_up_for_the_proof.sql
{BOOKMARK}
  applied 1 migration(s); 0 foreign-key violations; rows per table, before → after:
    d1_migrations: 5 → 6
    proof_notes: (new) → 4
    timer_adjustments: 1 → 0
    7 table(s) unchanged
production: 1 migration(s) applied'''

A_MIGRATION_THAT_FAILS = f'''"time-track-preprod": applying 0007_made_up_and_broken.sql
{BOOKMARK}
portfolio-app: wrangler d1 migrations apply on "time-track-preprod" failed (exit 1):
✘ [ERROR] UNIQUE constraint failed: users.id: SQLITE_CONSTRAINT (extended: SQLITE_CONSTRAINT_PRIMARYKEY)'''

# From the tool's source (lib/data.mjs, checkCopy and checkForeignKeys): not seen in a run.
A_COPY_THAT_IS_NOT_THE_EXPORT = ('portfolio-app: the copy in "time-track-preprod" is not the export: timers has 3 row(s), the export has 4; '
                                 'users has no row(s), the export has 2; "time-track-preprod" was emptied again, so it holds no uncleared copy of prod')
A_COPY_WITH_TOO_FEW_TABLES = ('portfolio-app: the copy in "time-track-preprod" has 8 table(s), the export has 9; '
                              '"time-track-preprod" was emptied again, so it holds no uncleared copy of prod')
FOREIGN_KEYS = ('portfolio-app: "time-track" has 12 foreign-key violation(s) after the migration (in timers, history_values); '
                'it was applied and is NOT rolled back — restore to the bookmark above, or fix forward')


# A number: digits that do not end a word (the table d1_migrations has none).
FIGURE = re.compile(r'(?<![A-Za-z])\d')


def printed(text):
    quiet = quiet_d1.Quiet()
    out = [said for line in text.splitlines() for said in quiet.feed(line)] + quiet.finish()
    return out, quiet


class WhatIsPrinted(unittest.TestCase):
    def test_a_copy_says_counts_match_and_no_table_or_row_count(self):
        out, quiet = printed(FIRST_DEPLOY)
        self.assertEqual(out, [
            '"time-track-preprod": 5 migration(s) pending — refreshing it from prod first, so they run on today\'s data',
            '"time-track-preprod": replaced by a copy of the live database',
            '  counts match: yes',
            '  foreign-key violations: none',
            '"time-track-preprod": prod already has every migration — nothing left to apply',
            'preprod: 0 migration(s) applied',
        ])
        self.assertIs(quiet.counts_match, True)

    def test_a_refresh_prints_three_lines(self):
        out, _ = printed(REFRESH)
        self.assertEqual(out, ['"time-track-preprod": replaced by a copy of the live database', '  counts match: yes', '  foreign-key violations: none'])

    def test_a_copy_followed_by_after_seed_says_so(self):
        out, _ = printed(REFRESH.replace('0 foreign-key violations', '0 foreign-key violations; preprod/after-seed.sql applied'))
        self.assertEqual(out[0], '"time-track-preprod": replaced by a copy of the live database, then preprod/after-seed.sql was applied')

    def test_nothing_pending_is_printed_as_the_tool_wrote_it(self):
        out, quiet = printed(NOTHING_PENDING)
        self.assertEqual(out, NOTHING_PENDING.splitlines())
        self.assertIsNone(quiet.counts_match)

    def test_a_migration_names_the_tables_whose_count_changed_and_no_count(self):
        out, _ = printed(RELEASE_WITH_A_MIGRATION)
        self.assertEqual(out, [
            '"time-track": applying 0006_made_up_for_the_proof.sql',
            BOOKMARK,
            '  applied; foreign-key violations: none',
            '  row counts changed in: d1_migrations, proof_notes, timer_adjustments',
            'production: 1 migration(s) applied',
        ])

    def test_a_migration_that_changes_no_count_says_so(self):
        out, _ = printed('  applied 1 migration(s); 0 foreign-key violations; rows per table, before → after:\n    9 table(s) unchanged')
        self.assertEqual(out, ['  applied; foreign-key violations: none', '  row counts changed in: no table'])

    def test_a_failed_migration_keeps_its_reason(self):
        out, _ = printed(A_MIGRATION_THAT_FAILS)
        self.assertEqual(out[2:4], [
            'portfolio-app: wrangler d1 migrations apply on "time-track-preprod" failed (exit #):',
            '✘ [ERROR] UNIQUE constraint failed: users.id: SQLITE_CONSTRAINT (extended: SQLITE_CONSTRAINT_PRIMARYKEY)',
        ])
        self.assertEqual(out[-1], quiet_d1.SCRUBBED)


class WhatIsKeptOut(unittest.TestCase):
    """No number about the rows reaches the log, whatever the tool prints."""

    ALLOWED = [re.compile(shape) for shape in (
        r'"[^"]+": (all )?\d+ migration\(s\) (are applied|pending)', r'"[^"]+": applying ', r'  Time Travel bookmark ', r'(preprod|production): \d+ migration\(s\) applied')]

    def assertNoFigure(self, lines):
        for line in lines:
            if line == quiet_d1.SCRUBBED or any(shape.match(line) for shape in self.ALLOWED):
                continue
            self.assertIsNone(FIGURE.search(line), line)

    def test_every_recorded_run(self):
        for text in (FIRST_DEPLOY, NOTHING_PENDING, REFRESH, RELEASE_WITH_A_MIGRATION, A_MIGRATION_THAT_FAILS,
                     A_COPY_THAT_IS_NOT_THE_EXPORT, A_COPY_WITH_TOO_FEW_TABLES, FOREIGN_KEYS):
            out, _ = printed(text)
            self.assertNoFigure(out)
            for count in ('20 row', '9 table', 'users: 2', '→ 4', '5 → 6', '12 foreign'):
                self.assertNotIn(count, '\n'.join(out))

    def test_a_copy_that_is_not_the_export_says_counts_match_no(self):
        for text in (A_COPY_THAT_IS_NOT_THE_EXPORT, A_COPY_WITH_TOO_FEW_TABLES):
            out, quiet = printed(text)
            self.assertIs(quiet.counts_match, False)
            self.assertEqual(out[1], 'counts match: no')
            self.assertIn('was emptied again', out[0])
            self.assertNoFigure(out)

    def test_a_foreign_key_failure_names_the_tables_and_no_count(self):
        out, _ = printed(FOREIGN_KEYS)
        self.assertEqual(out[0], 'portfolio-app: "time-track" has # foreign-key violation(s) after the migration (in timers, history_values); '
                                 'it was applied and is NOT rolled back — restore to the bookmark above, or fix forward')

    def test_a_line_of_another_shape_has_its_numbers_hidden(self):
        # What a later version of the tool might print, and lines that only look like a known one.
        for line in ('seeded "time-track-preprod": 9 tables and 1,204 rows copied',
                     '  users: 2 rows',
                     'users: 2',
                     '    timers: 4 -> 5',
                     '  applied 1 migration(s); 3 foreign-key violations; rows per table, before → after:',
                     '"time-track": all 5 migration(s) are applied, 2 foreign-key violations — nothing to do',
                     'copied 1_204 rows (0.5 MB) in 3.2s',
                     'preprod: 3 migration(s) applied to 1204 rows'):
            out, quiet = printed(line)
            self.assertIsNone(FIGURE.search(out[0]), out[0])
            self.assertTrue(quiet.scrubbed)
            self.assertEqual(out[-1], quiet_d1.SCRUBBED)

    def test_row_counts_after_a_copy_are_dropped_only_while_they_follow_it(self):
        out, _ = printed(REFRESH + '\nsomething else: 7\n  users: 2')
        self.assertEqual(out[3:5], ['something else: #', '  users: #'])


class TheToolsVersion(unittest.TestCase):
    def workflow(self, text):
        handle = tempfile.NamedTemporaryFile('w', suffix='.yml', delete=False, encoding='utf-8')
        self.addCleanup(os.unlink, handle.name)
        handle.write(text)
        handle.close()
        return handle.name

    def test_it_is_the_one_the_deploy_workflow_names_for_the_tools_actions(self):
        self.assertRegex(quiet_d1.tool_version(), r'^v\d+\.\d+\.\d+$')
        uses = f'      - uses: {quiet_d1.TOOL_REPO}/actions/'
        self.assertEqual(quiet_d1.tool_version(self.workflow(f'{uses}check-env@v3.1.4\n{uses}verify-deploy@v3.1.4\n')), 'v3.1.4')

    def test_two_versions_a_moving_tag_or_none_are_refused(self):
        uses = f'      - uses: {quiet_d1.TOOL_REPO}/actions/'
        for text in (f'{uses}check-env@v2.0.0\n{uses}verify-deploy@v2.0.1\n', f'{uses}check-env@v2\n', f'{uses}check-env@main\n',
                     '      - uses: actions/checkout@v6\n', f'      # uses: {quiet_d1.TOOL_REPO}/actions/check-env@v2.0.0\n'):
            with self.assertRaises(SystemExit):
                quiet_d1.tool_version(self.workflow(text))


STAND_IN = r'''
// Stands in for the tool's command line: says what it was run with, prints the lines it is
// told to on both streams, and exits as told.
const lines = JSON.parse(process.env.STAND_IN_LINES);
console.log(`argv ${JSON.stringify(process.argv.slice(2))} env ${process.env.INPUT_ENV} clone ${process.env.INPUT_CLONE === process.env.EXPECTED_CLONE}`);
for (const [stream, line] of lines) (stream === "err" ? console.error : console.log)(line);
process.exitCode = Number(process.env.STAND_IN_EXIT);
'''


class AsAProcess(unittest.TestCase):
    def run_it(self, args, lines=(), code=0):
        import json
        tool = Path(tempfile.mkdtemp())
        cli = tool / quiet_d1.TOOL_CLI
        cli.parent.mkdir(parents=True)
        cli.write_text(STAND_IN, encoding='utf-8')
        env = {**os.environ, 'PORTFOLIO_APP_TOOL': str(tool), 'STAND_IN_LINES': json.dumps(list(lines)), 'STAND_IN_EXIT': str(code),
               'EXPECTED_CLONE': str(quiet_d1.REPO), 'CLOUDFLARE_API_TOKEN': 'the-token', 'CLOUDFLARE_ACCOUNT_ID': 'the-account'}
        done = subprocess.run([sys.executable, '-B', str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60)
        return done.returncode, done.stdout.splitlines(), done.stderr

    def test_migrate_runs_the_tools_action_for_the_environment_named_on_this_checkout(self):
        for environment in ('preprod', 'production'):
            code, out, _ = self.run_it(['migrate', environment], [('out', line) for line in NOTHING_PENDING.splitlines()])
            self.assertEqual(code, 0)
            self.assertRegex(out[0], rf'^portfolio-app migrate \({environment}\), the tool at v\d+\.\d+\.\d+$')
            self.assertEqual(out[1], f'argv ["action","migrate"] env {environment} clone true')
            self.assertEqual(out[2:], NOTHING_PENDING.splitlines())

    def test_seed_is_pre_prod_only(self):
        code, out, _ = self.run_it(['seed'], [('out', line) for line in REFRESH.splitlines()])
        self.assertEqual(code, 0)
        self.assertEqual(out[1:], ['argv ["action","seed"] env preprod clone true', '"time-track-preprod": replaced by a copy of the live database',
                                   '  counts match: yes', '  foreign-key violations: none'])
        for args in (['seed', 'production'], ['seed', 'preprod'], ['migrate'], ['migrate', 'staging'], ['migrate', 'preprod', 'x'], []):
            code, out, err = self.run_it(args)
            self.assertNotEqual(code, 0, args)
            self.assertEqual(out, [], args)
            self.assertIn('usage', err)

    def test_the_tools_exit_code_is_this_ones(self):
        code, out, _ = self.run_it(['migrate', 'preprod'], [('out', line) for line in A_MIGRATION_THAT_FAILS.splitlines()[:2]]
                                   + [('err', line) for line in A_MIGRATION_THAT_FAILS.splitlines()[2:]], code=1)
        self.assertEqual(code, 1)
        self.assertIn('✘ [ERROR] UNIQUE constraint failed: users.id: SQLITE_CONSTRAINT (extended: SQLITE_CONSTRAINT_PRIMARYKEY)', out)

    def test_what_the_tool_writes_to_its_error_stream_is_filtered_too(self):
        code, out, err = self.run_it(['seed'], [('err', A_COPY_THAT_IS_NOT_THE_EXPORT)], code=1)
        self.assertEqual(code, 1)
        self.assertEqual(err, '')
        self.assertIn('counts match: no', out)
        self.assertIsNone(FIGURE.search('\n'.join(out[2:])), out)

    def test_counts_that_do_not_match_fail_the_step_even_if_the_tool_exits_0(self):
        code, out, _ = self.run_it(['seed'], [('out', A_COPY_THAT_IS_NOT_THE_EXPORT)], code=0)
        self.assertEqual(code, 1)
        self.assertIn('counts match: no', out)


if __name__ == '__main__':
    unittest.main()
