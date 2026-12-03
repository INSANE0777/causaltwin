const { chromium } = require('playwright');
const fs = require('fs');

const EXE = 'C:\\Users\\Afjal\\AppData\\Local\\ms-playwright\\chromium-1243\\chrome-win64\\chrome.exe';
const URL = 'file:///C:/SNH/design/koval/index.html';

(async () => {
  const browser = await chromium.launch({ executablePath: EXE });
  const results = {};

  for (const w of [390, 768, 1024, 1280, 1440, 1728]) {
    const h = w === 390 ? 844 : 720;
    const page = await browser.newPage({ viewport: { width: w, height: h } });
    const errors = [];
    const ext = [];
    page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('pageerror', e => errors.push('PAGEERROR ' + e.message));
    page.on('request', r => { if (!r.url().startsWith('file:') && !r.url().startsWith('data:')) ext.push(r.url()); });
    await page.goto(URL, { waitUntil: 'load' });
    await page.waitForTimeout(3000);
    const info = await page.evaluate(() => ({
      innerW: innerWidth,
      scrollW: document.documentElement.scrollWidth,
      clientW: document.documentElement.clientWidth,
      scrollH: document.documentElement.scrollHeight,
      nativeScrollbar: innerWidth - document.documentElement.clientWidth,
      sections: [...document.querySelectorAll('main > section, footer.site-footer')].map(s => Math.round(s.getBoundingClientRect().height)),
      menuToggle: (() => { const e = document.querySelector('[data-menu-toggle][data-when="rest"]'); return e && getComputedStyle(e).display !== 'none'; })(),
      drawerDisplay: getComputedStyle(document.getElementById('menu')).display,
      lenis: !!window.lenis,
      rail: !!document.querySelector('.rail-carrier'),
      errors: 0,
    }));
    await page.screenshot({ path: `shots/qa-final-${w}x${h}.png`, fullPage: w === 1280 });
    if (w === 390) {
      const toggle = await page.locator('[data-menu-toggle][data-when="rest"]').boundingBox();
      if (toggle) {
        await page.mouse.click(toggle.x + toggle.width / 2, toggle.y + toggle.height / 2);
        await page.waitForTimeout(900);
        const open = await page.evaluate(() => ({ menu: document.documentElement.dataset.menu, display: getComputedStyle(document.getElementById('menu')).display, scrollW: document.documentElement.scrollWidth, innerW: innerWidth }));
        await page.screenshot({ path: 'shots/qa-final-390-drawer.png' });
        await page.keyboard.press('Escape');
        await page.waitForTimeout(700);
        const closed = await page.evaluate(() => ({ menu: document.documentElement.dataset.menu, expanded: document.querySelector('[data-menu-toggle]').getAttribute('aria-expanded'), scrollW: document.documentElement.scrollWidth }));
        results.drawer = { open, closed };
      }
    }
    results[w] = { ...info, errors, externalRequests: ext };
    await page.close();
  }

  // reduced motion at 1280
  {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, reducedMotion: 'reduce' });
    const page = await ctx.newPage();
    const errors = [];
    page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('pageerror', e => errors.push('PAGEERROR ' + e.message));
    await page.goto(URL, { waitUntil: 'load' });
    await page.waitForTimeout(2500);
    results.reduced = await page.evaluate(() => ({
      lenis: !!window.lenis,
      entering: document.documentElement.dataset.entering ?? null,
      scrollW: document.documentElement.scrollWidth,
      innerW: innerWidth,
      h: document.documentElement.scrollHeight,
      visibleText: document.querySelector('.headline__claim')?.textContent.trim(),
    }));
    results.reduced.errors = errors;
    await page.screenshot({ path: 'shots/qa-final-1280-reduced.png', fullPage: true });
    await ctx.close();
  }

  // CLS-like geometry sampling during load at 1280
  {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
    await page.goto(URL, { waitUntil: 'commit' });
    const samples = [];
    for (let i = 0; i < 24; i++) {
      const s = await page.evaluate(() => {
        const el = document.querySelector('.headline__claim');
        const act = document.querySelector('.hero-action');
        const vow = document.querySelector('.hero-vow');
        if (!el) return null;
        const r = x => { const b = x.getBoundingClientRect(); return [Math.round(b.x * 100) / 100, Math.round(b.y * 100) / 100, Math.round(b.width * 100) / 100, Math.round(b.height * 100) / 100]; };
        return { t: Math.round(performance.now()), claim: r(el), action: r(act), vow: r(vow) };
      });
      if (s) samples.push(s);
      await page.waitForTimeout(100);
    }
    const base = samples.find(s => s.claim[2] > 0);
    let max = 0;
    for (const s of samples) {
      if (!base) break;
      max = Math.max(max, ...s.claim.map((v, i) => Math.abs(v - base.claim[i])), ...s.action.map((v, i) => Math.abs(v - base.action[i])));
    }
    results.cls = { samples: samples.length, maxDelta: Math.round(max * 100) / 100, first: samples[0], last: samples[samples.length - 1] };
    await page.close();
  }

  fs.writeFileSync('shots/qa-final.json', JSON.stringify(results, null, 2));
  console.log(JSON.stringify(results, null, 2));
  await browser.close();
})();
