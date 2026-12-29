#!/usr/bin/env python3
"""Run the portfolio-app tool's `migrate` or `seed`, and print no figure about the data.

    python3 .github/scripts/quiet_d1.py migrate preprod|production
    python3 .github/scripts/quiet_d1.py seed

This repository is public, so the log of every run is public. The tool's two database
commands print how many rows each table has: after a copy of the live database into
pre-prod, and before and after a migration. A workflow cannot filter what an action
prints, so the deploy runs the tool's own command line through this script instead of the
`migrate` and `seed` actions. It is the same code at the same version: the version the
deploy workflow names for the tool's other actions, cloned at that tag.

What is printed:

  * after a copy: `counts match: yes` (the tool compared every table of the copy with the
    export and found the same number of rows), or `counts match: no`, and the step fails;
  * after a migration: the names of the tables whose row count changed, never a count;
  * the lines that carry no figure about the data, as the tool wrote them: which migration
    files are applied or pending, the Time Travel bookmark to restore to, and one yes line
    for each column of preprod/contact-columns.json (`contact columns: users.email:
    placeholders verified: yes`: in the copy, every stored address but the owner's is a
    placeholder);
  * every other line, such as an error, with each number shown as `#` (the digits that
    end a word, as in `d1`, are left).

So a number from the tool reaches the log only in a line this script knows the shape of.
The exit code is the tool's.

A copy is made only by the tool from v4.0.0 on: before that version it left other people's
stored email addresses in the copy as they were. So `seed` and `migrate preprod` refuse an
older version before anything runs. The owner's address, the one a copy keeps, reaches the
tool as PREPROD_OWNER_EMAIL from this script's environment, like the two credentials; the
tool never prints it, and neither does this script.

The tool is found in PORTFOLIO_APP_TOOL when that names a checkout of it; otherwise it is
cloned into RUNNER_TEMP. The deploy token and account id are read by the tool from
CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID; this script passes its environment on and
puts none of the three on a command line.
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEPLOY_WORKFLOW = REPO / '.github' / 'workflows' / 'deploy.yml'
TOOL_REPO = 'akshaydev17-portfolio-apps/my-skills-package'
TOOL_CLI = 'packages/portfolio-app/skills/portfolio-app/scripts/portfolio-app.mjs'
ENVIRONMENTS = ('preprod', 'production')
# The first version of the tool that replaces other people's addresses in a copy, and proves it.
COPIES_FROM = (4, 0, 0)
SCRUBBED = 'Each number in a line this step does not know the shape of is shown as #: this log is public.'

DB = r'"(?P<db>[^"]+)"'
SEEDED = re.compile(rf"seeded {DB} from a copy of prod: \d+ table\(s\), \d+ row\(s\); every table had the export's row count, "
                    r'0 foreign-key violations')
TABLE_ROWS = re.compile(r'  \S.*: \d+')
APPLIED = re.compile(r'  applied \d+ migration\(s\); 0 foreign-key violations; rows per table, before → after:')
CHANGED = re.compile(r'    (?P<table>\S.*): (?:\d+|\(new\)) → (?:\d+|\(dropped\))')
UNCHANGED = re.compile(r'    \d+ table\(s\) unchanged')
# A column of preprod/contact-columns.json, as the tool names it: `users.email`. The names are
# this repository's own.
COLUMNS = r'[^:]+'
# After a copy, between the tool's line about it and its row counts.
CONTACTS = [re.compile(pattern) for pattern in (
    rf'  contact columns: {COLUMNS}: placeholders verified: yes',
    rf'  contact columns: none declared for {DB} in preprod/contact-columns\.json',
    rf'  contact columns: {COLUMNS}: prod does not have it yet; migrate replaces and proves it once the pending migration has added it',
)]
PLACEHOLDERS_NO = re.compile(r'contact columns: .*: placeholders verified: no')
NOT_THE_EXPORT = re.compile(rf'the copy in {DB} (?:is not the export|has \d+ table\(s\), the export has \d+)')
# Lines whose numbers say nothing about the rows: how many migration files there are, which
# ones, and a point in the database's history to restore to.
AS_WRITTEN = [re.compile(pattern) for pattern in (
    rf'{DB}: all \d+ migration\(s\) are applied, 0 foreign-key violations — nothing to do',
    rf"{DB}: \d+ migration\(s\) pending — refreshing it from prod first, so they run on today's data",
    rf'{DB}: prod already has every migration — nothing left to apply',
    rf'{DB}: applying [\w.-]+\.sql(?:, [\w.-]+\.sql)*',
    r'  Time Travel bookmark before the migration \(restore point\): [0-9a-f]+(?:-[0-9a-f]+)*',
    rf'  after the migration, contact columns: {COLUMNS}: placeholders verified: yes',
    r'(?:preprod|production): \d+ migration\(s\) applied',
)]
# A number, but not the digits that end a word such as `d1`.
NUMBER = re.compile(r'(?<![A-Za-z])\d[\d.,_]*')


class Quiet:
    """Turns the tool's lines into the lines to print.

    `counts_match` is None until a copy was judged; `placeholders` is None until the tool
    said yes or no about a contact column, and False from the first no.
    """

    def __init__(self):
        self.counts_match = None
        self.placeholders = None
        self.scrubbed = False
        self._in_rows = False
        self._changed = None

    def feed(self, line):
        if self._in_rows:
            if any(shape.fullmatch(line) for shape in CONTACTS):
                if 'verified: yes' in line:
                    self.placeholders = self.placeholders is not False
                return [line]
            if TABLE_ROWS.fullmatch(line):
                return []
            self._in_rows = False
        if self._changed is not None:
            changed = CHANGED.fullmatch(line)
            if changed:
                self._changed.append(changed['table'])
                return []
            tables, self._changed = self._changed, None
            said = [f"  row counts changed in: {', '.join(tables) if tables else 'no table'}"]
            return said if UNCHANGED.fullmatch(line) else said + self.feed(line)

        seeded = SEEDED.fullmatch(line)
        if seeded:
            self._in_rows = True
            self.counts_match = self.counts_match is not False
            return [f'"{seeded["db"]}": replaced by a copy of the live database', '  counts match: yes', '  foreign-key violations: none']
        if APPLIED.fullmatch(line):
            self._changed = []
            return ['  applied; foreign-key violations: none']
        if any(shape.fullmatch(line) for shape in AS_WRITTEN):
            return [line]
        out = [self._scrub(line)]
        if PLACEHOLDERS_NO.search(line):
            self.placeholders = False
        if NOT_THE_EXPORT.search(line):
            self.counts_match = False
            out.append('counts match: no')
        return out

    def finish(self):
        out = []
        if self._changed is not None:
            out.append(f"  row counts changed in: {', '.join(self._changed) if self._changed else 'no table'}")
            self._changed = None
        if self.scrubbed:
            out.append(SCRUBBED)
        return out

    def _scrub(self, line):
        clean = NUMBER.sub('#', line)
        self.scrubbed = self.scrubbed or clean != line
        return clean


def tool_version(workflow=DEPLOY_WORKFLOW):
    """The one version the deploy workflow names for the tool's actions, such as `v4.0.0`."""
    versions = set(re.findall(rf'^\s*(?:- )?uses: {re.escape(TOOL_REPO)}/actions/[a-z-]+@(\S+)\s*$', Path(workflow).read_text(encoding='utf-8'), re.M))
    if len(versions) != 1:
        raise SystemExit(f'{Path(workflow).name} must name one version of the tool for all its actions; it names {sorted(versions) or "none"}.')
    (version,) = versions
    if not re.fullmatch(r'v\d+\.\d+\.\d+', version):
        raise SystemExit(f'{Path(workflow).name} names the tool at "{version}", which is not a fixed vX.Y.Z version.')
    return version


def tool_checkout(version):
    """A checkout of the tool at `version`: PORTFOLIO_APP_TOOL, or a clone of that tag."""
    given = os.environ.get('PORTFOLIO_APP_TOOL')
    if given:
        return Path(given)
    there = Path(os.environ.get('RUNNER_TEMP') or tempfile.gettempdir()) / f'portfolio-app-{version}'
    if not (there / TOOL_CLI).is_file():
        subprocess.run(['git', '-c', 'advice.detachedHead=false', 'clone', '--quiet', '--depth', '1', '--branch', version,
                        f'https://github.com/{TOOL_REPO}.git', str(there)], check=True)
    return there


def run(command, environment, tool, clone=REPO, out=print):
    """Runs the tool's command, prints its lines through Quiet, returns the exit code."""
    cli = Path(tool) / TOOL_CLI
    if not cli.is_file():
        raise SystemExit(f'No portfolio-app tool at {cli}.')
    env = {**os.environ, 'INPUT_ENV': environment, 'INPUT_CLONE': str(clone)}
    quiet = Quiet()
    with subprocess.Popen(['node', str(cli), 'action', command], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding='utf-8', errors='replace') as tool_run:
        for line in tool_run.stdout:
            for said in quiet.feed(line.rstrip('\n')):
                out(said)
    for said in quiet.finish():
        out(said)
    if quiet.counts_match is False:
        out('::error title=The copy is not the export::counts match: no. The pre-prod database was not left holding it.')
        return tool_run.returncode or 1
    if quiet.placeholders is False:
        out("::error title=An address in the copy is not a placeholder::placeholders verified: no. The tool's line above says "
            'what became of the pre-prod database.')
        return tool_run.returncode or 1
    return tool_run.returncode


def main(argv):
    if argv[:1] == ['seed'] and len(argv) == 1:
        command, environment = 'seed', 'preprod'
    elif argv[:1] == ['migrate'] and len(argv) == 2 and argv[1] in ENVIRONMENTS:
        command, environment = argv
    else:
        raise SystemExit('usage: quiet_d1.py migrate preprod|production\n       quiet_d1.py seed')
    version = tool_version()
    if environment == 'preprod' and tuple(int(part) for part in version[1:].split('.')) < COPIES_FROM:
        raise SystemExit(f'Refusing {command} in pre-prod with the tool at {version}: before v{".".join(map(str, COPIES_FROM))} a copy of the '
                         "live database keeps other people's stored email addresses as they are.")
    print(f'portfolio-app {command} ({environment}), the tool at {version}', flush=True)
    return run(command, environment, tool_checkout(version), out=lambda line: print(line, flush=True))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
