"""What the three workflows may and may not do to each database and to the live Workers.

Run, from backend/ (PyYAML is in its dev group):
    uv run python -B -m unittest discover -s ../.github/scripts -p 'test_*.py' -v

Each workflow file is parsed as YAML into its triggers, jobs and steps. The tests then do
two things:

  * run the deploy's Guard step as bash, with a runner's environment variables, and assert
    what it exits with and says;
  * assert on the parsed model: which trigger starts what, which GitHub environment a job
    runs in, the inputs of every action of the portfolio-app tool, the deploy commands, and
    the order of a deploy's steps.

They hold the rules that keep a merge from writing the live database or deploying the live
Workers, a pre-prod step off the live database, and a release from reaching either around
the release gate. They show what the files say and what the Guard does; what a real run
does on GitHub and Cloudflare, only a real run shows
(docs/adr/005-pre-prod-and-release/005-pre-prod-and-release.md).
"""

import os
import re
import subprocess
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / '.github' / 'workflows'
ALL = ('ci.yml', 'deploy.yml', 'release.yml')
DEPLOY = './.github/workflows/deploy.yml'
TOOL = 'akshaydev17-portfolio-apps/my-skills-package/actions/'
TOOL_VERSION = 'v2.0.0'
ON_MERGE = "github.event_name == 'push' && github.ref == 'refs/heads/main'"
PREPROD_ONLY = "inputs.environment == 'preprod'"
PRODUCTION_ONLY = "inputs.environment == 'production'"
WRANGLER_ENV = "${{ inputs.environment == 'preprod' && '--env preprod' || '' }}"
A_SHA = 'a379796bf8a5fb7bcc877c2ee05ee8fc8bfa5a5e'
ANOTHER_SHA = '036f760c2f1d4e5b6a7988776655443322110fed'
TOKEN_SECRETS = ('CF_ACCESS_CLIENT_ID', 'CF_ACCESS_CLIENT_SECRET')


def text(name):
    return (WORKFLOWS / name).read_text(encoding='utf-8')


def workflow(name):
    return yaml.safe_load(text(name))


def triggers(name):
    """The events that start the workflow, each with its settings. YAML 1.1 reads a bare `on` as true."""
    doc = workflow(name)
    on = doc['on'] if 'on' in doc else doc[True]
    return on if isinstance(on, dict) else {event: None for event in ([on] if isinstance(on, str) else on)}


def jobs(name):
    return workflow(name)['jobs']


def deploy_steps():
    return jobs('deploy.yml')['deploy']['steps']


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
    done = subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', step['run']], env={**base, **env},
                          capture_output=True, text=True, timeout=30)
    return done.returncode, done.stdout + done.stderr


class TheFiles(unittest.TestCase):
    def test_every_workflow_file_is_one_these_tests_read(self):
        self.assertEqual(sorted(p.name for p in WORKFLOWS.iterdir()), sorted(ALL))

    def test_the_repos_own_access_check_is_gone(self):
        self.assertEqual(sorted(p.name for p in (REPO / '.github' / 'scripts').glob('*.py')),
                         ['smoke.py', 'test_smoke.py', 'test_workflows.py'])
        for name in ALL:
            self.assertNotIn('access_check', text(name))


class TheTool(unittest.TestCase):
    def test_its_actions_are_taken_at_one_exact_version_on_every_line(self):
        used = set()
        for name in ALL:
            for line in text(name).splitlines():
                if 'my-skills-package' not in line or line.lstrip().startswith('#'):
                    continue
                match = re.fullmatch(rf'\s*(?:- )?uses: {re.escape(TOOL)}([a-z-]+)@(\S+)', line)
                self.assertIsNotNone(match, f'{name}: {line.strip()}')
                self.assertEqual(match.group(2), TOOL_VERSION, f'{name}: {line.strip()}')
                used.add(match.group(1))
        self.assertEqual(used, {'check-env', 'check-access', 'migrate', 'seed', 'release-gate', 'verify-deploy'})

    def test_dependabot_proposes_its_new_versions_alone_and_at_once(self):
        config = yaml.safe_load((REPO / '.github' / 'dependabot.yml').read_text(encoding='utf-8'))
        self.assertEqual(config, {'version': 2, 'updates': [{
            'package-ecosystem': 'github-actions', 'directory': '/', 'schedule': {'interval': 'daily'},
            'cooldown': {'default-days': 3, 'exclude': ['akshaydev17-portfolio-apps/my-skills-package']},
            'groups': {'other-actions': {'patterns': ['*'], 'exclude-patterns': ['akshaydev17-portfolio-apps/my-skills-package*']}},
        }]})

    def test_every_token_it_is_handed_is_the_environments_deploy_token(self):
        for step in deploy_steps():
            if tool_action(step) in (None, 'check-env'):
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
        self.assertEqual(re.findall(r'secrets\S*', text('ci.yml')), ['secrets:'])  # `secrets: inherit`, for the deploy

    def test_every_deploy_command_ci_runs_itself_is_a_dry_run(self):
        commands = [line.strip() for step in jobs('ci.yml')['test']['steps'] for line in step.get('run', '').splitlines()
                    if re.search(r'\bdeploy\b', line)]
        self.assertEqual(len(commands), 4)
        for command in commands:
            self.assertIn('--dry-run', command)
        self.assertEqual(sum('--env preprod' in c for c in commands), 2)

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
        self.assertNotIn('environment: production', text('ci.yml'))
        self.assertNotIn('environment: production', text('deploy.yml'))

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
        self.assertEqual(workflow('ci.yml')['concurrency'], {'group': '${{ github.workflow }}-${{ github.ref }}',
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
                    self.assertIsNone(re.search(r'\bd1\b', step.get('run', '')), f'{name}: {step.get("name")}')

    def test_the_steps_that_write_a_database_are_the_tools_seed_and_migrate(self):
        self.assertEqual([tool_action(s) for s in deploy_steps() if tool_action(s) in ('seed', 'migrate')], ['seed', 'migrate', 'migrate'])
        for step in jobs('ci.yml')['test']['steps']:
            self.assertNotIn(tool_action(step), ('seed', 'migrate'))

    def test_the_copy_of_the_live_database_is_made_on_request_only_and_only_into_pre_prod(self):
        (seed,) = tool_steps('seed')
        self.assertEqual(seed['if'], f'{PREPROD_ONLY} && inputs.refresh')
        self.assertEqual(set(seed['with']), {'cloudflare-api-token', 'cloudflare-account-id'})  # the action takes no environment
        for name, with_ in (('ci.yml', jobs('ci.yml')['deploy-preprod']['with']), ('release.yml', jobs('release.yml')['production']['with'])):
            self.assertNotIn('refresh', with_, name)
        self.assertIs(triggers('deploy.yml')['workflow_call']['inputs']['refresh']['default'], False)

    def test_each_migrate_step_has_its_environment_written_out(self):
        preprod, production = tool_steps('migrate')
        self.assertEqual((preprod['with']['env'], preprod['if']), ('preprod', PREPROD_ONLY))
        self.assertEqual((production['with']['env'], production['if']),
                         ('production', f"{PRODUCTION_ONLY} && github.event_name == 'workflow_dispatch'"))

    def test_the_live_database_is_written_by_one_step_and_only_in_a_release(self):
        writers = [step for step in deploy_steps()
                   if tool_action(step) == 'migrate' and step['with']['env'] != 'preprod' or tool_action(step) == 'seed' and PREPROD_ONLY not in step['if']]
        self.assertEqual([step['name'] for step in writers], ['Apply pending migrations to the live database (production)'])
        # ... which the Guard lets no merge reach (TheGuard), and which comes after the release gate:
        self.assertLess(index_of(lambda s: tool_action(s) == 'release-gate'), index_of(named('live database (production)')))

    def test_migrations_and_the_copy_come_before_the_workers_that_need_them(self):
        order = [index_of(named(n)) for n in ('copy of the live one', 'pre-prod database (preprod)', 'live database (production)', 'Deploy the API Worker')]
        self.assertEqual(order, sorted(order))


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
            named('static export build'), lambda s: tool_action(s) == 'seed', named('pre-prod database (preprod)'),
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
        deploys = [s['name'] for s in deploy_steps() if re.search(r'\bdeploy\b', s.get('run', ''))]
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

    def test_the_smoke_check_runs_on_the_pre_prod_host_only_with_the_token_and_ends_the_pre_prod_job(self):
        at = index_of(named('Smoke-check'))
        step = deploy_steps()[at]
        self.assertEqual(step['if'], PREPROD_ONLY)
        self.assertEqual(step['run'], 'python3 .github/scripts/smoke.py "https://preprod.$DOMAIN" --host preprod')
        for name in TOKEN_SECRETS:
            self.assertEqual(step['env'][name], f"${{{{ inputs.environment == 'preprod' && secrets.{name} || '' }}}}")
        for later in deploy_steps()[at + 1:]:
            self.assertEqual(later['if'], PRODUCTION_ONLY, later['name'])
        self.assertNotIn('continue-on-error', text('deploy.yml').replace('# No `continue-on-error`', ''))

    def test_the_service_token_is_handed_to_the_guard_and_the_smoke_check_and_to_nothing_else(self):
        holders = [step['name'] for step in deploy_steps() if any(name in str(step.get('env', {})) + str(step.get('with', {})) for name in TOKEN_SECRETS)]
        self.assertEqual(holders, ['Guard', 'Smoke-check the deployment on the pre-prod host (preprod)'])
        self.assertNotIn('CF_ACCESS', str(jobs('deploy.yml')['deploy']['env']))

    def test_a_release_requests_nothing_from_the_live_host_and_says_so(self):
        step = deploy_steps()[index_of(named('did not check'))]
        self.assertEqual(step['if'], PRODUCTION_ONLY)
        self.assertIn('Not checked by this run', step['run'])
        self.assertIn('--host live', step['run'])
        for word in ('curl', 'wget', 'smoke.py "'):
            self.assertNotIn(word, step['run'])


if __name__ == '__main__':
    unittest.main()
