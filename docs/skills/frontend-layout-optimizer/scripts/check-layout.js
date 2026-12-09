#!/usr/bin/env node
'use strict';
const fs = require('node:fs');
const path = require('node:path');

function cli(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--help') { args.help = true; continue; }
    if (!['--config', '--playwright-module', '--browser-path'].includes(argv[i]) || !argv[i + 1]) throw new Error('Unknown or incomplete argument: ' + argv[i]);
    args[argv[i].slice(2)] = argv[++i];
  }
  return args;
}

function playwright(modulePath) {
  if (modulePath) return require(path.resolve(modulePath));
  for (const name of ['playwright', 'playwright-core']) {
    try { return require(name); } catch (error) { if (error.code !== 'MODULE_NOT_FOUND') throw error; }
  }
  throw new Error('Playwright not found; provide --playwright-module using an existing module directory.');
}

function slug(value) { return String(value).replace(/[^a-zA-Z0-9_-]+/g, '-').replace(/^-+|-+$/g, '') || 'page'; }

async function observe(scope, regions = {}, primary = []) {
  return scope.locator('body').evaluate((body, spec) => {
    const doc = body.ownerDocument, win = doc.defaultView;
    function box(selector) {
      const element = doc.querySelector(selector);
      if (!element) return null;
      const r = element.getBoundingClientRect(), s = win.getComputedStyle(element);
      const visible = r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
      return {
        x: r.x, y: r.y, width: r.width, height: r.height, visible,
        inViewport: visible && r.left >= -1 && r.top >= -1 && r.right <= win.innerWidth + 1 && r.bottom <= win.innerHeight + 1,
        display: s.display, columns: s.gridTemplateColumns, gap: s.gap, fontSize: s.fontSize,
        overflowY: s.overflowY, scrollHeight: element.scrollHeight, clientHeight: element.clientHeight,
      };
    }
    return {
      viewport: { width: win.innerWidth, height: win.innerHeight, dpr: win.devicePixelRatio },
      horizontalOverflow: Math.max(doc.documentElement.scrollWidth, body.scrollWidth) - win.innerWidth,
      regions: Object.fromEntries(Object.entries(spec.regions).map(([name, selector]) => [name, box(selector)])),
      primary: Object.fromEntries(spec.primary.map(selector => [selector, box(selector)])),
    };
  }, { regions, primary });
}

function inspect(snapshot, prefix, failures) {
  if (snapshot.horizontalOverflow > 1) failures.push(`${prefix}: horizontal overflow ${snapshot.horizontalOverflow}px`);
  for (const [name, box] of Object.entries(snapshot.regions)) if (!box?.visible) failures.push(`${prefix}: region ${name} missing or hidden`);
  for (const [selector, box] of Object.entries(snapshot.primary)) if (!box?.inViewport) failures.push(`${prefix}: primary ${selector} outside viewport or hidden`);
}

async function run(args) {
  if (!args.config) throw new Error('--config is required.');
  const configPath = path.resolve(args.config), root = path.dirname(configPath);
  const config = JSON.parse(fs.readFileSync(configPath, 'utf8').replace(/^\uFEFF/, ''));
  const base = new URL(config.baseUrl);
  if (!['http:', 'https:'].includes(base.protocol)) throw new Error('baseUrl must use http or https.');
  if (!config.pages?.length || !config.viewportMatrix?.length) throw new Error('pages and viewportMatrix must be nonempty arrays.');
  for (const size of config.viewportMatrix) {
    if (!size.name || !Number.isInteger(size.width) || !Number.isInteger(size.height) || size.width < 1 || size.height < 1 || (size.dpr !== undefined && !(size.dpr > 0))) throw new Error('Invalid viewport entry.');
  }
  const output = path.resolve(root, config.outputDir || 'layout-results');
  fs.mkdirSync(output, { recursive: true });
  const report = { baseUrl: base.href, startedAt: new Date().toISOString(), results: [], failures: [], errors: [] };
  const pw = playwright(args['playwright-module']);
  const browser = await pw.chromium.launch({ headless: true, ...(args['browser-path'] ? { executablePath: path.resolve(args['browser-path']) } : {}) });
  try {
    for (const size of config.viewportMatrix) {
      const context = await browser.newContext({
        viewport: { width: size.width, height: size.height }, deviceScaleFactor: size.dpr || 1, reducedMotion: 'reduce',
        ...(config.storageState ? { storageState: path.resolve(root, config.storageState) } : {}),
      });
      try {
        for (const [index, spec] of config.pages.entries()) {
          const label = `${size.name}/${spec.name || index}`;
          const screenshot = `${slug(size.name)}-${index}-${slug(spec.name || 'page')}.png`;
          const page = await context.newPage(), result = { viewportName: size.name, page: spec.name || String(index), screenshot };
          page.setDefaultTimeout(config.timeoutMs || 15000);
          page.on('pageerror', error => { report.errors.push({ page: label, message: error.message }); report.failures.push(`${label}: page script error ${error.message}`); });
          try {
            const target = new URL(spec.path || '/', base);
            if (target.origin !== base.origin) throw new Error('Page path leaves the configured origin.');
            await page.goto(target.href, { waitUntil: 'domcontentloaded' });
            for (const selector of spec.click || []) await page.locator(selector).click();
            await page.locator(spec.ready || 'body').waitFor({ state: 'visible' });
            await page.waitForTimeout(config.settleMs ?? 300);
            result.document = await observe(page, spec.regions, spec.primary);
            inspect(result.document, label, report.failures);
            if (spec.frame) {
              const frame = page.frameLocator(spec.frame.selector);
              await page.locator(spec.frame.selector).waitFor({ state: 'visible' });
              await frame.locator(spec.frame.ready || 'body').waitFor({ state: 'visible' });
              result.frame = await observe(frame, spec.frame.regions, spec.frame.primary);
              inspect(result.frame, label + '/frame', report.failures);
            }
          } catch (error) {
            result.error = error.message;
            report.failures.push(`${label}: ${error.message}`);
          } finally {
            try { await page.screenshot({ path: path.join(output, screenshot) }); } catch (error) { report.failures.push(`${label}: screenshot ${error.message}`); }
            report.results.push(result);
            await page.close();
          }
          console.log('Checked ' + label);
        }
      } finally { await context.close(); }
    }
  } finally {
    await browser.close();
    fs.writeFileSync(path.join(output, 'report.json'), JSON.stringify(report, null, 2) + '\n', 'utf8');
  }
  console.log(JSON.stringify({ pages: report.results.length, failures: report.failures.length, report: path.join(output, 'report.json') }, null, 2));
  if (report.failures.length) process.exitCode = 1;
}

if (require.main === module) {
  Promise.resolve().then(() => {
    const args = cli(process.argv.slice(2));
    if (args.help) { console.log('node check-layout.js --config config.json [--playwright-module directory] [--browser-path executable]'); return; }
    return run(args);
  }).catch(error => { console.error(error.message); process.exitCode = 1; });
}
