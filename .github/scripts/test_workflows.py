"""What the three workflows may and may not do to each database and to the live Workers.

Run, from backend/ (PyYAML is in its dev group):
    uv run python -B -m unittest discover -s ../.github/scripts -p 'test_*.py' -v

Each workflow file is parsed as YAML into its triggers, jobs and steps. The tests then do
two things:

  * run the deploy's Guard step and the step that closes a release as bash, with a runner's
    environment variables, and assert what each exits with, says and starts;
  * assert on the parsed model: which trigger starts what, which GitHub environment a job
    runs in, the inputs of every action of the portfolio-app tool, the deploy commands, and
    the order of a deploy's steps.

They hold the rules that keep a merge from writing the live database or deploying the live
Workers, a pre-prod step off the live database, and a release from reaching either around
the release gate. They show what the files say and what the Guard does; what a real run
does on GitHub and Cloudflare, only a real run shows
(docs/adr/005-pre-prod-and-release/005-pre-prod-and-release.md).
"""

import itertools
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import access_check  # noqa: E402
import quiet_d1  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / '.github' / 'workflows'
ALL = ('ci.yml', 'deploy.yml', 'release.yml')
DEPLOY = './.github/workflows/deploy.yml'
TOOL = 'akshaydev17-portfolio-apps/my-skills-package/actions/'
ON_MERGE = "github.event_name == 'push' && github.ref == 'refs/heads/main'"
PREPROD_ONLY = "inputs.environment == 'preprod'"
PRODUCTION_ONLY = "inputs.environment == 'production'"
WRANGLER_ENV = "${{ inputs.environment == 'preprod' && '--env preprod' || '' }}"
A_SHA = 'a379796bf8a5fb7bcc877c2ee05ee8fc8bfa5a5e'
ANOTHER_SHA = '036f760c2f1d4e5b6a7988776655443322110fed'
TOKEN_SECRETS = ('CF_ACCESS_CLIENT_ID', 'CF_ACCESS_CLIENT_SECRET')
# The tool's two database commands, run through quiet_d1.py so that no count reaches the log.
QUIET_D1 = '.github/scripts/quiet_d1.py'
SEED = 'python3 .github/scripts/quiet_d1.py seed'
MIGRATE = {'preprod': 'python3 .github/scripts/quiet_d1.py migrate preprod', 'production': 'python3 .github/scripts/quiet_d1.py migrate production'}
DATABASE_COMMANDS = (SEED, *MIGRATE.values())
OWN_ACCESS_CHECK = 'python3 .github/scripts/access_check.py'
# The owner's address: the one a pre-prod copy keeps. A secret of the `preprod` environment.
OWNER_ADDRESS = 'PREPROD_OWNER_EMAIL'
COPYING_COMMANDS = (SEED, MIGRATE['preprod'])


def workflow(name):
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding='utf-8'))


def jsonc(path):
    """A JSON file with comments, parsed."""
    text = (REPO / path).read_text(encoding='utf-8')
    return json.loads(re.sub(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', lambda found: found.group(0) if found.group(0).startswith('"') else '', text, flags=re.S))


def triggers(name):
    """The events that start the workflow, each with its settings. YAML 1.1 reads a bare `on` as true."""
    doc = workflow(name)
    on = doc['on'] if 'on' in doc else doc[True]
    return on if isinstance(on, dict) else {event: None for event in ([on] if isinstance(on, str) else on)}


def jobs(name):
    return workflow(name)['jobs']


def deploy_steps():
    return jobs('deploy.yml')['deploy']['steps']


def every_job_and_step(name):
    """Each job of a workflow, then each of its steps: everything that can hold `uses`, `run` or a setting."""
    for job in jobs(name).values():
        yield job
        yield from job.get('steps', [])


def strings(node):
    """Every string value under a parsed node, at any depth."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from strings(value)


def running(command):
    """The deploy steps whose whole script is `command`."""
    return [step for step in deploy_steps() if step.get('run', '').strip() == command]


def commands(step):
    """Each command of a step's script as the list of its arguments, without the comments."""
    for line in step.get('run', '').replace('\\\n', ' ').splitlines():
        words = shlex.shlex(line, posix=True, punctuation_chars=True)
        words.whitespace_split = True
        for is_operator, command in itertools.groupby(words, key=lambda word: word[:1] in tuple('();<>|&')):
            if not is_operator:
                yield list(command)


def names(step, word):
    """Whether `word` is an argument of a command the step runs."""
    return any(word in command for command in commands(step))


def tool_action(step):
    """The portfolio-app action a step uses (`check-env`), or None."""
    uses = step.get('uses', '')
    return uses[len(TOOL):].split('@')[0] if uses.startswith(TOOL) else None


def tool_steps(action):
    return [step for step in deploy_steps() if tool_action(step) == action]


def index_of(predicate):
    found = [i for i, step in enumerate(deploy_steps()) if predicate(step)]
    assert len(found) == 1, f'expected one such step, found {len(found)}'
    return found[0]


def named(fragment):
    return lambda step: fragment in step.get('name', '')


def run_script(step, env):
    """Runs a step's script as a runner would, with `env` as its whole environment."""
    # No standard input: handed a socket there, bash takes itself for a remote shell and
    # reads the user's ~/.bashrc first, whose output would be taken for the step's.
    return subprocess.run([shutil.which('bash'), '-e', '-o', 'pipefail', '-c', step['run']], env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=30)


def guard(**env):
    """Runs the deploy's Guard step as a runner would. Returns (exit code, what it printed)."""
    step = deploy_steps()[0]
    assert step['name'] == 'Guard'
    base = {
        'PATH': os.environ['PATH'], 'ENVIRONMENT': 'preprod', 'GITHUB_REF': 'refs/heads/main', 'EVENT': 'push',
        'SHA': A_SHA, 'GITHUB_SHA': A_SHA, 'GITHUB_REPOSITORY': 'akshaydev17-portfolio-apps/time-track',
        'CLOUDFLARE_API_TOKEN': 'token', 'CLOUDFLARE_ACCOUNT_ID': 'account',
        'CF_ACCESS_CLIENT_ID': 'id', 'CF_ACCESS_CLIENT_SECRET': 'secret',
    }
    done = run_script(step, {**base, **env})
    return done.returncode, done.stdout + done.stderr


class TheFiles(unittest.TestCase):
    def test_every_workflow_file_is_one_these_tests_read(self):
        self.assertEqual(sorted(p.name for p in WORKFLOWS.iterdir()), sorted(ALL))

    def test_every_script_has_its_tests_beside_it(self):
        self.assertEqual(sorted(p.name for p in (REPO / '.github' / 'scripts').glob('*.py')),
                         ['access_check.py', 'quiet_d1.py', 'smoke.py', 'test_access_check.py', 'test_quiet_d1.py', 'test_smoke.py', 'test_workflows.py'])


class TheTool(unittest.TestCase):
    def test_its_actions_are_taken_at_one_exact_version_on_every_line(self):
        version, used = quiet_d1.tool_version(), set()
        for name in ALL:
            for item in every_job_and_step(name):
                uses = item.get('uses', '')
                if 'my-skills-package' not in uses:
                    continue
                match = re.fullmatch(rf'{re.escape(TOOL)}([a-z-]+)@(.+)', uses)
                self.assertIsNotNone(match, f'{name}: {uses}')
                self.assertEqual(match.group(2), version, f'{name}: {uses}')
                used.add(match.group(1))
        # Not `migrate` and not `seed`: an action's output cannot be filtered, and theirs holds row counts.
        self.assertEqual(used, {'check-env', 'check-access', 'release-gate', 'verify-deploy'})

    def test_it_is_a_version_that_replaces_other_peoples_addresses_in_a_copy(self):
        # Any later version passes, so Dependabot's upgrade does; an earlier one copies the addresses as they are.
        version = tuple(int(part) for part in quiet_d1.tool_version()[1:].split('.'))
        self.assertEqual(quiet_d1.COPIES_FROM, (4, 0, 0))
        self.assertGreaterEqual(version, quiet_d1.COPIES_FROM)

    def test_its_two_database_commands_run_through_the_filter(self):
        self.assertEqual([step['run'].strip() for step in deploy_steps() if names(step, QUIET_D1)], list(DATABASE_COMMANDS))
        for command in DATABASE_COMMANDS:
            (step,) = running(command)
            # The deploy token reaches the tool from the job's environment, as for every step, never from a command line.
            # The two steps that may copy the live database are handed one thing more (TheCopy).
            self.assertEqual(sorted(step.get('env', {})), [OWNER_ADDRESS] if command in COPYING_COMMANDS else [])
            self.assertNotIn('with', step)
        self.assertEqual(jobs('deploy.yml')['deploy']['env']['CLOUDFLARE_API_TOKEN'], '${{ secrets.CLOUDFLARE_API_TOKEN }}')
        self.assertEqual(jobs('deploy.yml')['deploy']['env']['CLOUDFLARE_ACCOUNT_ID'], '${{ secrets.CLOUDFLARE_ACCOUNT_ID }}')

    def test_dependabot_proposes_its_new_versions_alone_and_at_once(self):
        config = yaml.safe_load((REPO / '.github' / 'dependabot.yml').read_text(encoding='utf-8'))
        self.assertEqual(config, {'version': 2, 'updates': [{
            'package-ecosystem': 'github-actions', 'directory': '/', 'schedule': {'interval': 'daily'},
            'cooldown': {'default-days': 3, 'exclude': ['akshaydev17-portfolio-apps/my-skills-package']},
            'groups': {'other-actions': {'patterns': ['*'], 'exclude-patterns': ['akshaydev17-portfolio-apps/my-skills-package*']}},
        }]})

    def test_every_token_it_is_handed_is_the_environments_deploy_token(self):
        for step in deploy_steps():
            if tool_action(step) in (None, 'check-env'):  # check-env needs none; the two database commands read the job's
                continue
            self.assertEqual(step['with']['cloudflare-api-token'], '${{ secrets.CLOUDFLARE_API_TOKEN }}', step['name'])
            self.assertEqual(step['with']['cloudflare-account-id'], '${{ secrets.CLOUDFLARE_ACCOUNT_ID }}', step['name'])

    def test_check_env_reads_both_worker_configs_and_the_environments_branch_rule(self):
        for step in [s for s in jobs('ci.yml')['test']['steps'] if tool_action(s) == 'check-env'] + tool_steps('check-env'):
            self.assertNotIn('wrangler', step['with'])  # default: every tracked wrangler.jsonc
            self.assertNotIn('files-only', step['with'])
            self.assertNotIn('path', step['with'])
            self.assertNotIn('allow-cron', step['with'])
        self.assertEqual(len([s for s in jobs('ci.yml')['test']['steps'] if tool_action(s) == 'check-env']), 1)
        self.assertEqual(len(tool_steps('check-env')), 1)


class WhoStartsWhat(unittest.TestCase):
    def test_a_merge_deploys_its_own_commit_to_pre_prod_after_the_tests(self):
        self.assertEqual(set(triggers('ci.yml')), {'push', 'pull_request', 'workflow_dispatch'})
        self.assertEqual(triggers('ci.yml')['push'], {'branches': ['main']})
        job = jobs('ci.yml')['deploy-preprod']
        self.assertEqual(job['needs'], 'test')
        self.assertEqual(job['if'], ON_MERGE)
        self.assertEqual(job['uses'], DEPLOY)
        self.assertEqual(job['with'], {'environment': 'preprod', 'sha': '${{ github.sha }}'})

    def test_ci_has_two_jobs_and_the_tests_hold_no_secret_and_run_in_no_environment(self):
        self.assertEqual(set(jobs('ci.yml')), {'test', 'deploy-preprod'})
        self.assertNotIn('environment', jobs('ci.yml')['test'])
        self.assertNotIn('secrets', jobs('ci.yml')['test'])
        for value in strings(jobs('ci.yml')['test']):
            self.assertIsNone(re.search(r'\bsecrets\.', value), value)
        self.assertEqual(jobs('ci.yml')['deploy-preprod']['secrets'], 'inherit')  # the deploy's, from its environment

    def test_every_deploy_command_ci_runs_itself_is_a_dry_run(self):
        deploys = [command for step in jobs('ci.yml')['test']['steps'] for command in commands(step) if 'deploy' in command]
        self.assertEqual(len(deploys), 4)
        for command in deploys:
            self.assertIn('--dry-run', command)
        self.assertEqual([command[command.index('--env') + 1] for command in deploys if '--env' in command], ['preprod', 'preprod'])

    def test_the_release_is_started_by_hand_with_a_commit_and_deploys_exactly_that_commit(self):
        self.assertEqual(set(triggers('release.yml')), {'workflow_dispatch'})
        self.assertEqual(triggers('release.yml')['workflow_dispatch']['inputs'], {
            'sha': {'description': 'The full 40-character sha of the commit to release: the one pre-prod is running',
                    'required': True, 'type': 'string'}})
        (job,) = jobs('release.yml').values()
        self.assertEqual(job['uses'], DEPLOY)
        self.assertEqual(job['with'], {'environment': 'production', 'sha': '${{ inputs.sha }}'})

    def test_every_call_of_the_deploy_is_by_ci_for_pre_prod_or_by_the_release(self):
        calls = [(name, job['with']['environment']) for name in ALL for job in jobs(name).values() if job.get('uses') == DEPLOY]
        self.assertEqual(calls, [('ci.yml', 'preprod'), ('release.yml', 'production')])
        # No job names the production environment itself: the only way into it is the deploy's
        # one job, which takes its environment from the input the Guard checks.
        environments = {name: [job['environment'] for job in jobs(name).values() if 'environment' in job] for name in ALL}
        self.assertEqual(environments, {'ci.yml': [], 'deploy.yml': ['${{ inputs.environment }}'], 'release.yml': []})

    def test_a_manual_run_of_the_deploy_offers_pre_prod_only(self):
        self.assertEqual(set(triggers('deploy.yml')), {'workflow_dispatch', 'workflow_call'})
        offered = triggers('deploy.yml')['workflow_dispatch']['inputs']
        self.assertEqual(offered['environment']['type'], 'choice')
        self.assertEqual(offered['environment']['options'], ['preprod'])
        self.assertEqual(set(offered), {'environment', 'refresh'})
        self.assertIs(offered['refresh']['default'], False)

    def test_only_the_deploy_job_runs_in_a_github_environment_and_it_is_the_one_asked_for(self):
        with_environment = [(name, job_name) for name in ALL for job_name, job in jobs(name).items() if 'environment' in job]
        self.assertEqual(with_environment, [('deploy.yml', 'deploy')])
        self.assertEqual(jobs('deploy.yml')['deploy']['environment'], '${{ inputs.environment }}')

    def test_each_environment_has_its_own_queue_and_a_deploy_is_never_cancelled_halfway(self):
        self.assertEqual(jobs('deploy.yml')['deploy']['concurrency'], {'group': 'deploy-${{ inputs.environment }}', 'cancel-in-progress': False})
        self.assertEqual(workflow('ci.yml')['concurrency'], {'group': '${{ github.workflow }}-${{ github.event_name }}-${{ github.ref }}',
                                                              'cancel-in-progress': "${{ github.event_name == 'pull_request' }}"})

    def test_every_job_that_reaches_the_gate_may_read_the_deployment_records(self):
        reads = {'contents': 'read', 'deployments': 'read'}
        self.assertEqual(jobs('deploy.yml')['deploy']['permissions'], reads)
        self.assertEqual(jobs('ci.yml')['deploy-preprod']['permissions'], reads)
        self.assertEqual(jobs('release.yml')['production']['permissions'], reads)
        for name in ALL:
            self.assertEqual(workflow(name)['permissions'], {'contents': 'read'})


class TheGuard(unittest.TestCase):
    def assertRefused(self, said, **env):
        code, out = guard(**env)
        self.assertEqual(code, 1, out)
        self.assertIn('::error title=Not deployed::', out)
        self.assertIn(said, out)

    def test_it_is_the_first_step_and_sees_the_event_that_started_the_run(self):
        step = deploy_steps()[0]
        self.assertEqual(step['env']['EVENT'], '${{ github.event_name }}')
        for name in TOKEN_SECRETS:
            self.assertEqual(step['env'][name], f"${{{{ inputs.environment == 'preprod' && secrets.{name} || '' }}}}")

    def test_a_merge_may_deploy_its_own_commit_to_pre_prod(self):
        self.assertEqual(guard(), (0, ''))
        self.assertEqual(guard(EVENT='workflow_dispatch'), (0, ''))

    def test_a_merge_can_never_reach_the_live_workers_or_the_live_database(self):
        for event in ('push', 'pull_request', 'schedule', 'workflow_call', ''):
            self.assertRefused('change only in a release a person starts by hand', ENVIRONMENT='production', EVENT=event)

    def test_a_release_started_by_hand_may_go_on_to_the_gate(self):
        self.assertEqual(guard(ENVIRONMENT='production', EVENT='workflow_dispatch', CF_ACCESS_CLIENT_ID='', CF_ACCESS_CLIENT_SECRET=''), (0, ''))
        # An older commit of main: the gate, not the Guard, decides whether pre-prod runs it.
        self.assertEqual(guard(ENVIRONMENT='production', EVENT='workflow_dispatch', SHA=ANOTHER_SHA)[0], 0)

    def test_no_other_environment(self):
        for environment in ('', 'staging', 'Production', 'preprod production'):
            self.assertRefused('environment must be preprod or production', ENVIRONMENT=environment, EVENT='workflow_dispatch')

    def test_main_only(self):
        for ref in ('refs/heads/feature', 'refs/pull/7/merge', 'refs/tags/v1'):
            self.assertRefused('Deploys run from main only', GITHUB_REF=ref)
            self.assertRefused('Deploys run from main only', GITHUB_REF=ref, ENVIRONMENT='production', EVENT='workflow_dispatch')

    def test_a_full_sha_and_for_pre_prod_only_the_runs_own_commit(self):
        for sha in ('', 'main', A_SHA[:7], A_SHA.upper(), A_SHA + '0'):
            self.assertRefused('is not a full 40-character commit sha', SHA=sha)
        self.assertRefused('Pre-prod takes only the commit this run was started on', SHA=ANOTHER_SHA)

    def test_both_deploy_secrets(self):
        for missing in ('CLOUDFLARE_API_TOKEN', 'CLOUDFLARE_ACCOUNT_ID'):
            self.assertRefused('must both be set in the preprod environment', **{missing: ''})
            self.assertRefused('must both be set in the production environment', ENVIRONMENT='production', EVENT='workflow_dispatch', **{missing: ''})

    def test_pre_prod_needs_the_service_token_or_its_pages_could_not_be_checked(self):
        for missing in TOKEN_SECRETS:
            self.assertRefused('without the service token this run could not check the pages it deploys', **{missing: ''})


class TheDatabases(unittest.TestCase):
    """time-track is the live database; time-track-preprod is its twin."""

    def test_no_step_runs_a_d1_command_of_its_own(self):
        for name in ALL:
            for job in jobs(name).values():
                for step in job.get('steps', []):
                    self.assertFalse(names(step, 'd1'), f'{name}: {step.get("name")}')

    def test_the_steps_that_write_a_database_are_the_tools_seed_and_migrate(self):
        self.assertEqual([step['name'] for command in DATABASE_COMMANDS for step in running(command)], [
            'Replace the pre-prod database with a copy of the live one (preprod, on request)',
            'Apply pending migrations to the pre-prod database (preprod)',
            'Apply pending migrations to the live database (production)'])
        for name in ('ci.yml', 'release.yml'):
            for item in every_job_and_step(name):
                self.assertFalse(names(item, QUIET_D1), name)
                self.assertNotIn(tool_action(item), ('seed', 'migrate'), name)

    def test_the_copy_of_the_live_database_is_made_on_request_only_and_only_into_pre_prod(self):
        (seed,) = running(SEED)  # the command takes no environment: it writes only the twin
        self.assertEqual(seed['if'], f'{PREPROD_ONLY} && inputs.refresh')
        for name, with_ in (('ci.yml', jobs('ci.yml')['deploy-preprod']['with']), ('release.yml', jobs('release.yml')['production']['with'])):
            self.assertNotIn('refresh', with_, name)
        self.assertIs(triggers('deploy.yml')['workflow_call']['inputs']['refresh']['default'], False)

    def test_each_migrate_step_has_its_environment_written_out(self):
        (preprod,), (production,) = running(MIGRATE['preprod']), running(MIGRATE['production'])
        self.assertEqual(preprod['if'], PREPROD_ONLY)
        self.assertEqual(production['if'], f"{PRODUCTION_ONLY} && github.event_name == 'workflow_dispatch'")
        for step in deploy_steps():  # and no step is handed the environment to migrate by an input
            if names(step, QUIET_D1):
                self.assertNotIn('$', step['run'], step['name'])

    def test_the_live_database_is_written_by_one_step_and_only_in_a_release(self):
        writers = [step for step in deploy_steps() if names(step, QUIET_D1) and PREPROD_ONLY not in step['if']]
        self.assertEqual([step['run'].strip() for step in writers], [MIGRATE['production']])
        self.assertEqual([step['name'] for step in writers], ['Apply pending migrations to the live database (production)'])
        # ... which the Guard lets no merge reach (TheGuard), and which comes after the release gate:
        self.assertLess(index_of(lambda s: tool_action(s) == 'release-gate'), index_of(named('live database (production)')))

    def test_migrations_and_the_copy_come_before_the_workers_that_need_them(self):
        order = [index_of(named(n)) for n in ('copy of the live one', 'pre-prod database (preprod)', 'live database (production)', 'Deploy the API Worker')]
        self.assertEqual(order, sorted(order))


class TheCopy(unittest.TestCase):
    """A pre-prod copy of the live database holds nobody's stored email address but the owner's."""

    DECLARATION = 'preprod/contact-columns.json'

    def schema(self):
        """Each table of the database after every migration, with its columns as (name, is the primary key alone)."""
        database = sqlite3.connect(':memory:')
        self.addCleanup(database.close)
        for migration in sorted((REPO / 'backend' / 'migrations').glob('*.sql')):
            database.executescript(migration.read_text(encoding='utf-8'))
        tables = [name for (name,) in database.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        self.assertIn('users', tables)
        out = {}
        for table in tables:
            columns = database.execute(f'PRAGMA table_info("{table}")').fetchall()
            keys = [column[1] for column in columns if column[5]]
            out[table] = {column[1]: keys == [column[1]] for column in columns}
        return out

    def test_the_live_database_has_its_entry_and_it_names_users_email_by_the_rows_key(self):
        config = jsonc('backend/wrangler.jsonc')
        (live,), (twin,) = config['d1_databases'], config['env']['preprod']['d1_databases']
        self.assertEqual((live['database_name'], twin['database_name']), ('time-track', 'time-track-preprod'))
        # Keyed by the live database's name: that is what a copy is made from.
        declaration = jsonc(self.DECLARATION)
        self.assertEqual(list(declaration), [live['database_name']])
        self.assertIn({'table': 'users', 'column': 'email', 'id': 'id'}, declaration[live['database_name']])

    def test_every_declared_column_exists_and_its_placeholder_is_built_from_the_rows_only_key(self):
        schema = self.schema()
        for entries in jsonc(self.DECLARATION).values():
            for entry in entries:
                self.assertIn(entry['column'], schema[entry['table']], entry)
                # The table's one primary-key column: unique, so `user-<id>@preprod.invalid` is too, and users.email stays UNIQUE.
                self.assertIs(schema[entry['table']][entry['id']], True, entry)

    def test_every_column_a_migration_names_after_mail_or_an_address_is_declared(self):
        # By name only: a column that stores an address under another name is not seen here, and is the author's to declare.
        declared = {(entry['table'], entry['column']) for entries in jsonc(self.DECLARATION).values() for entry in entries}
        named_so = {(table, column) for table, columns in self.schema().items() for column in columns if re.search(r'mail|address|contact', column, re.I)}
        self.assertIn(('users', 'email'), named_so)
        self.assertLessEqual(named_so, declared)

    def test_the_owners_address_is_handed_to_the_two_steps_that_may_copy_and_to_nothing_else(self):
        holders = []
        for name in ALL:
            self.assertNotIn(OWNER_ADDRESS, str(workflow(name).get('env', {})), name)
            for job_name, job in jobs(name).items():
                self.assertNotIn(OWNER_ADDRESS, str({key: value for key, value in job.items() if key != 'steps'}), f'{name}: {job_name}')
                holders += [(name, step) for step in job.get('steps', []) if any(OWNER_ADDRESS in text for text in strings(step))]
        self.assertEqual([(name, step['run'].strip()) for name, step in holders], [('deploy.yml', command) for command in COPYING_COMMANDS])
        for _, step in holders:
            # As an environment variable, which is what the tool's `preprod-owner-email` input sets; never on a command line.
            self.assertEqual(step['env'], {OWNER_ADDRESS: '${{ secrets.PREPROD_OWNER_EMAIL }}'})
            self.assertNotIn(OWNER_ADDRESS, step['run'])
            self.assertIn(PREPROD_ONLY, step['if'])

    def test_the_live_migration_is_not_given_it(self):
        (production,) = running(MIGRATE['production'])
        self.assertNotIn('env', production)

    def test_check_env_reads_the_declaration_in_every_run_of_the_tests_and_before_every_deploy(self):
        # From v4.0.0 on the tool's check-env refuses a repo with a database and no entry for it.
        (in_ci,) = [step for step in jobs('ci.yml')['test']['steps'] if tool_action(step) == 'check-env']
        self.assertEqual(in_ci['with'].get('clone', '.'), '.')
        before = index_of(lambda step: tool_action(step) == 'check-env')
        for command in COPYING_COMMANDS:
            self.assertLess(before, index_of(lambda step, command=command: step.get('run', '').strip() == command))


class TheDeploy(unittest.TestCase):
    def test_the_gate_sits_in_the_job_that_deploys_before_any_step_that_runs_a_file_of_the_commit(self):
        gate = index_of(lambda s: tool_action(s) == 'release-gate')
        before = deploy_steps()[:gate]
        self.assertEqual([s.get('name') or s['uses'].split('@')[0] for s in before], ['Guard', 'actions/checkout'])
        self.assertEqual(deploy_steps()[gate]['if'], PRODUCTION_ONLY)
        self.assertEqual(deploy_steps()[gate]['with']['sha'], '${{ env.SHA }}')
        self.assertEqual(before[1]['with'], {'ref': '${{ env.SHA }}'})

    def test_it_checks_builds_migrates_deploys_confirms_and_then_smoke_checks_in_that_order(self):
        order = [index_of(p) for p in (
            named('Guard'), lambda s: s.get('uses', '').startswith('actions/checkout'), lambda s: tool_action(s) == 'release-gate',
            lambda s: tool_action(s) == 'check-env', named('sign-in app (preprod)'), named('guards Time Track (production)'),
            named('by this repo\'s own rules'), named('static export build'), named('Backend — install and bundle'),
            named('copy of the live one'), named('pre-prod database (preprod)'),
            named('live database (production)'), named('Deploy the API Worker'), named('Deploy the frontend Worker'),
            lambda s: tool_action(s) == 'verify-deploy', named('Smoke-check'), named('did not check'))]
        self.assertEqual(order, sorted(order))

    def test_both_workers_are_deployed_to_the_environment_asked_for_tagged_with_the_commit(self):
        api, frontend = deploy_steps()[index_of(named('Deploy the API Worker'))], deploy_steps()[index_of(named('Deploy the frontend Worker'))]
        self.assertEqual((api['working-directory'], frontend['working-directory']), ('backend', 'frontend'))
        for step, command in ((api, 'uv run pywrangler deploy'), (frontend, 'npx wrangler deploy')):
            self.assertEqual(step['env'], {'WRANGLER_ENV': WRANGLER_ENV})
            lines = [line for line in step['run'].splitlines() if not line.lstrip().startswith('#')]
            self.assertEqual(lines, [f'{command} $WRANGLER_ENV --tag "$SHA" --message "$SHA"'])
            self.assertNotIn('if', step)
        deploys = [s['name'] for s in deploy_steps() for command in commands(s) if 'deploy' in command and '--dry-run' not in command]
        self.assertEqual(deploys, ['Deploy the API Worker', 'Deploy the frontend Worker'])

    def test_cloudflare_is_asked_which_commit_both_workers_run_in_every_deploy(self):
        (verify,) = tool_steps('verify-deploy')
        self.assertNotIn('if', verify)
        self.assertEqual((verify['with']['env'], verify['with']['sha']), ('${{ env.ENVIRONMENT }}', '${{ env.SHA }}'))
        self.assertNotIn('wrangler', verify['with'])  # default: every tracked wrangler.jsonc, so both Workers
        self.assertNotIn('wrangler', tool_steps('release-gate')[0]['with'])

    def test_the_sign_in_layout_is_checked_before_anything_is_built_or_changed(self):
        preprod, production = tool_steps('check-access')
        self.assertEqual((preprod['if'], preprod['with']['env']), (PREPROD_ONLY, 'preprod'))
        self.assertNotIn('path', preprod['with'])
        self.assertEqual((production['if'], production['with']['env'], production['with']['path']), (PRODUCTION_ONLY, 'production', '/time-track'))
        self.assertEqual(production['with']['public-path'].split(), ['/time-track', '/time-track/_next/*'])
        protected = production['with']['protected-path'].split()
        self.assertEqual(len(protected), 9)
        for path in protected:
            self.assertTrue(path.startswith('/time-track/') and not path.startswith('/time-track/_next/'), path)
        self.assertEqual(sum(path.startswith('/time-track/api/') for path in protected), 3)

    def test_a_release_is_also_refused_by_this_repos_own_access_rules_on_the_same_paths(self):
        (own,) = running(OWN_ACCESS_CHECK)
        self.assertEqual(own['if'], PRODUCTION_ONLY)
        self.assertNotIn('continue-on-error', own)
        (tools,) = [step for step in tool_steps('check-access') if step['with']['env'] == 'production']
        self.assertEqual(tools['with']['protected-path'].split(), access_check.PROTECTED_PATHS)
        self.assertEqual(tools['with']['public-path'].split(), access_check.PUBLIC_DESTINATIONS)
        self.assertEqual((tools['with']['path'], '${{ env.DOMAIN }}', jobs('deploy.yml')['deploy']['env']['DOMAIN']),
                         (access_check.APP, tools['with']['domain'], access_check.HOST))
        # Both come before anything is built, copied, migrated or deployed.
        first_change = index_of(named('static export build'))
        self.assertLess(deploy_steps().index(tools), first_change)
        self.assertLess(deploy_steps().index(own), first_change)

    def test_the_smoke_check_runs_on_the_pre_prod_host_only_with_the_token_and_ends_the_pre_prod_job(self):
        at = index_of(named('Smoke-check'))
        step = deploy_steps()[at]
        self.assertEqual(step['if'], PREPROD_ONLY)
        self.assertEqual(step['run'], 'python3 .github/scripts/smoke.py "https://preprod.$DOMAIN" --host preprod')
        for name in TOKEN_SECRETS:
            self.assertEqual(step['env'][name], f"${{{{ inputs.environment == 'preprod' && secrets.{name} || '' }}}}")
        for later in deploy_steps()[at + 1:]:
            self.assertEqual(later['if'], PRODUCTION_ONLY, later['name'])
        for item in every_job_and_step('deploy.yml'):
            self.assertNotIn('continue-on-error', item, item.get('name'))

    def test_the_service_token_is_handed_to_the_guard_and_the_smoke_check_and_to_nothing_else(self):
        holders = [step['name'] for step in deploy_steps() if any(name in str(step.get('env', {})) + str(step.get('with', {})) for name in TOKEN_SECRETS)]
        self.assertEqual(holders, ['Guard', 'Smoke-check the deployment on the pre-prod host (preprod)'])
        self.assertNotIn('CF_ACCESS', str(jobs('deploy.yml')['deploy']['env']))

    def test_a_release_requests_nothing_from_the_live_host_and_says_so(self):
        step = deploy_steps()[index_of(named('did not check'))]
        self.assertEqual(step['if'], PRODUCTION_ONLY)
        with tempfile.TemporaryDirectory() as scratch:
            # The step's whole PATH: any other program is not found, which fails the step.
            bin_, calls, summary = Path(scratch, 'bin'), Path(scratch, 'calls'), Path(scratch, 'summary')
            bin_.mkdir()
            calls.touch()
            for program in ('curl', 'wget', 'python3'):
                (bin_ / program).write_text(f'#!/bin/sh\necho "{program} $*" >> "{calls}"\n', encoding='utf-8')
                (bin_ / program).chmod(0o755)
            done = run_script(step, {'PATH': str(bin_), 'SHA': A_SHA, 'DOMAIN': access_check.HOST, 'GITHUB_STEP_SUMMARY': str(summary)})
            self.assertEqual((done.returncode, done.stdout + done.stderr), (0, ''))
            self.assertEqual(calls.read_text(encoding='utf-8'), '')
            said = summary.read_text(encoding='utf-8')
        self.assertIn(f'are running `{A_SHA}`', said)
        self.assertIn(f'Not checked by this run: any page or API answer on https://{access_check.HOST}/time-track.', said)
        self.assertIn(f'`python3 .github/scripts/smoke.py https://{access_check.HOST} --host live`', said)


if __name__ == '__main__':
    unittest.main()
