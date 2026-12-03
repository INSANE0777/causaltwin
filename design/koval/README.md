# North Lab — private design study

This folder is a **private study recreation** of the design system of **Koval SEO Console** (<https://kovalseo.com/>, Awwwards slug `koval-seo-console`). It exists to learn the layout, typography, spacing and interaction mechanics so a different product can be designed in that language.

## Study-build terms — read this first

- The original **design, copy, images, fonts and audio belong to their original owners**. This build is a private study/reference recreation.
- It **must not be deployed, published, sold, or presented as your own work**.
- Publishing requires replacing every borrowed asset (see provenance) and obtaining the relevant licences. The 16 px frame is a study addition, not a Koval asset.
- The HTML does **not** contain Koval's copy, logo or images. All copy, the wordmark and the mark are original placeholders. The reference screenshots in `shots/` are QA captures only and are not part of the page.

## Provenance

| Item | Origin | In this build |
|---|---|---|
| Layout, grid, type scale, component mechanics | Computed styles of <https://kovalseo.com/> (study reference) | Re-implemented in original HTML/CSS |
| Instrument Sans 400–700, latin | Koval's self-hosted woff2; upstream SIL OFL 1.1 | Embedded base64 in `index.html`; source + `OFL-InstrumentSans.txt` in `fonts/` |
| IBM Plex Mono 400/500, latin | Koval's self-hosted woff2; upstream SIL OFL 1.1 | Embedded base64; source + `OFL-IBMPlexMono.txt` in `fonts/` |
| Dotted raster pattern | Live inline SVG (4 px tile, 1 px square, 10%) | Reproduced as a CSS data URI |
| Koval copy, logo, wordmark, images | Koval | **Not used**; replaced with original placeholders |
| Reference screenshots (`shots/reference-*`) | Live page / Awwwards submission asset | QA only; do not publish |

No scripts, images, audio or third-party CSS from the reference are copied.

## Run

Open `index.html` directly. No server, no network, no install. The 1280×720 view is the target; a stacked layout below 1050 px is a safety fallback.

## Files

```
index.html                 the one-screen build (fonts inlined)
NOTES.md                   implementation spec, measurements, product mapping
fonts/                     source woff2 + OFL licences
shots/                     build, reference and QA screenshots
```
