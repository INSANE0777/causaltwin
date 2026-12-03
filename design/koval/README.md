# North Lab — private design study

This folder is a **private study recreation** of the design system and interaction runtime of **Koval SEO Console** (<https://kovalseo.com/>, Awwwards slug `koval-seo-console`). It exists to learn the layout, typography, spacing and motion mechanics so a different product can be designed in that language.

## Study-build terms — read this first

- The original **design, layout, CSS, interaction code, fonts and copy belong to their original owners**. This build is a private study/reference recreation.
- It **must not be deployed, published, sold, or presented as your own work**.
- Publishing requires replacing every borrowed asset and obtaining the relevant licences. In particular, the vendored site CSS/JS and the GSAP/MorphSVG files must be replaced or licensed before any publication.
- The HTML does **not** contain Koval's copy, logo, wordmark or images. All visible copy, the wordmark and the mark are original placeholders. The reference screenshots and mirrored files in `_reference/` and `shots/reference-*` are QA/source evidence only and are not part of the page.

## Provenance

| Item | Origin | In this build |
|---|---|---|
| Layout, grid, type scale, component CSS | <https://kovalseo.com/> (`BaseLayout`, `RailCarriers`, `RulebookSection`, Mark reset/tokens) | CSS copied into an inline `<style>` for the study; intended to be replaced for publication |
| Interaction runtime: page-turn, raster loupe, scrollbar, Lenis wrapper, scroll printer, rulebook scenes, rail carrier, footer tide, URL field | The site's `_astro/*.js` chunks | Vendored and bundled inline; module-preload helper stubbed for `file://`; study only |
| GSAP core + MorphSVGPlugin | Bundled in the reference's rail-carrier chunk | Vendored via the reference bundle; check GreenSock licensing before any publish |
| Lenis | Bundled in the reference | MIT; vendored |
| Instrument Sans 400–700, latin | Self-hosted woff2; upstream SIL OFL 1.1 | Embedded base64; source + `OFL-InstrumentSans.txt` in `fonts/` |
| IBM Plex Mono 400/500, latin | Self-hosted woff2; upstream SIL OFL 1.1 | Embedded base64; source + `OFL-IBMPlexMono.txt` in `fonts/` |
| Dotted raster / loupe tiles | Live inline SVG (4 px and 8 px tiles, 10% ink) | Reproduced by the reference runtime |
| Koval copy, logo, wordmark, images | Koval | **Not used**; replaced with original placeholders |
| Reference screenshots (`shots/reference-*`, `shots/ref-full-*`) | Live page / Awwwards submission asset | QA only; do not publish |
| Mirrored source (`_reference/`) | Live page CSS/JS/fonts | Evidence only; not loaded by `index.html` |

## Run

Open `index.html` directly. No server, no network, no install. The target is the full **6,208 px** page at 1280 (6,121 px with reduced motion); it is responsive down to 390.

## Files

```
index.html                 the full-page build (fonts, CSS and runtime inline)
NOTES.md                   measurements, section map, motion table, QA, gaps
fonts/                     source woff2 + OFL licences
shots/                     comparison, QA, frame strips
_reference/                mirrored source + frame-capture scripts (evidence only)
```
