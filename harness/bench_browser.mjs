#!/usr/bin/env node
/**
 * Zero-dependency Headless Chrome CDP runner measuring browser-visible interaction time
 * (click facet -> DOM product list updated) and full initial paint timing (XFT-77).
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';

function parseArgs(argv) {
  const out = { baseUrl: '', mode: '', out: '', samples: 10 };
  for (let i = 2; i < argv.length; i++) {
    if (argv[i] === '--base-url') out.baseUrl = argv[++i];
    else if (argv[i] === '--mode') out.mode = argv[++i];
    else if (argv[i] === '--out') out.out = argv[++i];
    else if (argv[i] === '--samples') out.samples = parseInt(argv[++i], 10);
  }
  if (!out.baseUrl || !out.mode || !out.out) {
    console.error('Usage: bench_browser.mjs --base-url URL --mode MODE --out FILE [--samples N]');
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
      this.pending.set(id, { resolve, reject });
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
      throw new Error(res.exceptionDetails.text || 'JS evaluation failed');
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
  await Promise.race([loaded, new Promise((_, rej) => setTimeout(() => rej(new Error('Load timeout')), 30000))]);
  return performance.now() - t0;
}

async function main() {
  const args = parseArgs(process.argv);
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
    interaction_method: '',
    notes: [],
  };

  try {
    const wsUrl = await waitForDebuggerUrl(port);
    const cdp = new CDPClient(wsUrl);
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');

    // Measure 5 warm initial shop page loads.
    for (let i = 0; i < 6; i++) {
      const ms = await navigateAndWait(cdp, `${args.baseUrl.replace(/\/$/, '')}/`);
      if (i > 0) report.initial_load_ms.push(Number(ms.toFixed(2)));
    }

    // Wait briefly for Vue / FacetWP hydration.
    await new Promise((r) => setTimeout(r, 800));

    if (args.mode === 'xfacets-local' || args.mode === 'xfacets-managed' || args.mode === 'facetwp') {
      report.interaction_method = 'ajax_dom_mutation';
      for (let i = 0; i < args.samples; i++) {
        const result = await cdp.eval(`
          (async () => {
            const listSel = 'ul.products';
            const list = document.querySelector(listSel);
            if (!list) return { error: 'Missing ul.products' };
            const before = list.innerHTML;
            const target = document.querySelector(
              'aside#bench-filters input[type="checkbox"], aside#bench-filters .facetwp-checkbox'
            );
            if (!target) return { error: 'No clickable facet checkbox found' };
            const t0 = performance.now();
            return await new Promise((resolve) => {
              const timer = setTimeout(() => {
                obs.disconnect();
                resolve({ error: 'Timeout waiting for DOM product grid update', ms: performance.now() - t0 });
              }, 15000);
              const obs = new MutationObserver(() => {
                const nowList = document.querySelector(listSel);
                if (nowList && nowList.innerHTML !== before) {
                  clearTimeout(timer);
                  obs.disconnect();
                  requestAnimationFrame(() => resolve({ ms: performance.now() - t0 }));
                }
              });
              obs.observe(document.body, { childList: true, subtree: true });
              target.click();
            });
          })()
        `);
        if (result && typeof result.ms === 'number' && !result.error) {
          report.interaction_ms.push(Number(result.ms.toFixed(2)));
        } else {
          report.notes.push(`Sample ${i + 1}: ${result?.error || 'unknown error'}`);
        }
        await new Promise((r) => setTimeout(r, 150));
      }
    } else {
      // ElasticPress standard facet widgets trigger full page navigation.
      report.interaction_method = 'full_page_navigation';
      const urls = [
        `${args.baseUrl.replace(/\/$/, '')}/?post_type=product&ep_filter_product_cat=footwear`,
        `${args.baseUrl.replace(/\/$/, '')}/`,
      ];
      for (let i = 0; i < args.samples; i++) {
        const ms = await navigateAndWait(cdp, urls[i % urls.length]);
        report.interaction_ms.push(Number(ms.toFixed(2)));
      }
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
