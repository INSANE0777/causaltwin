const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const EXE = 'C:\\Users\\Afjal\\AppData\\Local\\ms-playwright\\chromium-1243\\chrome-win64\\chrome.exe';
const BASE = 'file:///C:/SNH/design/koval/index.html';
const FRAMES = 'C:\\SNH\\design\\koval\\shots\\frames';

function mkdir(p) { fs.mkdirSync(p, { recursive: true }); }

async function scenario(browser, name, { viewport, init, run, waitMs = 0 }) {
  const page = await browser.newPage({ viewport });
  if (init) await page.addInitScript(init);
  const errors = [];
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', e => errors.push('PAGEERROR ' + e.message));

  const cdp = await page.context().newCDPSession(page);
  const frames = [];
  await cdp.send('Page.enable');
  await cdp.send('Page.startScreencast', { format: 'png', quality: 95, maxWidth: viewport.width, maxHeight: viewport.height, everyNthFrame: 1 });
  cdp.on('Page.screencastFrame', async ({ data, metadata, sessionId }) => {
    frames.push({ t: metadata.timestamp * 1000, data });
    try { await cdp.send('Page.screencastFrameAck', { sessionId }); } catch {}
  });

  await page.goto(BASE, { waitUntil: 'load' });
  await page.waitForTimeout(waitMs);
  const trigger = await page.evaluate(() => performance.now());
  const info = await run(page);
  await page.waitForTimeout(200);
  await cdp.send('Page.stopScreencast');

  const origin = await page.evaluate(() => performance.timeOrigin);
  const rel = frames.map((f, i) => ({ i, t: f.t - origin }));
  const dir = path.join(FRAMES, name);
  mkdir(dir);
  rel.forEach((r, i) => fs.writeFileSync(path.join(dir, `f-${String(i).padStart(3, '0')}-${Math.round(r.t)}.png`), Buffer.from(frames[i].data, 'base64')));
  fs.writeFileSync(path.join(dir, 'meta.json'), JSON.stringify({ name, trigger, origin, info, errors, rel: rel.map(r => Math.round(r.t)) }, null, 1));
  console.log(name, 'frames', frames.length, 'trigger', Math.round(trigger), 'info', info, 'errors', errors.slice(0, 3));
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ executablePath: EXE });

  // 1. entrance — timestamped from the attribute removal
  await scenario(browser, 'entrance', {
    viewport: { width: 1280, height: 720 },
    init: () => {
      window.__start = null;
      const watch = () => {
        const root = document.documentElement;
        if (!root) { requestAnimationFrame(watch); return; }
        new MutationObserver(() => {
          if (window.__start === null && !root.hasAttribute('data-entering')) window.__start = performance.now();
        }).observe(root, { attributes: true, attributeFilter: ['data-entering'] });
        if (!root.hasAttribute('data-entering')) window.__start = performance.now();
      };
      watch();
    },
    run: async page => {
      await page.waitForTimeout(1800);
      return await page.evaluate(() => ({ start: window.__start, entering: document.documentElement.dataset.entering ?? null, unprinted: document.querySelectorAll('[data-unprinted]').length }));
    },
  });

  // 2. scroll reveal of the plan drawing
  await scenario(browser, 'scroll-reveal', {
    viewport: { width: 1280, height: 720 },
    run: async page => {
      await page.waitForTimeout(3200);
      return await page.evaluate(async () => {
        const t = performance.now();
        window.scrollTo(0, 620);
        return { t, y: scrollY, unprinted: document.querySelectorAll('[data-unprinted]').length };
      });
    },
    waitMs: 0,
  });

  // 3. rail carrier morph between two stations
  await scenario(browser, 'rail-morph', {
    viewport: { width: 1280, height: 720 },
    run: async page => {
      await page.waitForTimeout(4000);
      await page.evaluate(() => window.scrollTo(0, 560));
      await page.waitForTimeout(500);
      return await page.evaluate(() => {
        const t = performance.now();
        window.scrollTo(0, 980);
        return { t, y: scrollY, carrier: !!document.querySelector('.rail-carrier') };
      });
    },
  });

  // 4. cursor loupe path
  await scenario(browser, 'loupe', {
    viewport: { width: 1280, height: 720 },
    run: async page => {
      await page.waitForTimeout(3000);
      const t = await page.evaluate(() => performance.now());
      await page.mouse.move(300, 650);
      await page.waitForTimeout(120);
      await page.mouse.move(650, 650);
      await page.waitForTimeout(120);
      await page.mouse.move(1000, 640);
      await page.waitForTimeout(120);
      await page.mouse.move(500, 660);
      await page.waitForTimeout(200);
      return await page.evaluate(t => ({ t, loupe: getComputedStyle(document.querySelector('.raster-loupe')).transform }), t);
    },
  });

  // 5. scrollbar hover + drag
  await scenario(browser, 'scrollbar', {
    viewport: { width: 1280, height: 720 },
    run: async page => {
      await page.waitForTimeout(3200);
      const mark = await page.locator('nav.scrollbar .scrollbar__mark').nth(2).boundingBox();
      const t = await page.evaluate(() => performance.now());
      await page.mouse.move(mark.x + mark.width / 2, mark.y + mark.height / 2);
      await page.waitForTimeout(450);
      const track = await page.locator('nav.scrollbar .scrollbar__track').boundingBox();
      await page.mouse.move(track.x + track.width / 2, track.y + 100);
      await page.mouse.down();
      await page.mouse.move(track.x + track.width / 2, track.y + 320, { steps: 12 });
      await page.waitForTimeout(300);
      await page.mouse.up();
      await page.waitForTimeout(300);
      return await page.evaluate(t => ({ t, scrollY: Math.round(scrollY), plate: document.querySelector('.scrollbar__plate')?.textContent }), t);
    },
  });

  // 6. rulebook hover print
  await scenario(browser, 'rulebook-hover', {
    viewport: { width: 1280, height: 720 },
    run: async page => {
      await page.waitForTimeout(3200);
      await page.evaluate(() => window.scrollTo(0, 2300));
      await page.waitForTimeout(600);
      const fig = await page.locator('#metadata .rulebook-scene').boundingBox();
      const t = await page.evaluate(() => performance.now());
      await page.mouse.move(fig.x + fig.width * 0.45, fig.y + fig.height * 0.5);
      await page.mouse.move(fig.x + fig.width * 0.46, fig.y + fig.height * 0.5, { steps: 8 });
      await page.waitForTimeout(1800);
      return await page.evaluate(t => ({ t, scrollY: Math.round(scrollY), printed: document.querySelectorAll('#metadata [data-unprinted]').length }), t);
    },
  });

  // 7. footer tide during a smooth scroll to the end
  await scenario(browser, 'footer-tide', {
    viewport: { width: 1280, height: 720 },
    run: async page => {
      await page.waitForTimeout(3600);
      await page.evaluate(() => window.scrollTo(0, 4200));
      await page.waitForTimeout(600);
      const t = await page.evaluate(() => performance.now());
      await page.evaluate(() => {
        const end = document.documentElement.scrollHeight;
        if (window.lenis) window.lenis.scrollTo(end, { duration: 1.4 });
        else window.scrollTo(0, end);
      });
      await page.waitForTimeout(2200);
      return await page.evaluate(t => ({ t, scrollY: Math.round(scrollY), tide: document.querySelector('.site-footer')?.dataset.tide ?? null }), t);
    },
  });

  // 8. drawer on mobile
  await scenario(browser, 'drawer', {
    viewport: { width: 390, height: 844 },
    run: async page => {
      await page.waitForTimeout(4200);
      const toggle = await page.locator('[data-menu-toggle][data-when="rest"]').boundingBox();
      const t = await page.evaluate(() => performance.now());
      await page.mouse.click(toggle.x + toggle.width / 2, toggle.y + toggle.height / 2);
      await page.waitForTimeout(1400);
      return await page.evaluate(t => ({ t, menu: document.documentElement.dataset.menu, open: document.querySelector('[data-menu-toggle]').getAttribute('aria-expanded'), pageMenu: !!window.pageMenu }), t);
    },
  });

  await browser.close();
})();
