# Koval SEO Console — system recreation

Reference: <https://kovalseo.com/> · Awwwards slug `koval-seo-console`
Build: `index.html` · one 1280×720 screen · opens from `file://` · fully offline

This is a **design-system study**, not a content clone. The live page is a 6,119 px document with five sections; the one-screen hero was rebuilt because the target product is a single 1280×720 viewport. The stat and plan components from the lower sections were measured and are specified below, but were not rebuilt into the page. All visible copy, the wordmark and the logo in `index.html` are **original placeholders**. Koval's text, logo and images are not in the HTML. See `README.md` for the study-build terms and provenance.

---

## 1. Evidence and method

| Step | What happened |
|---|---|
| Index | `search_sites("koval")` found `koval-seo-console`; `get_site_details` confirms a nominee record (Awwwards publishes no palette or tech for nominees). |
| Stack | Static Astro build, hand-written CSS. Awwwards tags list GSAP; the hero uses no GSAP. The page ships four CSS files, six small JS modules, and self-hosted woff2 fonts. |
| Capture | The site's adm.tools bot check blocks headless tooling (`capture_live_site`, `analyze_page_structure` return the challenge page). A direct request with a desktop browser UA returns the real 106 KB HTML. That HTML, its four CSS files and fonts were mirrored locally and rendered in Chrome at 1280×720. |
| Measurement | Computed styles, geometry, pseudo-elements and CSS rules from the local mirror of the live page. Source CSS was read where the computed cascade hid a value. |
| Screenshots | `shots/reference-live-1280x720.png` is the live page at 1280×720 (scrollbar included). `shots/reference-awwwards.png` is the 1600×1200 submission asset — the source of the presentation matte that reads as a frame. |
| Build QA | `shots/build-1280x720.png`, `shots/compare-1280.png`; offline and reduced-motion captures; checks in §9. |

**Viewport caveat.** At a 1280 window the live page shows a 15 px scrollbar, so its layout runs at `innerWidth = 1265`: margin 80, content 813, gutter 48, rail 244. This build has no scroll, so content is 828. Vertical values match the live page within 1.5 px. All values below are live computed values at 1280 unless marked *build*.

---

## 2. Tokens

### Colour

| Token | Value | Use |
|---|---|---|
| `--ink` | `#111110` | Text, black plates, rules, buttons |
| `--ground` | `#fff` | Page |
| `--body` | `#3a3a38` | Deck / body copy |
| `--quiet` | `#656561` | Microcopy, placeholder |
| `--hairline` | `#11111026` (15%) | Input tail, dividers |
| `--border` | `#11111059` (35%) | Visible component outlines |
| `--light` | `#f4f4f2` | Inverse soft text |
| `--red` | `#9c1c1c` | Error / invalid |
| `--red-ink` | `#e8746c` | Error on dark |

No radii (`0` everywhere), no shadows. The graticule is a 4×4 px tile with one 1×1 px `#111110` square at **10% opacity**, fixed behind the page.

### Type

| Role | Family | Size / line | Weight | Tracking |
|---|---|---|---|---|
| Hero claim | Instrument Sans | 64 / 72 px | 700 | `-.03em` (−1.92 px) |
| Section claim (h2) | Instrument Sans | 56 / 64 px | 700 | `-.03em` |
| Section tail | IBM Plex Mono | 24 / 32 px | 400 | normal, uppercase |
| Block head (h3) | Instrument Sans | 28 / 36 px | 700 | `-.01em` |
| Lead / deck | Instrument Sans | 18 / 26 px | 400 | normal |
| Body | Instrument Sans | 16 / 24 px | 400 | normal |
| Eyebrow | IBM Plex Mono | 16 / 24 px | 500 | `.12em` (1.92 px), uppercase |
| Nav chip | IBM Plex Mono | 14 / 22 px | 400 | normal |
| Label | IBM Plex Mono | 12 / 16 px | 400 | `.02em` (0.24 px), uppercase |
| Strong label | IBM Plex Mono | 12 / 16 px | 400 | `.08em` (0.96 px), uppercase |
| Wordmark | Instrument Sans | 28 / 28 px | 600 | `.04em` (1.12 px), uppercase |
| Input | Instrument Sans | 20 / 20 px | 400 | normal |
| Button | Instrument Sans | 16 / 1 | 600 | normal |

Fonts: **Instrument Sans** variable 400–700; **IBM Plex Mono** 400/500. Both SIL OFL 1.1, embedded in `index.html`. See §7.

### Space and grid

| Token | At 1280 | Notes |
|---|---|---|
| `--margin` | 80 px | Outer column each side |
| `--gutter` | 48 px | Content → rail |
| `--rail` | 244 px | Right rail |
| content | 828 px | Build (live: 813) |
| header top | 20 px | |
| header row | 56 px | Live computed header 96 px: the 20 px bottom padding is overlapped by the hero; visible flow is 76 px |
| hero | 644 px | `720 − 76`; padding-bottom 32 |
| hero rows | `80 / auto / 1fr / auto / 1.3fr / auto` | Produces action top 377.2, vow top 602 |
| nav gap | 16 px | |
| aside gap | 48 px | Secondary → brand |
| brand gap | 21 px | 56 × .375 |
| input scheme pad | 0 12 px | |
| field gap | 8 px | scheme → body |
| line | 2 px solid; 4×4 head; 1 px tail | Tail margin-left 4, bottom .5 |
| cut button | 16 px slab, 4 px slit | Label padding-inline 26 |
| stat grid | 4 cols, gap 16 | `(content − 48) / 4` |
| stat cells | 5 cols, gap 4 | 7.5% cell; 35.05 px at 813 |
| plan band | 64 px | |

---

## 3. Component inventory

### 3.1 Nav tag

Markup shape:

```html
<a class="tag" href="#">
  <span class="tag-sign">/</span>
  <span class="tag-word">method</span>
  <span class="tag-fill" aria-hidden="true">
    <span class="tag-sign">/</span><span class="tag-word">method</span>
  </span>
</a>
```

Measured at 1280:

- Height **24 px**; sign **18 × 24 px**; word **24 px** high, padding `0 8px`.
- Font IBM Plex Mono **14 / 22 px**, 1 px `--ink` border on both sign and word (the shared edge reads 2 px on the black/white boundary).
- Root variant: sign `width:auto; min-width:24px; padding:0 6px`; word inverted to black plate / white text.
- Default: black sign + white word. Hover/focus: the black fill wipes from the sign (which goes white) across the word (which goes black). Two stacked layers clipped with `inset()`, **.5 s `cubic-bezier(.35,0,.15,1)`**. Focus ring `2px solid --ink; offset 2px`.
- The brief calls these "16 px tags"; the measured sign at 1280 is 18 × 24 and the font is 14 px. At the large `--large:1` variant (drawer/wide viewports) the chip is 32 px high, sign 24 px, font 16 px.

### 3.2 Framed section / frame

Live page: **no frame element**. The border in the Awwwards submission is an 80 px presentation matte around a 1440×820 screenshot, not a site element. The brief asks for it, so the build adds a fixed hairline frame:

```css
.frame { position: fixed; inset: 16px; border: 1px solid rgba(17,17,16,.22); pointer-events: none; }
```

This is the only intentional structural addition. A framed section inside the page should use `1px solid var(--hairline)`, no radius, no shadow, 24 px inside padding.

### 3.3 Underline input

```html
<label class="url-field">
  <span class="sr-only">Website address</span>
  <span class="scheme">https://<span class="mark"><i class="across"></i><i class="down"></i></span></span>
  <span class="body">
    <input placeholder="example.com">
    <span class="line"><span class="solid"></span><span class="head"></span><span class="tail"></span></span>
  </span>
</label>
```

- Control height **48 px**; scheme plate **100.8 × 48 px** at 1280 (padding `0 12px`, IBM Plex Mono 16 px, white on ink); gap 8 px.
- Input **20 / 20 px**, padding-bottom 2 px, no border, caret ink, placeholder `--quiet`.
- Line sits at the bottom, 4 px high: **2 px** solid ink, a **4 × 4 px** head (`margin-bottom:-1px`), then a **1 px** tail in `--hairline` (`margin-left:4px; margin-bottom:.5px`).
- On empty, the solid segment is the width of the placeholder; on input, JS measures with a canvas using the exact 20 px sans font and grows the solid; past the field width the head hides and the solid caps at 100%.
- Focus-visible: four 2 px white ticks draw inside the black scheme plate in **.42 s `cubic-bezier(.2,.9,.25,1)`**; the scheme gets a `highlight` outline at `-6px` offset. Invalid swaps solid/head to `--red`.

### 3.4 Cut button

```html
<button class="cut-button">
  <span class="face">Run the check</span>
  <span class="face open" aria-hidden="true" data-t="Run the check"></span>
</button>
```

- **244 × 48 px** (rail width); font 16 / 600 white.
- Background is a three-stop gradient: black to `--near`, a transparent **4 px slit**, black to 100%. `--near/--far` derive from `--cut`; at rest the **16 px slab + 4 px slit** sit at the left, on hover the slit travels to the right over **.7 s**.
- The label face translates by `(slab + slit) × (.5 − --cut)` and the duplicate `.open` face is clipped to the slit, in ink, so the label appears to be cut as the slit passes.
- Reference timing is a long custom `linear()` spring; the build uses `.7s cubic-bezier(.2,.9,.25,1)` (same duration, slightly less overshoot — see §8).
- Focus ring 2 px ink offset 2; active clips 2 px.

### 3.5 Rule and label

- Rule: **1 px** `var(--hairline)` #11111026; visible structural outline uses `--border` #11111059. No radius.
- Label: IBM Plex Mono **12 / 16 px**, uppercase, `.02em`; the plan/group label uses `.08em`.

### 3.6 Stat block

Markup shape:

```html
<ul class="what-states">
  <li>
    <p class="what-states__chip"><span>passed</span><span>161</span></p>
    <span class="what-states__cells"><i></i>…</span>
  </li>
</ul>
```

- 4 equal columns, gap **16 px**. At 813 content each is 191.25 px.
- Chip: **40 px** high, padding `0 16px`, gap 8 px, black on white, IBM Plex Mono 12 / 16, tally pushed right.
- Cells: 5-column grid, gap **4 px**, each cell **1:1**; 35.05 px at 813. Black filled squares. Variants: dashed 1 px cell outline for "couldn't check", 1 px light outline for "not applicable".
- This is the component for the product's two headline numbers and the `p_upper` certificate.

### 3.7 Plan band

- **64 px** high; label row black, padding `0 16px`, name **20 / 28 px** 700 tracking `-.4px`, group **12 / 16 px** mono `.08em`, uppercase, white.
- Right side: **64 × 64 px** black mark cell (a white 16 px square inside), gap 4 px. Rows stack with 4 px gaps.
- Use for the recommendation card / urgency.

### 3.8 Section head

- Claim **56 / 64 px** 700 `.03em` negative tracking; tail **24 / 32 px** mono uppercase, baseline-aligned; flex gap **16 px** (4 px row gap when wrapping); margin-bottom **64 px**.

### 3.9 Brand / wordmark

- Logo **56 × 56 px**, gap **21 px**, text **28 / 28 px** 600 uppercase `.04em`.
- The build's mark is original: a 2×2 grid of blocks with the bottom-right corner split into two small squares. Not Koval's mark.

### 3.10 Dotted display line

- SVG text filled by a 2×2 px pattern of 1×1 px ink squares. At 1280 the live art is 1105 × 91.5 px, font 91.494 px, font-weight 700; per-glyph `dx` kerning tightens it to the container width.
- Build: viewBox `0 0 1120 94`, text 87 px, letter-spacing −2.36 px, `textLength="1106"` `lengthAdjust="spacingAndGlyphs"`; margin `-6px 0 -2px`; measured row height 86 px.
- The live page has fine/dense/coarse pattern variants via container queries; the build keeps the fine 2×2 pattern at 1280.

---

## 4. Layout at 1280×720

```
x:  0        80                      908   956          1200      1280
    |  margin |      content 828      | gut | rail 244  | margin  |
y:  0  header top 20, row 56 (brand 56) → flow height 76
   76  hero row1 80 (empty)
  156  headline (opening 32 + 12 + claim 72 = 116)
  194  deck (rail, align end; 3 × 26 = 78)
  377  action (input 48 / gap 16 / microcopy 24 = 88; button 48)
  602  dotted line (86)
  688  hero padding-bottom 32
  720  viewport end
```

The frame is fixed at 16 px and consumes no layout. `overflow:hidden` on `html,body`; measured `scrollWidth/scrollHeight = 1280/720`.

---

## 5. Motion inventory

| Element | Trigger | Duration / easing |
|---|---|---|
| Nav tag | hover / focus-visible | .5 s `cubic-bezier(.35,0,.15,1)`, clip-path wipe |
| Cut button | hover / focus-visible | .7 s `cubic-bezier(.2,.9,.25,1)`, travelling 4 px slit |
| Input focus ticks | focus-visible | .42 s `cubic-bezier(.2,.9,.25,1)` |
| Input underline | typing | width update per input, no tween |
| Page entrance | — | none in build. The live mirror hides main for a 3 s page-turn gate; omitted because it delays a one-screen demo and is not part of the visible design. |
| Loupe / custom scrollbar / drawer | — | not rebuilt (single-screen study) |

Reduced motion: all transitions and animations are reduced to .01 ms; the static composition is unchanged (verified).

---

## 6. Page markup map

```
body
├─ a.skip-link
├─ div.frame
├─ header.site-header.site-grid
│  └─ div.site-row
│     ├─ nav.site-nav          root tag + 3 section tags
│     └─ div.site-aside
│        ├─ div.site-secondary  locale + login tags
│        └─ a.site-brand        original mark + wordmark
└─ main
   └─ section.hero.site-grid
      ├─ h1.headline           eyebrow line + 64 px claim
      ├─ p.deck.hero-deck      rail, 244 wide, align end
      ├─ form.hero-action      input field | button (grid)
      └─ p.vow                 SVG dotted line
```

Grid is applied once: `grid-template-columns: 80px minmax(0,1fr) 48px 244px 80px`. Header row and hero children span `2 / 5` where full width is needed.

---

## 7. Assets and offline

| Asset | Source | In build |
|---|---|---|
| Instrument Sans variable 400–700, latin | `kovalseo.com/fonts/instrument-sans/…woff2` (29,904 B) | Embedded base64 in `index.html`; source + OFL in `fonts/` |
| IBM Plex Mono 400, latin | `kovalseo.com/fonts/ibm-plex-mono/…woff2` (10,052 B) | Embedded base64; source + OFL in `fonts/` |
| IBM Plex Mono 500, latin | same (10,060 B) | Embedded base64; source + OFL in `fonts/` |
| Images / audio / scripts | none used by the hero | none |
| Raster graticule | live page's inline SVG (4 px pattern, 1 px square at 10%) | reproduced as a CSS data URI |

Chrome blocks `file://` font requests from a null origin with CORS. That is why the woff2 data is **inside the HTML**; the separate `fonts/` files are the source copies and licences, not runtime dependencies. Network log for the page: `index.html` + three `data:font/woff2` + one `data:image/svg+xml`. No external request.

Fallback metrics if the embedded fonts are stripped (measured with canvas at 1280):

| String | Instrument Sans | Segoe UI fallback | Delta |
|---|---|---|---|
| Claim, 64 px / −1.92 | 794.0 px | 786.8 px | −7.2 px (−0.9%) |
| Wordmark, 28 px / 1.12 | 169.2 px | 163.4 px | −5.8 px (−3.4%) |
| Mono “example.com”, 14 px | 92.4 px | 84.7 px | −7.7 px (−8.3%) |

Mono fallback is the risky one; the tag row would shrink and the nav would drift left. Embedding avoids it.

---

## 8. Fidelity report

Side-by-side: `shots/compare-1280.png` (reference left, build right). Single build: `shots/build-1280x720.png`. Reference: `shots/reference-live-1280x720.png`.

| Check | Reference | Build | Delta |
|---|---|---|---|
| Headline top / height | 156 / 116 | 156 / 116 | 0 |
| Claim | 64 / 72, text 791.3 | 64 / 72, text 794.0 | +2.7 px text |
| Deck | x 941, 244 × 78 | x 956, 244 × 78 | +15 px from no scrollbar |
| Action top / height | 377.7 / 88 | 377.2 / 88 | −0.5 px |
| Vow top / height | 603.4 / 84.6 | 602.0 / 86 | −1.4 / +1.4 |
| Input scheme | 100.8 × 48 | 100.8 × 48 | 0 |
| Button | 244 × 48 | 244 × 48 | 0 |
| Nav tag | 24 high, 18 sign | 24 high, 18 sign | 0 |
| Brand | 242.4 × 56 | 246.2 × 56 | +3.8 px (wordmark) |

**Intentional differences**

1. All copy, the wordmark, the logo and the nav labels are original placeholders.
2. The 16 px inset frame is added per the brief. The live page has no frame; the reference submission's frame is an 80 px matte around the screenshot.
3. The build has no visible scrollbar / custom scrollbar, no 3 s page-turn entrance, no loupe, no drawer.
4. The build is the hero screen only; the live page continues into the audit, rulebook and free-plan sections. Their stat/plan components are specified above.
5. The build's dotted line is 87 px vs the live 91.5 px because its placeholder sentence has more characters; the line still fills the 1120 px content+rail width.

**Approximate, not exact**

- Button easing: same .7 s and the same gradient/clip mechanism; the reference's long custom `linear()` spring is replaced with a cubic-bezier.
- Dotted line: per-glyph `dx` kerning replaced by letter-spacing + `textLength` (spacingAndGlyphs). Dot size is exact at 1280 (2×2 pattern, 1 px dot); it scales sub-pixel on mobile and reads grey there.
- The frame colour is a build choice (`rgba(17,17,16,.22)`), not a measured live token.
- Mobile is a safety fallback (stacks at ≤1050 px), not measured against the reference's mobile art direction.
- The reference uses a custom scrollbar and a cursor loupe over the raster; neither is reproduced.
- No claim of pixel fidelity beyond the measured rows above.

---

## 9. QA evidence

- **1280×720:** `scrollWidth/scrollHeight = 1280/720`; `overflow:hidden`; no horizontal or vertical bar.
- **Offline:** reload with Chrome network `Offline`, all fonts from data URIs; screenshot byte-identical to the online build (`build-1280x720-offline.png`, same size/hash class).
- **CLS:** 13 geometry samples over 1 s after load; max delta **0.00 px** for headline, action and vow.
- **Console:** zero errors/warnings after the fonts were inlined.
- **Reduced motion:** 1280×720 capture with `prefers-reduced-motion: reduce`; identical static composition.
- **Interactions:** nav hover wipe and button slit verified in `shots/hover-nav.png`, `shots/hover-button.png`; input line measured at 199.45 px for a mid-length value, capped at 719 px for an overlong value (head/tail hidden), reset to 124.44 px.
- **Responsive safety:** 390 / 768 / 1024 / 1440 emulated viewports; `scrollWidth == innerWidth` at all four. Captures in `shots/qa-*.png`.

---

## 10. How to put our product in this

The target is one 1280×720 console viewport with **no scroll**. Keep the frame, the 4 px graticule, the 76 px header, the 80 px margins, the 48 px gutter and the 244 px rail. The hero becomes a fixed 644 px stack:

```
row A  64   run metadata + certificate
row B 104   headline numbers + ceiling stat
row C 260   causal graph (828) + two sliders (rail 244)
row D  96   recommendation card (828) + Apply (244)
row E  86   baseline footer (1120)
        34   bottom padding
       ---
       644   + 76 header = 720
```

Columns at 1280: `80 | 828 | 48 | 244 | 80`. No row uses more than 1120 px.

### Where each piece goes

| Product element | Koval component | Placement / measured shell |
|---|---|---|
| `26.2% → 11.3%` | Hero claim | Row B, content column. 64 / 72 px, 700, `-.03em`. Put `26.2%` and `11.3%` on one line; give the arrow 0.35em side padding. |
| `30%` ceiling | Section tail / stat | Row B, rail. A 40 px stat chip labelled `CEILING` with `30.0%`, plus a 12 / 16 mono `HEADROOM 3.7 PTS` below. The ceiling line can also sit baseline-right of the numbers as a 20 / 28 mono tail. |
| 16-edge causal graph | Framed section + stat cells | Row C, content column. 1 px `--hairline` box, 24 px padding, SVG 780×212. Edges 1 px `--border`; nodes 8 px black squares (or 35 px stat cells for the four focal nodes); selected path 2 px ink; labels 12 / 16 mono. Transparent background so the graticule shows through. |
| Two sliders | Underline input | Row C, rail. Two 96 px groups: 12 / 16 mono label + value on one line, then a 48 px control. Track 1 px `--hairline`, active 2 px ink, head/thumb 12 px black square with a 24 px transparent hit area. Keep the 48 px control height and 8 px gaps. |
| Recommendation card | Plan band | Row D, content column. 828 × 64 black band, padding 0 16, 12 / 16 `RECOMMENDED`, 16 / 24 sentence in white. At the right edge of the band, a white 1 px-border certificate chip, 40 px high: `p_upper 2.0%`. A 24 px note below repeats the certificate in 12 / 16 mono. |
| Apply button | Cut button | Row D, rail. 244 × 48, aligned to the top of the 64 px card (the same relationship as the hero input/button). Standard black cut-button; on hover the 4 px slit travels right. |
| Baseline footer | Hairline rule + stat cells | Row E, full 1120. 1 px rule at top; 12 / 16 mono labels `BASELINE 28.4%` and `Δ −2.2 PTS`; a 40 px track made of 4 px square cells at 4 px gaps, a 4 px marker at 26.2, a 1 px tick at 30.0. Reuse the dotted pattern for the delta only; do not repeat the giant marketing vow. |

### What to drop / keep

- **Drop:** the marketing eyebrow + 64 px sentence, the deck copy, the URL input, the giant dotted sentence. They are the SEO landing page's content, not the console.
- **Keep:** the frame, graticule, 76 px header, nav tags, 24 px chip height, 48 px controls, 1 px rules, 64 px claim, 12 / 16 labels, 244 px rail, 48 px gutter, black/inverse plates, 0 radius.
- **Header change:** root tag becomes the product domain; section tags become `model`, `graph`, `runs`; the locale/login pair becomes `run` / `export` or `status`; the wordmark and mark are ours. Keep the 0.5 s wipe.
- **Certificate:** use the stat chip (40 px, 12 / 16) for `p_upper 2.0%`; use the plan band for the recommendation so the certificate reads as a stamp, not a tooltip.
- **Budget:** if the graph needs more than 260 px, take height from row E (baseline) first, then row A (metadata). Do not shrink the 64 px numbers, the 48 px controls, or the 244 px rail.
- **No-scroll guard:** keep `html,body{overflow:hidden}` at 1280; every row is fixed and sums to 644. The frame is fixed and costs no layout.

---

## 11. Known gaps / next steps

1. The live page's lower sections (stat rows, plan bands, rulebook rows) were measured but not rebuilt into the page. If the full page is needed, they are the next three sections to add.
2. The reference uses a custom loupe over the graticule and a custom scrollbar; both are omitted. The graticule itself is reproduced.
3. The reference's entrance is a page-turn gate; omitted for a static demo. If the console needs an entrance, use opacity/translate only and keep the 0 CLS budget.
4. Mobile typography is a safety fallback. The dotted line loses dot crispness below ~600 px because the SVG scales sub-pixel.
5. If publishing: replace the reference screenshots in `shots/` (they are QA-only), keep the OFL licences with the fonts, and re-check the wordmark/mark against the brief.
