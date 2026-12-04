# CausalTwin — demo runbook

Two routes serve one API. This runbook uses `/twin` for the video and `/` as the working console.

## Which screen to open

Use `/twin` for the video: it is the designed page, it prints the sub-0.1% baseline as `0.0060%` instead of rounding it to `0.0%`, and it is the only route with the `LIVE` / `STALE` / `SNAPSHOT` chip. `/` is the working console and the place to check the raw API; it fits on one screen but has no snapshot state and rounds any risk below 0.1% to `0.0%`.

**Do not frame these `/twin` panels.** They still carry the earlier 11.3% forecast: the `The action — and the proof` comparison, the `What the plant did` prose, the `Model · 11.3%` rulebook label, and the `Claimed` column of the table. The live hero and recommendation read 10.1%; keep the camera on the hero, the graph, `What the twin hands back`, and the Apply line.

## Pre-flight

| item | value |
|---|---|
| start | `uv run uvicorn app.api:app --port 8010` |
| port | `8010` |
| cache | `cache/startup.pkl`; override with `CAUSALTWIN_CACHE` |
| cache hit | 1.59 s to load; 2.3 s from process start to first `/state` on a warm disk |
| cold build | 13.72 s end-to-end (11.3 s warm thread), measured on this machine |
| rebuild | `uv run python -m app.precompute`; any source change invalidates the fingerprint |
| browser | 1280×720, zoom 100%, no devtools; open `http://127.0.0.1:8010/twin` |

Wait for the chip to read `LIVE`, not `SETTLING`. On a cold cache the server answers `/state` and `/graph` immediately, `/recommend` returns `WARMING`, and the page retries every 2 s until the warm thread finishes. Do not delete the cache before the demo; deleting it only buys a 13.7 s rebuild.

Confirm the served numbers before recording:

```bash
curl -s -X POST http://127.0.0.1:8010/recommend
# status RECOMMEND · valve_pos 65.0 · predicted_risk 0.100866 · p95 0.165668
# p_upper 0.020104 · n 311 · m 6 · k_a 2 · cost 10.0

curl -s -X POST http://127.0.0.1:8010/apply -H "Content-Type: application/json" -d '{}'
# realised_risk 0.102412 · baseline_realised_risk 0.00006 · cost_ratio 4.5
```

## 90-second storyboard

Muted-safe: the on-screen text carries the claim. No logo, no intro animation, hard cuts.

| Time | Shot | On-screen text (quote exactly) |
|---|---|---|
| 0–5 s | `/twin` hero at t = 300. | "26.2% risk now. 10.1% after a ₹10 valve move. 2.01% under 30%." |
| 5–15 s | Scroll to the graph; chip reads `LIVE`. | "16 edges, 1 confounded pair, 12 variables" |
| 15–24 s | Point at the dashed pair and the scores line. | "precision 1.000 recall 1.000 SHD 0 directed, 3 all" |
| 24–36 s | `What the twin hands back`: move, cost, ceiling, certificate. | "The move 55 → 65" · "The cost ₹10" · "p_upper 2.010%" |
| 36–46 s | Back to the hero, press `Apply the change`. Pause three seconds. | "2 of 311 rollouts exceeded. m = 6." |
| 46–56 s | Point at the line that appears under the form. | "realised 10.2% · baseline 0.0060% · 4.5× cost" |
| 56–66 s | Hold on the baseline rule. | "Baseline · 0.006%" |
| 66–78 s | Certificate block. | "0/20 false certificates, bound coverage 19/20" |
| 78–90 s | Cut to the repo README, proof table. | "The claim is minimality, not safety." |

The last card is the README's own line; do not substitute a slogan. If the cut feels rushed, drop the 66–78 s beat and hold longer on the Apply result.

## 60-second live script

**Pre-flight.** Start the server, open `/twin`, wait for `LIVE`. Leave the browser at 1280×720, zoom 100%, no devtools. Do not reload during the demo.

| Time | Stage direction | Exact words |
|---|---|---|
| 0:00 | Stand at the hero. Point at risk now. | "This is cooling loop 04 at t equals 300. Risk is 26.2%, and the ceiling is 30%." |
| 0:06 | Point at the right-hand line. | "The twin forecasts 10.1% after a ₹10 valve move, with p_upper 2.01%." |
| 0:12 | Point at the form note. | "That bound comes from 2 exceedances in 311 rollouts, Holm across six candidates." |
| 0:20 | Scroll to the graph. | "From 3,000 stationary steps it recovered 16 directed edges over 12 variables: precision 1.000, recall 1.000, SHD 0 directed, 3 all." |
| 0:30 | Point at the dashed pair. | "The dashed pair is vibration and risk index. LPCMCI calls it a hidden shared cause; vibration is not a cause of failure." |
| 0:38 | Back to the hero, press `Apply the change`. **Say nothing for three seconds.** | "Apply is the only request that steps the plant." |
| 0:42 | Point at the new line under the form. | "Realised 10.2% after 120 steps. The correlation baseline, valve to 100 at ₹45, realises 0.0060%." |
| 0:50 | Point at the cost ratio. | "4.5 times the cost. The baseline is lower on realised risk; our claim is the cheapest certified action, not the safest." |
| 0:56 | Stop. Do not add a summary. | — |

### Failure beats (15 s, rehearse once)

1. Stop the server with Ctrl-C. On `/twin`, press `Apply the change` once. The request fails, the chip flips to `STALE`, and every number stays on screen.
   Say: "The twin stopped answering. The page keeps the last figures and says STALE."
2. Open `file:///C:/SNH/design/causaltwin/index.html`. The chip flips to `SNAPSHOT`; the graph is the baked snapshot.
   Say: "Opened from disk, it says SNAPSHOT and draws the saved graph."
3. Restart the server and reload. The chip returns to `LIVE`.

On `/`, the equivalent failure state is the masthead line `stale · last good <time>`; `/` has no `SNAPSHOT` state.

## Optional abstention beat

At τ = 0.30 the served demo does not abstain: all 20 audit states certify, and the demo recommends valve 65. There is no HTTP parameter that changes τ, so do not promise a live ABSTAIN frame.

The path is exercised at τ = 0.001 by `tests/test_optimize.py::test_abstains_when_nothing_clears_tau`, where even valve 100 is unsafe (plant p95 0.0016). If you want the beat, run the test and show the pass, or say the line without a screen:

> "At τ = 0.001 nothing on the grid certifies, so it returns ABSTAIN and Apply is disabled."

Do not use `docs/abstain.png`: it is an older screen with a `confidence` column and a ₹645.9 pump action.

## Rubric → artefact

| Criterion | Weight | Artefact | Evidence |
|---|---:|---|---|
| Technical implementation | 25% | `core/optimize.py`, `app/precompute.py`, `tests/` | 134 tests pass; 16/16 served edges; 15/20 seeds clear the 0.80 gate |
| Innovation & originality | 20% | `docs/proposer-quality.md` | 470 points; Spearman 0.91; 0/184 false certificates; the certificate itself is prior art |
| Problem solving & impact | 20% | `POST /apply`; `docs/certification.md` | 10.2% realised vs 0.0060% baseline at 4.5× cost; `p_upper` 2.01% (2/311) |
| User experience | 15% | `/twin`, `/`, `app/static/index.html` | one Apply returns both outcomes in place; what-if CPU under 200 ms (test) |
| Scalability & feasibility | 10% | `app/precompute.py` | cache hit ~2 s, cold 13.7 s; PCMCI+ 0.9 s / LPCMCI 4.2 s at T=4000; one plant, 12 variables |
| Presentation & demo | 10% | `README.md`, this file, `design/causaltwin/index.html` | first-screen claim, storyboard, live Apply line |

## What not to say

- ✗ "This is a novel certificate." — It is Clopper–Pearson plus Holm; the closest prior art is Vincent, Feldman & Schwager, IEEE T-RO 2024 (arXiv:2309.10874).
- ✗ "The causal action beats the baseline on safety." — The baseline realises 0.0060%; ours realises 10.2%. The claim is the cheapest certified action, not the lowest risk.
- ✗ "The fault changes the graph." — The graph is recovered once and held fixed. The windowed panel plots edge strength over a fixed declared set; no dynamic-graph claim is made.
- ✗ "It generalises to real plants." — 6 of 44 expert edges are recovered; the leakage-free real-data pipeline scores 0.530 against a 0.563 correlation baseline.
- ✗ "The model certifies the action." — The model only screens. The 311 twin rollouts and the Clopper–Pearson bound produce `p_upper`; the model's p95 is a forecast.

## Where the numbers come from

| Number | Value | Source |
|---|---|---|
| risk now | 26.2% | `GET /state` |
| forecast / p95 | 10.1% / 16.6% | `POST /recommend` |
| certificate | `p_upper` 2.01%, 2/311, m = 6 | `POST /recommend`; `docs/certification.md` |
| realised / baseline | 10.2% / 0.006% | `POST /apply` |
| audit | 0/20 false; 19/20 covered | `docs/certification.md` |
| proposer curve | 470 points; 0.91; 0/184 | `docs/proposer-quality.md` |
| twin fidelity | ±5% one-sided | `docs/twin-fidelity.md` |
| synthetic RCA | 60/60 vs 40/60 | `docs/fault-modes.md` |
| real RCA | 0.823 vs 0.753 pooled MAP@3 | `docs/real-rca.md` |
| real discovery | 6/44; 0.530 vs 0.563 | `docs/tier2-causrca.md`, `docs/real-rca.md` |
| tests | 134 passed | `uv run pytest -q` |
