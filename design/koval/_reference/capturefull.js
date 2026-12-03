const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({ executablePath: 'C:\\Users\\Afjal\\AppData\\Local\\ms-playwright\\chromium-1243\\chrome-win64\\chrome.exe' });
  const init = () => {
    const mark = () => {
      const el = document.documentElement;
      if (!el) return false;
      el.setAttribute('data-carried', '');
      return true;
    };
    if (!mark()) {
      const mo = new MutationObserver(() => { if (mark()) mo.disconnect(); });
      mo.observe(document, { childList: true, subtree: true });
    }
  };

  const a = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  await a.addInitScript(init);
  await a.goto('http://127.0.0.1:8765/', { waitUntil: 'networkidle' });
  await a.waitForTimeout(8000);
  console.log('ref', await a.evaluate(() => ({ h: document.documentElement.scrollHeight, carried: document.documentElement.hasAttribute('data-carried'), carrier: !!document.querySelector('.rail-carrier'), kept: document.querySelectorAll('[data-kept]').length })));
  await a.screenshot({ path: 'shots/ref-full-1280.png', fullPage: true });

  const b = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  await b.addInitScript(init);
  await b.goto('file:///C:/SNH/design/koval/index.html', { waitUntil: 'load' });
  await b.waitForTimeout(8000);
  console.log('build', await b.evaluate(() => ({ h: document.documentElement.scrollHeight, carried: document.documentElement.hasAttribute('data-carried'), carrier: !!document.querySelector('.rail-carrier'), kept: document.querySelectorAll('[data-kept]').length })));
  await b.screenshot({ path: 'shots/build-full-static-1280.png', fullPage: true });
  await browser.close();
})();
