const { chromium } = require('playwright');
(async () => {
  const browser = await chromium.launch({ executablePath: 'C:\\Users\\Afjal\\AppData\\Local\\ms-playwright\\chromium-1243\\chrome-win64\\chrome.exe' });
  for (const w of [390, 768, 1024, 1440, 1728]) {
    const h = w === 390 ? 844 : 720;
    const page = await browser.newPage({ viewport: { width: w, height: h } });
    await page.goto('http://127.0.0.1:8765/', { waitUntil: 'networkidle' });
    await page.waitForTimeout(3500);
    const info = await page.evaluate(() => ({
      scrollH: document.documentElement.scrollHeight,
      scrollW: document.documentElement.scrollWidth,
      innerW: innerWidth,
      sections: [...document.querySelectorAll('main > section, footer.site-footer')].map(s => Math.round(s.getBoundingClientRect().height)),
    }));
    console.log(w, JSON.stringify(info));
    await page.close();
  }
  await browser.close();
})();
