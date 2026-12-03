const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

(async () => {
  const browser = await chromium.launch({ executablePath: 'C:\\Users\\Afjal\\AppData\\Local\\ms-playwright\\chromium-1243\\chrome-win64\\chrome.exe' });
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  const cdp = await page.context().newCDPSession(page);
  const frames = [];
  await cdp.send('Page.enable');
  await cdp.send('Page.startScreencast', { format: 'png', quality: 95, maxWidth: 1280, maxHeight: 720, everyNthFrame: 1 });
  cdp.on('Page.screencastFrame', async ({ data, metadata, sessionId }) => {
    frames.push({ t: metadata.timestamp * 1000, data });
    try { await cdp.send('Page.screencastFrameAck', { sessionId }); } catch {}
  });
  await page.goto('file:///C:/SNH/design/koval/index.html', { waitUntil: 'load' });
  await page.waitForTimeout(4200);
  await page.evaluate(() => window.scrollTo(0, 2300));
  await page.waitForTimeout(600);
  const trigger = await page.evaluate(() => performance.now());
  await page.mouse.move(600, 400);
  await page.mouse.wheel(0, 1);
  await page.waitForTimeout(1800);
  await cdp.send('Page.stopScreencast');
  const origin = await page.evaluate(() => performance.timeOrigin);
  const dir = 'C:/SNH/design/koval/shots/frames/scroll-print';
  fs.mkdirSync(dir, { recursive: true });
  fs.readdirSync(dir).filter(f => f.startsWith('f-')).forEach(f => fs.unlinkSync(path.join(dir, f)));
  frames.forEach((f, i) => {
    const t = f.t - origin;
    fs.writeFileSync(path.join(dir, `f-${String(i).padStart(3, '0')}-${Math.round(t)}.png`), Buffer.from(f.data, 'base64'));
  });
  fs.writeFileSync(path.join(dir, 'meta.json'), JSON.stringify({ name: 'scroll-print', trigger, origin, info: await page.evaluate(() => ({ unprinted: document.querySelectorAll('[data-unprinted]').length, y: Math.round(scrollY) })), rel: frames.map(f => Math.round(f.t - origin)) }, null, 1));
  console.log('frames', frames.length, 'trigger', Math.round(trigger), await page.evaluate(() => ({ un: document.querySelectorAll('[data-unprinted]').length, y: Math.round(scrollY) })));
  await browser.close();
})();
