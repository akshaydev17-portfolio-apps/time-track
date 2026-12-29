// Both Worker configs as wrangler's own reader resolves them, for the live Workers (the top
// level) and for pre-prod (env.preprod). `portfolio-app check-env` reads the files as
// written; this reads what a deploy would be given. Wrangler copies routes, workers_dev,
// preview_urls and triggers from the top level into an environment that does not state
// them, so a pre-prod environment that forgot its routes would resolve to the live ones.
//
// Run: npm run test:config (wrangler is the one pinned in package.json; nothing is requested
// from Cloudflare).
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { unstable_readConfig } from 'wrangler';

const LIVE_HOST = 'akshayprabhakant.com';
const PREPROD_HOST = `preprod.${LIVE_HOST}`;
const LIVE_DATABASE_ID = 'aee403ba-5fb8-4e70-b0b7-7b93961809ee';
const FILES = { frontend: './wrangler.jsonc', backend: '../backend/wrangler.jsonc' };

const resolved = (worker, env) => unstable_readConfig({ config: fileURLToPath(new URL(FILES[worker], import.meta.url)), env });
/** Everything in a resolved config that names a place the Worker answers or a resource it holds. */
const reach = (c) => ({
  name: c.name, routes: c.routes, route: c.route, workers_dev: c.workers_dev, crons: c.triggers?.crons ?? [],
  services: c.services, d1_databases: c.d1_databases, r2_buckets: c.r2_buckets, kv_namespaces: c.kv_namespaces,
  queues: c.queues, durable_objects: c.durable_objects, send_email: c.send_email, vars: c.vars,
});
const zone = (pattern) => ({ pattern, zone_name: LIVE_HOST });
const nothingElse = { route: undefined, r2_buckets: [], kv_namespaces: [], queues: { producers: [], consumers: [] }, durable_objects: { bindings: [] }, send_email: [], vars: {} };

test('the live frontend Worker is what it was before pre-prod existed', () => {
  assert.deepEqual(reach(resolved('frontend')), {
    ...nothingElse, name: 'time-track-frontend', routes: [zone(`${LIVE_HOST}/time-track*`)], workers_dev: false, crons: [],
    services: [{ binding: 'SHELL', service: 'site-shell' }], d1_databases: [],
  });
});

test('the live API Worker is what it was before pre-prod existed', () => {
  assert.deepEqual(reach(resolved('backend')), {
    ...nothingElse, name: 'time-track-backend', routes: [zone(`${LIVE_HOST}/time-track/api/*`)], workers_dev: false, crons: [],
    services: [], d1_databases: [{ binding: 'DB', database_name: 'time-track', database_id: LIVE_DATABASE_ID, migrations_dir: 'migrations' }],
  });
});

test('the pre-prod frontend Worker answers only on the pre-prod host and binds the pre-prod shell', () => {
  const c = resolved('frontend', 'preprod');
  assert.deepEqual(reach(c), {
    ...nothingElse, name: 'time-track-frontend-preprod', routes: [zone(`${PREPROD_HOST}/time-track*`)], workers_dev: false, crons: [],
    services: [{ binding: 'SHELL', service: 'site-shell-preprod' }], d1_databases: [],
  });
  assert.equal(c.preview_urls, false);
});

test('the pre-prod API Worker answers only on the pre-prod host and holds only the pre-prod database', () => {
  const c = resolved('backend', 'preprod');
  const [db] = c.d1_databases;
  assert.deepEqual(reach(c), {
    ...nothingElse, name: 'time-track-backend-preprod', routes: [zone(`${PREPROD_HOST}/time-track/api/*`)], workers_dev: false, crons: [],
    services: [], d1_databases: [{ binding: 'DB', database_name: 'time-track-preprod', database_id: db.database_id, migrations_dir: 'migrations' }],
  });
  assert.equal(c.preview_urls, false);
  assert.match(db.database_id, /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/);
  assert.notEqual(db.database_id, LIVE_DATABASE_ID);
});

test('each Worker has, on either host, exactly the app’s own path and no site-wide one', () => {
  const paths = { frontend: '/time-track*', backend: '/time-track/api/*' };
  for (const worker of Object.keys(FILES)) {
    for (const [env, host] of [[undefined, LIVE_HOST], ['preprod', PREPROD_HOST]]) {
      assert.deepEqual(resolved(worker, env).routes.map((r) => r.pattern), [host + paths[worker]], `${worker} ${env ?? 'live'}`);
    }
  }
});

test('a pre-prod Worker shares no name, route, database or service with a live one', () => {
  const strings = (v) => (typeof v === 'string' ? [v] : v && typeof v === 'object' ? Object.values(v).flatMap(strings) : []);
  const live = new Set(Object.keys(FILES).flatMap((w) => strings(reach(resolved(w)))));
  live.delete(LIVE_HOST); // the zone both hosts are in
  live.delete('DB'); live.delete('SHELL'); live.delete('migrations'); // binding names and the migrations folder: the same code runs on both
  for (const worker of Object.keys(FILES)) {
    for (const value of strings(reach(resolved(worker, 'preprod')))) assert.ok(!live.has(value), `${worker}: pre-prod resolves to the live value ${value}`);
  }
});
