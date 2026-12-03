const { chromium } = require('playwright');
const fs = require('fs');
(async () => {
  const browser = await chromium.launch({ executablePath: 'C:\\Users\\Afjal\\AppData\\Local\\ms-playwright\\chromium-1243\\chrome-win64\\chrome.exe' });
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  const logs = [];
  const reqs = [];
  page.on('console', m => { if (m.type() === 'error') logs.push(m.text()); });
  page.on('pageerror', e => logs.push('PAGEERROR: ' + e.message));
  page.on('request', r => reqs.push(r.url()));
  page.on('requestfailed', r => logs.push('REQFAIL: ' + r.url().slice(0, 120)));
  await page.goto('file:///C:/SNH/design/koval/index.html', { waitUntil: 'load' });
  await page.waitForTimeout(3500);
  const info = await page.evaluate(() => {
    const secs = [...document.querySelectorAll('main > section, footer.site-footer, header.site-header')].map(el => {
      const r = el.getBoundingClientRect();
      return { tag: el.tagName, cls: el.className, top: Math.round(r.top + scrollY), h: Math.round(r.height) };
    });
    return {
      w: innerWidth, h: innerHeight, scrollH: document.documentElement.scrollHeight, scrollW: document.documentElement.scrollWidth,
      fonts: document.fonts.status, lenis: !!window.lenis, menu: !!window.pageMenu, rail: !!document.querySelector('.rail-carrier'),
      carrierH: document.querySelector('.rail-carrier')?.getBoundingClientRect().height ?? 0,
      secs,
      marks: [...document.querySelectorAll('.scrollbar__mark')].map(e => e.getAttribute('aria-label')),
      scrollbarHidden: document.querySelector('nav.scrollbar')?.hidden,
    };
  });
  console.log(JSON.stringify(info, null, 2));
  console.log('external requests', reqs.filter(u => !u.startsWith('file:') && !u.startsWith('data:')));
  console.log('errors', logs);
  await page.screenshot({ path: 'shots/build-full-1280.png', fullPage: true });
  await browser.close();
})();
