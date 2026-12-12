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

async function openPage(t, path, signedIn = true) {
  const page = await browser.newPage({ viewport: { width: 375, height: 812 }, timezoneId: 'Europe/Paris' });
  t.after(() => page.close());
  await page.clock.install({ time: new Date('2028-07-05T05:29:50Z') });
  if (signedIn) await page.addInitScript(() => localStorage.setItem('telegram_auth_token', 'calendar-test-session'));
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.fulfill({ body: '', contentType: 'application/javascript' });
    const data = {
      '/api/study-exams': events,
      '/api/weekly': { week_start: '2028-07-03', week_end: '2028-07-09', total_promised: 0, total_spent: 0, promises: {} },
      '/api/mentor/plans/101': { title: 'برنامهٔ نمونهٔ کنکور', name: 'دانش‌آموز', timezone: 'Asia/Tehran',
        books: [], sessions: [], exam_events: events },
      '/api/auth/bot-username': { bot_username: 'xaana_bot' },
      '/api/auth/telegram-login': { session_token: 'calendar-test-session' },
      '/api/user': { user_id: '101', first_name: 'Student', timezone: 'Asia/Tehran' },
    };
    if (url.pathname.startsWith('/api/')) return route.fulfill({ json: data[url.pathname] || [] });
    return route.continue();
  });
  await page.goto(origin + path);
  return page;
}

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
