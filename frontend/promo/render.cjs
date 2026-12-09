// Run from any directory: node frontend/promo/render.cjs --qa --export [--long|--v2]
// Needs Playwright Core and Microsoft Edge (or CHROME_BIN); audio muxing needs FFMPEG_BIN.
// The application itself remains build-free and has no npm runtime dependency.
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

const promoDir = __dirname;
const frontendDir = path.dirname(promoDir);
const args = new Set(process.argv.slice(2));
if (!args.has('--qa') && !args.has('--export')) args.add('--qa');
const v2 = args.has('--v2');
const long = args.has('--long') || v2;
const duration = long ? 60 : 30;
const frameCount = duration * 30;
const pageName = v2 ? 'promo-v2.html' : long ? 'promo-60.html' : 'promo.html';
const beatsName = long ? 'beats-60.json' : 'beats.json';
const outputName = v2 ? 'personal-memory-promo-60s-v2.mp4' : long ? 'personal-memory-promo-60s.mp4' : 'personal-memory-promo.mp4';

function playwright() {
  try { return require('playwright-core'); } catch {}
  const bundled = path.join(process.env.USERPROFILE || '', '.cache', 'codex-runtimes',
    'codex-primary-runtime', 'dependencies', 'node', 'node_modules', 'playwright-core');
  if (fs.existsSync(bundled)) return require(bundled);
  throw new Error('Playwright Core not found; install it in a temporary tools directory or set NODE_PATH.');
}

function edgePath() {
  const candidates = [process.env.CHROME_BIN,
    'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'];
  return candidates.find(p => p && fs.existsSync(p));
}

function startServer() {
  const types = { '.html': 'text/html', '.js': 'text/javascript', '.json': 'application/json',
    '.mp3': 'audio/mpeg', '.mjs': 'text/javascript', '.css': 'text/css' };
  const server = http.createServer((req, res) => {
    const pathname = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
    if (pathname === '/favicon.ico') { res.writeHead(204).end(); return; }
    const full = path.resolve(frontendDir, '.' + pathname);
    if (!full.startsWith(frontendDir + path.sep)) { res.writeHead(403).end(); return; }
    fs.readFile(full, (error, data) => {
      if (error) { res.writeHead(404).end(); return; }
      res.writeHead(200, { 'Content-Type': types[path.extname(full)] || 'application/octet-stream' });
      res.end(data);
    });
  });
  return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve(server)));
}

async function main() {
  const server = await startServer();
  const browser = await playwright().chromium.launch({
    headless: true, executablePath: edgePath(),
    args: ['--enable-webgl', '--use-angle=swiftshader', '--disable-gpu-sandbox'],
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 1 });
    page.setDefaultTimeout(120000);
    const errors = [];
    page.on('pageerror', error => errors.push(String(error)));
    page.on('console', message => { if (message.type() === 'error') errors.push(`${message.text()} ${message.location().url || ''}`); });
    const port = server.address().port;
    await page.goto(`http://127.0.0.1:${port}/promo/${pageName}?t=0&encode=1&mute=1`, { waitUntil: 'load' });
    await page.waitForFunction(() => window.__promoReady === true);
    if (errors.length) throw new Error(errors.join('\n'));

    if (args.has('--qa')) {
      const qaDir = path.join(require('node:os').tmpdir(), v2 ? 'personal-memory-promo-v2-qa' : long ? 'personal-memory-promo-60-qa' : 'personal-memory-promo-qa');
      fs.mkdirSync(qaDir, { recursive: true });
      const reviewTimes = long
        ? (v2 ? [1.8, 6.7, 12.5, 17.2, 22.8, 26, 31.7, 35.5, 40.5, 47.4, 50.2, 54.2, 58.4, 59.8] : [1.3, 4.5, 8.5, 15.5, 22, 29.5, 35, 42.5, 47, 52, 57, 59.5, 59.8, 59.97])
        : [0.8, 2.8, 7.7, 12.5, 17.3, 21.5, 26.5];
      for (const t of reviewTimes) {
        await page.evaluate(value => window.__seek(value), t);
        await page.screenshot({ path: path.join(qaDir, `${String(t).replace('.', '-')}.png`) });
      }
      console.log('QA frames:', qaDir);
    }

    if (args.has('--export')) {
      await page.evaluate(() => window.__encodeInit(30));
      for (let start = 0; start < frameCount; start += 30) {
        const result = await page.evaluate(([a, b]) => window.__encodeChunk(a, b), [start, start + 30]);
        if (result.error) throw new Error(result.error);
        console.log(`Encoded ${result.encoded}/${frameCount}`);
      }
      const result = await page.evaluate(() => window.__encodeFinish());
      if (result.error) throw new Error(result.error);
      const chunks = [];
      for (let i = 0; i < result.chunks; i++) {
        chunks.push(Buffer.from(await page.evaluate(index => window.__b64chunks[index], i), 'base64'));
      }
      const videoOnly = path.join(promoDir, v2 ? 'video-only-v2.mp4' : long ? 'video-only-60.mp4' : 'video-only.mp4');
      fs.writeFileSync(videoOnly, Buffer.concat(chunks));
      console.log('Video only:', videoOnly, result.bytes, 'bytes');

      let ffmpeg = process.env.FFMPEG_BIN;
      if (!ffmpeg) { try { ffmpeg = require('ffmpeg-static'); } catch {} }
      if (!ffmpeg) throw new Error('Set FFMPEG_BIN to finish audio muxing.');
      const beats = JSON.parse(fs.readFileSync(path.join(promoDir, beatsName), 'utf8'));
      const output = path.join(promoDir, outputName);
      const muxArgs = ['-y', '-i', videoOnly, '-ss', String(beats.window_start),
        '-i', path.join(promoDir, '3-strikes.mp3'), '-t', String(duration), '-map', '0:v:0', '-map', '1:a:0',
        '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k'];
      if (long) muxArgs.push('-af', 'afade=t=out:st=59.35:d=0.65');
      muxArgs.push('-movflags', '+faststart', output);
      execFileSync(ffmpeg, muxArgs, { stdio: 'inherit' });
      fs.unlinkSync(videoOnly);
      console.log('Final:', output);
    }
    if (errors.length) throw new Error(errors.join('\n'));
  } finally { await browser.close(); await new Promise(resolve => server.close(resolve)); }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
