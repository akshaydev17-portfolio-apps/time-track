// The signed-off board's views and transitions, clicked through in headless Chrome against the
// real app: the static export behind worker.js and the real site-shell (one `wrangler dev`
// session, no Cloudflare account), and the Python API over SQLite (backend/local_server.py).
//
// Each step asserts the board's wording and state; at each view the page is checked at desktop
// (1280) and phone (390) widths in light and dark: no horizontal page scroll, and, with
// SHOTS_DIR set, a screenshot. Any console error or page error fails the run.
//
// Needs: SITE_THEMES_DIR (a checkout of akshaydev17-portfolio-apps/site-themes), `uv` for the backend, and
// Chrome (CHROME_PATH, or the usual install path). It rebuilds out/ against the local API.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, rmSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';

const frontend = dirname(fileURLToPath(import.meta.url));
const backend = join(frontend, '..', 'backend');
const siteThemes = process.env.SITE_THEMES_DIR && resolve(process.env.SITE_THEMES_DIR);
const shots = process.env.SHOTS_DIR && resolve(process.env.SHOTS_DIR);
const CHROME = process.env.CHROME_PATH || [
  '/usr/bin/google-chrome', '/usr/bin/google-chrome-stable', '/usr/bin/chromium',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
].find((p) => existsSync(p));

const scratch = mkdtempSync(join(tmpdir(), 'time-track-views-'));
const children = [];
let api, app, browser;
/** Every console error and page error, from every page. */
const errors = [];

function freePort() {
  return new Promise((ok, no) => {
    const s = createServer();
    s.once('error', no);
    s.listen(0, '127.0.0.1', () => {
      const { port } = s.address();
      s.close(() => ok(port));
    });
  });
}

async function startProcess(cmd, args, opts, ready) {
  const child = spawn(cmd, args, { ...opts, stdio: ['ignore', 'pipe', 'pipe'] });
  children.push(child);
  let log = '';
  child.stdout.on('data', (d) => (log += d));
  child.stderr.on('data', (d) => (log += d));
  for (let i = 0; i < 240 && !ready(log); i++) await new Promise((r) => setTimeout(r, 500));
  if (!ready(log)) throw new Error(`${cmd} did not start:\n${log}`);
  return child;
}

before(async () => {
  assert.ok(siteThemes && existsSync(join(siteThemes, 'shell/wrangler.jsonc')), 'set SITE_THEMES_DIR to a checkout of akshaydev17-portfolio-apps/site-themes');
  assert.ok(CHROME, 'no Chrome found: set CHROME_PATH');
  if (shots) mkdirSync(shots, { recursive: true });
  const apiPort = await freePort();
  const appPort = await freePort();
  api = `http://127.0.0.1:${apiPort}`;
  app = `http://127.0.0.1:${appPort}`;
  const built = spawnSync('npx', ['next', 'build'], { cwd: frontend, env: { ...process.env, NEXT_PUBLIC_API_BASE: api }, encoding: 'utf8' });
  assert.equal(built.status, 0, built.stdout + built.stderr);
  await startProcess('uv', ['run', 'python', 'local_server.py'], {
    cwd: backend,
    env: { ...process.env, PYTHONUNBUFFERED: '1', PORT: String(apiPort), DB_PATH: join(scratch, 'views.db'), DEV_EMAIL: 'owner@example.com', SIGNED_OUT: '1', ALLOWED_ORIGIN: app },
  }, (log) => log.includes('time-track backend on'));
  await startProcess(join(frontend, 'node_modules/.bin/wrangler'), [
    'dev', '-c', join(frontend, 'wrangler.jsonc'), '-c', join(siteThemes, 'shell/wrangler.jsonc'),
    '--ip', '127.0.0.1', '--port', String(appPort), '--inspector-port', String(await freePort()),
    '--persist-to', join(scratch, 'state'), '--log-level', 'info',
  ], { cwd: frontend, env: { ...process.env, WRANGLER_SEND_METRICS: 'false', WRANGLER_REGISTRY_PATH: join(scratch, 'registry') } }, (log) => /Ready on/.test(log));
  browser = await chromium.launch({ executablePath: CHROME, headless: true });
});

after(async () => {
  await browser?.close();
  for (const c of children) c.kill('SIGTERM');
  rmSync(scratch, { recursive: true, force: true });
});

const dev = (path, body) => fetch(`${api}${path}`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }).then((r) => r.json());
const DAY = 86400000;

const VARIANTS = [
  { name: 'desktop', width: 1280, height: 900 },
  { name: 'phone', width: 390, height: 844 },
];

async function newPage() {
  const context = await browser.newContext({ timezoneId: 'Asia/Kolkata', viewport: { width: 1280, height: 900 }, deviceScaleFactor: 2 });
  const page = await context.newPage();
  page.on('console', (m) => {
    if (m.type() === 'error') errors.push(`${page.url()}: ${m.text()}`);
  });
  page.on('pageerror', (e) => errors.push(`${page.url()}: ${e.message}`));
  return page;
}

/** The view at both widths in both themes: no sideways scroll, no median switch cut off, and a screenshot if asked. */
async function look(page, view) {
  for (const v of VARIANTS) {
    await page.setViewportSize({ width: v.width, height: v.height });
    for (const scheme of ['light', 'dark']) {
      await page.emulateMedia({ colorScheme: scheme });
      const want = `classic-${scheme}`;
      await page.waitForFunction((t) => document.documentElement.dataset.theme === t, want, { timeout: 3000 }).catch(() => {});
      await page.waitForTimeout(150);
      const theme = await page.evaluate(() => document.documentElement.dataset.theme);
      assert.equal(theme, `classic-${scheme}`, `${view}: site-shell's theme follows the system`);
      const { sw, w } = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, w: window.innerWidth }));
      assert.ok(sw <= w, `${view} ${v.name} ${scheme}: page is ${sw}px wide in a ${w}px window`);
      // the last 7 day median switches: each label whole, inside its button and inside the window
      const cut = await page.evaluate(() => [...document.querySelectorAll('.ptog')].filter((el) => {
        const box = el.getBoundingClientRect();
        return el.scrollWidth > el.clientWidth || box.left < 0 || box.right > window.innerWidth;
      }).length);
      assert.equal(cut, 0, `${view} ${v.name} ${scheme}: ${cut} median switch label(s) cut off or outside the window`);
      if (shots) await page.screenshot({ path: join(shots, `${view}-${v.name}-${scheme}.png`), fullPage: true });
    }
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.emulateMedia({ colorScheme: 'light' });
}

const btn = (page, name) => page.getByRole('button', { name, exact: true });
async function text(page, t) {
  try {
    await page.getByText(t, { exact: false }).first().waitFor({ timeout: 15000 });
  } catch (err) {
    const body = await page.evaluate(() => document.body.innerText).catch(() => '');
    throw new Error(`waiting for "${t}" at ${page.url()}:\n${body.slice(0, 1500)}\nconsole errors: ${errors.join('\n')}\n${err.message}`);
  }
}
const enabled = async (page, name) => btn(page, name).isEnabled();
/** A locator's text with its no-break spaces (kept-together times and durations) read as spaces. */
const content = async (locator) => (await locator.textContent()).replace(/\u00a0/g, ' ');
const why = (page, label) => content(page.locator('.dbtn', { has: page.getByRole('button', { name: label, exact: true }) }).locator('.why'));

test('every view and transition on the board', async () => {
  const page = await newPage();

  // ── 1 · public page, signed out ────────────────────────────────────────────
  await page.goto(`${app}/time-track`);
  await text(page, 'Ten stopwatches you can use right now.');
  assert.equal(await page.locator('.tc').count(), 10);
  assert.equal(await page.locator('.grow').count(), 10);
  assert.equal(await page.locator('.tag.sample').count(), 11);
  assert.equal(await page.locator('.sp-app[aria-current="page"] .sp-label').textContent(), 'Time Track');
  await btn(page, 'Start timer 1').click();
  await page.locator('.tc.run').first().waitFor();
  assert.equal(await enabled(page, 'Clear all'), false);
  await text(page, 'Clear all waits until every timer is stopped.');
  await page.waitForTimeout(1200);
  await btn(page, 'Stop timer 1').click();
  await btn(page, 'Resume timer 1').waitFor();
  await page.getByLabel('Name for timer 1', { exact: true }).fill('Deep work');
  assert.equal(await page.locator('.tc-name').first().textContent(), 'Deep work');
  assert.equal(await page.locator('.gt').first().textContent(), 'Deep work');
  // the last 7 day median line: a switch on every sample graph and one for all, off at first
  assert.equal(await page.locator('.ptog').count(), 11);
  assert.equal(await page.locator('.ptog[aria-pressed="true"]').count(), 0);
  assert.equal(await page.locator('.pline').count(), 0);
  await page.locator('.grow .ptog').nth(2).click();
  assert.equal(await page.locator('.grow').nth(2).locator('.pline').count() > 0, true, 'its own switch draws the line on that graph');
  assert.equal(await page.locator('.grow:has(.pline)').count(), 1, 'and on no other');
  assert.equal(await content(page.locator('.pnote')), 'Last 7 day median');
  await btn(page, 'Last 7 day median on every chart').click();
  assert.equal(await page.locator('.ptog[aria-pressed="true"]').count(), 11);
  assert.equal(await page.locator('.grow:has(.pline)').count(), 10);
  await look(page, 'v1-public');
  await btn(page, 'Last 7 day median on every chart').click();
  assert.equal(await page.locator('.ptog[aria-pressed="true"]').count(), 0, 'all on, so the switch for all turns every one off');
  assert.equal(await page.locator('.pline, .pdot, .pnote').count(), 0);
  await page.getByRole('button', { name: 'Clear Deep work' }).click();
  await text(page, 'Deep work goes back to 00:00:00.0.');
  await look(page, 'v9-dialog-clear');
  await btn(page, 'Clear').click();
  await btn(page, 'Start Deep work').waitFor();
  await btn(page, 'Start all').click();
  assert.equal(await page.locator('.tc.run').count(), 10);
  await page.waitForTimeout(300);
  await btn(page, 'Stop all').click();
  await btn(page, 'Relaunch').click();
  assert.equal(await page.locator('.tc.run').count(), 10);
  await btn(page, 'Stop all').click();
  await btn(page, 'Clear all').click();
  await text(page, 'Every timer goes back to 00:00:00.0.');
  await look(page, 'v9-dialog-clear-all');
  await page.locator('.dlg').getByRole('button', { name: 'Clear all' }).click();
  assert.equal(await page.locator('.tc-clear').count(), 0);
  await page.reload();
  await text(page, 'Ten stopwatches');
  assert.equal(await page.getByLabel('Name for timer 1', { exact: true }).inputValue(), 'Deep work', 'kept in this browser (C10)');
  await btn(page, 'Delete names').click();
  assert.equal(await page.getByLabel('Name for timer 1', { exact: true }).inputValue(), '');

  // ── sign in → 2 · Trackers (C8) ───────────────────────────────────────────
  await dev('/__dev/session', { signed_in: true });
  await page.getByRole('link', { name: 'Sign in' }).first().click();
  await text(page, 'Your trackers');
  await text(page, 'No trackers yet. Make one with New tracker.');
  await text(page, 'owner@example.com');

  // ── 3 · New tracker ────────────────────────────────────────────────────────
  await page.getByRole('link', { name: 'New tracker' }).click();
  await page.waitForURL(/\/time-track\/new$/);
  await text(page, '1 to 15. You can add, remove and rename them later.');
  assert.equal(await page.locator('output').textContent(), '10');
  await page.getByRole('link', { name: 'Cancel' }).click();
  await text(page, 'Your trackers');
  await page.getByRole('link', { name: 'New tracker' }).click();
  await page.getByLabel('Name', { exact: true }).fill('Workday');
  await page.getByLabel('One fewer timer', { exact: true }).click();
  await page.getByLabel('One fewer timer', { exact: true }).click();
  assert.equal(await page.locator('output').textContent(), '8');
  await look(page, 'v3-new-tracker');
  await btn(page, 'Create tracker').click();

  // ── 4 · before Start today ────────────────────────────────────────────────
  await page.waitForURL(/\/time-track\/workday$/);
  await text(page, 'New tracker · not started yet');
  assert.equal(await page.locator('.sp-trail').textContent(), 'TrackersWorkday', 'trail: Trackers › Workday');
  assert.equal(await page.locator('.tc.grey').count(), 8);
  assert.deepEqual([await enabled(page, 'Start today'), await enabled(page, 'Save last day'), await enabled(page, 'Discard last day')], [true, false, false]);
  assert.equal(await page.getByLabel('Name for timer 1', { exact: true }).isDisabled(), true, 'rename greyed before Start today (C4)');
  await text(page, 'Greyed out until Start today.');
  await page.locator('.tc.grey').first().click({ force: true });
  await page.waitForTimeout(300);
  assert.equal(await page.locator('.tc.grey').count(), 8, 'a greyed card is look, not click');
  assert.equal(await page.locator('.tc[tabindex]').count(), 0, 'and it takes no focus');
  await look(page, 'v4-before-start-today');

  // ── 7 · today's open day ──────────────────────────────────────────────────
  await btn(page, 'Start today').click();
  await text(page, 'Open day · ');
  // the day ends 24 hours after it started: the same clock time, the next date
  assert.match(await content(page.locator('.dayp .pill')), /^Open day · \w{3} \d{1,2} \w{3} \d{4} · (\d{1,2}:\d{2} [ap]m) to \1 \w{3} \d{1,2} \w{3} · Kolkata \(IST\)$/);
  assert.match(await why(page, 'Save last day'), /^Saves itself at \d{1,2}:\d{2} [ap]m \w{3} \d{1,2} \w{3}, in (24 h 00 m|23 h \d{2} m)\.$/);
  assert.match(await why(page, 'Start today'), /^Opens the next day once this one ends, in (24 h 00 m|23 h \d{2} m)\.$/);
  assert.deepEqual([await enabled(page, 'Start today'), await enabled(page, 'Save last day'), await enabled(page, 'Discard last day')], [false, false, true]);
  for (const [i, name] of ['Deep work', 'Meetings', 'Email', 'Code review'].entries()) {
    await page.getByLabel(`Name for timer ${i + 1}`, { exact: true }).fill(name);
  }
  await page.getByLabel('Name for timer 1', { exact: true }).blur();
  await page.getByLabel('Name for timer 4', { exact: true }).press('Tab');
  await btn(page, 'Start Deep work').click();
  await page.locator('.tc.run').first().waitFor();
  await text(page, '1 running');

  // a press shows at once: clicking the card (not its button) stops it while the answer is held
  const card = (name) => page.locator('.tc', { has: page.locator('.tc-name', { hasText: name }) });
  const stopUrl = /\/time-track\/api\/trackers\/workday\/timers\/\d+\/stop$/;
  let releaseStop;
  const heldStop = new Promise((r) => (releaseStop = r));
  await page.route(stopUrl, async (route) => {
    await heldStop;
    await route.continue();
  });
  await card('Deep work').locator('.tc-disp').click();
  await btn(page, 'Resume Deep work').waitFor({ timeout: 500 });
  releaseStop();
  await page.waitForResponse(stopUrl);
  await page.unroute(stopUrl);
  // Enter on the focused card starts it again, at once
  await card('Deep work').focus();
  await page.keyboard.press('Enter');
  await btn(page, 'Stop Deep work').waitFor({ timeout: 500 });
  // a press the server refuses snaps back, with the reason
  const startUrl = /\/time-track\/api\/trackers\/workday\/timers\/\d+\/start$/;
  await page.route(startUrl, async (route) => {
    await new Promise((r) => setTimeout(r, 400));
    await route.fulfill({
      status: 409,
      headers: { 'access-control-allow-origin': app, 'access-control-allow-credentials': 'true', 'content-type': 'application/json' },
      body: JSON.stringify({ error: 'This day has ended and saved itself. Press Start today for the next one.', code: 'day_ended' }),
    });
  });
  await card('Meetings').click({ position: { x: 20, y: 60 } });
  await btn(page, 'Stop Meetings').waitFor({ timeout: 300 });
  await btn(page, 'Start Meetings').waitFor();
  await text(page, 'This day has ended and saved itself. Press Start today for the next one.');
  await page.unroute(startUrl);
  // the browser logs that refused answer as a console error: the one this step asked for
  const refusedLog = errors.findIndex((e) => e.endsWith('the server responded with a status of 409 (Conflict)'));
  assert.ok(refusedLog >= 0);
  errors.splice(refusedLog, 1);
  await btn(page, 'Dismiss').click();
  assert.equal(await page.locator('.tc.run').count(), 1, 'only Deep work runs');
  // Stop one timer, then start another at once while the stop's answer is slow: the start is
  // sent after that answer, stamped with its own click time, so its time never jumps back
  const shown = async (name) => {
    const [h, m, s] = (await card(name).locator('.tc-disp').textContent()).split(':').map(Number);
    return ((h * 60 + m) * 60 + s) * 1000;
  };
  let releaseSlow;
  const slowStop = new Promise((r) => (releaseSlow = r));
  await page.route(stopUrl, async (route) => {
    await slowStop;
    await route.continue();
  });
  const startSent = page.waitForRequest(startUrl);
  await btn(page, 'Stop Deep work').click();
  await btn(page, 'Start Meetings').click();
  await btn(page, 'Stop Meetings').waitFor({ timeout: 300 });
  await page.waitForTimeout(1500);
  const beforeAnswers = await shown('Meetings');
  releaseSlow();
  const startRequest = await startSent;
  const startAnswer = await (await startRequest.response()).json();
  await page.unroute(stopUrl);
  const meetingsId = Number(startRequest.url().match(/timers\/(\d+)\/start$/)[1]);
  const pressedAt = startRequest.postDataJSON().pressed_at_ms;
  assert.equal(startAnswer.tracker.timers.find((t) => t.id === meetingsId).running_since_ms, pressedAt, 'stamped at the click, not on arrival');
  const afterAnswers = await shown('Meetings');
  assert.ok(beforeAnswers >= 1400 && afterAnswers >= beforeAnswers, `Meetings never jumps back: ${beforeAnswers} ms, then ${afterAnswers} ms`);
  await btn(page, 'Stop Meetings').click();
  await btn(page, 'Clear Meetings').click();
  await btn(page, 'Clear').click();
  await btn(page, 'Start Meetings').waitFor();
  await btn(page, 'Resume Deep work').click();
  assert.equal(await page.locator('.tc.run').count(), 1, 'only Deep work runs');
  await btn(page, '+ Add timer').click();
  await text(page, '9 of 15 timers');
  await look(page, 'v7-open-day');

  // view 12: the same open day on a second device follows within a poll
  const phone = await newPage();
  await phone.setViewportSize({ width: 390, height: 844 });
  // while its first answer is on its way the page says Loading, never "No such tracker"
  const firstAnswer = `${api}/time-track/api/trackers/workday`;
  let release;
  const held = new Promise((r) => (release = r));
  await phone.route(firstAnswer, async (route) => {
    await held;
    await route.continue();
  });
  const asked = phone.waitForRequest(firstAnswer);
  await phone.goto(`${app}/time-track/workday`);
  await asked;
  assert.equal(await phone.getByText('Loading…').count(), 1, 'the tracker page waits for its first answer');
  assert.equal(await phone.getByText('No such tracker').count(), 0, 'a tracker still loading is not a missing one');
  release();
  await phone.locator('.tc.run').first().waitFor();
  await phone.unroute(firstAnswer);
  // "HH:MM:SS.t" in ms. Each page repaints every 100 ms and the two reads are not one instant,
  // so the same server state shows within a few tenths, never a second boundary apart.
  const read = async (p) => {
    const [h, m, s] = (await p.locator('.tc.run .tc-disp').first().textContent()).split(':').map(Number);
    return ((h * 60 + m) * 60 + s) * 1000;
  };
  const [a, b] = await Promise.all([read(page), read(phone)]);
  assert.ok(a > 0 && Math.abs(a - b) <= 400, `laptop and phone show the same time: ${a} ms vs ${b} ms`);
  await btn(phone, 'Stop Deep work').click();
  await page.locator('.tc.run').waitFor({ state: 'detached', timeout: 8000 });
  await btn(phone, 'Resume Deep work').click();
  await page.locator('.tc.run').first().waitFor({ timeout: 8000 });
  if (shots) {
    await phone.screenshot({ path: join(shots, 'v12-phone.png'), fullPage: true });
    await page.screenshot({ path: join(shots, 'v12-laptop.png') });
  }
  await phone.context().close();

  // remove a timer that was never saved: gone (C5), after "Are you sure?"
  await page.locator('.rn-f', { has: page.getByLabel('Name for timer 9', { exact: true }) }).getByRole('button', { name: 'Remove' }).click();
  await text(page, 'Timer 9 leaves this tracker.');
  await look(page, 'v9-dialog-remove');
  await page.locator('.dlg').getByRole('button', { name: 'Remove timer' }).click();
  await text(page, '8 of 15 timers');
  await page.waitForTimeout(400);
  await btn(page, 'Stop Deep work').click();
  await btn(page, 'Resume Deep work').waitFor();
  await btn(page, 'Start Meetings').click();
  await page.waitForTimeout(1100);
  await btn(page, 'Stop Meetings').click();
  await page.getByRole('button', { name: 'Clear Meetings' }).click();
  assert.equal(await page.locator('.tc.run', { hasText: 'Meetings' }).count(), 0, 'the trash icon only clears');
  await btn(page, 'Clear').click();
  await btn(page, 'Start Meetings').waitFor();
  await btn(page, 'Start Email').click();

  // ── its 24 hours are up → 10: Email (running) stopped at the end, saved, every timer zero ──
  await dev('/__dev/clock', { offset_ms: DAY });
  await text(page, 'and saved to History and the Charts page. Every timer is back at zero: press Start today to begin the next day.');
  assert.match(await content(page.locator('.dayp .pill')), /^Saved · \w{3} \d{1,2} \w{3} \d{4}$/);
  assert.equal(await page.locator('.tc.run').count(), 0);
  assert.equal(await page.locator('.tc-clear').count(), 0, 'every timer back at zero');
  assert.equal(await page.locator('.tc.grey').count(), 8);
  assert.deepEqual([await enabled(page, 'Start today'), await enabled(page, 'Save last day'), await enabled(page, 'Discard last day')], [true, false, false]);
  assert.equal(await why(page, 'Save last day'), 'Already saved.');
  await look(page, 'v10-saved-day');

  // ── 11 · Charts page ──────────────────────────────────────────────────────
  await page.getByRole('link', { name: 'Charts' }).click();
  await page.waitForURL(/\/time-track\/workday\/charts$/);
  await text(page, 'Workday · charts');
  assert.equal(await page.locator('.grow').count(), 9, 'the Total graph, then one per timer');
  assert.equal(await page.locator('.grow').first().getAttribute('class'), 'grow total');
  assert.equal(await page.locator('.grow.total .gt').textContent(), 'Total · every timer');
  assert.equal(await page.locator('.rseg [aria-pressed="true"]').textContent(), '30 days');
  // one saved day: a circle on it, and hovering shows its date and value
  assert.equal(await page.locator('.grow.total .gdot').count(), 1);
  await page.locator('.grow.total .plot').hover();
  assert.match(await page.locator('.grow.total .gtip').textContent(), /^\w{3} \d{1,2} \w{3} · (\d+ h \d{2} m|\d+ m)$/);
  await text(page, 'a day, over 1 saved day in the last 30 days');
  // the last 7 day median: every switch off at first; the one for all sets every chart's
  const every = btn(page, 'Last 7 day median on every chart');
  const pressed = () => page.locator('.ptog[aria-pressed="true"]').count();
  assert.equal(await page.locator('.grow .ptog').count(), 9);
  assert.equal(await pressed(), 0);
  await every.click();
  assert.equal(await pressed(), 10);
  // the one saved day counts itself: a circle on every chart, at the day's own value, and no line to join
  assert.equal(await page.locator('.pline').count(), 0);
  assert.equal(await page.locator('.pdot').count(), 9);
  assert.equal(await page.locator('.pnote').count(), 9);
  assert.deepEqual([...new Set((await page.locator('.pnote').allTextContents()).map((t) => t.trim()))], ['Last 7 day median']);
  await page.locator('.grow.total .plot').hover();
  assert.equal(
    await page.locator('.grow.total .gtip-last7').textContent(),
    `Last 7 day median · ${(await page.locator('.grow.total .gtip').evaluate((el) => el.firstChild.textContent)).split(' · ')[1]}`,
    'on a first saved day the median is the day itself',
  );
  await page.locator('.grow .ptog').nth(1).click();
  assert.equal(await every.getAttribute('aria-pressed'), 'false', 'one chart off: the switch for all reads off');
  assert.equal(await pressed(), 8);
  await every.click();
  assert.equal(await pressed(), 10, 'not all on, so it turns every one on');
  await every.click();
  assert.equal(await pressed(), 0);
  assert.equal(await page.locator('.pnote').count(), 0);
  await btn(page, 'All').click();
  await text(page, 'in all saved days');
  await page.getByRole('link', { name: 'Back to tracker' }).click();

  // ── Start today from a saved day → 7 at zero; remove a saved timer (A3) ───
  await btn(page, 'Start today').click();
  await text(page, 'Open day · ');
  assert.equal(await page.locator('.tc-clear').count(), 0, 'every timer back to zero');
  await page.locator('.rn-f', { has: page.getByLabel('Name for timer 4', { exact: true }) }).getByRole('button', { name: 'Remove' }).click();
  await text(page, 'Code review leaves this tracker.');
  await page.locator('.dlg').getByRole('button', { name: 'Remove timer' }).click();
  await text(page, '7 of 15 timers');

  // ── Discard last day, before the day ends → 4 (C1) ───────────────────────
  await btn(page, 'Discard last day').click();
  await text(page, 'is deleted for good. It never reaches History or the Charts page.');
  await look(page, 'v9-dialog-discard');
  await page.locator('.dlg').getByRole('button', { name: 'Discard last day' }).click();
  await text(page, 'The last day was discarded. Press Start today to begin a new day.');
  await text(page, 'No open day');

  // ── a discarded date was never saved: Start today opens it again; its 24 hours end → 10 ──
  await btn(page, 'Start today').click();
  await text(page, 'Open day · ');
  await btn(page, 'Start Deep work').click();
  await page.locator('.tc.run').first().waitFor();
  await dev('/__dev/clock', { offset_ms: 3 * DAY });
  await text(page, 'Every timer is back at zero: press Start today to begin the next day.');
  assert.equal(await page.locator('.tc.run').count(), 0);

  // charts: two saved days, the removed timer kept and marked
  await page.getByRole('link', { name: 'Charts' }).click();
  await text(page, 'Workday · charts');
  await text(page, 'Its saved days stay.');
  assert.equal(await page.locator('.tag.removed').count(), 1);
  await text(page, 'a day, over 2 saved days in the last 30 days');
  assert.equal(await page.locator('.grow.total .gdot').count(), 2);
  // both saved days have a point: the first its own value, the second the median of the two
  await page.locator('.grow.total .ptog').click();
  assert.equal(await page.locator('.grow.total .pdot').count(), 2);
  assert.equal(await content(page.locator('.grow.total .pnote')), 'Last 7 day median');
  assert.equal(await page.locator('.grow:not(.total) .pdot, .grow:not(.total) .pnote').count(), 0, 'the other charts stay off');
  // its circle fills on the hovered day and the readout gains its value under the day's own,
  // on the first saved day as well
  const totalPlot = page.locator('.grow.total .plot');
  const plotBox = await totalPlot.boundingBox();
  await totalPlot.hover({ position: { x: plotBox.width - 4, y: 20 } });
  assert.equal(await page.locator('.grow.total .pdot.on').count(), 1);
  assert.match(await page.locator('.grow.total .gtip-last7').textContent(), /^Last 7 day median · (\d+ h \d{2} m|\d+ m)$/);
  await totalPlot.hover({ position: { x: 4, y: 20 } });
  assert.equal(await page.locator('.grow.total .pdot.on').count(), 1);
  assert.match(await page.locator('.grow.total .gtip').textContent(), /^\w{3} \d{1,2} \w{3} · (\d+ h \d{2} m|\d+ m)Last 7 day median · (\d+ h \d{2} m|\d+ m)$/);
  // with the switch off the readout is the day's own alone
  await page.locator('.grow.total .ptog').click();
  await totalPlot.hover({ position: { x: 4, y: 20 } });
  assert.equal(await page.locator('.grow.total .pdot, .grow.total .gtip-last7').count(), 0);
  assert.match(await page.locator('.grow.total .gtip').textContent(), /^\w{3} \d{1,2} \w{3} · (\d+ h \d{2} m|\d+ m)$/);
  await page.locator('.grow.total .ptog').click();
  // range is kept by the page, and so are the switches when it changes
  await btn(page, '90 days').click();
  assert.equal(await page.locator('.grow.total .ptog').getAttribute('aria-pressed'), 'true');
  await btn(page, '30 days').click();
  await btn(page, 'Last 7 day median on every chart').click();
  assert.equal(await page.locator('.ptog[aria-pressed="true"]').count(), await page.locator('.ptog').count());
  await look(page, 'v11-charts');

  // ── 2 · Trackers list states, chart icon, Delete (after "Are you sure?") ──
  await page.locator('.sp-trail').getByRole('link', { name: 'Trackers' }).click();
  await text(page, 'Your trackers');
  assert.match(await content(page.locator('.trk', { hasText: 'Workday' }).locator('.pill')), /^Saved · \w{3} \d{1,2} \w{3}$/);
  // The form is in the page's HTML, so a name can be typed before the page's scripts have run,
  // and it must still be the tracker's name. The scripts are held back until the name is in.
  const SCRIPTS = '**/_next/static/**/*.js';
  let letScriptsRun;
  const scriptsHeld = new Promise((go) => (letScriptsRun = go));
  await page.route(SCRIPTS, async (route) => {
    await scriptsHeld;
    await route.continue();
  });
  await page.getByRole('link', { name: 'New tracker' }).click();
  await page.getByLabel('Name', { exact: true }).fill('Reading');
  assert.equal(await page.locator('.uname').count(), 0, 'no script has run yet: the masthead does not know who is signed in');
  letScriptsRun();
  await text(page, 'owner@example.com'); // the scripts ran and the form was drawn again
  await page.unroute(SCRIPTS);
  assert.equal(await page.getByLabel('Name', { exact: true }).inputValue(), 'Reading', 'a name typed before the scripts ran stays in the field');
  await btn(page, 'Create tracker').click();
  await page.waitForURL(/\/time-track\/reading$/);
  await page.getByRole('link', { name: 'Trackers' }).first().click();
  await text(page, 'New · not started yet');
  await look(page, 'v2-trackers');
  await page.getByRole('link', { name: 'Charts for Workday' }).click();
  await text(page, 'Workday · charts');
  await page.goBack();
  await text(page, 'Your trackers');
  await page.locator('.trk', { hasText: 'Reading' }).getByRole('button', { name: 'Delete' }).click();
  await text(page, 'Reading and every day in it are deleted for good.');
  await look(page, 'v9-dialog-delete');
  await page.locator('.dlg').getByRole('button', { name: 'Delete tracker' }).click();
  await page.locator('.trk', { hasText: 'Reading' }).waitFor({ state: 'detached' });

  // ── Sign out → 1 ──────────────────────────────────────────────────────────
  await btn(page, 'Sign out').click();
  await text(page, 'Ten stopwatches you can use right now.');

  await page.context().close();
  assert.deepEqual(errors, []);
});

/** Move the API's clock so that it reads `ms` (the page syncs to it from every answer). */
async function serverAt(ms) {
  const { now_ms: real } = await dev('/__dev/clock', { offset_ms: 0 });
  await dev('/__dev/clock', { offset_ms: ms - real });
}

test('a day lasts 24 hours from its start, whatever the clock read, then closes and saves itself', async () => {
  // Start today at 11:59 pm: the day used to end at midnight, a minute later, and stay open
  // with its timers counting until someone saved it by hand.
  const START = Date.parse('2026-11-20T23:59:00+05:30');
  await dev('/__dev/session', { signed_in: true });
  await serverAt(START);
  const page = await newPage();
  await page.goto(`${app}/time-track/new`);
  await page.getByLabel('Name', { exact: true }).fill('Late night');
  await btn(page, 'Create tracker').click();
  await page.waitForURL(/\/time-track\/late-night$/);
  await btn(page, 'Start today').click();
  await text(page, 'Open day · ');
  await page.getByLabel('Name for timer 1', { exact: true }).fill('Deep work');
  await page.getByLabel('Name for timer 1', { exact: true }).blur();
  await btn(page, 'Start Deep work').click();
  const pill = 'Open day · Fri 20 Nov 2026 · 11:59 pm to 11:59 pm Sat 21 Nov · Kolkata (IST) · 1 running';
  await text(page, pill);
  await look(page, 'v7-open-day-from-2359');

  // past midnight: the same day, still open, Deep work still running
  const answered = () => page.waitForResponse((r) => r.url() === `${api}/time-track/api/trackers/late-night` && r.request().method() === 'GET');
  await serverAt(START + 2 * 60000);
  await answered();
  await page.waitForTimeout(200);
  assert.equal(await content(page.locator('.dayp .pill')), pill);
  assert.equal(await page.locator('.tc.run').count(), 1);

  // four seconds before the end: the page has the server's clock, then hears nothing more, so
  // what follows is the open tab's own doing, at the end moment, without a reload
  await serverAt(START + 24 * 3600000 - 4000);
  await answered();
  let release;
  const held = new Promise((r) => (release = r));
  await page.route(`${api}/time-track/api/trackers/late-night`, async (route) => {
    await held;
    await route.continue();
  });
  await text(page, 'Ended at 11:59 pm Sat 21 Nov and saved to History and the Charts page.');
  assert.equal(await content(page.locator('.dayp .pill')), 'Saved · Fri 20 Nov 2026');
  assert.equal(await page.locator('.tc.run').count(), 0);
  assert.equal(await page.locator('.tc-clear').count(), 0, 'every timer back at zero');
  assert.equal(await page.locator('.tc.grey').count(), 10);
  await look(page, 'v10-saved-at-24h');
  const heard = answered();
  release();
  await heard;
  await page.unroute(`${api}/time-track/api/trackers/late-night`);

  // the server agrees: on its next request it closed the day at its end
  await page.reload();
  await text(page, 'Ended at 11:59 pm Sat 21 Nov and saved to History and the Charts page.');
  assert.equal(await page.locator('.tc-clear').count(), 0);
  await page.getByRole('link', { name: 'Charts' }).click();
  await text(page, 'Late night · charts');
  await page.locator('.grow.total .plot').hover();
  assert.equal(await page.locator('.grow.total .gtip').textContent(), 'Fri 20 Nov · 24 h 00 m', 'Deep work counted up to the end, not past it');
  await page.context().close();
  await dev('/__dev/session', { signed_in: false });
  assert.deepEqual(errors, []);
});

/**
 * A tracker as migration 0004 leaves one that had saved days and became a Running total: its
 * kind is fixed, so no click can make it. Written straight into the API's SQLite file.
 */
const SEED_OLD_HABITS = `
import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
c = db.cursor()
user = c.execute("SELECT id FROM users WHERE email = 'owner@example.com'").fetchone()[0]
c.execute("INSERT INTO trackers (user_id, slug, name, kind, last_outcome, created_at_ms) VALUES (?, 'old-habits', 'Old habits', 'running_total', 'saved', 0)", (user,))
tracker = c.lastrowid
timers = []
for position, name in enumerate(('Piano', 'Sketching'), 1):
    c.execute("INSERT INTO timers (tracker_id, position, name) VALUES (?, ?, ?)", (tracker, position, name))
    timers.append(c.lastrowid)
for n, date in enumerate(('2026-11-10', '2026-11-11', '2026-11-13')):
    c.execute("INSERT INTO history_days (tracker_id, date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms, saved_at_ms) VALUES (?, ?, 'Asia/Kolkata', 'Kolkata (IST)', 0, 0, 0, 0)", (tracker, date))
    day = c.lastrowid
    for i, timer in enumerate(timers):
        c.execute("INSERT INTO history_values (day_id, timer_id, ms) VALUES (?, ?, ?)", (day, timer, (n + 1) * (i + 2) * 600000))
db.commit()
`;

test('a tracker\'s kind: chosen in the form, shown on the list, the tracker page and its charts; a Running total has no day', async () => {
  const START = Date.parse('2026-12-01T10:00:00+05:30');
  await dev('/__dev/session', { signed_in: true });
  await serverAt(START);
  const page = await newPage();
  const kindOn = (scope) => content(scope.locator('.kind'));

  // ── 3 · New tracker: the kind is one of the form's fields, opening on Daily log ──
  await page.goto(`${app}/time-track/new`);
  const kind = page.getByLabel('Kind', { exact: true });
  assert.equal(await kind.inputValue(), 'daily_log');
  assert.deepEqual(await kind.locator('option').allTextContents(), ['Daily log', 'Running total']);
  await text(page, 'The kind is fixed once the tracker is created.');
  // its arrow is the theme picker's chevron, not the browser's, to the picker's measures: 12px in
  // from the field's right edge, .75em wide, centred on the field, the value 8px clear of it
  const arrow = await kind.evaluate((el) => {
    const field = getComputedStyle(el), mark = getComputedStyle(el.parentElement, '::after'), width = parseFloat(mark.width);
    const edge = parseFloat(mark.right) - parseFloat(field.borderRightWidth);
    return {
      native: field.appearance, drawn: mark.maskImage.includes('M1 1l4 4 4-4'), right: parseFloat(mark.right),
      width: width / parseFloat(mark.fontSize), centred: Math.abs(parseFloat(mark.top) - el.getBoundingClientRect().height / 2) < 0.5,
      clear: parseFloat(field.paddingRight) - edge - width,
    };
  });
  assert.deepEqual(arrow, { native: 'none', drawn: true, right: 12, width: 0.75, centred: true, clear: 8 });
  const picker = await page.locator('site-theme-picker').evaluate((host) => {
    const control = host.shadowRoot.querySelector('[role=combobox]'), chevron = control.querySelector('svg');
    const box = control.getBoundingClientRect(), mark = chevron.getBoundingClientRect();
    return { right: Math.round(box.right - mark.right), width: mark.width / parseFloat(getComputedStyle(control).fontSize) };
  });
  assert.deepEqual(picker, { right: arrow.right, width: arrow.width }, 'the same inset and size as the theme picker\'s arrow');
  await page.getByLabel('Name', { exact: true }).fill('Lifetime');
  await kind.selectOption({ label: 'Running total' });
  for (let i = 0; i < 6; i++) await page.getByLabel('One fewer timer', { exact: true }).click();
  assert.equal(await page.locator('output').textContent(), '4');
  await look(page, 'v3-new-tracker-kind');
  await btn(page, 'Create tracker').click();

  // ── a Running total: its kind beside its name, no day, every timer works at once ──
  await page.waitForURL(/\/time-track\/lifetime$/);
  await text(page, 'Running total · nothing running');
  assert.equal(await kindOn(page.locator('.thead')), 'Running total');
  assert.equal(await page.locator('.thead .kind.total').count(), 1);
  await text(page, 'There is no Start today and no 24-hour day: nothing stops, saves or resets them for you.');
  for (const day of ['Start today', 'Save last day', 'Discard last day']) assert.equal(await btn(page, day).count(), 0, `no ${day}`);
  assert.equal(await page.locator('.tc.grey').count(), 0);
  assert.equal(await page.locator('.tc.press').count(), 4);
  assert.equal(await page.getByLabel('Name for timer 1', { exact: true }).isEnabled(), true);
  assert.equal(await page.locator('select').count(), 0, 'nothing on the page changes its kind');
  for (const [i, name] of ['Reading', 'Guitar'].entries()) await page.getByLabel(`Name for timer ${i + 1}`, { exact: true }).fill(name);
  await page.getByLabel('Name for timer 2', { exact: true }).press('Tab');
  await btn(page, 'Start Reading').click();
  await text(page, 'Running total · 1 running');
  await btn(page, 'Start Guitar').click();
  await page.waitForTimeout(1100);
  await btn(page, 'Stop Guitar').click();
  await btn(page, 'Resume Guitar').waitFor();
  await look(page, 'v13-running-total');

  // three days on: nothing closed, saved or reset it; Reading has counted every hour
  const card = (name) => page.locator('.tc', { has: page.locator('.tc-name', { hasText: name }) });
  const hours = async (name) => Number((await card(name).locator('.tc-disp').textContent()).split(':')[0]);
  const answered = () => page.waitForResponse((r) => r.url() === `${api}/time-track/api/trackers/lifetime` && r.request().method() === 'GET');
  await serverAt(START + 3 * DAY);
  await answered();
  await page.waitForFunction(() => document.querySelector('.tc.run .tc-disp')?.textContent.startsWith('72:'));
  assert.equal(await hours('Reading'), 72);
  assert.equal(await page.locator('.tc.run').count(), 1);
  assert.equal(await content(page.locator('.dayp .pill')), 'Running total · 1 running');
  assert.equal(await btn(page, 'Resume Guitar').count(), 1, 'the stopped timer kept its time');
  assert.equal(await btn(page, 'Start today').count(), 0);
  assert.equal(await page.getByText('Saved ·').count(), 0);
  // timers are added, removed and cleared by hand, with no day needed
  await btn(page, '+ Add timer').click();
  await text(page, '5 of 15 timers');
  await page.locator('.rn-f', { has: page.getByLabel('Name for timer 5', { exact: true }) }).getByRole('button', { name: 'Remove' }).click();
  await text(page, 'Timer 5 leaves this tracker. Its total is not kept.');
  await page.locator('.dlg').getByRole('button', { name: 'Remove timer' }).click();
  await text(page, '4 of 15 timers');
  await page.getByRole('button', { name: 'Clear Guitar' }).click();
  await btn(page, 'Clear').click();
  await btn(page, 'Start Guitar').waitFor();
  await btn(page, 'Start Guitar').click();
  await page.waitForTimeout(1100);
  await btn(page, 'Stop Guitar').click();
  await btn(page, 'Resume Guitar').waitFor();

  // ── its Charts page: what each timer has added up to, no day graphs ──────
  await page.getByRole('link', { name: 'Charts' }).click();
  await page.waitForURL(/\/time-track\/lifetime\/charts$/);
  await text(page, 'Lifetime · charts');
  assert.equal(await kindOn(page.locator('.thead')), 'Running total');
  await text(page, 'A Running total saves no days, so there is no day-by-day graph.');
  await page.locator('.totals .tot.run').waitFor();
  assert.equal(await page.locator('.totals ol .tot').count(), 4, 'one row per timer');
  assert.deepEqual(await page.locator('.totals ol .tot-name').allTextContents(), ['Reading', 'Guitar', 'Timer 3', 'Timer 4']);
  assert.equal(await page.locator('.totals .tot.run').count(), 1);
  assert.match(await page.locator('.totals .tot.run .tot-v').textContent(), /^72:0\d:\d\d$/);
  assert.match(await page.locator('.totals .tot.sum .tot-v').textContent(), /^72:0\d:\d\d$/, 'the sum of every timer');
  assert.equal(await page.locator('.totals .tot.run .tot-bar span').evaluate((el) => el.style.width), '100%', 'the largest fills its bar');
  assert.equal(await page.locator('.totals ol .tot-bar span').count(), 2, 'a timer at zero draws no bar');
  assert.equal(await page.locator('.grow, .rseg, .ptog').count(), 0, 'no day graphs and none of their controls');
  assert.equal(await page.getByText('No saved days yet').count(), 0);
  await look(page, 'v14-running-total-charts');

  // ── one that saved days while it still had days: they stay readable, under their own heading ──
  const seeded = spawnSync('uv', ['run', 'python', '-c', SEED_OLD_HABITS, join(scratch, 'views.db')], { cwd: backend, encoding: 'utf8' });
  assert.equal(seeded.status, 0, seeded.stdout + seeded.stderr);
  await page.goto(`${app}/time-track/old-habits/charts`);
  await text(page, 'Old habits · charts');
  assert.equal(await kindOn(page.locator('.thead')), 'Running total');
  assert.equal(await page.locator('.totals ol .tot').count(), 2);
  await text(page, 'Saved days from before it was a Running total');
  await text(page, 'These days were saved while this tracker still had days.');
  assert.equal(await page.locator('.gsec.before .tag').first().textContent(), 'Before the change');
  assert.equal(await page.locator('.gsec.before .grow').count(), 3, 'the Total graph, then one per timer');
  assert.equal(await page.locator('.grow').count(), 3, 'and they are all inside that section');
  assert.equal(await page.locator('.grow.total .gdot').count(), 3, 'its three saved days');
  await text(page, 'a day, over 3 saved days in the last 30 days');
  await btn(page, 'Last 7 day median on every chart').click();
  assert.equal(await page.locator('.ptog[aria-pressed="true"]').count(), 4);
  await btn(page, 'All').click();
  await text(page, 'in all saved days');
  await look(page, 'v14-running-total-charts-before');
  // and it is a Running total from here: at zero, and a press needs no Start today
  await page.getByRole('link', { name: 'Back to tracker' }).click();
  await page.waitForURL(/\/time-track\/old-habits$/);
  await text(page, 'Running total · nothing running');
  await btn(page, 'Start Piano').click();
  await text(page, 'Running total · 1 running');

  // a timer removed at 2 am in Pune, still the day before in UTC, is marked with Pune's date
  await serverAt(Date.parse('2026-12-05T02:00:00+05:30'));
  await page.reload();
  await page.locator('.rn-f', { has: page.getByLabel('Name for timer 2', { exact: true }) }).getByRole('button', { name: 'Remove' }).click();
  await page.locator('.dlg').getByRole('button', { name: 'Remove timer' }).click();
  await text(page, '1 of 15 timers');
  await page.getByRole('link', { name: 'Charts' }).click();
  await text(page, 'Removed Sat 5 Dec. Its saved days stay.');

  // ── its Charts page says why when the totals cannot be read, and when the tracker is gone ──
  // (its own tab: the failed requests below are the point, so its console is not watched)
  const other = await page.context().newPage();
  const cors = { 'access-control-allow-origin': app, 'access-control-allow-credentials': 'true' };
  let answer = { status: 500, headers: cors, json: { error: 'internal error' } };
  await other.route(`${api}/time-track/api/trackers/lifetime`, (route) => (answer ? route.fulfill(answer) : route.continue()));
  await other.goto(`${app}/time-track/lifetime/charts`);
  await text(other, 'internal error');
  assert.equal(await other.getByText('Loading…').count(), 0);
  await look(other, 'v14-running-total-charts-error');
  answer = null;
  await other.locator('.totals .tot.run').waitFor();
  assert.equal(await other.getByText('internal error').count(), 0, 'the next good answer clears it');
  answer = { status: 401, headers: cors, json: { error: 'not signed in' } };
  await text(other, 'Your sign-in expired.');
  assert.equal(await other.locator('.banner').count(), 1);
  answer = null;

  // ── 2 · Trackers: every row carries its kind as a pill ───────────────────
  await page.locator('.sp-trail').getByRole('link', { name: 'Trackers' }).click();
  await text(page, 'Your trackers');
  const row = (name) => page.locator('.trk', { has: page.locator('.tn', { hasText: name }) });
  assert.equal(await page.locator('.trk .kind').count(), await page.locator('.trk').count(), 'one on every row');
  for (const [name, label, cls] of [['Workday', 'Daily log', 'daily'], ['Late night', 'Daily log', 'daily'], ['Lifetime', 'Running total', 'total'], ['Old habits', 'Running total', 'total']]) {
    assert.equal(await kindOn(row(name)), label, name);
    assert.equal(await row(name).locator(`.kind.${cls}`).count(), 1, name);
  }
  assert.equal(await content(row('Lifetime').locator('.pill')), '1 running');
  assert.match(await content(row('Workday').locator('.pill')), /^Saved · /);
  await look(page, 'v2-trackers-kinds');

  // ── a Daily log says so too, on its page and its charts, and still has its day ──
  await row('Workday').locator('.tn').click();
  await page.waitForURL(/\/time-track\/workday$/);
  await text(page, 'Saved · ');
  assert.equal(await kindOn(page.locator('.thead')), 'Daily log');
  assert.equal(await page.locator('.thead .kind.daily').count(), 1);
  assert.equal(await enabled(page, 'Start today'), true);
  await look(page, 'v10-daily-log-kind');
  await page.getByRole('link', { name: 'Charts' }).click();
  await text(page, 'Workday · charts');
  assert.equal(await kindOn(page.locator('.thead')), 'Daily log');
  assert.equal(await page.locator('.totals').count(), 0);
  assert.equal(await page.locator('.grow.total').count(), 1);
  await look(page, 'v11-charts-daily-log-kind');

  // ── deleting a Running total says its totals go; its Charts page elsewhere says it is gone ──
  await page.locator('.sp-trail').getByRole('link', { name: 'Trackers' }).click();
  await row('Lifetime').getByRole('button', { name: 'Delete' }).click();
  await text(page, 'Lifetime and the totals its timers have added up to are deleted for good, with any days it saved before.');
  await look(page, 'v9-dialog-delete-running-total');
  await page.locator('.dlg').getByRole('button', { name: 'Delete tracker' }).click();
  await row('Lifetime').waitFor({ state: 'detached' });
  await text(other, 'No such tracker.');
  assert.equal(await other.getByText('Loading…').count(), 0);
  assert.equal(await other.locator('.totals').count(), 0);

  await page.context().close();
  await dev('/__dev/session', { signed_in: false });
  assert.deepEqual(errors, []);
});

/**
 * A Daily log with eight saved days, 1 to 8 Dec 2026: Bath has 10, 20 … 80 minutes on them and
 * Timepass 30 on each. Written straight into the API's SQLite file: saving eight days by
 * clicking would take eight Start todays and eight days of clock.
 */
const SEED_CORRECTIONS = `
import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
c = db.cursor()
user = c.execute("SELECT id FROM users WHERE email = 'owner@example.com'").fetchone()[0]
c.execute("INSERT INTO trackers (user_id, slug, name, kind, last_outcome, created_at_ms) VALUES (?, 'corrections', 'Corrections', 'daily_log', 'saved', 0)", (user,))
tracker = c.lastrowid
timers = []
for position, name in enumerate(('Bath', 'Timepass'), 1):
    c.execute("INSERT INTO timers (tracker_id, position, name) VALUES (?, ?, ?)", (tracker, position, name))
    timers.append(c.lastrowid)
for n in range(8):
    start = 1796095800000 + n * 86400000  # 9:00 am IST on 1 Dec 2026, then each day after
    c.execute("INSERT INTO history_days (tracker_id, date, tz, tz_label, day_start_ms, day_end_ms, started_at_ms, saved_at_ms) VALUES (?, ?, 'Asia/Kolkata', 'Kolkata (IST)', ?, ?, ?, ?)",
              (tracker, '2026-12-%02d' % (n + 1), start, start + 86400000, start, start + 86400000))
    day = c.lastrowid
    c.execute("INSERT INTO history_values (day_id, timer_id, ms) VALUES (?, ?, ?)", (day, timers[0], (n + 1) * 600000))
    c.execute("INSERT INTO history_values (day_id, timer_id, ms) VALUES (?, ?, ?)", (day, timers[1], 1800000))
db.commit()
`;

test('adjust time: the signed-in owner adds time to one timer or takes time off it; a signed-out visitor has no such control', async () => {
  const START = Date.parse('2026-12-09T10:00:00+05:30');
  await serverAt(START);
  const trackerApi = (slug) => `${api}/time-track/api/trackers/${slug}`;

  // ── signed out: the public page has no way to adjust anything ─────────────
  await dev('/__dev/session', { signed_in: false });
  const page = await newPage();
  await page.goto(`${app}/time-track`);
  await text(page, 'Ten stopwatches you can use right now.');
  await btn(page, 'Start timer 1').click();
  await page.locator('.tc.run').first().waitFor();
  assert.equal(await page.locator('.adj').count(), 0);
  assert.equal(await page.getByText('Adjust time').count(), 0);
  assert.equal(await page.getByRole('button', { name: /adjust|apply|undo|subtract/i }).count(), 0);
  assert.equal(await page.getByLabel(/hours|minutes/i).count(), 0);
  await btn(page, 'Stop timer 1').click();

  // ── signed in ─────────────────────────────────────────────────────────────
  await dev('/__dev/session', { signed_in: true });
  await page.getByRole('link', { name: 'Sign in' }).first().click();
  await text(page, 'Your trackers');
  const seeded = spawnSync('uv', ['run', 'python', '-c', SEED_CORRECTIONS, join(scratch, 'views.db')], { cwd: backend, encoding: 'utf8' });
  assert.equal(seeded.status, 0, seeded.stdout + seeded.stderr);

  const panel = page.locator('.adj');
  const day = panel.getByLabel('Day', { exact: true });
  const timer = panel.getByLabel('Timer', { exact: true });
  const hoursField = panel.getByLabel('Hours', { exact: true });
  const minutesField = panel.getByLabel('Minutes', { exact: true });
  const apply = panel.getByRole('button', { name: 'Apply', exact: true });
  const preview = () => content(panel.locator('.adj-ba'));
  const list = panel.locator('.adj-l li');
  const rows = async () => (await list.allTextContents()).map((t) => t.replace(/\u00a0/g, ' '));
  const amount = async (sign, h, m) => {
    await panel.getByRole('button', { name: sign === 'add' ? '+ Add' : '− Subtract', exact: true }).click();
    await hoursField.fill(h);
    await minutesField.fill(m);
  };
  const said = (role, words) => panel.getByRole(role).filter({ hasText: words }).waitFor({ timeout: 15000 });
  const card = (name) => page.locator('.tc', { has: page.locator('.tc-name', { hasText: name }) });
  const reads = (name, clock) => page.waitForFunction(
    ([n, c]) => [...document.querySelectorAll('.tc')].some((el) => el.querySelector('.tc-name')?.textContent === n && el.querySelector('.tc-disp')?.textContent.startsWith(c)),
    [name, clock],
  );

  // ── Charts before any adjustment: what the saved days hold ────────────────
  await page.goto(`${app}/time-track/corrections/charts`);
  await text(page, 'Corrections · charts');
  const graph = (title) => page.locator('.grow', { has: page.locator('.gt', { hasText: title }) });
  /** Hover day `i` of the eight on a graph's axis; answers its readout, both lines. */
  const readout = async (title, i) => {
    const plot = graph(title).locator('.plot');
    const box = await plot.boundingBox();
    const last = box.width - 4;
    await plot.hover({ position: { x: i === 7 ? last : 4 + ((last - 4) * i) / 7, y: 20 } });
    return (await content(graph(title).locator('.gtip'))).trim();
  };
  await graph('Bath').locator('.ptog').click();
  // 5 Dec counts 1 to 5 Dec: 10, 20, 30, 40, 50 → 30; 8 Dec counts 2 to 8 Dec: 20, 30, 40, 50, 60, 70, 80 → 50
  assert.equal(await readout('Bath', 4), 'Sat 5 Dec · 50 mLast 7 day median · 30 m');
  assert.equal(await readout('Bath', 7), 'Tue 8 Dec · 1 h 20 mLast 7 day median · 50 m');
  assert.equal(await readout('Timepass', 4), 'Sat 5 Dec · 30 m');
  assert.equal(await readout('Total', 4), 'Sat 5 Dec · 1 h 20 m');

  // ── a past day, already saved to History ──────────────────────────────────
  await page.goto(`${app}/time-track/corrections`);
  await text(page, 'Saved · Tue 8 Dec 2026');
  await btn(page, 'Adjust time').waitFor();
  assert.equal(await panel.locator('.adj-b').count(), 0, 'closed until asked for');
  await btn(page, 'Adjust time').click();
  assert.deepEqual((await day.locator('option').allTextContents()).slice(0, 2), ['Tue 8 Dec 2026', 'Mon 7 Dec 2026']);
  assert.equal(await day.locator('option').count(), 8);
  await day.selectOption('2026-12-05');
  assert.deepEqual(await timer.locator('option').allTextContents(), ['Bath', 'Timepass']);
  assert.equal(await preview(), 'Now 00:50:00');
  assert.equal(await apply.isEnabled(), false, 'no amount yet');
  // more than the timer has on that day: refused before it is sent, with the reason
  await amount('subtract', '1', '');
  assert.equal(await preview(), 'Now 00:50:00 → After below zero (−1 h 00 m)');
  await said('alert', 'Bath has 00:50:00, so 1 h 00 m cannot be taken off it.');
  assert.equal(await apply.isEnabled(), false);
  // before and after are shown before anything is applied
  await amount('subtract', '', '30');
  assert.equal(await preview(), 'Now 00:50:00 → After 00:20:00 (−30 m)');
  assert.equal(await list.count(), 0);
  await apply.click();
  await said('status', 'Took 30 m off Bath.');
  assert.equal(await preview(), 'Now 00:20:00');
  await timer.selectOption({ label: 'Timepass' });
  await amount('add', '0', '15');
  assert.equal(await preview(), 'Now 00:30:00 → After 00:45:00 (+15 m)');
  await apply.click();
  await said('status', 'Added 15 m to Timepass.');
  await page.waitForFunction(() => document.querySelectorAll('.adj-l li').length === 2);
  const made = await rows();
  assert.match(made[0], /^Timepass\+15 m10:00 am Wed 9 DecUndo$/);
  assert.match(made[1], /^Bath−30 m10:00 am Wed 9 DecUndo$/);
  // another day's list is its own
  await day.selectOption('2026-12-08');
  assert.equal(await list.count(), 0);
  await text(page, 'None.');
  await day.selectOption('2026-12-05');
  await page.waitForFunction(() => document.querySelectorAll('.adj-l li').length === 2);
  await look(page, 'v14-adjust-saved-day');

  // Charts and the last 7 day median draw that day as adjusted
  await page.goto(`${app}/time-track/corrections/charts`);
  await text(page, 'Corrections · charts');
  await graph('Bath').locator('.ptog').click();
  // 5 Dec counts itself as adjusted: 10, 20, 30, 40, 20 → 20, where it was 30
  assert.equal(await readout('Bath', 4), 'Sat 5 Dec · 20 mLast 7 day median · 20 m');
  // 8 Dec counts 2 to 8 Dec: 20, 30, 40, 20, 60, 70, 80 → 40, where it was 50
  assert.equal(await readout('Bath', 7), 'Tue 8 Dec · 1 h 20 mLast 7 day median · 40 m');
  assert.equal(await readout('Timepass', 4), 'Sat 5 Dec · 45 m');
  assert.equal(await readout('Total', 4), 'Sat 5 Dec · 1 h 05 m');
  await look(page, 'v14-charts-after-adjust');

  // undo puts the saved day back
  await page.goto(`${app}/time-track/corrections`);
  await btn(page, 'Adjust time').click();
  await day.selectOption('2026-12-05');
  await page.waitForFunction(() => document.querySelectorAll('.adj-l li').length === 2);
  await panel.getByRole('button', { name: 'Undo −30 m on Bath', exact: true }).click();
  await said('status', 'Undone: Bath −30 m.');
  await page.waitForFunction(() => document.querySelectorAll('.adj-l li').length === 1);
  await timer.selectOption({ label: 'Bath' });
  assert.equal(await preview(), 'Now 00:50:00');

  // ── the open day ──────────────────────────────────────────────────────────
  await btn(page, 'Start today').click();
  await text(page, 'Open day · Wed 9 Dec 2026');
  await page.waitForFunction(() => document.querySelector('.adj select')?.value === '2026-12-05');
  assert.equal(await day.locator('option').first().textContent(), 'Open day · Wed 9 Dec 2026');
  await day.selectOption('2026-12-09');
  assert.equal(await preview(), 'Now 00:00:00');
  await amount('add', '1', '20');
  assert.equal(await preview(), 'Now 00:00:00 → After 01:20:00 (+1 h 20 m)');
  await apply.click();
  await said('status', 'Added 1 h 20 m to Bath.');
  await reads('Bath', '01:20:00');
  await amount('subtract', '1', '0');
  await apply.click();
  await said('status', 'Took 1 h 00 m off Bath.');
  await reads('Bath', '00:20:00');
  assert.equal((await card('Timepass').locator('.tc-disp').textContent()).startsWith('00:00:00'), true, 'only the one timer changed');
  // below zero: Apply is off, with the reason
  await amount('subtract', '', '21');
  await said('alert', 'Bath has 00:20:00, so 21 m cannot be taken off it.');
  assert.equal(await apply.isEnabled(), false);
  // hours and minutes are whole numbers in range
  await amount('subtract', '', '75');
  await said('alert', 'Minutes are a whole number from 0 to 59.');
  assert.equal(await apply.isEnabled(), false);

  // another device takes 15 minutes off while this page has not heard: the server refuses what
  // no longer fits, and the page says so beside the form, in the server's words
  let release;
  const held = new Promise((r) => (release = r));
  await page.route(trackerApi('corrections'), async (route) => {
    if (route.request().method() === 'GET') await held;
    await route.continue();
  });
  const bathId = Number(await timer.inputValue());
  const elsewhere = await page.evaluate(async ([url, body]) => (await fetch(url, {
    method: 'POST', credentials: 'include', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body),
  })).status, [`${trackerApi('corrections')}/timers/${bathId}/adjust`, { delta_ms: -15 * 60000, date: '2026-12-09' }]);
  assert.equal(elsewhere, 200);
  await amount('subtract', '', '10');
  assert.equal(await preview(), 'Now 00:20:00 → After 00:10:00 (−10 m)');
  await apply.click();
  await said('alert', 'Bath has 00:05:00, so 10 m cannot be taken off it.');
  assert.equal(await page.locator('.banner').count(), 0, 'the refusal stays beside the form');
  release();
  await page.unroute(trackerApi('corrections'));
  await reads('Bath', '00:05:00');
  await page.waitForFunction(() => document.querySelectorAll('.adj-l li').length === 3);

  // undo one: its amount comes back out, the others stay
  await panel.getByRole('button', { name: 'Undo −1 h 00 m on Bath', exact: true }).click();
  await said('status', 'Undone: Bath −1 h 00 m.');
  await reads('Bath', '01:05:00');
  assert.equal(await list.count(), 2);
  // an undo that would take the timer below zero is refused too
  await amount('subtract', '1', '');
  await apply.click();
  await reads('Bath', '00:05:00');
  await panel.getByRole('button', { name: 'Undo +1 h 20 m on Bath', exact: true }).click();
  await said('alert', 'Bath has 00:05:00, so 1 h 20 m cannot be taken off it.');
  assert.equal(await list.count(), 3);
  // and says so beside whatever is wrong with the amount typed, whichever sign is chosen then
  await amount('subtract', '', '10');
  await said('alert', 'Bath has 00:05:00, so 10 m cannot be taken off it.');
  assert.equal(await panel.getByRole('alert').count(), 1);
  await panel.getByRole('button', { name: 'Undo +1 h 20 m on Bath', exact: true }).click();
  await said('alert', 'Bath has 00:05:00, so 1 h 20 m cannot be taken off it.');
  await said('alert', 'Bath has 00:05:00, so 10 m cannot be taken off it.');
  await panel.getByRole('button', { name: '+ Add', exact: true }).click();
  assert.deepEqual((await panel.getByRole('alert').allTextContents()).map((t) => t.replace(/\u00a0/g, ' ')), ['Bath has 00:05:00, so 1 h 20 m cannot be taken off it.']);

  // a running timer takes the amount and keeps running
  await btn(page, 'Resume Bath').click();
  await page.locator('.tc.run').waitFor();
  await text(page, 'Bath on the open day · running, and it keeps running');
  await amount('add', '', '15');
  await apply.click();
  await said('status', 'Added 15 m to Bath.');
  await reads('Bath', '00:20:0');
  assert.equal(await page.locator('.tc.run').count(), 1);
  const ticking = await card('Bath').locator('.tc-disp').textContent();
  await page.waitForTimeout(1200);
  assert.notEqual(await card('Bath').locator('.tc-disp').textContent(), ticking, 'still counting');
  await look(page, 'v14-adjust-open-day');
  await btn(page, 'Stop Bath').click();
  await btn(page, 'Resume Bath').waitFor();

  // ── a Running total: the amount goes on a timer's total, and there is no day to pick ──
  await page.goto(`${app}/time-track/new`);
  await page.getByLabel('Name', { exact: true }).fill('Hours');
  await page.getByLabel('Kind', { exact: true }).selectOption({ label: 'Running total' });
  for (let i = 0; i < 8; i++) await page.getByLabel('One fewer timer', { exact: true }).click();
  await btn(page, 'Create tracker').click();
  await page.waitForURL(/\/time-track\/hours$/);
  await text(page, 'Running total · nothing running');
  await page.getByLabel('Name for timer 1', { exact: true }).fill('Reading');
  await page.getByLabel('Name for timer 1', { exact: true }).press('Tab');
  await btn(page, 'Start Reading').waitFor();
  await btn(page, 'Adjust time').click();
  assert.equal(await panel.getByLabel('Day', { exact: true }).count(), 0, 'a Running total has no day to pick');
  await text(page, 'Adjustments made');
  // far past 24 hours: nothing caps a timer, and three-digit hours fit the card
  await amount('add', '999', '59');
  assert.equal(await preview(), 'Now 00:00:00 → After 999:59:00 (+999 h 59 m)');
  await apply.click();
  await reads('Reading', '999:59:00');
  await amount('add', '0', '1');
  await apply.click();
  await reads('Reading', '1000:00:00');
  await page.setViewportSize({ width: 390, height: 844 });
  const fits = await card('Reading').evaluate((el) => {
    const disp = el.querySelector('.tc-disp');
    return { card: el.scrollWidth <= el.clientWidth, disp: disp.getBoundingClientRect().right <= el.getBoundingClientRect().right };
  });
  assert.deepEqual(fits, { card: true, disp: true }, 'a four-digit hour count stays inside its card at phone width');
  await page.setViewportSize({ width: 1280, height: 900 });
  await hoursField.fill('1a'); // the field holds three characters, so 999 is the most it can say
  await said('alert', 'Hours are a whole number from 0 to 999.');
  await amount('subtract', '999', '59');
  await apply.click();
  await reads('Reading', '00:01:00');
  assert.equal(await list.count(), 3);
  await look(page, 'v14-adjust-running-total');
  assert.equal(await page.locator('.banner').count(), 0);

  // ── a Daily log with no day open and none saved has nothing to adjust ─────
  await page.goto(`${app}/time-track/new`);
  await page.getByLabel('Name', { exact: true }).fill('Fresh');
  await btn(page, 'Create tracker').click();
  await page.waitForURL(/\/time-track\/fresh$/);
  await btn(page, 'Start today').waitFor();
  await page.waitForTimeout(400);
  assert.equal(await panel.count(), 0);
  await btn(page, 'Start today').click();
  await btn(page, 'Adjust time').waitFor();

  // ── signed out again: the write is turned away before it reaches the app ──
  await dev('/__dev/session', { signed_in: false });
  await page.goto(`${app}/time-track`);
  await text(page, 'Ten stopwatches you can use right now.');
  assert.equal(await page.locator('.adj').count(), 0);
  const refused = await page.evaluate(async ([url, body]) => {
    const r = await fetch(url, { method: 'POST', credentials: 'include', redirect: 'manual', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
    return r.type === 'opaqueredirect' ? 'sent to sign in' : r.status;
  }, [`${trackerApi('corrections')}/timers/${bathId}/adjust`, { delta_ms: 60 * 60000, date: '2026-12-09' }]);
  assert.equal(refused, 'sent to sign in');
  await dev('/__dev/session', { signed_in: true });
  const after = await page.evaluate(async (url) => (await (await fetch(url, { credentials: 'include' })).json()).tracker, trackerApi('corrections'));
  assert.equal(after.adjustments.length, 4, 'nothing was added while signed out');
  assert.equal(after.timers[0].acc_ms, 20 * 60000 + (after.timers[0].acc_ms % 60000));

  await page.context().close();
  await dev('/__dev/session', { signed_in: false });
  // Chrome logs every refused request: the refusals this test asked the server for (the
  // adjustment that no longer fitted, the undo below zero twice) are the only errors there may be
  const refusals = errors.splice(0);
  const asked = /\/time-track\/corrections: Failed to load resource: the server responded with a status of 409 \(Conflict\)$/;
  assert.deepEqual(refusals.filter((e) => !asked.test(e)), []);
  assert.equal(refusals.length, 3);
});

test('adjust time: the form never moves to another day or timer, and says when an answer or the saved days did not come', async () => {
  await serverAt(Date.parse('2026-12-09T10:00:00+05:30'));
  await dev('/__dev/session', { signed_in: true });
  const page = await newPage();
  await page.goto(`${app}/time-track/signin`);
  await text(page, 'Your trackers');
  const seed = SEED_CORRECTIONS.replace("'corrections', 'Corrections'", "'steady', 'Steady'");
  const seeded = spawnSync('uv', ['run', 'python', '-c', seed, join(scratch, 'views.db')], { cwd: backend, encoding: 'utf8' });
  assert.equal(seeded.status, 0, seeded.stdout + seeded.stderr);
  const steady = `${api}/time-track/api/trackers/steady`;
  const elsewhere = (method, path, body) => page.evaluate(async ([url, m, b]) => (await fetch(url, {
    method: m, credentials: 'include', ...(b ? { headers: { 'content-type': 'application/json' }, body: JSON.stringify(b) } : {}),
  })).json(), [`${steady}${path}`, method, body]);
  const saved = async (date, id) => (await elsewhere('GET', '/history')).days.find((d) => d.date === date).values[id];

  const panel = page.locator('.adj');
  const day = panel.getByLabel('Day', { exact: true });
  const timer = panel.getByLabel('Timer', { exact: true });
  const minutesField = panel.getByLabel('Minutes', { exact: true });
  const apply = panel.getByRole('button', { name: 'Apply', exact: true });
  const said = (role, words) => panel.getByRole(role).filter({ hasText: words }).waitFor({ timeout: 15000 });
  const now = (clock) => panel.locator('.adj-ba b').first().filter({ hasText: clock }).waitFor({ timeout: 15000 });

  // the saved days do not load: the page says so and offers them again
  await page.route(`${steady}/history`, (route) => route.abort());
  await page.goto(`${app}/time-track/steady`);
  await btn(page, 'Adjust time').click();
  await said('alert', 'Could not load the saved days');
  await look(page, 'v14-adjust-history-failed');
  await page.unroute(`${steady}/history`);
  await btn(page, 'Try again').click();
  await day.waitFor();
  assert.equal(await panel.getByRole('alert').count(), 0);

  // a day opens while an amount is typed for the default day: the form stays on that day
  assert.equal(await day.inputValue(), '2026-12-08');
  await minutesField.fill('15');
  await btn(page, 'Start today').click();
  await day.locator('option', { hasText: 'Open day' }).waitFor({ state: 'attached' });
  assert.equal(await day.inputValue(), '2026-12-08');

  // the change is made but its answer is lost: the page does not say it was not made
  const bath = await timer.inputValue();
  await page.route(`${steady}/timers/${bath}/adjust`, async (route) => {
    await route.fetch();
    await route.abort();
  });
  await apply.click();
  await said('alert', 'No answer from Time Track, so that change may have gone through.');
  await now('01:35:00');
  assert.equal(await panel.locator('.adj-l li').count(), 1);
  await page.unroute(`${steady}/timers/${bath}/adjust`);

  // changes made on another device show once the panel is opened again
  await btn(page, 'Adjust time').click();
  await elsewhere('POST', `/timers/${bath}/adjust`, { delta_ms: 5 * 60000, date: '2026-12-08' });
  await btn(page, 'Adjust time').click();
  await now('01:40:00');

  // the same with time taken off: what is left no longer covers the amount still typed, and the
  // page says that beside the lost answer, not in place of it
  const hoursField = panel.getByLabel('Hours', { exact: true });
  await panel.getByRole('button', { name: '− Subtract', exact: true }).click();
  await hoursField.fill('1');
  await minutesField.fill('');
  await page.route(`${steady}/timers/${bath}/adjust`, async (route) => {
    await route.fetch();
    await route.abort();
  });
  await apply.click();
  await now('00:40:00');
  await said('alert', 'Bath has 00:40:00, so 1 h 00 m cannot be taken off it.');
  await said('alert', 'No answer from Time Track, so that change may have gone through.');
  assert.equal(await apply.isEnabled(), false);
  await look(page, 'v14-adjust-no-answer');
  await page.unroute(`${steady}/timers/${bath}/adjust`);
  await panel.getByRole('button', { name: '+ Add', exact: true }).click();
  await said('alert', 'No answer from Time Track, so that change may have gone through.');
  await hoursField.fill('');
  await minutesField.fill('15');

  // the chosen timer is removed on another device: no other timer takes its place
  await day.selectOption('2026-12-09');
  await timer.selectOption({ label: 'Timepass' });
  const timepass = await timer.inputValue();
  await elsewhere('DELETE', `/timers/${timepass}`);
  await said('alert', 'The timer you were on is not on this day. Choose a timer.');
  assert.equal(await timer.inputValue(), '');
  assert.equal(await apply.isEnabled(), false);
  await look(page, 'v14-adjust-timer-gone');
  await timer.selectOption({ label: 'Bath' });
  assert.equal(await apply.isEnabled(), true);

  // the open day ends and the saved days do not load: not the day before; then it is back
  const before = await saved('2026-12-08', bath);
  await page.route(`${steady}/history`, (route) => route.abort());
  await serverAt(Date.parse('2026-12-10T10:00:01+05:30'));
  await said('alert', 'The day you were on is not listed now. Choose a day.');
  assert.equal(await day.inputValue(), '');
  assert.equal(await apply.isEnabled(), false);
  await page.unroute(`${steady}/history`);
  await btn(page, 'Try again').click();
  await page.waitForFunction(() => document.querySelector('.adj select')?.value === '2026-12-09');
  await apply.click();
  await said('status', 'Added 15 m to Bath.');
  await now('00:15:00');
  assert.equal(await saved('2026-12-09', bath), 15 * 60000);
  assert.equal(await saved('2026-12-08', bath), before);

  // the next day opens: opened again with nothing typed, the form is on the open day
  await btn(page, 'Start today').click();
  await day.locator('option', { hasText: 'Open day' }).waitFor({ state: 'attached' });
  assert.equal(await day.inputValue(), '2026-12-09', 'it stays put while the panel is open');
  await btn(page, 'Adjust time').click();
  await btn(page, 'Adjust time').click();
  assert.equal(await day.inputValue(), '2026-12-10');
  await minutesField.fill('20');
  await apply.click();
  await said('status', 'Added 20 m to Bath.');
  await now('00:20:00');
  assert.equal(await saved('2026-12-09', bath), 15 * 60000);

  // a running timer lost time on another device before this page heard: once it hears, the
  // server's refusal gives way to the page's own, which keeps up with the clock
  await btn(page, 'Resume Bath').click();
  await page.locator('.tc.run').waitFor();
  let release;
  const held = new Promise((r) => (release = r));
  await page.route(steady, async (route) => {
    if (route.request().method() === 'GET') await held;
    await route.continue();
  });
  await elsewhere('POST', `/timers/${bath}/adjust`, { delta_ms: -15 * 60000, date: '2026-12-10' });
  await panel.getByRole('button', { name: '− Subtract', exact: true }).click();
  await minutesField.fill('10');
  await apply.click();
  await said('alert', /Bath has 00:05:\d\d, so 10 m cannot be taken off it\./);
  const refusal = await panel.getByRole('alert').textContent();
  release();
  await page.unroute(steady);
  await now('00:05:');
  await page.waitForFunction((old) => ![...document.querySelectorAll('.adj [role="alert"]')].some((el) => el.textContent === old), refusal, { timeout: 15000 });
  assert.equal(await panel.getByRole('alert').count(), 1);
  // adding instead fits, so nothing is left of the refusal
  await panel.getByRole('button', { name: '+ Add', exact: true }).click();
  assert.equal(await panel.getByRole('alert').count(), 0);
  assert.equal(await apply.isEnabled(), true);
  await minutesField.fill('');

  // that day is discarded: opened again, the form is on the latest saved day, with no complaint
  await btn(page, 'Discard last day').click();
  await page.locator('.dlg').getByRole('button', { name: 'Discard last day' }).click();
  await said('alert', 'The day you were on is not listed now. Choose a day.');
  await btn(page, 'Adjust time').click();
  await btn(page, 'Adjust time').click();
  assert.equal(await day.inputValue(), '2026-12-09');
  assert.equal(await panel.getByRole('alert').count(), 0);

  await page.context().close();
  await dev('/__dev/session', { signed_in: false });
  // the requests this test cut off, and the one refusal it asked the server for
  const logged = errors.splice(0).filter((e) => !/Failed to load resource: net::ERR_FAILED$/.test(e));
  assert.equal(logged.length, 1, logged.join('\n'));
  assert.match(logged[0], /status of 409 \(Conflict\)$/);
});
