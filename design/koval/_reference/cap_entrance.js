const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

function mkdir(p) { fs.mkdirSync(p, { recursive: true }); }

async function screencast(page, fn) {
  const cdp = await page.context().newCDPSession(page);
  const frames = [];
  await cdp.send('Page.enable');
  await cdp.send('Page.startScreencast', { format: 'png', quality: 95, maxWidth: page.viewportSize().width, maxHeight: page.viewportSize().height, everyNthFrame: 1 });
  cdp.on('Page.screencastFrame', async ({ data, metadata, sessionId }) => {
    frames.push({ t: metadata.timestamp * 1000, data });
    try { await cdp.send('Page.screencastFrameAck', { sessionId }); } catch {}
  });
  await fn();
  await cdp.send('Page.stopScreencast');
  return frames;
}

(async () => {
  const browser = await chromium.launch({ executablePath: 'C:\\Users\\Afjal\\AppData\\Local\\ms-playwright\\chromium-1243\\chrome-win64\\chrome.exe' });
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  await page.addInitScript(() => {
    window.__marks = { origin: performance.timeOrigin };
    const watch = () => {
      const root = document.documentElement;
      if (!root) { requestAnimationFrame(watch); return; }
      window.__marks.enterAttr = performance.now();
      const mo = new MutationObserver(() => {
        if (!root.hasAttribute('data-entering')) {
          window.__marks.enterRemoved = performance.now();
          mo.disconnect();
        }
      });
      mo.observe(root, { attributes: true, attributeFilter: ['data-entering'] });
      if (!root.hasAttribute('data-entering')) window.__marks.enterRemoved = performance.now();
    };
    watch();
  });
  const frames = await screencast(page, async () => {
    await page.goto('file:///C:/SNH/design/koval/index.html', { waitUntil: 'load' });
    await page.waitForTimeout(2200);
  });
  const marks = await page.evaluate(() => window.__marks);
  console.log('marks', marks);
  const rel = frames.map((f, i) => ({ i, t: Math.round(f.t - marks.origin) }));
  console.log('frames', rel.length, rel.slice(0, 8), rel.slice(-4));
  const start = marks.enterAttr;
  const want = [0, 60, 120, 200, 300, 450, 650, 900, 1200];
  mkdir('shots/frames');
  const chosen = [];
  for (const off of want) {
    const target = start + off;
    let best = rel[0], bd = 1e9;
    for (const r of rel) { const d = Math.abs(r.t - target); if (d < bd) { bd = d; best = r; } }
    if (!chosen.find(c => c.i === best.i)) chosen.push({ ...best, off });
  }
  chosen.sort((a, b) => a.t - b.t);
  chosen.forEach(c => {
    fs.writeFileSync(`shots/frames/entrance-${String(c.off).padStart(3, '0')}-at-${c.t}.png`, Buffer.from(frames[c.i].data, 'base64'));
  });
  console.log('chosen', chosen.map(c => [c.off, c.t]));
  fs.writeFileSync('shots/frames/entrance.json', JSON.stringify({ marks, chosen }, null, 1));
  await browser.close();
})();
