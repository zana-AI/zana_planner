const { spawn } = require('node:child_process');
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { setTimeout: delay } = require('node:timers/promises');
const { chromium, expect } = require('@playwright/test');

const origin = 'http://127.0.0.1:5198';
const audioUrl = 'https://publisher.test/episode.wav';
const item = {
  id: 'episode', content_id: 'episode', title: 'Une promenade', provider: 'podcast',
  content_type: 'audio', status: 'saved', original_url: 'https://feeds.example.org/show',
  canonical_url: 'https://feeds.example.org/show#episode=aaaaaaaaaaaaaaaaaaaaaaaa',
  metadata_json: { audio_url: audioUrl },
};

function silentWav() {
  const samples = 20 * 8000 * 2;
  const data = Buffer.alloc(44 + samples);
  data.write('RIFF', 0);
  data.writeUInt32LE(36 + samples, 4);
  data.write('WAVEfmt ', 8);
  data.writeUInt32LE(16, 16);
  data.writeUInt16LE(1, 20);
  data.writeUInt16LE(1, 22);
  data.writeUInt32LE(8000, 24);
  data.writeUInt32LE(16000, 28);
  data.writeUInt16LE(2, 32);
  data.writeUInt16LE(16, 34);
  data.write('data', 36);
  data.writeUInt32LE(samples, 40);
  return data;
}

test('a saved feed supports interactive captions, timestamp links, and resume', async (t) => {
  const server = spawn(process.execPath, [
    'node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '5198', '--strictPort', '--force',
  ], { stdio: 'ignore' });
  t.after(() => server.kill());
  for (let attempt = 0; attempt < 40; attempt++) {
    try { if ((await fetch(origin)).ok) break; } catch {}
    if (server.exitCode !== null) throw new Error('Vite exited');
    await delay(250);
  }
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const errors = [];
  const wav = silentWav();
  let saved = false;
  let wordSaved = false;
  let position = 4;
  page.on('pageerror', (err) => errors.push(err.message));
  await page.addInitScript(() => {
    localStorage.setItem('telegram_auth_token', 'offline-test');
    Object.defineProperty(window, 'speechSynthesis', { value: {
      cancel() {}, speak(utterance) { window.spoken = { word: utterance.text, language: utterance.lang }; },
    } });
  });
  await page.route('**/*', (route) => {
    const url = new URL(route.request().url());
    if (url.href === audioUrl) {
      const range = route.request().headers().range?.match(/^bytes=(\d+)-(\d*)$/);
      if (range) {
        const start = Number(range[1]);
        const end = range[2] ? Math.min(Number(range[2]), wav.length - 1) : wav.length - 1;
        return route.fulfill({
          contentType: 'audio/wav', status: 206, body: wav.subarray(start, end + 1),
          headers: { 'accept-ranges': 'bytes', 'content-range': `bytes ${start}-${end}/${wav.length}` },
        });
      }
      return route.fulfill({ contentType: 'audio/wav', body: wav, headers: { 'accept-ranges': 'bytes' } });
    }
    if (url.origin !== origin) return route.fulfill({ body: '', contentType: 'application/javascript' });
    if (url.pathname === '/api/content/resolve') {
      assert.deepEqual(route.request().postDataJSON(), { url: item.original_url, save_podcast: true });
      saved = true;
      return route.fulfill({ json: { ...item, podcast_saved: true } });
    }
    if (url.pathname === '/api/my-contents') return route.fulfill({ json: { items: saved ? [item] : [], count: +saved } });
    if (url.pathname === '/api/content/episode/podcast') return route.fulfill({ json: {
      title: item.title, show: 'Example show', audio_url: audioUrl, has_transcript: true, last_position: position,
      source_url: item.original_url, share_url: item.canonical_url,
    } });
    if (url.pathname.endsWith('/podcast/transcript')) return route.fulfill({ json: {
      cues: [{ start: 4, end: 6, text: 'Bonjour !' }, { start: 8, end: 10, text: 'On continue.' }],
      language: 'fr-FR',
    } });
    if (url.pathname === '/api/flashcards/lookup') {
      assert.deepEqual(route.request().postDataJSON(), {
        word: 'Bonjour', context: 'Bonjour !', source_language: 'fr', target_language: 'en',
      });
      return route.fulfill({ json: { available: true, translation: 'Hello' } });
    }
    if (url.pathname.endsWith('/podcast/words')) {
      assert.deepEqual(route.request().postDataJSON(), {
        word: 'Bonjour', context: 'Bonjour !', seconds: 4, translation: 'Hello',
        source_language: 'fr-FR', target_language: 'en',
      });
      wordSaved = true;
      return route.fulfill({ json: { note_id: 'word' } });
    }
    if (url.pathname === '/api/flashcards/content-notes') {
      return route.fulfill({ json: { items: wordSaved ? [{ front: 'Bonjour' }] : [] } });
    }
    if (url.pathname.endsWith('/podcast/position')) {
      position = route.request().postDataJSON().seconds;
      return route.fulfill({ json: { saved: true } });
    }
    if (url.pathname === '/api/user') return route.fulfill({ json: { user_id: 7, language: 'en' } });
    if (url.pathname.startsWith('/api/')) return route.fulfill({ json: { items: [] } });
    return route.continue();
  });

  await page.goto(origin + '/my-contents?lang=en');
  await page.getByRole('button', { name: 'Add to Library' }).click();
  await page.getByRole('textbox', { name: 'Content link' }).fill(item.original_url);
  await page.getByRole('button', { name: 'Add', exact: true }).click();
  await page.getByText(item.title).click();
  await expect(page.getByRole('heading', { name: item.title })).toBeVisible();
  const audio = page.locator('audio');
  await expect.poll(() => audio.evaluate((media) => media.currentTime)).toBe(4);
  await page.getByRole('button', { name: 'Play from 0:04' }).click();
  await expect.poll(() => audio.evaluate((media) => media.paused)).toBe(false);
  const word = page.getByRole('button', { name: 'Bonjour', exact: true });
  await word.click();
  await expect.poll(() => audio.evaluate((media) => media.paused)).toBe(true);
  await expect(page.getByText('Hello', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Pronounce word' }).click();
  assert.deepEqual(await page.evaluate(() => window.spoken), { word: 'Bonjour', language: 'fr-FR' });
  await page.getByRole('button', { name: 'Save card' }).click();
  await expect(word).toHaveAttribute('data-saved', 'true');
  await page.getByRole('button', { name: 'Play from 0:08' }).click();
  await expect.poll(() => audio.evaluate((media) => media.paused)).toBe(false);
  await expect.poll(() => position).toBeGreaterThanOrEqual(8);
  await audio.evaluate((media) => media.pause());
  const checkpoint = position;
  await page.reload();
  await expect.poll(() => audio.evaluate((media) => media.currentTime)).toBe(checkpoint);
  await expect(word).toHaveAttribute('data-saved', 'true');
  await page.goto(`${origin}/podcast?content_id=episode&start=4`);
  await expect.poll(() => audio.evaluate((media) => media.currentTime)).toBe(4);
  assert.equal(position, checkpoint);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  assert.deepEqual(errors, []);
});
