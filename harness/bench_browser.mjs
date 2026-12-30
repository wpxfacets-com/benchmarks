#!/usr/bin/env node
/**
 * Zero-dependency Headless Chrome CDP runner measuring browser-visible interaction time
 * (click facet -> DOM product list updated) and full initial paint timing (XFT-77).
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

function parseArgs(argv) {
  const out = { baseUrl: '', mode: '', out: '', samples: 10 };
  for (let i = 2; i < argv.length; i++) {
    if (argv[i] === '--base-url') out.baseUrl = argv[++i];
    else if (argv[i] === '--ground-truth') out.truth = argv[++i];
    else if (argv[i] === '--mode') out.mode = argv[++i];
    else if (argv[i] === '--out') out.out = argv[++i];
    else if (argv[i] === '--samples') out.samples = parseInt(argv[++i], 10);
  }
  if (!out.baseUrl || !out.mode || !out.out || !out.truth || !Number.isInteger(out.samples) || out.samples < 2) {
    console.error('Usage: bench_browser.mjs --base-url URL --mode MODE --ground-truth FILE --out FILE [--samples N>=2]');
    process.exit(1);
  }
  return out;
}

function percentile(values, p) {
  if (!values.length) return 0;
  const s = [...values].sort((a, b) => a - b);
  const k = (s.length - 1) * (p / 100);
  const f = Math.floor(k);
  const c = Math.ceil(k);
  if (f === c) return Number(s[k].toFixed(2));
  return Number((s[f] + (s[c] - s[f]) * (k - f)).toFixed(2));
}

async function waitForDebuggerUrl(port, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/list`);
      if (res.ok) {
        const targets = await res.json();
        const page = targets.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
        if (page) return page.webSocketDebuggerUrl;
      }
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error('Timed out waiting for Chrome DevTools endpoint');
}

class CDPClient {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.listeners = new Map();
  }

  async connect() {
    await new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true });
      this.ws.addEventListener('error', reject, { once: true });
    });
    this.ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(String(ev.data));
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message || JSON.stringify(msg.error)));
        else resolve(msg.result);
      } else if (msg.method && this.listeners.has(msg.method)) {
        for (const fn of this.listeners.get(msg.method)) fn(msg.params);
      }
    });
  }

  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`CDP timeout: ${method}`));
      }, 20000);
      this.pending.set(id, {
        resolve: value => { clearTimeout(timer); resolve(value); },
        reject: err => { clearTimeout(timer); reject(err); },
      });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  on(method, fn) {
    if (!this.listeners.has(method)) this.listeners.set(method, []);
    this.listeners.get(method).push(fn);
  }

  async eval(expression) {
    const res = await this.send('Runtime.evaluate', {
      expression,
      awaitPromise: true,
      returnByValue: true,
    });
    if (res.exceptionDetails) {
      throw new Error(res.exceptionDetails.exception?.description || res.exceptionDetails.text);
    }
    return res.result?.value;
  }

  close() {
    this.ws.close();
  }
}

async function navigateAndWait(cdp, url) {
  let loadResolve;
  const loaded = new Promise((r) => { loadResolve = r; });
  cdp.on('Page.loadEventFired', () => loadResolve && loadResolve());
  const t0 = performance.now();
  await cdp.send('Page.navigate', { url });
  let timer;
  try {
    await Promise.race([loaded, new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error('Load timeout')), 30000);
    })]);
  } finally {
    clearTimeout(timer);
  }
  return performance.now() - t0;
}

// Evaluated inside the page. Reselect after every AJAX replacement or navigation.
function storefront(mode, locate) {
  const visible = el => el?.checkVisibility({ visibilityProperty: true, opacityProperty: true })
    && el.getClientRects().length > 0;
  let control, active;
  if (mode === 'elasticpress') {
    const term = document.querySelector('#secondary #ep-facet-2 [data-term-slug="footwear"]');
    control = term?.querySelector('a[href]');
    active = term?.classList.contains('selected');
  } else if (mode === 'facetwp') {
    control = document.querySelector('#bench-filters [data-facet-slug="product_cat"] .facetwp-checkbox[data-value="footwear"]');
    active = control?.classList.contains('checked');
  } else {
    const input = document.querySelector('#bench-filters .facet-product_cat input[type="checkbox"][value="footwear"]');
    control = input?.closest('label');
    active = input?.checked;
  }
  if (!visible(control)) return null;
  const label = control.querySelector('.facet-label') || control;
  if (!/^Footwear(?:\s*\(.*\))?$/i.test(label.textContent.trim())) return null;
  const cards = [...document.querySelectorAll('main ul.products > li.product')].filter(visible);
  if (!cards.length) return null;
  const ids = cards.map(card => Number(card.className.match(/\bpost-(\d+)\b/)?.[1]));
  const state = { active, ids, url: location.href };
  if (locate) {
    control.scrollIntoView({ block: 'center', behavior: 'instant' });
    const rect = control.getBoundingClientRect();
    state.x = rect.left + rect.width / 2;
    state.y = rect.top + rect.height / 2;
    if (!control.contains(document.elementFromPoint(state.x, state.y))) return null;
  }
  return state;
}

function validGrid(state, selected, catalog, footwear) {
  if (!state || state.active !== selected) return false;
  const ids = state.ids;
  const expected = selected ? footwear : catalog;
  return ids.length === Math.min(12, expected.size) && new Set(ids).size === ids.length
    && ids.every(id => expected.has(id)) && (selected || ids.some(id => !footwear.has(id)));
}

async function waitForGrid(cdp, mode, selected, catalog, footwear, before = null) {
  const read = `(${storefront.toString()})(${JSON.stringify(mode)}, ${!before})`;
  const deadline = performance.now() + 20000;
  while (performance.now() < deadline) {
    try {
      const state = await cdp.eval(read);
      if (validGrid(state, selected, catalog, footwear)) {
        if (!before) return state;
        if (state.ids.some((id, i) => id !== before.ids[i])) {
          // Cross a paint boundary and verify again, including on a new document.
          const painted = await cdp.eval(`new Promise(resolve => requestAnimationFrame(() =>
            requestAnimationFrame(() => resolve(${read}))))`);
          if (validGrid(painted, selected, catalog, footwear)
              && painted.ids.every((id, i) => id === state.ids[i])) return painted;
        }
      }
    } catch (err) {
      // A native link can replace the execution context between polls.
      if (!/context.*destroyed|cannot find context|navigated|inspected target/i.test(err.message)) throw err;
    }
    await new Promise(resolve => setTimeout(resolve, 10));
  }
  throw new Error(`No verified ${selected ? 'Footwear' : 'Shop'} grid for ${mode}`);
}

async function main() {
  const args = parseArgs(process.argv);
  const truth = JSON.parse(fs.readFileSync(args.truth, 'utf8')).scenarios;
  const catalog = new Set(truth.S1_shop_initial.strict_ids);
  const footwear = new Set(truth.S2_single_facet.strict_ids);
  if (!footwear.size || !catalog.size) throw new Error('Missing complete catalog IDs');
  const chromeBin = process.env.CHROME_BIN || '/usr/bin/google-chrome';
  const port = 19222 + Math.floor(Math.random() * 500);
  const tmpRoot = path.resolve(path.dirname(new URL(import.meta.url).pathname), '..', '.tmp');
  fs.mkdirSync(tmpRoot, { recursive: true });
  const userDataDir = fs.mkdtempSync(path.join(tmpRoot, 'chrome-'));

  const chrome = spawn(
    chromeBin,
    [
      '--headless=new',
      '--no-sandbox',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      `--remote-debugging-port=${port}`,
      `--user-data-dir=${userDataDir}`,
      '--window-size=1440,900',
      'about:blank',
    ],
    { stdio: 'ignore' }
  );

  const report = {
    mode: args.mode,
    recorded_at_utc: new Date().toISOString(),
    chrome_binary: chromeBin,
    viewport: '1440x900',
    initial_load_ms: [],
    interaction_ms: [],
    interaction_method: 'Footwear sidebar mouse click to verified painted grid',
    interactions: [],
    apply_ms: [],
    reset_ms: [],
  };

  try {
    const wsUrl = await waitForDebuggerUrl(port);
    const cdp = new CDPClient(wsUrl);
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Network.enable');
    report.chrome_version = (await cdp.send('Browser.getVersion')).product;

    // Measure 5 warm initial shop page loads.
    for (let i = 0; i < 6; i++) {
      const ms = await navigateAndWait(cdp, `${args.baseUrl.replace(/\/$/, '')}/`);
      if (i > 0) report.initial_load_ms.push(Number(ms.toFixed(2)));
    }

    let requests = [];
    cdp.on('Network.requestWillBeSent', ({ request, type }) => {
      const url = new URL(request.url);
      if (url.origin !== new URL(args.baseUrl).origin) return;
      const refresh = request.postData?.includes('facetwp_refresh');
      if (type === 'Document' || refresh || url.pathname.endsWith('/xfacets/v1/search/products')) {
        requests.push({ method: request.method, url: request.url, body: refresh ? request.postData : undefined });
      }
    });
    for (let i = 0; i < args.samples; i++) {
      const apply = i % 2 === 0;
      const before = await waitForGrid(cdp, args.mode, !apply, catalog, footwear);
      const point = { x: before.x, y: before.y, button: 'left', clickCount: 1 };
      requests = [];
      const start = performance.now();
      await cdp.send('Input.dispatchMouseEvent', { ...point, type: 'mousePressed' });
      await cdp.send('Input.dispatchMouseEvent', { ...point, type: 'mouseReleased' });
      const after = await waitForGrid(cdp, args.mode, apply, catalog, footwear, before);
      const ms = Number((performance.now() - start).toFixed(2));
      const action = apply ? 'apply' : 'reset';
      report.interactions.push({ action, ms, ...after, requests });
      report[action + '_ms'].push(ms);
      report.interaction_ms.push(ms);
      await new Promise(resolve => setTimeout(resolve, 150));
    }

    cdp.close();
  } finally {
    const exited = new Promise((resolve) => chrome.once('close', resolve));
    chrome.kill('SIGTERM');
    await Promise.race([exited, new Promise((r) => setTimeout(r, 1500))]);
    if (chrome.exitCode === null) {
      chrome.kill('SIGKILL');
      await new Promise((r) => setTimeout(r, 400));
    }
    try {
      fs.rmSync(userDataDir, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
    } catch {
      // Best-effort cleanup if a detached crashpad child lags behind exit.
    }
  }

  report.summary = {
    initial_load_p50_ms: percentile(report.initial_load_ms, 50),
    initial_load_p95_ms: percentile(report.initial_load_ms, 95),
    apply_p50_ms: percentile(report.apply_ms, 50),
    apply_p95_ms: percentile(report.apply_ms, 95),
    reset_p50_ms: percentile(report.reset_ms, 50),
    reset_p95_ms: percentile(report.reset_ms, 95),
    interaction_samples: report.interaction_ms.length,
    interaction_p50_ms: percentile(report.interaction_ms, 50),
    interaction_p95_ms: percentile(report.interaction_ms, 95),
  };

  fs.mkdirSync(path.dirname(args.out), { recursive: true });
  fs.writeFileSync(args.out, JSON.stringify(report, null, 2) + '\n');
  console.log(
    `[BROWSER ${args.mode}] load_p50=${report.summary.initial_load_p50_ms}ms ` +
    `interact_p50=${report.summary.interaction_p50_ms}ms interact_p95=${report.summary.interaction_p95_ms}ms ` +
    `(n=${report.summary.interaction_samples})`
  );
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
