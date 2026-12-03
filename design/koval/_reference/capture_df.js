const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const EXE = 'C:\\Users\\Afjal\\AppData\\Local\\ms-playwright\\chromium-1243\\chrome-win64\\chrome.exe';
const BASE = 'file:///C:/SNH/design/koval/index.html';
const OUT = 'C:\\SNH\\design\\koval\\shots\\frames';

async function rec(name, viewport, fn) {
  const browser = await chromium.launch({ executablePath: EXE });
  const page = await browser.newPage({ viewport });
  const cdp = await page.context().newCDPSession(page);
  const frames = [];
  await cdp.send('Page.enable');
  await cdp.send('Page.startScreencast', { format: 'png', quality: 95, maxWidth: viewport.width, maxHeight: viewport.height, everyNthFrame: 1 });
  cdp.on('Page.screencastFrame', async ({ data, metadata, sessionId }) => {
    frames.push({ t: metadata.timestamp * 1000, data });
    try { await cdp.send('Page.screencastFrameAck', { sessionId }); } catch {}
  });
  await page.goto(BASE, { waitUntil: 'load' });
  const info = await fn(page);
  await page.waitForTimeout(300);
  await cdp.send('Page.stopScreencast');
  const origin = await page.evaluate(() => performance.timeOrigin);
  const dir = path.join(OUT, name);
  fs.mkdirSync(dir, { recursive: true });
  fs.readdirSync(dir).filter(f => f.startsWith('f-')).forEach(f => fs.unlinkSync(path.join(dir, f)));
  frames.forEach((f, i) => {
    const t = f.t - origin;
    fs.writeFileSync(path.join(dir, `f-${String(i).padStart(3, '0')}-${Math.round(t)}.png`), Buffer.from(f.data, 'base64'));
  });
  fs.writeFileSync(path.join(dir, 'meta.json'), JSON.stringify({ name, origin, info, rel: frames.map(f => Math.round(f.t - origin)) }, null, 1));
  console.log(name, frames.length, info);
  await browser.close();
}

(async () => {
  await rec('drawer', { width: 390, height: 844 }, async page => {
    await page.waitForTimeout(4200);
    const toggle = await page.locator('[data-menu-toggle][data-when="rest"]').boundingBox();
    const t = await page.evaluate(() => performance.now());
    await page.mouse.click(toggle.x + toggle.width / 2, toggle.y + toggle.height / 2);
    await page.waitForTimeout(1400);
    return await page.evaluate(t => ({ t, menu: document.documentElement.dataset.menu, pageMenu: !!window.pageMenu }), t);
  });

  await rec('footer-tide', { width: 1280, height: 720 }, async page => {
    await page.waitForTimeout(4200);
    await page.evaluate(() => window.scrollTo(0, 4200));
    await page.waitForTimeout(600);
    const t = await page.evaluate(() => performance.now());
    await page.evaluate(() => {
      const end = document.documentElement.scrollHeight;
      if (window.lenis) window.lenis.scrollTo(end, { duration: 1.4 });
      else window.scrollTo(0, end);
    });
    await page.waitForTimeout(2200);
    return await page.evaluate(t => ({ t, y: Math.round(scrollY), tide: document.querySelector('.site-footer')?.dataset.tide ?? null }), t);
  });
})();
