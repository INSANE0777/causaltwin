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
  await page.waitForTimeout(3600);
  const mark = await page.locator('nav.scrollbar .scrollbar__mark').nth(2).boundingBox();
  const t = await page.evaluate(() => performance.now());
  await page.mouse.move(mark.x + mark.width / 2, mark.y + mark.height / 2);
  await page.waitForTimeout(500);
  const track = await page.locator('nav.scrollbar .scrollbar__track').boundingBox();
  await page.mouse.move(track.x + track.width / 2, track.y + 100);
  await page.mouse.down();
  await page.mouse.move(track.x + track.width / 2, track.y + 330, { steps: 14 });
  await page.waitForTimeout(400);
  await page.mouse.up();
  await page.waitForTimeout(500);
  await page.waitForTimeout(200);
  await cdp.send('Page.stopScreencast');
  const origin = await page.evaluate(() => performance.timeOrigin);
  const dir = 'C:/SNH/design/koval/shots/frames/scrollbar';
  fs.mkdirSync(dir, { recursive: true });
  fs.readdirSync(dir).filter(f => f.startsWith('f-')).forEach(f => fs.unlinkSync(path.join(dir, f)));
  frames.forEach((f, i) => {
    const time = f.t - origin;
    fs.writeFileSync(path.join(dir, `f-${String(i).padStart(3, '0')}-${Math.round(time)}.png`), Buffer.from(f.data, 'base64'));
  });
  fs.writeFileSync(path.join(dir, 'meta.json'), JSON.stringify({ trigger: t, origin, info: await page.evaluate(() => ({ plate: document.querySelector('.scrollbar__plate')?.textContent })), rel: frames.map(f => Math.round(f.t - origin)) }, null, 1));
  console.log('frames', frames.length, 'trigger', Math.round(t), await page.evaluate(() => document.querySelector('.scrollbar__plate')?.textContent));
  await browser.close();
})();
