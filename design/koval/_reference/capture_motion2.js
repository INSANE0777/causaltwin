const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const EXE = 'C:\\Users\\Afjal\\AppData\\Local\\ms-playwright\\chromium-1243\\chrome-win64\\chrome.exe';
const BASE = 'file:///C:/SNH/design/koval/index.html';
const OUT = 'C:\\SNH\\design\\koval\\shots\\frames';

async function record(page, fn) {
  const cdp = await page.context().newCDPSession(page);
  const frames = [];
  await cdp.send('Page.enable');
  await cdp.send('Page.startScreencast', { format: 'png', quality: 95, maxWidth: page.viewportSize().width, maxHeight: page.viewportSize().height, everyNthFrame: 1 });
  cdp.on('Page.screencastFrame', async ({ data, metadata, sessionId }) => {
    frames.push({ t: metadata.timestamp * 1000, data });
    try { await cdp.send('Page.screencastFrameAck', { sessionId }); } catch {}
  });
  await page.goto(BASE, { waitUntil: 'load' });
  const info = await fn();
  await page.waitForTimeout(250);
  await cdp.send('Page.stopScreencast');
  const origin = await page.evaluate(() => performance.timeOrigin);
  return { frames, rel: frames.map(f => f.t - origin), info, origin };
}

function save(name, { frames, rel, info, origin }, trigger) {
  const dir = path.join(OUT, name);
  fs.mkdirSync(dir, { recursive: true });
  fs.readdirSync(dir).filter(f => f.startsWith('f-')).forEach(f => fs.unlinkSync(path.join(dir, f)));
  rel.forEach((t, i) => fs.writeFileSync(path.join(dir, `f-${String(i).padStart(3, '0')}-${Math.round(t)}.png`), Buffer.from(frames[i].data, 'base64')));
  fs.writeFileSync(path.join(dir, 'meta.json'), JSON.stringify({ name, trigger, origin, info, rel: rel.map(Math.round) }, null, 1));
  console.log(name, frames.length, 'trigger', Math.round(trigger), info);
}

(async () => {
  const browser = await chromium.launch({ executablePath: EXE });

  // slow scroll reveals the plan drawing through the intersection printer
  {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
    const rec = await record(page, async () => {
      await page.waitForTimeout(3600);
      await page.evaluate(() => window.scrollTo(0, 230));
      await page.waitForTimeout(300);
      const t = await page.evaluate(() => performance.now());
      await page.evaluate(async () => {
        for (let i = 0; i < 34; i++) {
          window.scrollBy(0, 11);
          await new Promise(r => setTimeout(r, 38));
        }
      });
      await page.waitForTimeout(1200);
      return await page.evaluate(t => ({ t, y: Math.round(scrollY), unprinted: document.querySelectorAll('[data-unprinted]').length }), t);
    });
    save('scroll-reveal', rec, rec.info.t);
    await page.close();
  }

  // hover print with scroll printing disabled
  {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
    await page.addInitScript(() => {
      const set = () => {
        const m = document.querySelector('main[data-prints]');
        if (!m) { requestAnimationFrame(set); return; }
        m.dataset.prints = 'narrow';
      };
      set();
    });
    const rec = await record(page, async () => {
      await page.waitForTimeout(3600);
      await page.evaluate(() => window.scrollTo(0, 2300));
      await page.waitForTimeout(500);
      const fig = await page.locator('#metadata .rulebook-scene').boundingBox();
      const t = await page.evaluate(() => performance.now());
      await page.mouse.move(fig.x + fig.width * 0.42, fig.y + fig.height * 0.55);
      await page.mouse.move(fig.x + fig.width * 0.45, fig.y + fig.height * 0.55, { steps: 10 });
      await page.waitForTimeout(2200);
      return await page.evaluate(t => ({ t, y: Math.round(scrollY), unprinted: document.querySelectorAll('#metadata [data-unprinted]').length }), t);
    });
    save('rulebook-hover', rec, rec.info.t);
    await page.close();
  }

  // rail morph with pre/post frames
  {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
    const rec = await record(page, async () => {
      await page.waitForTimeout(4200);
      await page.evaluate(() => window.scrollTo(0, 520));
      await page.waitForTimeout(600);
      const t = await page.evaluate(() => performance.now());
      await page.evaluate(() => window.scrollTo(0, 980));
      await page.waitForTimeout(1100);
      return await page.evaluate(t => ({ t, y: Math.round(scrollY), carrier: !!document.querySelector('.rail-carrier') }), t);
    });
    save('rail-morph', rec, rec.info.t);
    await page.close();
  }

  // scrollbar hover / drag with pre/post
  {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
    const rec = await record(page, async () => {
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
      return await page.evaluate(t => ({ t, y: Math.round(scrollY), plate: document.querySelector('.scrollbar__plate')?.textContent }), t);
    });
    save('scrollbar', rec, rec.info.t);
    await page.close();
  }

  await browser.close();
})();
