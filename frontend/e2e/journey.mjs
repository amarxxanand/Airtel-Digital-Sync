// Real-browser end-to-end journey: landing -> Hindi -> advisor -> quote -> KYC -> order
// -> tracker (activated) -> partner portal -> demo benchmark -> WhatsApp simulator.
// Usage: npm run e2e   (E2E_BASE_URL defaults to http://localhost:8080; CHROME_PATH, HEADFUL=1)
import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const BASE = (process.env.E2E_BASE_URL || 'http://localhost:8080').replace(/\/$/, '');
const SHOTS = resolve(here, '../docs/screenshots');
const KYC_DIR = resolve(here, '../../data/kyc_documents');
const ADMIN = process.env.E2E_ADMIN_TOKEN || 'demo-admin-token';
const PROMPT = 'मेरी इंदौर में दवाई की दुकान है, 6 लोग, 3 बिलिंग काउंटर, GST है, बजट 4000';
mkdirSync(SHOTS, { recursive: true });

const errors = [];
let step = 0;
const log = (m) => console.log(`[e2e] ${m}`);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const browser = await puppeteer.launch({
  executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome',
  headless: process.env.HEADFUL ? false : 'new',
  args: ['--no-sandbox', '--lang=en-IN'],
  defaultViewport: { width: 1280, height: 900 },
});
const page = await browser.newPage();
page.setDefaultTimeout(30000);
page.on('pageerror', (e) => errors.push(`pageerror: ${e.message}`));
page.on('console', (m) => { if (m.type() === 'error' && !/favicon|Failed to load resource: the server responded with a status of 404/.test(m.text())) errors.push(`console: ${m.text()}`); });
page.on('response', (r) => { if (r.url().includes('/api/') && r.status() >= 500) errors.push(`HTTP ${r.status()} ${r.url()}`); });

async function shot(name) {
  step += 1;
  const file = `${SHOTS}/e2e-${String(step).padStart(2, '0')}-${name}.png`;
  await sleep(350); // let entry animations settle
  await page.screenshot({ path: file, fullPage: false });
  log(`screenshot ${file}`);
}
const go = (path) => page.goto(`${BASE}${path}`, { waitUntil: 'networkidle2' });
const click = async (sel) => { const el = await page.waitForSelector(sel, { visible: true }); await el.scrollIntoView(); await el.click(); };
const text = (sel) => page.$eval(sel, (e) => e.textContent.trim());
// The quote total counts up (CountUp); its aria-label holds the settled value.
const total = () => page.$eval('[data-testid="quote-total"] [aria-label]', (e) => e.getAttribute('aria-label'));
const totalIsNot = (v) => page.waitForFunction((x) => document.querySelector('[data-testid="quote-total"] [aria-label]')?.getAttribute('aria-label') !== x, { timeout: 15000 }, v);
const waitEnabled = (sel, timeout = 30000) => page.waitForFunction((s) => { const e = document.querySelector(s); return e && !e.disabled; }, { timeout }, sel);

try {
  // 1. Landing, pick Hindi
  await go('/');
  await click('button[role="radio"][lang="hi"]');
  await page.waitForFunction(() => document.documentElement.lang === 'hi', { timeout: 5000 }).catch(() => {});
  const checked = await page.$$eval('button[role="radio"][aria-checked="true"]', (els) => els.map((e) => e.getAttribute('lang')));
  if (checked.length !== 1 || checked[0] !== 'hi') throw new Error(`language picker selection wrong: ${checked}`);
  const ringed = await page.$$eval('button[role="radio"][lang]', (els) => els.filter((e) => e.className.includes('ring-2')).map((e) => e.getAttribute('lang')));
  if (ringed.join() !== 'hi') throw new Error(`language picker highlight wrong: ${ringed}`);
  await page.$eval('button[role="radio"][lang="hi"]', (e) => e.scrollIntoView({ block: 'center' }));
  await shot('landing-hindi');

  // 2. Advisor: one-shot prompt -> recommendation
  await go('/advisor/');
  const input = 'form input:not([type])';
  await waitEnabled(input);
  await page.type(input, PROMPT);
  await page.keyboard.press('Enter');
  await page.waitForSelector('[data-testid="rec-quote"]', { visible: true, timeout: 60000 });
  await shot('advisor-recommendation');

  // 3. Quote: add an add-on, 24 months, totals change
  await click('[data-testid="rec-quote"]');
  await page.waitForFunction(() => location.pathname.startsWith('/quote'), { timeout: 30000 });
  await page.waitForSelector('[data-testid="quote-total"]', { visible: true });
  const t0 = await total();
  await click('[data-testid="addon-add"]');
  await totalIsNot(t0);
  const t1 = await total();
  log(`quote total ${t0} -> ${t1} (add-on)`);
  const is24 = await page.$eval('[data-testid="contract-24"]', (e) => e.getAttribute('aria-checked') === 'true');
  const months = is24 ? 36 : 24;
  await click(`[data-testid="contract-${months}"]`);
  await page.waitForFunction((m) => document.querySelector(`[data-testid="contract-${m}"]`)?.getAttribute('aria-checked') === 'true', { timeout: 15000 }, months);
  await totalIsNot(t1);
  log(`contract set to ${months} months, total now ${await total()}`);
  await shot('quote-edited');
  await waitEnabled('[data-testid="quote-accept"]');
  await click('[data-testid="quote-accept"]');

  // 4. KYC: consent, upload K12, verify
  await page.waitForFunction(() => location.pathname.startsWith('/kyc'), { timeout: 30000 });
  await page.waitForSelector('[data-testid="consent-agree"]', { visible: true });
  for (const cb of await page.$$('fieldset input[type="checkbox"]')) {
    if (!(await cb.evaluate((e) => e.checked))) await cb.click();
  }
  await shot('kyc-consent');
  await waitEnabled('[data-testid="consent-agree"]');
  await click('[data-testid="consent-agree"]');
  for (const t of ['gst_certificate', 'udyam_certificate', 'signatory_id', 'address_proof']) {
    const el = await page.waitForSelector(`[data-testid="upload-${t}"]`);
    await page.waitForFunction((s) => !document.querySelector(s)?.closest('div')?.querySelector('button[disabled]'), { timeout: 60000 }, `[data-testid="upload-${t}"]`).catch(() => {});
    await el.uploadFile(`${KYC_DIR}/K12_${t}.png`);
    log(`uploaded ${t}`);
    await sleep(300);
  }
  await waitEnabled('[data-testid="kyc-verify"]', 120000);
  await shot('kyc-uploaded');
  await click('[data-testid="kyc-verify"]');
  await page.waitForSelector('[data-testid="kyc-decision"]', { visible: true, timeout: 120000 });
  const decision = await page.$eval('[data-testid="kyc-decision"]', (e) => e.dataset.decision);
  await shot('kyc-decision');
  if (decision !== 'APPROVED') throw new Error(`KYC decision ${decision}`);

  // 5. Order with phone number
  const phone = await page.$('#kyc-phone');
  if (phone) { await phone.click({ clickCount: 3 }); await phone.type('9876543210'); }
  await click('[data-testid="order-place"]');
  await page.waitForFunction(() => location.pathname.startsWith('/track'), { timeout: 30000 });

  // 6. Tracker: advance until activated
  await page.waitForFunction(() => /\d/.test(document.querySelector('main')?.innerText || ''), { timeout: 30000 });
  await shot('tracker');
  // presenter mode (as linked from /demo/): ?demo=1 shows the "advance milestone" control
  await page.evaluate((tk) => { try { localStorage.removeItem('udyam.adminToken'); } catch { /* ignore */ } }, ADMIN);
  await page.goto(`${page.url()}&demo=1`, { waitUntil: 'networkidle2' });
  await page.waitForSelector('[data-testid="track-advance"]', { visible: true });
  for (let i = 0; i < 10; i++) {
    const st = await page.$eval('[data-testid="track-advance"]', (e) => e.dataset.status);
    if (st === 'activated') break;
    await waitEnabled('[data-testid="track-advance"]');
    await click('[data-testid="track-advance"]');
    const modal = await page.waitForSelector('[data-testid="admin-token-save"]', { visible: true, timeout: 1500 }).catch(() => null);
    if (modal) await modal.click();
    await page.waitForFunction((s) => document.querySelector('[data-testid="track-advance"]')?.dataset.status !== s, { timeout: 15000 }, st);
  }
  const final = await page.$eval('[data-testid="track-advance"]', (e) => e.dataset.status);
  await sleep(800);
  await shot('tracker-activated');
  if (final !== 'activated') throw new Error(`order status ${final}`);

  // 7. Partner portal: pick a partner, triage, lead detail
  await go('/partner/');
  await click('[data-testid="partner-pick"]');
  await page.waitForSelector('a[href="/partner/triage/"]', { visible: true });
  await shot('partner-dashboard');
  await click('a[href="/partner/triage/"]');
  await page.waitForSelector('main a[href^="/partner/lead/?id="]', { visible: true, timeout: 30000 });
  await shot('partner-triage');
  await click('main a[href^="/partner/lead/?id="]');
  await page.waitForFunction(() => location.pathname.startsWith('/partner/lead') && location.search.includes('id='), { timeout: 15000 });
  await page.waitForNetworkIdle({ idleTime: 500 });
  await shot('partner-lead');

  // 8. Demo console benchmark 12/12
  await go('/demo/');
  await page.waitForFunction(() => { const e = document.querySelector('[data-testid="bench-stats"]'); return e && e.dataset.total; }, { timeout: 180000 });
  const bench = await page.$eval('[data-testid="bench-stats"]', (e) => `${e.dataset.passed}/${e.dataset.total}`);
  log(`benchmark ${bench}`);
  await shot('demo-benchmark');
  if (bench !== '12/12') throw new Error(`benchmark ${bench}`);

  // 9. WhatsApp simulator reaches a recommendation
  await go('/whatsapp/');
  const wa = 'form input:not([type])';
  await page.waitForSelector(wa, { visible: true });
  await page.waitForFunction(() => !document.querySelector('form button[type="submit"]')?.disabled || document.querySelector('form input:not([type])'), {});
  await page.type(wa, PROMPT);
  await waitEnabled('form button[type="submit"]');
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => /₹[\d,]+\/(महीना|month)/.test(document.body.innerText), { timeout: 60000 });
  await shot('whatsapp-recommendation');

  if (errors.length) throw new Error(`browser errors:\n  ${errors.join('\n  ')}`);
  log('PASS: full journey completed');
  await browser.close();
} catch (e) {
  await shot('FAILED').catch(() => {});
  console.error(`[e2e] FAIL at step ${step + 1}: ${e.message}`);
  if (errors.length) console.error(`[e2e] browser errors:\n  ${errors.join('\n  ')}`);
  await browser.close();
  process.exit(1);
}
