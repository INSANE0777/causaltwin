const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
(async () => {
  const browser = await chromium.launch({ executablePath: 'C:\\Users\\Afjal\\AppData\\Local\\ms-playwright\\chromium-1243\\chrome-win64\\chrome.exe' });
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  await page.goto('file:///C:/SNH/design/koval/index.html', { waitUntil: 'load' });
  await page.waitForTimeout(3600);
  const dir = 'C:/SNH/design/koval/shots/frames/loupe2';
  fs.readdirSync(dir).filter(f => f.startsWith('f-')).forEach(f => fs.unlinkSync(path.join(dir, f)));
  const shots = [];
  const spots = [[300, 650], [640, 300], [900, 650], [480, 210], [820, 320]];
  for (const [x, y] of spots) {
    await page.mouse.move(x, y);
    await page.waitForTimeout(140);
    const t = await page.evaluate(() => performance.now());
    const w = 640, h = 420;
    const clip = { x: Math.max(0, Math.min(1280 - w, x - w / 2)), y: Math.max(0, Math.min(720 - h, y - h / 2)), width: w, height: h };
    const file = path.join(dir, `f-${String(shots.length).padStart(3, '0')}-${Math.round(t)}.png`);
    await page.screenshot({ path: file, clip });
    shots.push({ x, y, t, file });
  }
  fs.writeFileSync(path.join(dir, 'meta.json'), JSON.stringify({ name: 'loupe2', shots }, null, 1));
  console.log(shots.map(s => [s.x, s.y, Math.round(s.t)]));
  await browser.close();
})();
