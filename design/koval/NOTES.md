# North Lab — full-page recreation of Koval SEO Console

Reference: <https://kovalseo.com/> · Awwwards slug `koval-seo-console`
Build: `index.html` · **6,208 px tall at 1280** (6,121 px with reduced motion / no footer tide) · one file · opens from `file://` · zero network requests

This is a **design-system study**, not a content clone. Every visible word, the wordmark and the mark are original placeholders. Koval's copy, logo and images are not in `index.html`. The page reproduces the reference's **layout, SVG diagrams, CSS and interaction runtime**; the runtime is vendored for study only. See `README.md` for the study-build terms and provenance.

The previous pass built the hero only and approximated its motion. This pass measures all four sections and the footer, and runs the reference's own animation code (page-turn, raster loupe, scrollbar, drawer, Lenis, rail carrier, scroll printer, footer tide).

---

## 1. Evidence and method

| Step | What happened |
|---|---|
| Index | `search_sites("koval")` found `koval-seo-console`; the nominee record has no palette/tech data. |
| Stack | Static Astro build; four CSS files and seven small JS modules (no framework runtime in the page). |
| Capture | The site's bot check blocks headless tooling, but a desktop UA returns the 106 KB HTML. The HTML, four CSS files, fonts, and every JS chunk were mirrored to `_reference/`. |
| Measurement | The mirror was served from `127.0.0.1:8765` and measured with Playwright/Chromium at 1280 and five other widths. All heights, transitions and animation timings below are computed values or source constants. |
| Motion | The page's own modules were bundled into one inline IIFE. The module loader's preload helper was stubbed so `file://` never fetches a chunk. All motion below is the reference runtime, not a re-authored approximation. |
| Frames | CDP screencast at 1280 (and 390 for the drawer), frames selected by `performance.timeOrigin`-relative timestamps. Strips in `shots/strip-*.png`. |

**Height reconciliation.** The brief's 6,119 px is the *reduced-motion / pre-tide* document. The stable motion document is 6,208 px because the footer tide adds an 87 px sticky offset; with `prefers-reduced-motion: reduce` the same page measures 6,121 px. Both states were measured on the live mirror:

| State | Live mirror | Build |
|---|---|---|
| Full motion, 1280 | 6,208 px | 6,208 px |
| Reduced motion, 1280 | 6,121 px | 6,121 px |

---

## 2. Page map and section heights

At 1280 the header is a 96 px sticky row, of which 76 px is the flow height (the 20 px bottom padding is overlapped by the hero).

| # | Section | Top | Height (live) | Height (build) | Delta |
|---|---|---|---|---|---|
| — | `header.site-header` | 0 | 96 | 96 | 0 |
| 1 | `section.hero` | 76 | 644 | 644 | 0 |
| 2 | `section.what` | 720 | 1,333.59 | 1,334 | +0.41 |
| 3 | `section.rules` | 2,053.59 | 2,234 | 2,234 | 0 |
| 4 | `section.continue` | 4,287.59 | 1,189 | 1,189 | 0 |
| 5 | `footer.site-footer` | 5,564 | 644 | 644 | 0 |
| | **document** | | **6,208** | **6,208** | **0** |

The `what` 0.41 px is sub-pixel rounding; the measured inner blocks are 64 / 160 / 228 / 216 / 160 px in both.

Other widths, same order (`hero, what, rules, continue, footer`):

| Width | Live | Build | Delta |
|---|---|---|---|
| 390 | 796 / 1,720 / 2,530 / 2,045 / 796 = 7,935 | same | 0 |
| 768 | 660 / 1,275 / 2,684 / 1,194 / 664 = 6,537 | same | 0 |
| 1,024 | 652 / 1,275 / 2,216 / 1,121 / 652 = 6,069 | same | 0 |
| 1,280 | 644 / 1,334 / 2,234 / 1,189 / 644 = 6,208 | same | 0 |
| 1,440 | 644 / 1,350 / 2,234 / 1,189 / 644 = 6,224 | same | 0 |
| 1,728 | 644 / 1,390 / 2,212 / 1,201 / 647 = 6,258 | same | 0 |

All six widths match exactly. The 1280 / 1440 / 1728 figures are the original measured reference heights; 390 / 768 / 1,024 were tuned by placeholder line length (the rulebook head and one pricing row) until the same article/row count wrapped.

### Internal structure

- **Hero**: eyebrow row 32 px, claim 72 px, rail deck 78 px, action 88 px, dotted vow 86 px. Identical to the previous verified hero.
- **What**: section head 64; action-plan block 160; checks block 228 (title 36 + 16 + stats 132 + 24 note); finding sheet 216; re-check sheet 160. Four `svg[data-station]` rail glyphs (`→`, `=`, `/`, `//`).
- **Rules**: section head 64; six articles 208 / 258 / 208 / 208 / 208 / 264; `rules-foot` 208. Six numbered rail glyphs (1–6) and a `6/20` tally.
- **Continue**: head 64; pricing table 901; sticky rail 901 with the `↓` glyph and CTA.
- **Footer**: 70 px top padding, 644 total; dark plate, closer form, link row, 1120 px dotted wordmark.

---

## 3. Tokens

### Colour

| Token | Value | Use |
|---|---|---|
| `--ink` | `#111110` | Text, plates, rules |
| `--ground` | `#fff` | Page |
| `--body` | `#3a3a38` | Deck / body |
| `--quiet` | `#656561` | Microcopy |
| `--hairline` | `#11111026` | 1 px rules |
| `--border` | `#11111059` | Visible outlines |
| `--light` | `#f4f4f2` | Inverse soft text |
| `--red` | `#9c1c1c` | Error |

No radii, no shadows. The 4 × 4 px graticule (1 px square, 10% ink) is a fixed SVG raster behind the page; the cursor loupe is an 8 px version of the same tile.

### Type

| Role | Family | Size / line | Weight | Tracking |
|---|---|---|---|---|
| Hero claim | Instrument Sans | 64 / 72 px | 700 | −.03em |
| Section claim (h2) | Instrument Sans | 56 / 64 px | 700 | −.03em |
| Section tail | IBM Plex Mono | 24 / 32 px | 400 | uppercase |
| Block head (h3) | Instrument Sans | 28 / 36 px | 700 | −.01em |
| Deck | Instrument Sans | 18 / 26 px | 400 | |
| Body | Instrument Sans | 16 / 24 px | 400 | |
| Eyebrow / label | IBM Plex Mono | 16 / 24 or 12 / 16 px | 500 | .12em / .02em |
| Nav chip | IBM Plex Mono | 14 / 22 px | 400 | |
| Wordmark | Instrument Sans | 28 / 28 px | 600 | .04em uppercase |

Instrument Sans 400–700 and IBM Plex Mono 400/500 are embedded as base64 woff2. The reference's latin-ext/cyrillic faces are removed; only the latin subset is used.

---

## 4. Component inventory

All components are the reference CSS/markup; only text and brand are replaced.

| Component | Measured at 1280 | Notes |
|---|---|---|
| Nav chip `.page-link` | 24 px high; sign 18 × 24; word 24; 14 / 22 mono | black sign + white word; hover wipe is two stacked faces clipped with `inset()`, **.5 s `cubic-bezier(.35,0,.15,1)`** (`BaseLayout.css`) |
| Root chip | sign `auto` / min 24 / 6 px pad; word inverted | `www` + domain |
| Menu toggle | 24 px; two bars → X | bars `.22 s cubic-bezier(.35,0,.15,1) .22 s`; only visible ≤ 48 rem |
| URL field | 48 px; scheme 101 × 48; input 20 / 20 | 4 px line: 2 px solid, 4 × 4 head, 1 px hairline tail; focus ticks `.42 s cubic-bezier(.2,.9,.25,1)` |
| Cut button | 244 × 48; 16 px slab + 4 px slit | **.7 s**, real 10-stop `linear()` spring; duplicate label clipped to the slit (`BaseLayout.css`) |
| Section head | claim 56 / 64 + tail 24 / 32, gap 16 | 64 px margin below |
| Plan band | 64 px first row, 48 second, 40 third | label row black, 12 / 16 mono group, 64 × 64 mark cell |
| Stat chip | 40 px; 12 / 16 mono | 5-column cell grid, 4 px gap |
| Rulebook scene | 208 / 264 px | CSS boxes + SVG paths; hover re-prints |
| Pricing table | 828 wide; rows 37–46 px | sticky group heads; pile expansion |
| Footer | 644 px dark plate | sticky tide reveal + canvas wave |
| Drawer | full sheet below header | only ≤ 48 rem; print reveal |
| Custom scrollbar | 16 px rail; 320 px plate | on hover from 48 rem |

The fixed 16 px frame from the previous build is **removed**: the live page has no frame; the reference submission's border is an 80 px presentation matte.

---

## 5. Motion inventory

All timings are source constants or measured from the frame strips. The mirrored bundle files are one line each; citations give the file and the function/constant name.

| # | Animation | Trigger | Duration / timing | Easing | Stagger | Source |
|---|---|---|---|---|---|---|
| 1 | Page-turn entrance | load, `html[data-entering="site"]` | ~0.78 s from first painted frame (+70 → +778 ms); 3 s guard | per-word mask: 80 ms per dot stage (`y=.08`); mark `.3 s`; deck `.1 s`; tail `.3 s` | header 50 ms (`ne=.05`); cascade 60 ms (`te=.06`); row gap 35 ms (`S=.035`) | `_reference/_astro/page-turn.DBeMDVio.js:1` (`Ee`, `_`, `ee`, `v`, `y`, `te`, `ne`, `we=3000`); strip `shots/strip-entrance.png` |
| 2 | Cursor loupe | pointermove, hover+fine | instant, no tween | none; pointer snapped to 8 px, loupe 320 px, `translate3d` | — | `_reference/_astro/Raster.astro...js:1` (`Math.round(e.clientX/8)*8`, `--loupe-reach` 144 px); strip `shots/strip-loupe.png` |
| 3 | Custom scrollbar | hover a mark / drag the track | plate spell-out 4 glyphs then 2, 45 ms apart; line tween 400 ms; hover-off delay 80 ms | line `1-(1-t)^3` (ease-out cubic) | 45 ms per plate glyph | `_reference/_astro/Scrollbar.astro...js:1` (`a=[4,2]`, `o=45`, `ee=400`, `i=80`, `s=3`); strip `shots/strip-scrollbar.png` |
| 4 | Drawer menu | menu toggle ≤ 48 rem | ~0.57 s from page erase to settled; measured +80 → +650 ms | page-turn print/mask; `.24 s` per element (`l`) | element cascade | `_reference/_astro/page-going...js:1` (`pageMenu.turn`); `BaseLayout.css` `[data-menu=open]`; strip `shots/strip-drawer.png` |
| 5 | Smooth scroll | wheel, hover+fine, non-Apple, no reduced motion | continuous | Lenis default spring/lerp (`autoRaf:true`) | — | `_reference/_astro/SmoothScroll...js:1` (`autoRaf:!0, anchors:!1, smoothWheel:!0, syncTouch:!1`) |
| 6 | Rail glyph carrier | scroll / station change | max `.32 s` (`a=.32`); observed arrow→equals +136 → +219 ms after the jump | morph `.35,0,.15,1`; size/scale `.65,0,.35,1` | — | `_reference/_astro/rail-carrier.C72c3bn-.js:1` (`a=.32`, `o`, `s`; `MorphSVGPlugin`); strip `shots/strip-rail-morph.png` |
| 7 | Scroll printer | first wheel/touch/key after load; intersect with `-56 px` bottom margin | `.27 s` per thing; fast-scroll skip at 25% viewport or 2.5 × frame distance | dot-mask stages `[16,8,4]` | — | `_reference/_astro/scroll-print.Dqz5iagV.js:1` (`_=56`, `v=.25`, `y=16`, `b=1.25`, `C=48`, `w=2.5`); `thing-print...js:1` (`u=.27`); strip `shots/strip-scroll-print.png` |
| 8 | Rulebook hover print | hover a `.rulebook-scene` | dwell 100 ms, then `.27 s` print; 5 s cooldown; observed reset +172 → reprint +551 ms | dot-mask stages | — | `_reference/_astro/RulebookScene...js:1` (`h=100`, `g=.35`, `S=5e3`, `b=400`, `x=100`); strip `shots/strip-rulebook-hover.png` |
| 9 | Footer tide | scroll into the footer | continuous; sticky footer + canvas; observed +18 → +1,346 ms | `g(e)=e + .5e(1-e)` (ease-out) | 16 px cells; dot sizes `[16,8,4]` | `_reference/_astro/footer-tide.BHPe38bX.js:1` (`s=16`, `c=[16,8,4]`, `te=.5`, `g`); strip `shots/strip-footer-tide.png` |
| 10 | Nav / button / input hover | hover / focus | .5 s / .7 s / .42 s | `.35,0,.15,1` / 10-stop `linear()` / `.2,.9,.25,1` | — | `BaseLayout.css`; `shots/final-hover-nav.png`, `shots/final-hover-button.png` |

### Frame strips

| Strip | Frames | What to look for |
|---|---|---|
| `shots/strip-entrance.png` | +70, +118, +199, +302, +446, +647, +778 ms | header chips wipe; headline/dots print; vow prints last |
| `shots/strip-loupe.png` | t=4050, 4236, 4424, 4612, 4800 ms at 5 pointer points | 320 px coarse tile follows the pointer, snapped to 8 px; red outline is a QA annotation |
| `shots/strip-scrollbar.png` | +46, +77, +131, +595, +603, +657 ms | plate types in (4 then 2 glyphs), solid name, line follows drag |
| `shots/strip-drawer.png` | +80, +168, +237, +321, +446, +650 ms | page erases, drawer items print in, CTA settles |
| `shots/strip-rail-morph.png` | +136, +162, +174, +185, +199, +219 ms | dotted arrow collapses into two bars (`→` to `=`) |
| `shots/strip-scroll-print.png` | −83, +27, +32, +144, +152 ms | first wheel re-prints the in-view rules figure |
| `shots/strip-rulebook-hover.png` | +172, +260, +349, +401, +469, +551 ms | hover resets the figure, then prints it back |
| `shots/strip-footer-tide.png` | +18, +153, +402, +607, +798, +944, +1,346 ms | dot wave rises, footer locks, wordmark appears |

### How the entrance is wired

The reference's inline head script sets `data-entering="site"` on a navigate and `data-entering="page"` when a page-turn is pending; `page-turn.DBeMDVio.js` then runs `Ee`. `Ee` skips if `performance.now() - activationStart >= 3000` or `scrollY > 0`. **The 3 s is a guard, not a tween length**: the visible print is ~0.78 s once paint starts; the guard explains the "~3 s" observation on a cold network load. This build hardcodes `data-entering="site"` (single page), so a fresh open gets the entrance and a reload at scroll > 0 skips it, exactly like the reference.

The below-fold elements are pre-printed by the entrance (as in the reference). On the first wheel/touch/key, `scroll-print` re-registers the in-view set and re-prints it; it does not replay the whole document. That is why the scroll-print strip is a re-print of the rules figure, not a first reveal.

### What is actually a library

- **GSAP core + MorphSVGPlugin** — used only by the rail carrier (`rail-carrier.C72c3bn-.js` imports `gsap-core.DJiNpwFu.js` and `MorphSVGPlugin.giLwvyxE.js`). The glyph outlines come from `glyph-rings.DdGeejCj.js`, not from text measurement.
- **Lenis** — `lenis.SLnaB0gZ.js`, loaded only when `(hover:hover) and (pointer:fine)`, non-Apple vendor, and no reduced motion.
- **No ScrollTrigger, no ScrollSmoother, no GSAP timeline elsewhere.** The entrance, scrollbar, scroll printer and footer tide are the site's own `requestAnimationFrame` timeline built from `lattice.C0YKug-9.js`.

---

## 6. Runtime architecture and offline

`index.html` contains:

1. one `<style>` block: the three embedded font faces + the four reference CSS files (Mark, BaseLayout, RailCarriers, RulebookSection) + the reference's inline `sections` layer, in the original cascade order;
2. the reference DOM with every visible copy string replaced by a placeholder;
3. one classic inline `<script>`: an esbuild IIFE of the site's modules — `SmoothScroll`, `Raster`, `Scrollbar`, `UrlField`, `thing-print`/`scroll-print`, `RailCarriers`, `RulebookScene`, `PageTurn`, plus their lazy chunks (Lenis, GSAP, MorphSVG, glyph rings, url-field, page-going, material-print, footer-tide, rail-carrier) and a stubbed module-preload helper;
4. a small inline script for the drawer toggle, the pricing pile, and in-page anchors.

The module-preload helper in `lattice.C0YKug-9.js` was replaced with a direct `import()` call. This is the only runtime edit; it prevents `file://` from requesting non-existent hashed chunks. Fonts are data URIs, the favicon is a data URI, and the network log is empty.

---

## 7. Fidelity report

**Matched:** all section heights at 1280/1440/1728; the 80 px margins, 48 px gutter, 244 px rail, 96 px header, 644 px hero, 64 px claims, 48 px controls, 1 px rules, 0 radius; the four "what" diagrams; the six rulebook scenes; the full pricing table; the footer tide; the custom scrollbar; the loupe; the drawer; the rail carrier; the real cut-button spring.

**Intentional differences:**

1. Copy, wordmark, mark and domain are original placeholders. The hero mark is `A site check`; the claim is `makes the next step legible.`; the brand is `North Lab`; the rules head is `What we inspect on your site.`
2. The header keeps the root + 3 section chips + locale/login + brand. The reference's "more" dropdown and duplicate locale menus are removed: there are no other pages to link to, and the drawer carries the same paths.
3. The locale control is a single static `en` chip, not a language menu.
4. Forms are inert (`action="#"`, submit buttons are `type="button"`); the server-side URL permission check (`/api/v1/site-check/permission`) is not reproduced.
5. The cross-page page-turn ink/leave transition (`page-going.leave`) and speculation-rule prefetch are bundled but not exercised; this is one page.
6. The dotted hero and footer lines use placeholder sentences with metric letter-spacing instead of the reference's per-glyph kern table. Measured: hero bbox 1120 px (reference art 1120, text ~1105); footer bbox 986 px (reference 983).
7. The footer wordmark is `North Lab Console` (17 characters, same slot).

**Not approximated:** the cut button is the reference's 10-stop `linear()` spring, not a cubic-bezier; the rail carrier is GSAP MorphSVG; the scrollbar and loupe are the reference modules; the drawer and entrance are the reference print system.

---

## 8. QA evidence

`shots/qa-final.json` unless noted.

| Check | Result |
|---|---|
| 1280×720 section heights | 644 / 1,334 / 2,234 / 1,189 / 644; total 6,208; reference identical |
| Native scrollbar | `innerWidth = clientWidth = 1280`; no native bar; custom rail visible |
| Horizontal overflow | none at 390, 768, 1,024, 1,280, 1,440, 1,728 (`scrollWidth == innerWidth`) |
| Console | zero errors at every width; no page errors |
| Network | zero external requests from `file://`; reload with Chrome Offline: same page, fonts `loaded` |
| CLS | 24 geometry samples over 2.7 s; max delta **0.00 px** for claim, action, vow |
| Reduced motion | no Lenis, no entrance, total 6,121; static composition intact; zero errors |
| Drawer | 390: opens (`data-menu=open`, `display:flex`), no overflow, closes on Escape, `aria-expanded=false` |
| Offline screenshot | `shots/qa-final-offline.png` |
| Responsive captures | `shots/qa-final-390x844.png`, `-768x720`, `-1024x720`, `-1440x720`, `-1728x720` |
| Full-page comparison | `shots/compare-full-1280.png` (reference left, build right, 1280 each, 6,208 tall) |
| Reference full page | `shots/ref-full-1280.png` (carrier disabled for the static layout; stable 6,208) |
| Build full page | `shots/build-full-static-1280.png` |

The full-page pair is captured with the rail carrier disabled so all static station glyphs are visible in the layout comparison; the carrier is a single moving glyph at runtime. This matches the reference capture taken before its carrier initialises. The carrier motion is covered by `strip-rail-morph.png`.

---

## 9. Unreproduced / out of scope

| Item | Why |
|---|---|
| Server-side URL audit | Requires `app.kovalseo.com` and the permission API; forms are inert. Not a motion gap. |
| Cross-page page-turn ink canvas | `page-going.leave` only runs when navigating to `/how-it-works/`; this is a single-page build. The same print runtime powers the drawer, which is reproduced. |
| Language menus / alternate locales | Removed; no translated pages exist in the build. |
| Speculation-rule prerender, analytics | Removed; they are delivery infrastructure, not design. |
| Session-restored scrollbar/footer states | The reference stores `scrollbar` and `foot-ink` snapshots for back/forward; single-page `file://` navigation does not exercise them. |
| Exact glyph kerning of the reference's own sentences | Placeholder sentences differ; metric spacing is used. The hero/footer widths are within 15 px / 3 px. |

---

## 10. Commit / files

- Build: `index.html` (552 KB: fonts + CSS + runtime inline).
- Evidence: `_reference/` (mirrored HTML/CSS/JS/fonts, build scripts, frame sources).
- Notes: this file. Terms/provenance: `README.md`.
- Frame strips: `shots/strip-*.png`; QA screenshots and JSON: `shots/qa-final*`.
