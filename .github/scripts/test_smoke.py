"""The smoke check against a stand-in deployment.

Run: python3 -B .github/scripts/test_smoke.py

The stand-in is a local HTTP server that answers the way each host is meant to: the
pre-prod host lets nothing through without the service token's two headers and then serves
the pages composed with the PRE-PROD ribbon and an API that answers 401 to a request with
no identity; the live host serves the public page signed out and sends everything else to
the Access login. Each test breaks one thing and the check must fail on it.

These show what smoke.py does with an answer. That the real hosts give these answers,
only a request to them shows.
"""

import contextlib
import io
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import smoke  # noqa: E402

TOKEN = {'CF_ACCESS_CLIENT_ID': 'the-id.access', 'CF_ACCESS_CLIENT_SECRET': 'the-secret'}
GATE = smoke.access_headers(TOKEN)
LOGIN = 'https://team.cloudflareaccess.com/cdn-cgi/access/login/host'
CHUNK = '/time-track/_next/static/chunks/webpack-0123456789abcdef.js'
RIBBON = '<style data-site-shell>html::before{content:"PRE-PROD"}</style>'


def page(ribbon):
    return (f'<!DOCTYPE html><html><head><title>Time Track</title>{RIBBON if ribbon else ""}</head>'
            f'<body><script src="{CHUNK}" async=""></script></body></html>')


class StandIn:
    """One host. `faults` names the things broken in it; `seen` is every request it got."""

    def __init__(self, host, faults=()):
        self.host, self.faults, self.seen = host, set(faults), []
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                stand_in.seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
                status, headers, body = stand_in.answer(self.path, self.headers)
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header('content-length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def has(self, fault):
        return fault in self.faults

    def html(self):
        composed = {} if self.has('not_composed') else {'x-site-shell': 'b1d2; app=time-track'}
        ribbon = (self.host == 'preprod') != self.has('wrong_shell')
        return 200, {'content-type': 'text/html; charset=utf-8', **composed}, page(ribbon).encode()

    def answer(self, path, headers):
        login = 302, {'location': LOGIN}, b''
        if self.host == 'preprod':
            passed = all(headers.get(name) == value for name, value in GATE.items())
            if not passed or self.has('token_refused'):
                return login
        if self.has('cloudflare_403'):
            return 403, {'content-type': 'text/html', 'cf-mitigated': 'challenge'}, b'<html>Just a moment...</html>'
        if path == '/time-track':
            if self.has('page_500'):
                return 500, {'content-type': 'text/plain'}, b'error'
            if self.has('redirect_elsewhere'):
                return 302, {'location': self.faults_target + '/time-track'}, b''
            return self.html()
        if path == CHUNK:
            if self.has('chunk_404'):
                return 404, {'content-type': 'text/html'}, b'not found'
            return 200, {'content-type': 'application/javascript; charset=utf-8'}, b'console.log(1)'
        signed_in_only = path.startswith('/time-track/')
        if signed_in_only and self.host == 'live' and not self.has('open_on_live'):
            return login
        if path.startswith('/time-track/api/'):
            if self.has('api_200'):
                return 200, {'content-type': 'application/json', 'cache-control': 'no-store'}, b'{"email": "token@machine"}'
            cache = {} if self.has('api_cached') else {'cache-control': 'no-store'}
            if self.has('api_404'):
                return 404, {'content-type': 'text/html'}, b'not found'
            return 401, {'content-type': 'application/json', **cache}, json.dumps({'error': 'not signed in'}).encode()
        if path == '/time-track/workday':
            if self.has('tracker_404'):
                return 404, {'content-type': 'text/html'}, b'not found'
            return self.html()
        if path == '/time-trackfoo' and self.has('outside_served'):
            return self.html()
        return 404, {'content-type': 'text/html'}, b'<html>404</html>'


class Case(unittest.TestCase):
    def stand_in(self, host, faults=()):
        deployment = StandIn(host, faults)
        self.addCleanup(deployment.close)
        return deployment

    def check(self, host, faults=(), gate=None):
        """(failed count, the lines printed) for one run against a stand-in of `host`."""
        deployment = self.stand_in(host, faults)
        lines = []
        gate = (GATE if host == 'preprod' else {}) if gate is None else gate
        failed = smoke.run(smoke.Client(deployment.base, gate, timeout=10), host, wait=0, pause=0, log=lines.append)
        return failed, lines, deployment

    def assertFails(self, host, fault, *fragments, gate=None):
        failed, lines, _ = self.check(host, [fault], gate=gate)
        self.assertGreater(failed, 0, f'{fault}: expected the check to fail\n' + '\n'.join(lines))
        for fragment in fragments:
            self.assertTrue(any(line.startswith('FAIL') and fragment in line for line in lines), f'{fragment!r} not in a FAIL line of:\n' + '\n'.join(lines))


class Passes(Case):
    def test_a_sound_pre_prod_deployment(self):
        failed, lines, deployment = self.check('preprod')
        self.assertEqual(failed, 0, '\n'.join(lines))
        self.assertEqual([path for path, _ in deployment.seen],
                         ['/time-track', CHUNK, '/time-track/workday', '/time-track/api/me', '/time-track/api/trackers', '/time-trackfoo'])

    def test_a_sound_live_deployment_signed_out(self):
        failed, lines, deployment = self.check('live')
        self.assertEqual(failed, 0, '\n'.join(lines))
        self.assertEqual([path for path, _ in deployment.seen],
                         ['/time-track', CHUNK, '/time-track/workday', '/time-track/api/me', '/time-trackfoo'])


class PreProdFails(Case):
    def test_without_the_token_everything_ends_at_the_login(self):
        self.assertFails('preprod', 'nothing', 'sent to the Access login: the service token is not set', gate={})

    def test_a_token_the_gate_does_not_admit(self):
        self.assertFails('preprod', 'token_refused', '/time-track is the Time Track page', 'sent to the Access login')

    def test_cloudflare_refusing_the_client_before_the_worker(self):
        self.assertFails('preprod', 'cloudflare_403', 'not the Time Track page (403, text/html, cf-mitigated: challenge)',
                         "not the API Worker's 401")

    def test_the_page_not_answering(self):
        self.assertFails('preprod', 'page_500', '/time-track is the Time Track page', 'no such link in the page')

    def test_a_page_site_shell_did_not_compose(self):
        self.assertFails('preprod', 'not_composed', 'not composed by site-shell (x-site-shell: none)')

    def test_a_page_composed_by_the_live_shell(self):
        self.assertFails('preprod', 'wrong_shell', 'without the PRE-PROD ribbon, so not by site-shell-preprod')

    def test_the_pages_script_missing(self):
        self.assertFails('preprod', 'chunk_404', f'{CHUNK} answers: 404')

    def test_a_tracker_address_not_mapped_to_its_page(self):
        self.assertFails('preprod', 'tracker_404', '/time-track/workday is the tracker page')

    def test_the_api_taking_the_machine_token_for_a_person(self):
        self.assertFails('preprod', 'api_200', '/time-track/api/me answers the service token 401, as nobody: answered 200',
                         '/time-track/api/trackers answers the service token 401, as nobody: answered 200')

    def test_the_api_route_not_reaching_the_api_worker(self):
        self.assertFails('preprod', 'api_404', "not the API Worker's 401")

    def test_an_api_answer_that_may_be_cached(self):
        self.assertFails('preprod', 'api_cached', 'may be cached')

    def test_a_path_outside_the_app_served_as_the_app(self):
        self.assertFails('preprod', 'outside_served', '/time-trackfoo is outside the app', 'answered with a Time Track page')


class ANewDeployment(Case):
    """Routes seconds old have answered 404 and then 200; the check asks again, for a bounded time."""

    def settling(self, host, slow_path, answers_404):
        deployment = self.stand_in(host)
        answer, left = deployment.answer, {'n': answers_404}

        def at_first_404(path, headers):
            if path == slow_path and left['n'] > 0:
                left['n'] -= 1
                return 404, {'content-type': 'text/html'}, b'<html>404</html>'
            return answer(path, headers)

        deployment.answer = at_first_404
        lines = []
        gate = GATE if host == 'preprod' else {}
        return smoke.run(smoke.Client(deployment.base, gate, timeout=10), host, wait=5, pause=0.01, log=lines.append), lines, deployment

    def test_a_request_answered_404_at_first_is_asked_again(self):
        for path in ('/time-track', CHUNK, '/time-track/workday', '/time-track/api/me'):
            failed, lines, deployment = self.settling('preprod', path, 3)
            self.assertEqual(failed, 0, f'{path}\n' + '\n'.join(lines))
            self.assertEqual([seen for seen, _ in deployment.seen].count(path), 4, path)

    def test_one_still_404_at_the_deadline_fails(self):
        failed, lines, _ = self.settling('preprod', '/time-track/api/me', 10**9)
        self.assertEqual(failed, 1, '\n'.join(lines))

    def test_no_other_answer_is_asked_for_twice(self):
        deployment = self.stand_in('preprod', ['api_200', 'tracker_404'])
        deployment.faults.discard('tracker_404')
        smoke.run(smoke.Client(deployment.base, GATE, timeout=10), 'preprod', wait=5, pause=0.01, log=lambda line: None)
        paths = [path for path, _ in deployment.seen]
        self.assertEqual(len(paths), len(set(paths)), paths)

    def test_the_path_outside_the_app_is_asked_once_since_404_is_its_right_answer(self):
        failed, _, deployment = self.settling('preprod', '/nowhere', 0)
        self.assertEqual(failed, 0)
        self.assertEqual([path for path, _ in deployment.seen].count('/time-trackfoo'), 1)


class LiveFails(Case):
    def test_the_public_page_behind_sign_in(self):
        deployment = self.stand_in('preprod')  # every path ends at the login, as a gated public page would
        lines = []
        failed = smoke.run(smoke.Client(deployment.base, {}, timeout=10), 'live', wait=0, pause=0, log=lines.append)
        self.assertGreater(failed, 0)
        self.assertTrue(any('sent to the Access login, so it is not public' in line for line in lines), lines)

    def test_the_live_page_composed_by_the_pre_prod_shell(self):
        self.assertFails('live', 'wrong_shell', 'carries the PRE-PROD ribbon')

    def test_a_tracker_page_or_the_api_reachable_signed_out(self):
        self.assertFails('live', 'open_on_live', '/time-track/workday sends a signed-out request to the Access login: 200',
                         '/time-track/api/me sends a signed-out request to the Access login: 401')

    def test_a_path_outside_the_app_served_as_the_app(self):
        self.assertFails('live', 'outside_served', 'answered with a Time Track page')


class TheToken(Case):
    def test_it_goes_with_every_request_to_the_base_urls_host(self):
        _, _, deployment = self.check('preprod')
        for path, headers in deployment.seen:
            self.assertEqual(headers.get('cf-access-client-id'), 'the-id.access', path)
            self.assertEqual(headers.get('cf-access-client-secret'), 'the-secret', path)

    def test_it_is_not_sent_to_another_host(self):
        deployment, elsewhere = self.stand_in('preprod'), self.stand_in('live')
        client = smoke.Client(deployment.base, GATE, timeout=10)
        client.get(elsewhere.base + '/time-track')
        self.assertEqual(len(elsewhere.seen), 1)
        self.assertNotIn('cf-access-client-id', elsewhere.seen[0][1])
        self.assertNotIn('cf-access-client-secret', elsewhere.seen[0][1])

    def test_a_redirect_to_another_host_is_reported_not_followed(self):
        elsewhere = self.stand_in('live')
        deployment = self.stand_in('preprod', ['redirect_elsewhere'])
        deployment.faults_target = elsewhere.base
        lines = []
        failed = smoke.run(smoke.Client(deployment.base, GATE, timeout=10), 'preprod', wait=0, pause=0, log=lines.append)
        self.assertGreater(failed, 0)
        self.assertEqual(elsewhere.seen, [], 'the redirect was followed')
        self.assertTrue(any('not the Time Track page (302 to 127.0.0.1' in line for line in lines), lines)

    def test_no_token_is_sent_in_live_mode_even_when_one_is_set(self):
        deployment = self.stand_in('live')
        code, said = self.main([deployment.base, '--host', 'live', '--wait', '0'], TOKEN)
        self.assertEqual(code, 0, said)
        self.assertEqual(len(deployment.seen), 5)
        for path, headers in deployment.seen:
            self.assertNotIn('cf-access-client-id', headers, path)
            self.assertNotIn('cf-access-client-secret', headers, path)

    def main(self, argv, environ):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = smoke.main(argv, environ)
        return code, out.getvalue()

    def test_pre_prod_mode_refuses_a_host_that_is_not_the_pre_prod_one(self):
        code, said = self.main(['https://akshayprabhakant.com', '--host', 'preprod'], TOKEN)
        self.assertEqual(code, 1)
        self.assertIn('is not the preprod host', said)

    def test_live_mode_refuses_the_pre_prod_host(self):
        code, said = self.main(['https://preprod.akshayprabhakant.com', '--host', 'live'], {})
        self.assertEqual(code, 1)
        self.assertIn('is not the live host', said)

    def test_pre_prod_mode_without_the_token_checks_nothing_and_fails(self):
        for environ in ({}, {'CF_ACCESS_CLIENT_ID': 'the-id.access'}, {'CF_ACCESS_CLIENT_ID': ' ', 'CF_ACCESS_CLIENT_SECRET': 'x'}):
            code, said = self.main(['https://preprod.akshayprabhakant.com', '--host', 'preprod'], environ)
            self.assertEqual(code, 1, environ)
            self.assertIn('Nothing was checked', said)

    def test_a_failure_line_never_prints_a_body(self):
        failed, lines, _ = self.check('preprod', ['api_200'])
        self.assertGreater(failed, 0)
        self.assertFalse(any('token@machine' in line for line in lines), lines)


if __name__ == '__main__':
    unittest.main()
