# Design references — single-screen chiller-plant console

Research date: 2026-12-03. Target: 1280×720, no scroll, vanilla JS + SVG.
Source: awwwards MCP (`search_sites`, `get_site_details`, `export_design_tokens`) plus
full-size screenshots. Every colour and type size below was read from the live page's
computed styles, not guessed from a thumbnail.

The screen is already 70% right: warm cream ink, amber accent, mono status line, three-tier
hero. The problem is not the palette. It is that the *rules* are soft (2px amber bar, 6–14px
radii, panel-in-panel), the *labels* are prose, and *nothing is aligned to a measured edge*.
Everything below is a correction of those three things.

---

## 1. References

### 1.1 FieldRank — `field-rank`
https://www.fieldrank.run

A live rankings database: two tables of 1,238 finishes on a cream field, no cards-in-cards,
no gradients. The closest thing on awwwards to a real data product rather than a chart on a
portfolio.

**Steal — the row grammar.**
Column header: 10px mono, uppercase, `letter-spacing: 1.4px`, colour `#6B6862`, sitting 8px
above a 1px rule. Row: 14px sans, 36px tall, rank numeral in mono at 30% opacity, last column
right-aligned in mono with tabular figures. No row fills, no zebra stripes, no row borders —
only the header rule and a closing rule. Card index `01 / 02 / 03` at 10px mono.

Monday change: convert every label in the app from sentence case 8px mono to 10px uppercase
mono at `+0.14em`, and right-align every unit and every timestamp.

*Verified:* screenshot + tokens (Geist / Geist Mono, 56px single display size, 1px borders).

---

### 1.2 Grids — `grids-1` (Site of the Day, 7.63)
https://grids03.obys.agency/

A black-and-white index of grid experiments. It is literally a table: number in the margin,
title, description, duration right-aligned, then a 2px full-bleed rule, then the next group.

**Steal — the ruled index, and the 2px group rule.**
`05` in the left margin at 10px mono, title at 13px, `−30:00` right-aligned at 10px mono.
Groups are separated by a 2px black bar that runs the full width of the column — the *only*
2px element on the page. Nothing is boxed.

Monday change: replace the panel borders on `Causal graph` and `What if` with a single
full-width 2px rule above each section title, and delete the rounded panel containers.

*Verified:* screenshot + tokens (`#0f172a #94a3b8 #ffffff #2563eb #17233b #c54545`, Inter,
1px borders, zero shadows).

---

### 1.3 Koval SEO Console — `koval-seo-console`
https://kovalseo.com/

A tool landing page that refuses to look like a landing page: one hairline frame inset on a
faint square graticule, black square tags for navigation, and the product input drawn as a
single underline.

**Steal — the frame-on-graticule and the square tag.**
The whole viewport is one 1px rectangle floating 24px inside the page edge, over a 24px square
grid at ~4% opacity. Navigation items are 16px solid black squares with 9px white caps at
`+0.16em`. Inputs are a 1px bottom rule with a black square prefix — never a rounded field.

Monday change: wrap the screen in one hairline frame with 24px of graticule visible outside
it, and turn the three status words in the masthead into square tags.

*Verified:* screenshot + tokens (same custom properties as Grids — same studio system; treat
as one confirmation, not two).

---

### 1.4 The grid to the page — `the-grid-to-the-page`
https://consider.digital/story/

A scroll story about electricity, drawn entirely in 1px SVG: wind, solar, nuclear, gas, with
mono annotations and one amber dot marking the current sample.

**Steal — the annotation-with-leader and the spec footer.**
`alternating current · 50 Hz` set at 11px mono, `+0.28em`, connected to the sine by a 1px
leader that ends in a 4px amber dot. The footer is a single line of measured facts —
`1 request · 14 kB · 0 images · 0 fonts · 0 tracking · ≈ 0.01 g CO2e per view` — with a tiny
bar meter. Nothing is decorated; every mark is a measurement.

Monday change: put the footer comparison on one 11px mono line with `·` separators, and give
the bidirected confounder edge a 1px leader to a 9px label with a dot at the tip.

*Verified:* screenshot + tokens (`#0e1113 #cfc8ba #7a7568 #b5afa2 #0000ee #d9a441 #8fb896`;
system-ui + ui-monospace; letter-spacing up to 3.8px; zero radii, zero borders — all strokes).

---

### 1.5 Clinia — `clinia`
https://clinia.com

The only reference here with a real causal graph. Warm paper `#f9f7f2`, a 12-node health graph
with 9px mono caps node labels, relationship types in tiny outlined pills, and one orange
highlight on the active node.

**Steal — graph label hierarchy.**
Node = 4px dot + 9px mono uppercase label at `+0.02em`. Edge type = 8px caps in a 2px-radius
pill with a 1px border, placed *on* the edge, not beside it. Exactly one saturated element on
the whole canvas: the active node's 2px `#ff5c00` outline. `#ff5c00` appears once in the entire
computed palette — count 1.

Monday change: label all 16 edges with an 8px outlined pill, colour all nodes `--ink-3`, and
spend the only saturated outline on the intervention path.

*Verified:* screenshot + tokens (`#f9f7f2 #1a1a1e #95795c #ecd9b9 #ff5c00` ×1; Circular Mono
at 9px; radii 2/4).

---

### 1.6 DOT Audio Recorder — `dot-audio-recorder`
https://plastic.audio/dot/

A Mac recorder's hero panel is a real instrument face: a 45px timecode, a waveform with chord
labels, and a clip table. Near-black panel on cream type.

**Steal — the dominant readout and its metadata strip.**
`0:03.5` at 45px, with the fractional digit at ~45% opacity so the eye lands on the seconds.
Under it, four label-above-value cells — `Key / F maj`, `Tempo / 100 BPM`, `Source / Mac audio`,
`Recorded / Today, 2:28 PM` — at 9px label, 13px value, separated by 12px of air, not by boxes.
Clip table rows are 11.5px with right-aligned durations.

Monday change: set `11.3` at 128px with the `%` at 0.3em in `--ink-3`, and put `p_upper 2.0%`,
`2/311`, `₹10`, `08:41` in a four-cell metadata strip underneath.

*Verified:* screenshot + tokens (`#0a0908 #f2f0ea #da291c #35bd82`; 1px solid + 1px dashed;
radii 24/8/999 — note the panel itself uses 8, the marketing shell uses 24).

---

### 1.7 RTM Audio — `rtm-audio`
https://www.rtmaudio.com

A photographed hardware equaliser: engraved caps labels above every control, tick scales around
every knob, values under each control.

**Steal — control anatomy.**
Label above (9px caps, `+0.12em`, `--ink-2`), then an 11-tick rail (1px, 6px long, `--rule`),
then the thumb as a 2px × 12px filled bar — not a circle with a shadow, then the value below in
mono with the unit as a separate dimmed span (`55` + `%`). A control group is one outlined
sub-panel with its label at top-left, never a card with a shadow.

Monday change: restyle both sliders to a tick rail + 2px bar thumb, value below in mono, unit
dimmed. This single change does most of the work of making the screen read as equipment.

*Verified:* screenshot + tokens (`#f0e9dc #d6c5a3 #0e0f10 #b08b5c`; JetBrains Mono present;
letter-spacing 0.22–2.05px on caps).

---

### 1.8 Atlas by Vaonis — `atlas-by-vaonis`
https://vaonis.com/pages/product/atlas

"The instrument you won't outgrow." A precision optical instrument, presented with 10px caps
labels, 1px rules, and exactly one saturated fill on the entire page.

**Steal — the single saturating action.**
The palette is 13 near-blacks and greys, one white, and `#009aff` used twice: the primary
button block and its hover. Everything else earns attention through size and rule weight.
A callout is a 1px leader ending in a dot, never an arrow or a tooltip bubble.

Monday change: make `APPLY` the only filled amber rectangle on the screen. The `CERTIFIED`
stamp becomes a 1px amber outline with 9px amber caps, not a second filled block; the
recommendation card loses its accent bar and keeps only the stamp.

*Verified:* screenshot + tokens (`#141414 #323232 #009aff` ×2; Montserrat 10px caps; 1px
borders; radii 5/8; zero shadows).

---

## 2. Token set

### Colour — 11 tokens, warm-black bench, one accent

| Token | Hex | Job | From |
|---|---|---|---|
| `--bg` | `#0B0C0B` | page field | RTM `#0e0f10`, DOT `#0a0908` |
| `--surface` | `#121413` | panel field, one step up | app `#151918`, de-greened |
| `--surface-2` | `#171A18` | control wells, hover only | app `#121615` |
| `--rule` | `#2A2E2B` | every 1px divider | app `--line`, warmed |
| `--rule-strong` | `#3F4641` | section rules, frame | app `--line2` |
| `--ink` | `#F2F0EA` | primary text, dominant number | DOT cream |
| `--ink-2` | `#A8A29A` | labels, secondary values | DOT `#a39f98` |
| `--ink-3` | `#6E6A63` | units, axes, inactive nodes | DOT `#6b6862` |
| `--amber` | `#D9A441` | the intervention; the one accent | grid-to-page |
| `--red` | `#DA291C` | ceiling breach, only | DOT signal red |
| `--green` | `#8FB896` | certified / realised, only | grid-to-page |

**Colour rules (these are the system, not the palette):**

1. Amber is a *pointer*, not a theme. It appears on: the predicted number, the intervention
   path, the active slider thumb, the Apply fill. Nowhere else. Count them — if more than four
   amber marks are visible, delete one.
2. Red means "this crosses 30%", nothing else. Never red for errors of the UI, never red text
   in the footer.
3. Green means "certified or realised", nothing else.
4. The bidirected (confounded) edge is `#C9875F` at 1px dashed — the only third hue, and only
   in the graph.
5. No hue is allowed to be a gradient stop. The screen has zero gradients.
6. No pure black, no pure white, no blue. The current file's `#0f1211` and `#2a312d` carry a
   green cast; move to `#0B0C0B` / `#2A2E2B`. That one substitution is most of the "ugly".

### Type

**Family rule — two roles, zero downloads.**
Every reference pairs a grotesque for language with a mono for measurements (Geist / Geist
Mono, system-ui / ui-monospace, Söhne / JetBrains Mono, Circular / Circular Mono). Copy the
pairing, not the fonts — all four are licensed webfonts and the demo runs offline.

```css
--font-ui:  system-ui, "Segoe UI Variable Text", "Segoe UI", Roboto, Arial, sans-serif;
--font-num: ui-monospace, "Cascadia Mono", Consolas, "SF Mono", Menlo, monospace;
/* numerals only */ font-variant-numeric: tabular-nums slashed-zero;
```

Both stacks resolve locally on Windows, macOS and Linux; the worst case is a metric shift of
a few percent in the mono, which is why every numeral sits in a fixed-width or right-aligned
slot. Do not put Bahnschrift, Inter, Geist or any `@font-face` in the critical path.

| Role | px | Weight | Tracking | Case | Family |
|---|---|---|---|---|---|
| Edge-type pill, stamp caps | 9 | 500 | +0.14em | upper | num |
| Column header, axis, tag | 10 | 400 | +0.12em | upper | num |
| Metadata, footer, tick label | 11 | 400 | +0.04em | upper | num |
| Body, table row, slider label | 13 | 400 | 0 | sentence | ui |
| Panel title, recommendation action | 15 | 500 | −0.01em | sentence | ui |
| Section title | 18 | 500 | −0.01em | sentence | ui |
| Supporting figure (ceiling, band ends) | 28 | 300 | −0.02em | — | num |
| Secondary hero figure (risk now) | 48 | 300 | −0.03em | — | num |
| Dominant figure (after) | 128 | 300 | −0.04em | — | num |

Line-height: `1.0` for every numeral, `1.25` for 13px text, `1.1` for 15–18px titles.
The dominant number is the only thing above 48px. If a second element is 128px, the
composition is gone.

### Spacing, grid, radii, borders

- **Base 4px.** Allowed: 2, 4, 8, 12, 16, 24, 32, 48, 64. No 5s, 10s or 15s except a 2px
  optical nudge under a rule.
- **Frame at 1280×720:** 24px side margins, 16px top, 20px bottom. 12 columns, 20px gutters.
- **Vertical bands:** masthead 36 / hero 168 / body 1fr (min 300) / action 216 / footer 28,
  with 12px gaps. This is the whole page.
- **Radii:** `0` on every field, panel, button and frame. `2px` on pills and tags only.
  `50%` on the 4px live dot only. The current 8–14px radii are the loudest "template" signal.
- **Borders:** always `1px solid var(--rule)`; never 2px, never a colour. Group separation is
  a 2px *gap of background* then another 1px rule (double rule), or a single full-bleed 2px
  rule as in Grids. Emphasis comes from `--rule-strong` and full-bleed width, not thickness.
- **Shadows:** none. Elevation is one surface step (`--bg` → `--surface`) and nothing else.
- **One 2px element allowed on the page:** the amber top bar, 2px, full width. Keep it; it is
  the "power" light. Everything else is 1px.

---

## 3. Three layouts

All three assume the existing DOM: masthead, three hero numbers, graph, two sliders + band,
recommendation with stamp, Apply, footer.

### A — Bench instrument (rail on the right)

```
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ CAUSALTWIN  COOLING LOOP 04      t 04:12:07   τ 0.82   RISK 0.61        ● LIVE 04:12 │
├─────────────────────────────────────────────────────────────┬────────────────────────┤
│ RISK NOW        AFTER ₹10 VALVE                CEILING      │ RECOMMENDATION         │
│ 26.2 %          11.3 %                          30 %        │ swap valve · ₹10       │
│ ▁▂▃▅▆▇          ███████████████  ← dominant     ──────      │ p_upper 2.0%  (2/311)  │
│                 band 8.9 – 13.6                −18.7 pts    │ ┌────────────────────┐ │
│ ──────────────────────────────────────────────────────────  │ │ CERTIFIED   08:41  │ │
├──────────────────────────────────────┬──────────────────────┤ └────────────────────┘ │
│ CAUSAL GRAPH   16 edges · 12 nodes   │ WHAT IF              │                        │
│                                      │ valve  ────●──── 55% │                        │
│    ○──────○          ○ ⇄ ○           │ pump   ──────●── 62% │                        │
│    │  ╭───╯          ╰─╮             │ tick rails, 11 per   │                        │
│    ○──╯  ○────○───────○              │ control, 2px thumb   │                        │
│                                      │                      │                        │
│                                      │ 11.3 %  ▏▓▓▓▓▓▕ 8.9–13.6                    │
├──────────────────────────────────────┴──────────────────────┤                        │
│ corr-only 18.4 → 17.9  ·  causal 11.3  ·  Δ 6.6 pts         │ [     APPLY     ]     │
└─────────────────────────────────────────────────────────────┴────────────────────────┘
```

### B — Lab report (label rail on the left)

```
┌────────────┬─────────────────────────────────────────────────────────────────────────┐
│ CAUSALTWIN │ cooling loop 04          t 04:12:07   τ 0.82            ● live         │
│ loop 04    ├─────────────────────────────────────────────────────────────────────────┤
│            │ RISK NOW ................................................. 26.2 %       │
│ 01 READOUT │ AFTER ₹10 VALVE ......................................... 11.3 %  ←    │
│ 02 GRAPH   │ CEILING ................................................. 30.0 %       │
│ 03 WHAT-IF │ ─────────────────────────────────────────────────────────────────────── │
│ 04 ACTION  │ ┌─────────────────────────────┐ ┌─────────────────────────────────────┐ │
│            │ │  causal graph               │ │ valve ────●──── 55%                 │ │
│            │ │   ○──○    ○ ⇄ ○    ○──○     │ │ pump  ──────●── 62%                 │ │
│            │ │                             │ │ 11.3% ▏▓▓▓▓▓▕ 8.9–13.6             │ │
│            │ └─────────────────────────────┘ └─────────────────────────────────────┘ │
│            │ RECOMMENDATION  swap valve · ₹10 · 2/311 · CERTIFIED                    │
│            │ ─────────────────────────────────────────────────────────────────────── │
│            │ [ APPLY ]   corr-only 18.4 → 17.9   causal 11.3   Δ 6.6                 │
└────────────┴─────────────────────────────────────────────────────────────────────────┘
```

### C — Single readout (poster)

```
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ 26.2 → 11.3                                   CEILING 30%   ● live   t 04:12:07     │
│                                                                                      │
│        11.3                                                                          │
│        %                                                                             │
│        after ₹10 valve change · certified 2/311 · band 8.9 – 13.6                    │
│                                                                                      │
│ ┌────────────────────────────────┐ ┌───────────────────────────────────────────────┐ │
│ │  causal graph  12n · 16e       │ │ valve ─────────●──────── 55%                  │ │
│ │    ○──○    ○ ⇄ ○    ○──○       │ │ pump  ───────────●────── 62%                  │ │
│ └────────────────────────────────┘ │ what-if 11.3%  ▏▓▓▓▓▓▕ 8.9–13.6              │ │
│                                    └───────────────────────────────────────────────┘ │
│  RECOMMENDATION  swap valve (₹10) · 2/311        [ CERTIFIED ]          [ APPLY ]     │
│  corr-only 18.4 → 17.9   ·   causal 11.3   ·   Δ 6.6 pts                             │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

**Pick A.** It is the only layout that renders the product's actual claim — *risk now → risk
after → ceiling* — as one left-to-right sentence at projector distance, and it puts Apply at
the end of that sentence rather than in a toolbar. B reads as a form and C turns the number
into a poster while demoting the graph to a strip, which is backwards for a causal twin.

---

## 4. Three motion ideas that read as instrumentation

No fades. No entrance animations. Only state changes move, and every move is monotonic —
a needle settles, a sweep passes, a current runs. 20 lines each, no library.

**1. Needle settle.** When the what-if band changes, the predicted number travels to its new
value on an exponential curve in 220ms and lands exactly on it — no overshoot, no bounce.

```js
const settle = (el, from, to, ms = 220) => {
  const t0 = performance.now(), k = 1 - Math.exp(-6);
  const frame = (t) => {
    const p = Math.min(1, (t - t0) / ms);
    if (p < 1) {
      el.textContent = (from + (to - from) * (1 - Math.exp(-6 * p)) / k).toFixed(1);
      requestAnimationFrame(frame);
    } else el.textContent = to.toFixed(1);
  };
  requestAnimationFrame(frame);
};
```

**2. Apply sweep.** On Apply, a 1px amber scan line crosses the graph left-to-right in 700ms
while the realised trace is revealed behind it by `stroke-dashoffset`; both stop, the line
disappears, nothing loops.

```js
const sweep = (svg, path, ms = 700) => {
  const w = svg.getBoundingClientRect().width, len = path.getTotalLength();
  const line = document.createElementNS(svg.namespaceURI, 'line');
  line.setAttribute('y1', 0); line.setAttribute('y2', '100%');
  line.setAttribute('stroke', 'var(--amber)'); line.setAttribute('stroke-width', 1);
  svg.append(line);
  const t0 = performance.now();
  const frame = (t) => {
    const p = Math.min(1, (t - t0) / ms);
    line.setAttribute('x1', w * p); line.setAttribute('x2', w * p);
    path.style.strokeDashoffset = len * (1 - p);
    p < 1 ? requestAnimationFrame(frame) : line.remove();
  };
  requestAnimationFrame(frame);
};
```

**3. Edge current.** When an intervention path is chosen, a 2px amber dot runs that path once
in 600ms and vanishes — the graph equivalent of a signal trace, not a pulsing glow.

```js
const current = (path, ms = 600) => {
  const len = path.getTotalLength(), ns = path.namespaceURI;
  const dot = document.createElementNS(ns, 'circle');
  dot.setAttribute('r', 2); dot.setAttribute('fill', 'var(--amber)');
  path.parentNode.append(dot);
  const t0 = performance.now();
  const frame = (t) => {
    const p = Math.min(1, (t - t0) / ms), pt = path.getPointAtLength(len * p);
    dot.setAttribute('cx', pt.x); dot.setAttribute('cy', pt.y);
    p < 1 ? requestAnimationFrame(frame) : dot.remove();
  };
  requestAnimationFrame(frame);
};
```

All three respect `prefers-reduced-motion`: skip to the end state.

---

## 5. Anti-patterns — what makes it look AI-generated

| # | Tell | Do instead |
|---|---|---|
| 1 | Radial gradient or glow behind the hero number | Flat `--bg`. Depth comes from the 1px rules, nothing else. |
| 2 | Four KPI cards in a row | One relationship: now → after → ceiling on a single baseline. Everything else is a row on a rule. |
| 3 | Glowing / animated border on the "active" panel | A 2px amber tick on the one affected row, or a plain `--rule-strong` rule. |
| 4 | Purple-blue palette, indigo accents | Warm black + cream + amber. One red, one green, no blue. |
| 5 | Card-in-card, 16px radius, soft drop shadow | Zero radius, one hairline frame per region, never nested. |
| 6 | An icon above every metric (thermometer, gauge, bolt) | No icons. A 10px tracked caps label is the icon. |
| 7 | Counter that spring-bounces for 2s on load | 220ms monotonic settle, and only when the value actually changes. |
| 8 | Decorative sparkline behind text | Sparkline only where it is a real edge-strength series, with an axis rule and a dot at the last sample. |
| 9 | "LIVE" pill with pulsing green dot and backdrop blur | 4px square dot, no blur, `LIVE 04:12:07` in 10px mono. |
| 10 | Centered hero copy — "Welcome to your digital twin" | Nothing centered. Masthead top-left at 11px; numbers start at the 24px margin. |
| 11 | Rainbow categorical colours on the graph | One ink for nodes, amber for the intervention path, copper dashed for the confounded pair. |
| 12 | Emoji or ✅ glyphs for certification | A 1px amber outline stamp box, rotated −2°, 9px caps at `+0.14em`, 04:41 timestamp. |
| 13 | 9-item sidebar with icons, because dashboards have sidebars | No navigation. This is one screen of one loop. |
| 14 | Faux-3D bevels, glass panels, noise texture | Photographic realism is for hardware. Here the interface *is* the instrument face: flat ink on warm black. |

The one-sentence test: **if you removed the colour, would it still look measured?** If the
answer depends on glow, gradients or icons, it is decoration.

---

## 6. Evidence notes

- **Verified by screenshot + computed tokens:** all eight references. Sizes, tracking, radii,
  border widths, shadows and palettes above are read from live computed styles via
  `export_design_tokens` on 2026-12-03.
- **Not verified:** motion. `get_motion_dna` returned empty library and scroll-trigger
  censuses for `consider.digital/story` and `plastic.audio/dot` (headless capture, no
  ScrollTrigger registry), so no claim here rests on measured easing or duration from those
  pages. The motion ideas are derived from the instrument metaphor, not copied frame data.
- **Taxonomy limits:** awwwards has no dashboard / terminal / oscilloscope / avionics
  category. `search_sites` returns 1 result for `dashboard` (Viture, a glasses configurator)
  and 0 for `monitoring`, `terminal`, `simulation`, `control`, `oscilloscope`. Only FieldRank
  and Grids are genuinely data-table interfaces; Koval is a tool page built as its own
  console. The rest are instrument, graph or hardware surfaces, and are used for one named
  convention each rather than as layout models.
- **One palette counted twice:** Grids and Koval return identical CSS custom properties
  (`#0f172a`, `#94a3b8`, `#2563eb`, `#c54545`), so they confirm one studio system, not two
  independent ones.
- **Offline:** no webfont is recommended. Every family named in the token set is a local
  system stack; reference sites that use Geist, Circular, Söhne or Season Mix are cited for
  the *rule*, not the file.
