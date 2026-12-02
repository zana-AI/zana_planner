// Run from the repository root: node --test tests/webapp/youtube_watch_startup.test.cjs
const {test, before, after} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium, devices, expect} = require('../../webapp_frontend/node_modules/@playwright/test');
const html = fs.readFileSync('tm_bot/webapp/static/youtube_watch.html', 'utf8');
let browser;
before(async () => { browser = await chromium.launch({headless: true}); });
after(async () => { await browser?.close(); });

async function openViewer(t, options = {}) {
  const page = await browser.newPage(options.device ? devices[options.device] : {
    viewport: options.viewport || (options.mobile ? {width: 390, height: 844} : {width: 1100, height: 850})
  });
  const errors = [], reports = [], annotationRequests = [];
  let transcriptRequests = 0;
  page.on('pageerror', error => errors.push(error.message));
  t.after(async () => { await page.close(); assert.deepEqual(errors, []); });
  await page.clock.install({time: new Date('2026-09-24T12:00:00Z')});
  await page.clock.pauseAt(new Date('2026-09-24T12:00:01Z'));
  await page.addInitScript(options => {
    if (!options.guest && !options.freshBrowser) localStorage.setItem('telegram_auth_token', 'test-session');
    if (options.noNativeFullscreen) {
      Element.prototype.requestFullscreen = undefined;
      Element.prototype.webkitRequestFullscreen = undefined;
    }
    if (options.telegram) {
      const callbacks = {};
      window.Telegram = {WebApp: {initData: 'current-telegram-account', isFullscreen: false,
        ready() {}, expand() {}, MainButton: {hide() {}}, onEvent(name, fn) { callbacks[name] = fn; },
        isVersionAtLeast() { return !!options.telegramFullscreen; },
        requestFullscreen() { this.isFullscreen = true; callbacks.fullscreenChanged(); },
        exitFullscreen() { this.isFullscreen = false; callbacks.fullscreenChanged(); }
      }};
    }
  }, {guest: !!options.guest, telegram: !!options.telegram, telegramFullscreen: options.telegramFullscreen,
    freshBrowser: !!options.freshBrowser, noNativeFullscreen: !!options.noNativeFullscreen});
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/youtube-watch') return route.fulfill({contentType: 'text/html', body: html});
    if (url.pathname.endsWith('/progress')) {
      if (options.guest || options.expired) return route.fulfill({status: 401, json: {detail: 'Sign in'}});
      if (options.telegram) {
        assert.equal(route.request().headers()['x-telegram-init-data'], 'current-telegram-account');
        assert.equal(route.request().headers().authorization, undefined);
      } else assert.equal(route.request().headers().authorization, 'Bearer test-session');
      if (options.progressGate) await options.progressGate;
      return route.fulfill({json: options.progress || {duration_seconds: 100, segments: [[0, 20], [50, 75]]}});
    }
    if (url.pathname.endsWith('/transcript')) {
      transcriptRequests++;
      const result = options.transcript ? options.transcript(transcriptRequests) : {available: false, status: 'unavailable'};
      return route.fulfill({status: result.httpStatus || 200, json: result});
    }
    if (url.pathname.endsWith('/summary') && options.summary) {
      return route.fulfill({json: options.summary(route.request(), url)});
    }
    if (url.pathname.endsWith('/report_stats')) {
      reports.push(route.request().postDataJSON().stats);
      return route.fulfill({json: {ok: true}});
    }
    if (url.pathname.endsWith('/flashcards/lookup') && options.lookupWord) {
      return route.fulfill({json: options.lookupWord(route.request().postDataJSON())});
    }
    if (url.pathname.endsWith('/video-notes')) {
      if (route.request().method() === 'POST' && options.saveWord) {
        return route.fulfill({json: options.saveWord(route.request().postDataJSON())});
      }
      return route.fulfill({json: {items: options.personalCards || []}});
    }
    if (options.club && url.pathname.endsWith('/club-video-words')) {
      assert.equal(url.searchParams.get('club_id'), 'club-1');
      return route.fulfill({json: {items: options.clubCards || []}});
    }
    if (options.club && url.pathname.endsWith('/club-video-progress')) {
      return route.fulfill({json: options.clubProgress || {duration_seconds: 100, items: [{user_id: '7', name: 'Marzieh', segments: [[5, 12]]}]}});
    }
    if (options.club && url.pathname.endsWith('/co-readers')) {
      assert.equal(url.searchParams.get('club_id'), 'club-1');
      assert.equal(route.request().headers().authorization, 'Bearer test-session');
      return route.fulfill({json: {items: [{user_id: '7', name: 'Marzieh', progress_ratio: 0.4}]}});
    }
    if (options.club && url.pathname.endsWith('/club-video-annotations')) {
      annotationRequests.push(route.request().method());
      return route.fulfill({status: 503, json: {detail: 'Separate club notes are unavailable'}});
    }
    if (url.hostname === 'xaana.test') return route.fulfill({json: {items: []}});
    // Never depend on YouTube, Telegram or a live account for this regression test.
    return route.fulfill({body: '', contentType: url.pathname.endsWith('.js') || url.pathname === '/iframe_api' ? 'application/javascript' : 'text/html'});
  });
  await page.goto('https://xaana.test/youtube-watch?video_id=du-G1B785Fs&content_id=item&lang=' + (options.lang || 'en') + (options.club ? '&club_id=club-1' : '') + (options.freshBrowser ? '#session_token=test-session' : ''));
  return {page, reports, annotationRequests, transcriptRequests: () => transcriptRequests};
}

test('a guest club link immediately offers sign in with the same video destination', async t => {
  const {page, reports} = await openViewer(t, {guest: true, club: true});
  await expect(page.locator('#watchAuthNotice')).toBeVisible();
  const link = new URL(await page.locator('#watchSignIn').getAttribute('href'), page.url());
  assert.equal(link.pathname, '/login');
  const destination = new URL(link.searchParams.get('return_to'), page.url());
  assert.equal(destination.pathname, '/youtube-watch');
  assert.equal(destination.searchParams.get('video_id'), 'du-G1B785Fs');
  assert.equal(destination.searchParams.get('content_id'), 'item');
  assert.equal(destination.searchParams.get('club_id'), 'club-1');
  assert.equal(reports.length, 0);
});

test('expired sessions offer sign in; authenticated viewers need no save button', async t => {
  const expired = await openViewer(t, {expired: true, club: true});
  await expect(expired.page.locator('#watchAuthNotice')).toBeVisible();
  const signedIn = await openViewer(t, {club: true});
  await expect(signedIn.page.locator('#watchAuthNotice')).toBeHidden();
  await installPlayer(signedIn.page);
  await signedIn.page.evaluate(() => {
    window.testState = 1; window.playerEvents.onStateChange({data: 1}); window.testTime = 12;
    window.testState = 2; window.playerEvents.onStateChange({data: 2});
  });
  await expect.poll(() => signedIn.reports.length).toBe(1);
  assert.deepEqual(signedIn.reports[0].segments, [[0, 12]]);
});

test('signed LoginUrl handoff authenticates a fresh in-app browser and records club viewing', async t => {
  const {page, reports} = await openViewer(t, {freshBrowser: true, club: true});
  await expect(page.locator('#watchAuthNotice')).toBeHidden();
  assert.equal(await page.evaluate(() => localStorage.getItem('telegram_auth_token')), 'test-session');
  assert.equal(new URL(page.url()).hash, '');
  await installPlayer(page);
  await page.evaluate(() => {
    window.testState = 1; window.playerEvents.onStateChange({data: 1}); window.testTime = 12;
    window.testState = 2; window.playerEvents.onStateChange({data: 2});
  });
  await expect.poll(() => reports.length).toBe(1);
  assert.deepEqual(reports[0].segments, [[0, 12]]);
});

test('the Telegram account takes priority over a remembered browser account', async t => {
  const {page} = await openViewer(t, {telegram: true});
  await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '45');
  await expect(page.locator('#watchAuthNotice')).toBeHidden();
});

test('club video uses the existing progress bar without a separate note feature', async t => {
  const {page, annotationRequests} = await openViewer(t, {club: true});
  await expect(page.locator('#clubActivity')).toBeVisible();
  await expect(page.locator('#clubReaderList')).toContainText('Marzieh');
  await page.locator('#clubActivity summary').click();
  await expect(page.locator('#clubReaderList .progress-container .progress-segment')).toHaveCount(1);
  await expect(page.getByRole('textbox')).toHaveCount(0);
  assert.deepEqual(annotationRequests, []);
});

test('empty club activity keeps the same layout as the normal video viewer', async t => {
  const personalCards = [{note_id: 'mine', front: 'voyager', back: 'travel', deck_id: 'my-deck', deck_name: 'French'}];
  const club = await openViewer(t, {club: true, personalCards, clubCards: personalCards,
    clubProgress: {duration_seconds: 100, items: [
      {user_id: '7', name: 'Marzieh', segments: []},
      {user_id: '8', name: 'AA', segments: [[12, 12]]},
    ]},
  });
  const normal = await openViewer(t, {personalCards});
  for (const {page} of [club, normal]) {
    await expect(page.locator('#clubActivity')).toBeHidden();
    await expect(page.locator('#savedWords')).toBeVisible();
    await expect(page.locator('#savedReview')).toBeVisible();
    await expect(page.getByRole('textbox')).toHaveCount(0);
    await expect(page.locator('#watchProgress')).toHaveAttribute('aria-valuenow', '45');
  }
});

test('club video shows each member card with a decorative creator circle', async t => {
  const {page} = await openViewer(t, {club: true,
    personalCards: [{note_id: 'mine', front: 'voyager', back: 'travel', deck_id: 'my-deck', deck_name: 'French'}],
    clubCards: [
      {note_id: 'mine', user_id: '7', creator_name: 'You', front: 'voyager', back: 'travel', start: 3, is_mine: true},
      {note_id: 'peer', user_id: '8', creator_name: 'Marzieh', front: 'partir', back: 'leave', start: 5, is_mine: false},
    ],
  });
  await expect(page.locator('#savedWords')).toBeVisible();
  await expect(page.locator('.saved-card')).toHaveCount(2);
  await expect(page.locator('.saved-creator')).toHaveCount(2);
  assert.equal(await page.locator('.saved-creator').first().evaluate(el => el.tagName), 'SPAN');
  await expect(page.locator('#savedReview')).toBeVisible();
  await expect(page.locator('#savedList')).toContainText('partir');
  assert.equal(await page.locator('.saved-creator').last().getAttribute('aria-label'), 'Saved by Marzieh');
});

test('peer cards do not provide a review link and progress rows open profiles', async t => {
  const {page} = await openViewer(t, {club: true,
    clubCards: [{note_id: 'peer', user_id: '8', creator_name: 'Marzieh', front: 'partir', back: 'leave'}],
    clubProgress: {duration_seconds: 100, items: [{user_id: '8', name: 'Marzieh', segments: [[5, 12]]}]},
  });
  await expect(page.locator('#savedWords')).toBeVisible();
  await expect(page.locator('#savedReview')).toBeHidden();
  await page.locator('#clubActivity summary').click();
  await expect(page.locator('#clubReaderList .club-reader-person')).toBeVisible();
  await page.locator('#clubReaderList .club-reader-person').click();
  await expect(page).toHaveURL(/\/users\/8$/);
});

async function installPlayer(page) {
  await page.evaluate(() => {
    window.testTime = 0;
    window.testState = 2;
    window.seekCalls = [];
    window.playCalls = 0;
    window.pauseCalls = 0;
    window.YT = {PlayerState: {PLAYING: 1, PAUSED: 2, ENDED: 0}, Player: function(id, config) {
      window.playerEvents = config.events;
      this.getCurrentTime = () => window.testTime;
      this.getPlayerState = () => window.testState;
      this.getDuration = () => 0; // metadata unavailable before playback
      this.seekTo = seconds => { window.seekCalls.push(seconds); };
      this.playVideo = () => { window.playCalls++; };
      this.pauseVideo = () => { window.pauseCalls++; window.testState = 2; };
    }};
    window.onYouTubeIframeAPIReady();
    window.playerEvents.onReady();
  });
}

test('stored duration and coverage display before player readiness, including on reload', async t => {
  const {page, reports} = await openViewer(t);
  await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '45');
  await expect(page.locator('.progress-segment')).toHaveCount(2);
  const resume = page.getByRole('button', {name: /Jump to furthest watched point/});
  await expect(resume).toBeDisabled();
  await installPlayer(page);
  await expect(resume).toBeEnabled();
  await resume.click();
  assert.deepEqual(await page.evaluate(() => window.seekCalls), [75]);
  assert.equal(await page.evaluate(() => window.playCalls), 1);
  await page.locator('#transcriptTitle').click();
  await expect(page.locator('#transcript')).not.toHaveAttribute('open', '');
  await expect(resume).toBeVisible();
  const settings = page.getByRole('button', {name: 'Transcript settings'});
  await expect(settings).toBeVisible();
  await resume.click();
  assert.deepEqual(await page.evaluate(() => window.seekCalls), [75, 75]);
  await settings.click();
  await expect(page.locator('#transcript')).toHaveAttribute('open', '');
  await expect(page.getByRole('slider', {name: 'Transcript text size'})).toBeVisible();
  await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '45');
  await page.reload();
  await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '45');
  assert.equal(reports.length, 0);
});

test('Persian watch header matches the reader bar with a left back button', async t => {
  const {page} = await openViewer(t, {mobile: true, lang: 'fa'});
  const layout = await page.evaluate(() => {
    const title = document.getElementById('videoTitle');
    title.textContent = 'AMD Acquires World Labs';
    title.hidden = false;
    const back = document.getElementById('backBtn').getBoundingClientRect();
    const heading = title.getBoundingClientRect();
    const bar = document.querySelector('.watch-header');
    return {
      backLeft: back.left,
      titleLeft: heading.left,
      direction: getComputedStyle(bar).direction,
      titleSize: getComputedStyle(title).fontSize,
      barHeight: bar.getBoundingClientRect().height,
      barLeft: bar.getBoundingClientRect().left,
      barWidth: bar.getBoundingClientRect().width
    };
  });
  assert.ok(layout.backLeft < layout.titleLeft);
  assert.equal(layout.direction, 'ltr');
  assert.equal(layout.titleSize, '13px');
  assert.equal(layout.barHeight, 48);
  assert.equal(layout.barLeft, 0);
  assert.equal(layout.barWidth, 390);
});

test('unwatched video still displays an empty bar on a Persian mobile layout', async t => {
  const {page} = await openViewer(t, {mobile: true, lang: 'fa', progress: {duration_seconds: 100, segments: []}});
  await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0');
  await expect(page.locator('#resumeWatched')).toBeHidden();
  await expect(page.locator('#transcriptMessage')).toContainText('زیرنویسی پیدا نشد');
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
});

test('fully watched video resumes at its last playable second', async t => {
  const {page} = await openViewer(t, {progress: {duration_seconds: 100, segments: [[0, 100]]}});
  await installPlayer(page);
  await page.getByRole('button', {name: /Jump to furthest watched point/}).click();
  assert.deepEqual(await page.evaluate(() => window.seekCalls), [99]);
});

test('transcript text size persists on this device without closing the panel', async t => {
  const {page} = await openViewer(t, {mobile: true, lang: 'fa', transcript: () => ({
    available: true, language: 'fr', source: 'automatic', cues: [{start: 0, end: 2, text: 'Bonjour à tous'}]
  })});
  const settings = page.getByRole('button', {name: 'تنظیمات زیرنویس'});
  const slider = page.getByRole('slider', {name: 'اندازهٔ متن زیرنویس'});
  const cueText = page.locator('.transcript-text');
  await expect(cueText).toHaveCSS('font-size', '15px');
  await expect(slider).toBeHidden();
  assert.equal(await page.evaluate(() => {
    const title = document.getElementById('transcriptTitle');
    const titleText = document.createRange();
    titleText.selectNodeContents(title);
    const titleBounds = titleText.getBoundingClientRect();
    const controlsBounds = document.querySelector('.transcript-header-actions').getBoundingClientRect();
    return titleBounds.left >= controlsBounds.right;
  }), true);
  await settings.click();
  await expect(slider).toBeVisible();
  await expect(settings).toHaveAttribute('aria-expanded', 'true');
  await slider.focus();
  await slider.press('End');
  await expect(slider).toHaveValue('28');
  await expect(cueText).toHaveCSS('font-size', '28px');
  await expect(page.locator('#transcript')).toHaveAttribute('open', '');
  assert.equal(await page.evaluate(() => localStorage.getItem('xaana-transcript-font-size')), '28');
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  await page.setViewportSize({width: 320, height: 844});
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  await page.reload();
  await settings.click();
  await expect(slider).toHaveValue('28');
  await expect(cueText).toHaveCSS('font-size', '28px');
});

test('automatic caption fragments read together and a Persian summary is loaded once', async t => {
  let summaryCalls = 0;
  const {page} = await openViewer(t, {
    lang: 'fa',
    mobile: true,
    transcript: () => ({available: true, source: 'automatic', language: 'fr', cues: [
      {start: 0, end: 2, text: 'Le sujet de cette'},
      {start: 2, end: 3, text: 'vidéo est la lecture.'},
      {start: 3, end: 5, text: 'Une autre phrase.'},
    ]}),
    summary: (request, url) => {
      ++summaryCalls;
      assert.equal(request.method(), 'POST');
      assert.equal(url.searchParams.get('language'), 'fa');
      return {summary: 'این ویدیو دربارهٔ مطالعه است.'};
    },
  });
  const summary = page.getByText('خلاصهٔ ویدیو', {exact: true});
  await expect(summary).toBeVisible();
  await expect(page.locator('.transcript-cue')).toHaveCount(2);
  await expect(page.locator('.transcript-text').first()).toHaveText('Le sujet de cette vidéo est la lecture.');
  await installPlayer(page);
  await page.locator('.transcript-text > span').nth(1).dispatchEvent('click');
  assert.deepEqual(await page.evaluate(() => window.seekCalls), [2]);
  assert.equal(summaryCalls, 0);
  await summary.click();
  await expect(page.locator('#videoSummaryText')).toHaveText('این ویدیو دربارهٔ مطالعه است.');
  await summary.click();
  await summary.click();
  assert.equal(summaryCalls, 1);
});

test('landscape captions follow playback without covering YouTube and remember their toggle', async t => {
  const {page} = await openViewer(t, {telegram: true, mobile: true, transcript: () => ({
    available: true, language: 'fa', cues: [{start: 1, end: 3, text: 'این یک نمونه است'}]
  })});
  const frame = page.locator('#yt');
  const strip = page.locator('#watchCaptions');
  const line = page.locator('#watchCaptionLine');
  const toggle = page.getByRole('button', {name: 'Xaana captions', exact: true});
  await expect(strip).toBeVisible();
  await installPlayer(page);
  await page.setViewportSize({width: 844, height: 390});
  await expect(strip).toBeVisible();
  const box = await frame.boundingBox();
  assert.ok((await strip.boundingBox()).y >= box.y + box.height - 1);
  const playerSource = await frame.getAttribute('src');
  await page.evaluate(() => { window.testTime = 2; });
  await page.clock.runFor(250);
  await expect(line).toHaveText('این یک نمونه است');
  await expect(line).toHaveCSS('direction', 'rtl');
  await toggle.click();
  await expect(line).toBeHidden();
  await expect(frame).toHaveAttribute('src', playerSource);
  await page.reload();
  await expect(toggle).toHaveAttribute('aria-pressed', 'false');
  await toggle.click();
  await installPlayer(page);
  await page.evaluate(() => { window.testTime = 4; });
  await page.clock.runFor(250);
  await expect(line).toBeEmpty();
  await page.setViewportSize({width: 390, height: 844});
  await expect(strip).toBeVisible();
});

const watchTestTranscript = () => ({available:true, language:'en', cues:[{start:0, end:10, text:'A caption.'}]});

test('live captions and transcript words share lookup, pronunciation and saving', async t => {
  const {page} = await openViewer(t, {mobile: true, noNativeFullscreen: true, transcript: () => ({
    available: true, language: 'fr', cues: [
      {start:0, end:3, text:'Bonjour !'}, {start:3, end:9, text:'Bonjour !'}
    ]
  }), lookupWord: payload => {
    assert.equal(payload.word, 'Bonjour');
    assert.equal(payload.context, 'Bonjour !');
    return {available:true, translation:'Hello'};
  }, saveWord: payload => {
    assert.equal(payload.fields.front, 'Bonjour');
    assert.equal(payload.fields.back, 'Hello');
    assert.equal(payload.fields.source_start, 3);
    return {_created: true};
  }});
  await installPlayer(page);
  await page.evaluate(() => {
    window.testState = 1;
    Object.defineProperty(window, 'speechSynthesis', {value: {
      cancel() {}, speak(utterance) { window.spoken = [utterance.text, utterance.lang]; }
    }});
    window.SpeechSynthesisUtterance = function(text) { this.text = text; };
  });
  const word = page.locator('#watchCaptionLine').getByRole('button', {name:'Bonjour', exact:true});
  await page.clock.runFor(250);
  await expect(word).toBeVisible();
  await page.locator('#watchFullscreen').click();
  await page.locator('#watchTranscriptToggle').click();
  await expect(page.locator('#transcript')).toBeHidden();
  await page.evaluate(() => { window.testTime = 4; });
  await page.clock.runFor(250);
  await word.click();
  assert.equal(await page.evaluate(() => window.pauseCalls), 1);
  await expect(page.locator('#wordTranslation')).toHaveText('Hello');
  await page.getByRole('button', {name:'Listen', exact:true}).click();
  assert.deepEqual(await page.evaluate(() => window.spoken), ['Bonjour', 'fr-FR']);
  await page.getByRole('button', {name:'Save card'}).click();
  await expect(page.locator('#wordStatus')).toHaveText('Saved');
  await page.locator('#watchTranscriptToggle').click();
  const transcriptWord = page.locator('#transcriptList').getByRole('button', {name:'Bonjour', exact:true}).last();
  await transcriptWord.focus();
  await expect(page.locator('#wordTools')).toBeHidden();
  await transcriptWord.press('Enter');
  await expect(page.locator('#wordTranslation')).toHaveText('Hello');
  assert.equal(await page.evaluate(() => window.pauseCalls), 2);
});

test('expanded mode keeps the full transcript scrollable beside or below the video', async t => {
  const {page} = await openViewer(t, {mobile: true, noNativeFullscreen: true, transcript: () => ({
    available: true, language: 'en',
    cues: Array.from({length: 80}, (_, index) => ({start:index * 3, end:index * 3 + 3, text:`Caption ${index + 1}.`}))
  })});
  const panel = page.locator('#transcript');
  const expand = page.locator('#watchFullscreen');
  const toggle = page.locator('#watchTranscriptToggle');
  const frame = page.locator('#yt');
  const source = await frame.getAttribute('src');
  await installPlayer(page);
  await page.locator('#transcriptTitle').click();
  await expect(panel).not.toHaveAttribute('open', '');
  await expand.click();
  await expect(panel).toBeVisible();
  await expect(page.locator('.transcript-cue')).toHaveCount(80);
  for (const viewport of [{width:390,height:844}, {width:844,height:390}]) {
    await page.setViewportSize(viewport);
    const video = await frame.boundingBox();
    const bar = await page.locator('#watchCaptions').boundingBox();
    const transcript = await panel.boundingBox();
    assert.ok(Math.abs(bar.y - (video.y + video.height)) <= 2);
    if (viewport.height > viewport.width) {
      assert.ok(video.y < 24 && video.height <= video.width / (16 / 9) + 2);
      assert.ok(transcript.y >= bar.y + bar.height && transcript.height > 300);
    } else {
      assert.ok(transcript.x >= video.x + video.width && transcript.height > 260);
    }
  }
  const follow = page.getByRole('button', {name:'Follow playback'});
  await panel.hover();
  await page.mouse.wheel(0, 2800);
  await expect(follow).toBeVisible();
  await expect.poll(() => panel.evaluate(view => view.scrollTop)).toBeGreaterThan(500);
  await page.evaluate(() => { window.testTime = 12; window.testState = 1; });
  await page.clock.runFor(250);
  await expect(page.locator('.transcript-cue.is-active')).toContainText('Caption 5.');
  assert.ok(await panel.evaluate(view => view.scrollTop > 500));
  await follow.click();
  await expect(follow).toBeHidden();
  assert.ok(await panel.evaluate(view => view.scrollTop < 200));
  await page.locator('.transcript-jump').last().click();
  assert.deepEqual(await page.evaluate(() => window.seekCalls), [237]);
  await toggle.click();
  await expect(page.locator('#watchTranscript')).toBeHidden();
  await toggle.click();
  await expect(panel).toBeVisible();
  await expand.click();
  await expect(panel).not.toHaveAttribute('open', '');
  await expect(frame).toHaveAttribute('src', source);
});

test('expanded captions fit iPhone, iPad and Android when the browser denies fullscreen', async t => {
  for (const device of ['iPhone 13', 'iPad (gen 7)', 'Pixel 7']) {
    const {page} = await openViewer(t, {device, noNativeFullscreen: true, transcript: watchTestTranscript});
    const expand = page.locator('#watchFullscreen');
    await expect(expand).toBeVisible();
    await expand.click();
    await expect(expand).toHaveAttribute('aria-expanded', 'true');
    assert.equal(await page.evaluate(() => document.fullscreenElement), null);
    const portrait = page.viewportSize();
    for (const viewport of [portrait, {width: portrait.height, height: portrait.width}]) {
      await page.setViewportSize(viewport);
      const frame = await page.locator('#yt').boundingBox();
      const bar = await page.locator('#watchCaptions').boundingBox();
      assert.ok(bar.y >= frame.y + frame.height - 1);
      assert.ok(bar.y + bar.height <= viewport.height);
    }
    await expand.click();
    await expect(expand).toHaveAttribute('aria-expanded', 'false');
    await expect(page.locator('.watch-header')).toBeVisible();
  }
});

test('desktop YouTube fullscreen and Xaana fullscreen keep their own states', async t => {
  const {page} = await openViewer(t, {viewport: {width: 1920, height: 1080}, transcript: watchTestTranscript});
  const expand = page.locator('#watchFullscreen');
  await page.frameLocator('#yt').locator('body').evaluate(body => body.requestFullscreen());
  await expect.poll(() => page.evaluate(() => document.fullscreenElement?.id)).toBe('yt');
  await expect(expand).toHaveAttribute('aria-expanded', 'false');
  await page.evaluate(() => document.exitFullscreen());
  await expect(expand).toBeVisible();
  await expand.click();
  await expect.poll(() => page.evaluate(() => document.fullscreenElement?.id)).toBe('watchPlayer');
  await expect(page.locator('#watchCaptions')).toBeVisible();
  await page.evaluate(() => document.exitFullscreen());
  await expect(expand).toHaveAttribute('aria-expanded', 'false');
});

test('Telegram uses shell fullscreen when supported and keeps the expanded view on older clients', async t => {
  for (const telegramFullscreen of [true, false]) {
    const {page} = await openViewer(t, {telegram: true, telegramFullscreen, mobile: true, transcript: watchTestTranscript});
    const expand = page.locator('#watchFullscreen');
    await expand.click();
    await expect(expand).toHaveAttribute('aria-expanded', 'true');
    assert.equal(await page.evaluate(() => window.Telegram.WebApp.isFullscreen), telegramFullscreen);
    await page.setViewportSize({width: 844, height: 390});
    await expect(page.locator('#watchCaptions')).toBeVisible();
    if (telegramFullscreen) await page.evaluate(() => window.Telegram.WebApp.exitFullscreen());
    else await expand.click();
    await expect(expand).toHaveAttribute('aria-expanded', 'false');
  }
});

test('pending subtitles turn into interactive cues without playing the video', async t => {
  const {page, transcriptRequests} = await openViewer(t, {transcript: n => n === 1
    ? {available: false, pending: true, status: 'pending'}
    : {available: true, language: 'fr', cues: [{start: 0, end: 2, text: 'Bonjour à tous'}]}});
  await expect(page.locator('#transcriptMessage')).toHaveText('Fetching subtitles…');
  await page.clock.runFor(10000);
  await expect(page.locator('.transcript-cue')).toHaveCount(1);
  await expect(page.locator('#transcriptStatus')).toBeHidden();
  assert.equal(transcriptRequests(), 2);
});

test('unavailable subtitles stop polling; transport failure offers a retry', async t => {
  const first = await openViewer(t);
  await expect(first.page.locator('#transcriptMessage')).toContainText('aren’t available');
  await first.page.clock.runFor(30000);
  assert.equal(first.transcriptRequests(), 1);
  const second = await openViewer(t, {transcript: n => n === 1 ? {httpStatus: 503} : {available: false, status: 'failed'}});
  await expect(second.page.getByRole('button', {name: 'Check again'})).toBeVisible();
  await second.page.getByRole('button', {name: 'Check again'}).click();
  await expect(second.page.locator('#transcriptMessage')).toContainText('couldn’t be loaded');
  await expect(second.page.locator('#transcriptRetry')).toBeHidden();
  assert.equal(second.transcriptRequests(), 2);
});

test('replays retain separate events and backward seeks leave unwatched gaps', async t => {
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const {page, reports} = await openViewer(t, {progressGate: gate, progress: {duration_seconds: 100, segments: [[80, 90]]}});
  await installPlayer(page);
  await page.evaluate(() => { window.testState = 1; window.playerEvents.onStateChange({data: 1}); });
  async function tick(time) {
    await page.evaluate(value => { window.testTime = value; }, time);
    await page.clock.runFor(1000);
  }
  for (let i = 0; i <= 6; i++) await tick(i);
  await tick(2); // replay within the first interval
  for (let i = 3; i <= 8; i++) await tick(i);
  await tick(50);
  for (let i = 51; i <= 55; i++) await tick(i);
  await tick(0); // backward seek across an unwatched gap
  for (let i = 1; i <= 3; i++) await tick(i);
  await page.evaluate(() => { window.testState = 2; window.playerEvents.onStateChange({data: 2}); });
  await expect.poll(() => reports.length).toBeGreaterThan(0);
  assert.deepEqual(reports.flatMap(report => report.segments), [[0, 6], [2, 8], [50, 55], [0, 3]]);
  release();
  await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '23');
  await expect(page.getByRole('button', {name: /Jump to furthest watched point/})).toBeEnabled();
  await expect(page.locator('.progress-segment')).toHaveCount(3);
  // Saved [80,90] is visible, but never sent again as newly watched time.
  assert.equal(reports.flatMap(report => report.segments).some(range => range[0] === 80), false);
});
