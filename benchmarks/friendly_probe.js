// benchmarks/friendly_probe.js — the Friendly part of benchmarks/field_score.py.
//
// A first-time visitor at 1366x768: counts the choices visible on the first
// screen without scrolling, then types the topic, presses Find gaps, gets past
// a sign-up form if one appears (a made-up local account), and times until the
// first gap card ("Gap 1") is on screen. Writes friendly.json.
//
// Usage: node benchmarks/friendly_probe.js http://127.0.0.1:8511 OUT_DIR ["topic"]
const { chromium } = require('playwright');
const fs = require('fs');

(async () => {
  const [url, outDir, topicArg] = process.argv.slice(2);
  const topic = topicArg || 'microplastics in freshwater fish';
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: 1 });
  const t0 = Date.now();
  await page.goto(url);
  const box = page.locator('input[type="text"]').first();
  await box.waitFor({ timeout: 60000 });
  await page.waitForTimeout(3000);
  const choices = await page.evaluate(() => {
    const sel = 'button, input:not([type="hidden"]), textarea, select, a[href], [role="tab"], [role="radio"], [role="checkbox"], [role="switch"]';
    const seen = new Set();
    let n = 0;
    for (const el of document.querySelectorAll(sel)) {
      const r = el.getBoundingClientRect();
      const st = getComputedStyle(el);
      if (r.width < 4 || r.height < 4 || st.visibility === 'hidden' || st.display === 'none') continue;
      if (r.bottom <= 0 || r.top >= window.innerHeight || r.right <= 0 || r.left >= window.innerWidth) continue;
      // a radio's input and its label count once
      const key = el.closest('label') || el;
      if (seen.has(key)) continue;
      seen.add(key);
      if (el.closest('[data-testid="stSidebar"]') && getComputedStyle(el.closest('[data-testid="stSidebar"]')).transform !== 'none') continue;
      n += 1;
    }
    return n;
  });
  await page.screenshot({ path: `${outDir}/first-screen.png` });
  await box.fill(topic);
  await page.getByRole('button', { name: /Find gaps/ }).first().click();
  let signedUp = false;
  const deadline = t0 + 400000;
  while (Date.now() < deadline) {
    if (await page.getByText(/^Gap 1\b/).first().isVisible().catch(() => false)) break;
    const user = page.locator('input[aria-label="Username"]').first();
    if (!signedUp && await user.isVisible().catch(() => false)) {
      const name = 'probe' + Math.floor(Math.random() * 1e9);
      await user.fill(name);
      await page.locator('input[aria-label="Password"]').first().fill('probe-Password-123456');
      const conf = page.locator('input[aria-label="Confirm Password"]').first();
      if (await conf.isVisible().catch(() => false)) await conf.fill('probe-Password-123456');
      await page.getByRole('button', { name: /^Register$/ }).first().click();
      signedUp = true;
    }
    await page.waitForTimeout(1000);
  }
  const seconds = (Date.now() - t0) / 1000;
  const found = await page.getByText(/^Gap 1\b/).first().isVisible().catch(() => false);
  await page.screenshot({ path: `${outDir}/first-gap.png` });
  const out = { seconds_to_first_gap: found ? Math.round(seconds * 10) / 10 : 400, first_screen_choices: choices,
                needed_sign_up: signedUp, found, topic, viewport: '1366x768' };
  fs.writeFileSync(`${outDir}/friendly.json`, JSON.stringify(out, null, 1));
  console.log(JSON.stringify(out));
  await browser.close();
})();
