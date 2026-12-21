// From webapp_frontend: npm run build && node --test scripts/test_study_exam_calendar.cjs
const { test, before, after } = require('node:test');
const { createServer } = require('node:http');
const { readFile } = require('node:fs/promises');
const { extname, resolve, sep } = require('node:path');
const { chromium, expect } = require('@playwright/test');

let origin;
const countdownAt = '2028-07-07T04:30:00Z';
const events = [
  { event_key: 'past', title: 'ماز · جمع‌بندی', exam_date: '2028-07-02', status: 'attended', countdown_at: null, time_zone: null },
  { event_key: 'next', title: 'ماز · آزمون بعدی', exam_date: '2028-07-06', status: 'scheduled', countdown_at: null, time_zone: null },
  { event_key: 'konkur', title: 'کنکور ۱۴۰۷', exam_date: '2028-07-07', status: 'tentative',
    countdown_at: countdownAt, time_zone: 'Asia/Tehran' },
];
let server, browser;

before(async () => {
  const dist = resolve('dist');
  const mediaTypes = { '.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html' };
  server = createServer(async (request, response) => {
    const pathname = new URL(request.url, origin).pathname;
    const file = pathname.startsWith('/assets/') ? resolve(dist, '.' + pathname) : resolve(dist, 'index.html');
    if (!file.startsWith(dist + sep)) return response.writeHead(404).end();
    try {
      const data = await readFile(file);
      response.setHeader('content-type', mediaTypes[extname(file)] || 'application/octet-stream');
      response.end(data);
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  origin = 'http://127.0.0.1:' + server.address().port;
  browser = await chromium.launch({ headless: true });
});

after(async () => { await browser?.close(); server?.close(); });

async function openPage(t, path, signedIn = true, overrides = {}) {
  const page = await browser.newPage({ viewport: { width: 375, height: 812 }, timezoneId: 'Europe/Paris' });
  t.after(() => page.close());
  await page.clock.install({ time: new Date('2028-07-05T05:29:50Z') });
  if (signedIn) await page.addInitScript(() => localStorage.setItem('telegram_auth_token', 'calendar-test-session'));
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.fulfill({ body: '', contentType: 'application/javascript' });
    if (url.pathname === '/api/focus/current') return route.fulfill({ status: 404, json: {} });
    const data = {
      '/api/study-exams': events,
      '/api/weekly': { week_start: '2028-07-03', week_end: '2028-07-09', total_promised: 0, total_spent: 0, promises: {} },
      '/api/mentor/plans/101': { title: 'برنامهٔ نمونهٔ کنکور', name: 'دانش‌آموز', timezone: 'Asia/Tehran',
        books: [], sessions: [], exam_events: events },
      '/api/auth/bot-username': { bot_username: 'xaana_bot' },
      '/api/auth/telegram-login': { session_token: 'calendar-test-session' },
      '/api/user': { user_id: '101', first_name: 'Student', timezone: 'Asia/Tehran' },
      ...overrides,
    };
    if (url.pathname.startsWith('/api/')) return route.fulfill({ json: data[url.pathname] || [] });
    return route.continue();
  });
  await page.goto(origin + path);
  return page;
}

const studySessions = [
  { id: 20, title: 'حسابان ۱ · مقدار تابع', planned_start: '2028-07-05T12:30:00Z',
    planned_duration_min: 180, notes: 'سه مثال حل کن و دلیل هر جواب را بنویس.', promise_id: 'P01', status: 'planned',
    checklist: [{ id: 41, text: 'Draw a graph', done: false, position: 0 }] },
  { id: 21, title: 'هماهنگی با دبیر', planned_start: '2028-07-05T15:55:00Z',
    planned_duration_min: 10, notes: null, promise_id: null, status: 'planned' },
  { id: 22, title: 'فیزیک ۲ · جریان', planned_start: '2028-07-05T16:20:00Z',
    planned_duration_min: 120, notes: 'چهار تمرین ساده را حل کن.', promise_id: 'P04', status: 'planned' },
  // Tomorrow in Tehran, still today on the viewing device in Paris.
  { id: 23, title: 'تمرین دامنه', planned_start: '2028-07-05T21:15:00Z',
    planned_duration_min: 90, notes: null, promise_id: 'P01', status: 'planned' },
];
const weekly = { week_start: '2028-07-03', week_end: '2028-07-09', total_promised: 0, total_spent: 0,
  promises: { P01: { text: 'حسابان ۱', recurring: true, hours_promised: 0, hours_spent: 0, sessions: [] } } };

test('study home separates Tehran today, later and books and opens the actual-time form', async t => {
  const page = await openPage(t, '/dashboard?lang=fa', true, {
    '/api/weekly': weekly, '/api/plan-sessions/upcoming': studySessions,
    '/api/plan-sessions/20': studySessions[0],
  });
  const today = page.locator('.study-today');
  await expect(today.locator('li')).toHaveCount(3);
  await expect(today.locator('li').first()).toContainText('۳ ساعت');
  await expect(today.locator('li').nth(1)).toContainText('هماهنگی');
  await expect(today).toContainText('۲ ساعت');
  await expect(page.locator('.next-up')).toHaveCount(0);
  await expect(page.locator('.study-fold[open], .study-exam-list[open]')).toHaveCount(0);
  await expect(today.locator('details[open]')).toHaveCount(1);
  await expect(today.getByText('چهار تمرین ساده را حل کن.')).toBeHidden();
  await today.getByText('فیزیک ۲ · جریان').click();
  await expect(today.getByText('چهار تمرین ساده را حل کن.')).toBeVisible();
  await expect(page.locator('.study-agenda').getByText('تمرین دامنه')).toBeHidden();
  await page.locator('.study-agenda .study-fold summary').click();
  await expect(page.locator('.study-agenda').getByText('تمرین دامنه')).toBeVisible();
  await page.getByText('پیشرفت به تفکیک کتاب').click();
  await expect(page.locator('.weekly-report')).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(375);
  await today.getByRole('link').first().click();
  await expect(page.locator('#session-actual-minutes')).toHaveValue('180');
});

test('mentor sees history separately, without learner controls', async t => {
  const page = await openPage(t, '/mentor/101?lang=en', true, {
    '/api/mentor/plans/101': { title: 'Shared plan', timezone: 'Asia/Tehran', books: [], exam_events: events,
      sessions: [...studySessions, { id: 24, title: 'Earlier plan', planned_start: '2028-07-03T13:00:00Z', status: 'planned' }] },
  });
  await expect(page.locator('.study-today li')).toHaveCount(3);
  await expect(page.locator('.study-agenda a')).toHaveCount(0);
  await expect(page.getByRole('checkbox', { name: 'Draw a graph' })).toBeDisabled();
  await expect(page.getByText('Earlier plan')).toBeHidden();
  await page.getByText('Previous sessions').click();
  await expect(page.getByText('Earlier plan')).toBeVisible();
  await expect(page.getByText('Unconfirmed')).toBeVisible();
});

test('checking a follow-up saves once, supports undo and never logs study time', async t => {
  const task = { id: 24, title: 'Teacher', planned_start: null, planned_duration_min: null, promise_id: null,
    status: 'planned', checklist: [{ id: 50, position: 0, text: 'Call teacher', done: false }] };
  const page = await openPage(t, '/dashboard?lang=en', true, {
    '/api/weekly': weekly, '/api/plan-sessions/upcoming': [task, studySessions[0]],
  });
  const requests = [];
  let fail = false;
  await page.route('**/api/plan-sessions/*/**', route => {
    const request = route.request();
    requests.push(request.method() + ' ' + new URL(request.url()).pathname);
    if (fail) return route.fulfill({ status: 404, json: {} });
    const { done } = request.postDataJSON();
    const session = request.url().includes('/24/') ? task : studySessions[0];
    return route.fulfill({ json: { ...session, status: session === task && done ? 'done' : 'planned',
      checklist: [{ ...session.checklist[0], done }] } });
  });
  const followUp = page.getByRole('checkbox', { name: 'Call teacher' });
  await expect(page.locator('.study-followups a')).toHaveCount(0);
  await followUp.check();
  await expect(page.locator('.study-followups .step-count')).toHaveText('1/1');
  await followUp.uncheck();
  await expect(page.locator('.study-followups .step-count')).toHaveText('0/1');
  await page.getByRole('checkbox', { name: 'Draw a graph' }).check();
  await expect(page.locator('.study-today .step-count')).toHaveText('1/1');
  await expect(page.locator('.study-today a')).toBeVisible();
  fail = true;
  await followUp.click();
  await expect(page.getByRole('alert')).toBeVisible();
  await expect(followUp).not.toBeChecked();
  expect(requests).toEqual([24, 24, 20, 24].map(id =>
    'PATCH /api/plan-sessions/' + id + '/checklist/' + (id === 24 ? 50 : 41)));
});

test('ordinary accounts keep their existing promises and next-up list', async t => {
  const page = await openPage(t, '/dashboard?lang=en', true, {
    '/api/study-exams': [], '/api/weekly': weekly, '/api/plan-sessions/upcoming': studySessions,
  });
  await expect(page.locator('.next-up')).toBeVisible();
  await expect(page.locator('.weekly-report')).toBeVisible();
  await expect(page.locator('.study-agenda, .study-fold')).toHaveCount(0);
});

test('the Persian home shows the next exam, all stages, and a live countdown on mobile', async t => {
  const page = await openPage(t, '/dashboard?lang=fa');
  const calendar = page.getByRole('region', { name: 'آزمون‌ها' });
  await expect(calendar).toBeVisible();
  await expect(calendar.getByRole('timer')).toHaveText('۱ روز و ۲۳ ساعت');
  await page.clock.fastForward(30_000);
  await expect(calendar.getByRole('timer')).toHaveText('۱ روز و ۲۲ ساعت');
  await expect(calendar.locator('summary')).toContainText('آزمون بعدی');
  await calendar.locator('summary').click();
  await expect(calendar.getByRole('row')).toHaveCount(4);
  await expect(calendar.getByRole('row', { name: /جمع‌بندی/ })).toContainText('حضور');
  await expect(calendar.getByRole('row', { name: /کنکور/ })).toContainText('Jul 7, 2028');
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(375);
  await page.clock.fastForward(Date.parse(countdownAt) - (await page.evaluate(() => Date.now())) + 30_000);
  await expect(calendar.getByRole('timer')).toHaveCount(0);
});

test('a signed-out Mentor returns to the Persian plan and sees the same exam calendar', async t => {
  const page = await openPage(t, '/mentor/101?lang=fa', false);
  await expect.poll(() => page.evaluate(() => typeof window.onTelegramAuth)).toBe('function');
  await page.evaluate(() => window.onTelegramAuth({ id: 2 }));
  await expect(page).toHaveURL(origin + '/mentor/101?lang=fa');
  await expect(page.getByRole('heading', { name: 'برنامهٔ نمونهٔ کنکور' })).toBeVisible();
  const calendar = page.getByRole('region', { name: 'آزمون‌ها' });
  await expect(calendar.getByRole('timer')).toBeVisible();
  await calendar.locator('summary').click();
  await expect(calendar.getByRole('row')).toHaveCount(4);
});
