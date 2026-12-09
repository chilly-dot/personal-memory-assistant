// Verify the delivered file, not the source canvas: browser decode, seeked frames and playback.
const fs = require('node:fs'), http = require('node:http'), path = require('node:path');
const root = path.resolve(__dirname, '../../..');
const out = path.join(root, 'build/promo-motion');
const movie = path.join(root, 'frontend/promo/personal-memory-product-film-motion-2026.mp4');
function playwright() {
  try { return require('playwright-core'); }
  catch { return require(path.join(process.env.USERPROFILE, '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright-core')); }
}
function readJson(file) { return JSON.parse(fs.readFileSync(file, 'utf8')); }

// Single byte range including suffix ranges; malformed/unsatisfiable ranges receive 416.
function byteRange(header, length) {
  if (!header) return null;
  const match = /^bytes=(\d*)-(\d*)$/.exec(header.trim());
  if (!match || (!match[1] && !match[2])) return false;
  let start, end;
  if (!match[1]) {
    const suffix = Number(match[2]);
    if (!Number.isSafeInteger(suffix) || suffix <= 0) return false;
    start = Math.max(0, length - suffix); end = length - 1;
  } else {
    start = Number(match[1]); end = match[2] ? Math.min(Number(match[2]), length - 1) : length - 1;
  }
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start >= length || start < 0 || end < start) return false;
  return { start, end };
}

async function main() {
  if (!fs.existsSync(movie)) throw Error('Export the motion film before verification: ' + movie);
  const music = readJson(path.join(__dirname, 'music.json'));
  const timelineFile = path.join(out, 'timeline.json');
  if (!fs.existsSync(timelineFile)) throw Error('Render timeline is required for scene-by-scene verification.');
  const timeline = readJson(timelineFile);
  const expectedDuration = Number(timeline.duration ?? music.duration);
  if (!(expectedDuration > 0)) throw Error('Invalid expected duration.');
  const bytes = fs.readFileSync(movie);
  const server = http.createServer((req, res) => {
    const route = new URL(req.url, 'http://localhost').pathname;
    if (route === '/film.mp4') {
      const range = byteRange(req.headers.range, bytes.length);
      const headers = { 'Content-Type': 'video/mp4', 'Accept-Ranges': 'bytes' };
      if (range === false) { res.writeHead(416, { ...headers, 'Content-Range': `bytes */${bytes.length}` }).end(); return; }
      if (range) {
        Object.assign(headers, { 'Content-Length': range.end - range.start + 1, 'Content-Range': `bytes ${range.start}-${range.end}/${bytes.length}` });
        res.writeHead(206, headers);
        res.end(req.method === 'HEAD' ? undefined : bytes.subarray(range.start, range.end + 1)); return;
      }
      res.writeHead(200, { ...headers, 'Content-Length': bytes.length });
      res.end(req.method === 'HEAD' ? undefined : bytes); return;
    }
    if (route === '/favicon.ico') { res.writeHead(204).end(); return; }
    if (route !== '/') { res.writeHead(404).end(); return; }
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }).end('<style>*{margin:0}html,body{width:1920px;height:1080px;background:#111}video{display:block;width:1920px;height:1080px}</style><video id="video" preload="auto" src="/film.mp4"></video>');
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  let browser;
  try {
    browser = await playwright().chromium.launch({ headless: true, executablePath: process.env.CHROME_BIN || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', args: ['--autoplay-policy=no-user-gesture-required'] });
    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
    const errors = [];
    page.on('pageerror', error => errors.push(String(error)));
    await page.goto(`http://127.0.0.1:${server.address().port}/`);
    await page.waitForFunction(() => { const video = document.querySelector('video'); return video.readyState >= 2 || video.error; });
    const metadata = await page.evaluate(() => { const v = document.querySelector('video'); return { duration: v.duration, width: v.videoWidth, height: v.videoHeight, error: v.error?.message || null }; });
    if (metadata.width !== 1920 || metadata.height !== 1080 || Math.abs(metadata.duration - expectedDuration) > .08 || metadata.error) throw Error('Unexpected delivered MP4 metadata: ' + JSON.stringify({ metadata, expectedDuration }));
    const centerTimes = timeline.scenes.map(scene => (Number(scene.start) + Number(scene.end)) / 2);
    // Additional samples reveal changes during the unusually long PPT choreography.
    const candidates = [.8, 2.8, ...centerTimes, 46.4, 48.5, 50.8, 52.5, 55.5, 57.3, 58.7, 60.9, expectedDuration - .15];
    const times = [...new Set(candidates.filter(t => t >= 0 && t < expectedDuration).map(t => Math.round(t * 1000) / 1000))].sort((a, b) => a - b);
    const dir = path.join(out, 'decoded'); fs.mkdirSync(dir, { recursive: true });
    for (const t of times) {
      await page.evaluate(t => new Promise((resolve, reject) => {
        const v = document.querySelector('video');
        const deadline = setTimeout(() => reject(Error('Timed out decoding seeked frame ' + t)), 12000);
        const done = () => { clearTimeout(deadline); resolve(); };
        if (Math.abs(v.currentTime - t) < .01 && !v.seeking) { done(); return; }
        // Wait two paints after seek completion; a paused video does not guarantee another
        // requestVideoFrameCallback if its new frame was presented before `seeked`.
        v.addEventListener('seeked', () => requestAnimationFrame(() => requestAnimationFrame(done)), { once: true });
        v.currentTime = t;
      }), t);
      await page.waitForFunction(t => { const v = document.querySelector('video'); return !v.seeking && v.readyState >= 2 && Math.abs(v.currentTime - t) < .04; }, t);
      await page.locator('video').screenshot({ path: path.join(dir, `frame-${t}.png`) });
      console.log('Decoded keyframe', t);
    }
    await page.evaluate(async () => { const v = document.querySelector('video'); v.currentTime = 0; v.playbackRate = 4; v.muted = true; await v.play(); });
    await page.waitForFunction(() => { const v = document.querySelector('video'); return v.ended || v.error; }, null, { timeout: Math.ceil(expectedDuration / 4 * 1000) + 20000 });
    const playback = await page.evaluate(() => { const v = document.querySelector('video'), q = v.getVideoPlaybackQuality(); return { ended: v.ended, time: v.currentTime, playbackRate: v.playbackRate, totalFrames: q.totalVideoFrames, droppedFrames: q.droppedVideoFrames, error: v.error?.message || null }; });
    if (errors.length || playback.error || !playback.ended || Math.abs(playback.time - metadata.duration) > .1) throw Error('Delivered MP4 playback failed: ' + JSON.stringify({ playback, errors }));
    const report = { movie, expectedDuration, metadata, playback, decodedKeyframes: times.length, keyframeTimes: times, sceneCount: timeline.scenes.length, errors, bytes: bytes.length };
    fs.writeFileSync(path.join(out, 'browser-verification.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report));
  } finally {
    if (browser) await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
