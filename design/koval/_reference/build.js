const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const ROOT = 'C:\\SNH\\design\\koval';
const REF = path.join(ROOT, '_reference');
const OUT = path.join(ROOT, 'index.html');

const textMap = {
  // brand + chrome
  'kovalseo.com': 'northlab.test',
  'Koval SEO': 'North Lab',
  'Koval SEO Console': 'North Lab Console',
  'hello@kovalseo.com': 'hello@northlab.test',
  'how-it-works': 'method',
  'rulebook': 'library',
  'blog': 'notes',
  'Check my site': 'Run the check',
  'No account required.': 'Nothing to install.',
  'Create free account': 'Open an account',
  'what we read': 'what we read',

  // hero
  'that reads your site and': 'that reads the page and',
  'An SEO check': 'A site check',
  'finds what needs attention.': 'makes the next step legible.',
  'Koval SEO Console is a free SEO audit: the exact page, the proof, the next step.':
    'One line on the check, one on the proof, one on the next step.',
  'your-site.com': 'example.com',
  'We only read what’s public.': 'Every check has a trace.',
  'We only read what’s public': 'Every check has a trace',
  'We only read': 'Every check',
  'what’s public': 'has a trace.',

  // what
  'What your audit': 'What the check',
  'gives you.': 'surfaces.',
  'Fix first': 'Start here',
  'highest urgency': 'highest lift',
  'Fix soon': 'Next up',
  'lower urgency': 'lower lift',
  'Needs review': 'Your call',
  'your call': 'review',
  'Action plan': 'The plan',
  'Urgent fixes first. Items that need review stay separate.':
    'Highest lift first. Items that need a decision stay separate.',
  'What came back from the checks.': 'What the checks returned.',
  'couldn’t check': 'couldn’t run',
  'See more than issues — including checks that passed, couldn’t be checked, or don’t apply.':
    'More than issues — including checks that passed, couldn’t run, or don’t apply.',
  'The page it’s on — and the proof.': 'The page — and its proof.',
  'Each issue shows the page, what we read, and the evidence behind it.':
    'Each issue names the page, what was read, and the evidence behind it.',
  'What your page says': 'What the page says',
  'proof from your site': 'proof from the page',
  'What the re-check read.': 'What the re-check saw.',
  'When an issue can be checked on its own, re-check it after your fix to see if the problem remains.':
    'When an issue can be checked on its own, re-check it after the fix to see if the problem remains.',

  // rules
  'What we check': 'What we inspect',
  'Crawlability · 13 rules': 'Crawling · 13 rules',
  'What can interfere with crawling your pages?': 'What stops a crawler reaching your pages?',
  'Googlebot': 'Crawler',
  'How does your page introduce itself to Google?': 'How does a page introduce itself to a search engine?',
  'Does your padlock tell the truth?': 'Does the padlock tell the truth?',
  'Performance · 10 rules': 'Speed · 10 rules',
  'What could slow your pages down?': 'What makes a page slow?',
  'How does your site handle AI crawlers, controls and content?':
    'How does the site treat AI search crawlers and their controls?',
  'What changes when your page is served to a phone?':
    'What changes when the page is served to a phone?',
  '6 of 20 categories are shown here.': '6 of 20 categories shown here.',
  'Every check is explained — what it looks for, why it matters, and whether you need to act.':
    'Every check is explained — what it reads, why it matters, and what to do.',
  'Read the rules in': 'Read the notes in',
  'crawlability': 'crawling',

  // continue
  'What you get': 'What comes',
  'for free.': 'with it.',
  'Audit again': 'Re-check',
  'Between audits': 'After the check',
  'Email or Google, no card': 'Email only, no card',
  'Up to 25': 'Up to 20',
  '500 every month': '400 every month',
  'Up to 3': 'Up to 4',
  'Every one we found': 'Every issue found',
  'For the most important': 'For the top issues',
  'For every problem': 'For every issue',
  'Kept for 24 hours': 'Kept for 48 hours',
  'Saved in your account': 'Saved to the account',
  'Free account only': 'Account only',
  'Each one with its result': 'Each with its result',
  'Each one with its problems': 'Each with its issues',
  'Steps for each problem': 'Steps for each issue',
  'For a developer or AI, ready to copy': 'Ready to hand to a developer or an AI',
  'Not a problem for you': 'Not an issue for you',
  'Audit again to confirm it': 'Re-check to confirm it',
  'What’s new, fixed, or back': 'What changed since then',

  // footer
  'Start with': 'Begin with',
  'your site.': 'one page.',
  'your-page': 'your-page',
};

// attribute values that are full strings
const attrMap = {
  'Koval SEO Console, home': 'North Lab, home',
  'What your audit gives you.': 'What the check surfaces.',
  'What we check on your site.': 'What we inspect on your site.',
  'What you get for free.': 'What comes with it.',
  'Start with your site.': 'Begin with one page.',
  'Koval SEO Console': 'North Lab Console',
  'Home': 'Index',
  "Googlebot's request runs into a solid barrier, and past it the road to the page is only a dashed line.":
    'A request line stops at a solid barrier, and the page beyond is reached only by a dashed line.',
  "The page's title bar runs out of the page and appears, the same length, inside a search result.":
    'A page title is lifted out and repeated at the same length inside a search result.',
  'A connection line runs into a padlock and out the other side, on to the page.':
    'A connection line runs into a padlock and out the other side, on to the page.',
  'A loading bar, part filled, runs towards the page, whose last line has not arrived.':
    'A loading bar, part filled, runs toward the page, whose last line has not arrived.',
  'Three named search bots each run a line of their own to the same page.':
    'Three named search agents each run a line of their own to the same page.',
  'The same page drawn wide and drawn narrow, with each part of one joined to its part in the other.':
    'The same page drawn wide and narrow, with each part of one joined to its part in the other.',
};

const notes = JSON.stringify({
  empty: 'Enter a website address.',
  shape: 'That doesn\u2019t look like a website address.',
  credentials: 'Remove the username and password from the address.',
  public: 'Enter the domain of a public website.',
  long: 'That address is too long.',
  checking: 'Asking the site for permission\u2026',
  denied: 'This site\u2019s robots.txt doesn\u2019t allow us to read it.',
  unconfirmed: 'We couldn\u2019t confirm that this site allows us to read it.',
  unavailable: 'We couldn\u2019t read this site\u2019s robots.txt. Try again later.',
  tls: 'We couldn\u2019t verify this site\u2019s https certificate.',
  dns: 'We couldn\u2019t find this site. Check the address.',
  unreachable: 'We couldn\u2019t connect to this site over https.',
  http: 'This site redirects to http. We only read sites over https.',
  busy: 'Too many checks in a row. Try again in a minute.',
});

(async () => {
  const browser = await chromium.launch({
    executablePath: 'C:\\Users\\Afjal\\AppData\\Local\\ms-playwright\\chromium-1243\\chrome-win64\\chrome.exe',
  });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, javaScriptEnabled: false });
  const page = await ctx.newPage();
  await page.goto('http://127.0.0.1:8765/', { waitUntil: 'networkidle' });

  const html = await page.evaluate(({ textMap, attrMap, notes }) => {
    const doc = document;
    doc.querySelectorAll('script, noscript, link, meta, style, title').forEach(el => el.remove());
    doc.querySelectorAll('.locale, .site-more, .site-drawer__language').forEach(el => el.remove());

    // links become in-page anchors
    const anchorFor = href => {
      if (href.startsWith('/how-it-works')) return '#what';
      if (href.startsWith('/rulebook')) return '#rules';
      if (href.startsWith('/blog')) return '#continue';
      if (href === '/#start') return '#start';
      if (href === '/' || href === '') return '#top';
      return '#';
    };
    doc.querySelectorAll('a[href]').forEach(a => {
      const h = a.getAttribute('href');
      if (/^https?:|^\//.test(h)) a.setAttribute('href', anchorFor(h));
      else if (h === '/') a.setAttribute('href', '#top');
    });
    doc.querySelectorAll('form').forEach(f => f.setAttribute('action', '#'));
    doc.querySelectorAll('button[type="submit"]').forEach(b => b.setAttribute('type', 'button'));
    doc.querySelectorAll('a[href^="mailto:"]').forEach(a => a.setAttribute('href', 'mailto:hello@northlab.test'));

    // locale leftovers
    doc.querySelectorAll('[data-was],[data-was-wide],[data-now],[data-now-wide]').forEach(el => {
      ['data-was', 'data-was-wide', 'data-now', 'data-now-wide'].forEach(k => el.removeAttribute(k));
      if (el.getAttribute('style')) {
        el.getAttribute('style').split(';').forEach(decl => {
          const p = decl.split(':')[0].trim();
          if (p.startsWith('--was')) el.style.removeProperty(p);
        });
        if (el.getAttribute('style') === '') el.removeAttribute('style');
      }
    });

    // a static language chip keeps the aside's two-chip rhythm without a locale menu
    const secondary = doc.querySelector('.site-secondary');
    if (secondary) {
      secondary.insertAdjacentHTML('afterbegin', '<span class="page-link at-aside" aria-label="Language"><span class="page-link__box"><span class="face"><i>/</i><b>en</b></span><span class="face fill" aria-hidden="true"><i data-t="/"></i><b data-t="en"></b></span></span></span>');
    }

    // brand mark: original placeholder mark, not the reference logo
    const brand = doc.querySelector('.site-brand');
    if (brand) {
      brand.setAttribute('aria-label', 'North Lab, home');
      const svg = brand.querySelector('svg');
      if (svg) {
        svg.setAttribute('viewBox', '0 0 100 100');
        svg.innerHTML = '<rect x="0" y="0" width="42" height="42"></rect><rect x="58" y="0" width="42" height="42"></rect><rect x="0" y="58" width="42" height="42"></rect><rect x="58" y="58" width="18" height="18"></rect><rect x="82" y="82" width="18" height="18"></rect>';
      }
    }

    // attributes with copy
    doc.querySelectorAll('input').forEach(input => {
      if (input.hasAttribute('data-notes')) input.setAttribute('data-notes', notes);
      if (input.getAttribute('data-examples')) input.setAttribute('data-examples', '["example.com","northlab.test"]');
      if (input.getAttribute('placeholder') === 'your-site.com') input.setAttribute('placeholder', 'example.com');
    });
    doc.querySelectorAll('[aria-label]').forEach(el => {
      const v = el.getAttribute('aria-label');
      if (attrMap[v]) el.setAttribute('aria-label', attrMap[v]);
    });
    doc.querySelectorAll('[data-map],[data-map-end],[data-page]').forEach(el => {
      for (const a of ['data-map', 'data-map-end', 'data-page']) {
        const v = el.getAttribute(a);
        if (v && attrMap[v]) el.setAttribute(a, attrMap[v]);
      }
    });

    const remap = s => {
      if (Object.prototype.hasOwnProperty.call(textMap, s)) return textMap[s];
      let out = s
        .replace(/Koval SEO Console/g, 'North Lab Console')
        .replace(/Koval SEO/g, 'North Lab')
        .replace(/kovalseo\.com/g, 'northlab.test')
        .replace(/Koval/g, 'North Lab');
      return out;
    };

    // text nodes
    const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    for (const n of nodes) {
      const raw = n.textContent;
      const t = raw.trim();
      if (!t) continue;
      const rep = remap(t);
      if (rep !== t) {
        const lead = raw.match(/^\s*/)[0];
        const trail = raw.match(/\s*$/)[0];
        n.textContent = lead + rep + trail;
      }
    }

    // remaining copy in animation attributes
    doc.querySelectorAll('[data-t]').forEach(el => {
      const v = el.getAttribute('data-t');
      if (v) el.setAttribute('data-t', remap(v));
    });

    // the reference ships per-glyph kerning for its own sentences; placeholder copy gets metric spacing
    doc.querySelectorAll('.hero-vow__line, .site-footer__vow-line').forEach(el => el.removeAttribute('dx'));

    // state the page opens in
    const root = doc.documentElement;
    root.setAttribute('data-entering', 'site');
    root.setAttribute('data-scrollbar', 'on');
    root.setAttribute('data-script', 'latin');
    root.removeAttribute('data-menu');

    // a little breathing room target at the top for anchor links
    return '<!DOCTYPE html>\n' + root.outerHTML;
  }, { textMap, attrMap, notes });

  await browser.close();

  // ---- CSS ----
  const fontFaces = fs.readFileSync(path.join(REF, 'fonts.css'), 'utf8');
  const read = f => fs.readFileSync(path.join(REF, '_astro', f), 'utf8');
  const mark = read('Mark.v0I983zs.css').replace(/@font-face\{[^}]*\}/g, '');
  const inline = [...fs.readFileSync(path.join(REF, 'index.html'), 'utf8').matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map(m => m[1]).join('\n');
  const css = [
    fontFaces,
    mark,
    inline,
    read('BaseLayout.D75LNL08.css'),
    read('RailCarriers.0UmVU7Ua.css'),
    read('RulebookSection.BM1yf6UQ.css'),
    '.hero-vow__line{letter-spacing:.028em}',
    '.site-footer__vow-line{letter-spacing:-.018em}',
  ].join('\n');

  // ---- JS ----
  execFileSync(process.env.ComSpec || 'cmd.exe', ['/d', '/s', '/c', `npx --yes esbuild ${path.join(REF, 'entry.vendor.js')} --bundle --format=iife --outfile=${path.join(REF, 'bundle.js')} --log-level=warning`], { cwd: REF, stdio: 'inherit' });
  const bundle = fs.readFileSync(path.join(REF, 'bundle.js'), 'utf8').replace(/<\/script/gi, '<\\/script');

  const behaviour = `
(function () {
  var root = document.documentElement;
  var toggles = [].slice.call(document.querySelectorAll('[data-menu-toggle]'));
  var drawer = document.getElementById('menu');
  var first = toggles[0];
  if (first && drawer) {
    var paint = function (open) {
      root.dataset.menu = open ? 'open' : '';
      toggles.forEach(function (t) { t.setAttribute('aria-expanded', String(open)); });
      if (open) {
        var target = drawer.querySelector('a[href], button');
        if (target) target.focus({ preventScroll: true });
      } else {
        first.focus({ preventScroll: true });
      }
    };
    var set = function (open) {
      var menu = window.pageMenu;
      if (!menu) { paint(open); return; }
      menu.said(open);
      menu.turn(open, function () { paint(open); });
    };
    var isOpen = function () { return first.getAttribute('aria-expanded') === 'true'; };
    toggles.forEach(function (t) {
      t.addEventListener('click', function (e) {
        e.preventDefault();
        set(!isOpen());
      });
    });
    drawer.addEventListener('click', function (e) {
      if (e.target.closest('a[href]')) set(false);
    });
    addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && isOpen()) set(false);
    });
  }

  // pricing pile expansion, ported from the reference inline script
  var table = document.querySelector('.continue-table');
  var lead = table && table.querySelector('.continue-lead');
  if (table && lead) {
    var piles = [].slice.call(lead.querySelectorAll('.result-pile'));
    var sheets = [].slice.call(lead.querySelectorAll('.result-sheet'));
    var places = piles.map(function (p) { return [].slice.call(p.querySelectorAll('.result-sheet')).map(function (s) { return +s.dataset.place; }); });
    var count = Math.max.apply(null, places.flat()) + 1;
    var open = false;
    var measure = function () {
      table.toggleAttribute('data-measuring', true);
      var a = lead.cells[0].getBoundingClientRect();
      var b = lead.cells[lead.cells.length - 1].getBoundingClientRect();
      var rects = sheets.map(function (s) { return s.getBoundingClientRect(); });
      table.toggleAttribute('data-measuring', false);
      var w = rects[0].width;
      var span = b.right - a.left;
      var step = Math.min(w + 4, (span - w) / (count - 1));
      var start = b.right - (w + (count - 1) * step);
      var floor = Math.max.apply(null, rects.map(function (r) { return r.bottom; }));
      table.style.setProperty('--sheet-step', step + 'px');
      sheets.forEach(function (s, i) {
        var x = start + +s.dataset.place * step - rects[i].left;
        var y = floor - rects[i].bottom;
        s.style.setProperty('--spread-x', Math.round(x) + 'px');
        s.style.setProperty('--spread-y', Math.round(y) + 'px');
      });
    };
    var out = function (on) {
      sheets.forEach(function (s) { s.toggleAttribute('data-out', on && places[0].indexOf(+s.dataset.place) === -1); });
    };
    var head = table.tHead.rows[table.tHead.rows.length - 1].cells[1];
    var over = function (x) { var r = head.getBoundingClientRect(); return x >= r.left && x < r.right; };
    var spread = function (on, x) {
      open = on;
      if (on) measure();
      table.toggleAttribute('data-spread', on);
      piles.forEach(function (p) { p.setAttribute('aria-expanded', String(on)); });
      out(on && over(x == null ? NaN : x));
    };
    piles.forEach(function (p) {
      p.addEventListener('click', function (e) { spread(!open, e.detail ? e.clientX : NaN); });
    });
    table.addEventListener('pointermove', function (e) { if (open) out(over(e.clientX)); });
    table.addEventListener('pointerleave', function () { out(false); });
    addEventListener('keydown', function (e) { if (e.key === 'Escape' && open) spread(false); });
    new ResizeObserver(function () { if (open) measure(); }).observe(lead);
  }

  // forms are inert in this study build; keep the field's own validation messages
  document.querySelectorAll('form').forEach(function (form) {
    var showNote = function () {
      var input = form.querySelector('input[name="site"]');
      var note = form.querySelector('.url-field__note');
      if (!note) return;
      if (input && !input.value.trim()) {
        note.textContent = 'Enter a website address.';
        note.classList.add('is-wrong');
        input.focus();
        return;
      }
      note.classList.remove('is-wrong');
      note.textContent = 'This study build does not run site checks.';
    };
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      e.stopImmediatePropagation();
      showNote();
    }, true);
    var button = form.querySelector('.cut-button');
    if (!button) return;
    button.addEventListener('click', function (e) {
      e.preventDefault();
      showNote();
    });
  });

  // in-page anchors: use Lenis when it is present, native smooth otherwise
  document.addEventListener('click', function (e) {
    var a = e.target.closest('a[href^="#"]');
    if (!a || a.hasAttribute('data-menu-toggle')) return;
    var id = a.getAttribute('href').slice(1);
    if (!id) return;
    var el = document.getElementById(id);
    if (!el) return;
    e.preventDefault();
    var reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (window.lenis) window.lenis.scrollTo(el, { offset: -24 });
    else el.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' });
  });
})();
`;

  const title = 'North Lab — site check';
  const head = `<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title}</title>
<meta name="description" content="A full-page recreation study of a search-console landing page. Original placeholder copy, mark and wordmark.">
<meta name="theme-color" content="#ffffff">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Crect width='42' height='42'/%3E%3Crect x='58' width='42' height='42'/%3E%3Crect y='58' width='42' height='42'/%3E%3Crect x='58' y='58' width='18' height='18'/%3E%3Crect x='82' y='82' width='18' height='18'/%3E%3C/svg%3E">`;
  const finalHtml = html
    .replace('<head>', `<head>\n${head}\n`)
    .replace('</head>', `<style>\n${css}\n</style>\n</head>`)
    .replace('</body>', `<script>\n${bundle}\n</script>\n<script>\n${behaviour}\n</script>\n</body>`);

  // head: charset/title/description/icon
  const outHtml = finalHtml.replace('<!DOCTYPE html>', `<!DOCTYPE html>\n<!-- Private study build: design, layout and type belong to the original owners; not for deployment. Copy, mark and wordmark are placeholders. -->`);

  fs.writeFileSync(OUT, outHtml);
  console.log('wrote', OUT, outHtml.length, 'bytes');
})();
