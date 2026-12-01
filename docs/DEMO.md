# CausalTwin — demo

The app is the demo: `uv run uvicorn app.api:app --port 8010`, then open
`http://127.0.0.1:8010`. There is no landing page, no login and no second screen.
Every number on screen is returned by `/state`, `/recommend` or `/apply`; none is typed by hand.

## 90-second storyboard

Muted-safe: the captions carry every claim. No logo, no intro animation, hard cuts only.

| Time | Shot | On-screen text |
|---|---|---|
| 0–4 s | Cold open on the full app at t = 300. Risk now, predicted risk after the action, ceiling. | "Risk 26.2% → 8.5%. Ceiling 30%." |
| 4–14 s | The causal graph. The valve → pressure → risk path is highlighted in amber. | "16 directed edges from 3,000 steps of sensor data." |
| 14–22 s | The scores line above the graph, then the legend. | "Precision 1.00 directed / 0.84 all · recall 1.00 · SHD 0 / 3." |
| 22–30 s | The dashed `vibration ↔ risk_index` pair and the footer "hidden shared cause (LPCMCI)". | "Vibration and risk share a hidden cause. Vibration is not a cause." |
| 30–40 s | The recommendation card: valve +10.0 → 65.0, ₹10.0, predicted 8.5%, p95 17.9%. | "Valve 55 → 65. Predicted 8.5%, p95 17.9%, ceiling 30%. ₹10." |
| 40–50 s | Cursor presses "Apply both to plant →". The two-clone result replaces the button row. | "120 steps on a clone of the plant." |
| 50–58 s | Hold on the result: causal 10.2% certified; baseline 0.006% also certified. | "Predicted 8.5. Realised 10.2." |
| 58–68 s | Push in on the baseline column and the cost ratio. | "Correlation model: valve to 100, ₹45, realised 0.006%. Cheaper risk, and its p95 0.013% also certifies — but it costs 4.5× as much." |
| 68–78 s | Five-box architecture, one red arrow on the intervention search. | "The red arrow reads the learned model. Never the plant." |
| 78–90 s | Limitations, four lines, then the repo URL. | "AC-7 fails as a point forecast. AC-14 holds 5/5. One plant, synthetic only." |

## 60-second live script

**Pre-flight.** Start the server, open the app, and wait for the badge to read `RECOMMEND` (about 46 s after start; the warm thread fits the model and runs the search). Leave the browser at 1280×720, zoom 100%, no devtools. Do not reload during the demo — the graph, model and search are cached at startup.

| Time | Stage direction | Exact words |
|---|---|---|
| 0:00 | Stand at the app. Point at the risk line. | "This is cooling loop 04 at t equals 300. Risk is 26.2%, and the ceiling is 30%." |
| 0:08 | Point at the graph footer. | "From 3,000 steps of sensor data it recovered 16 directed edges. Precision 1.00 directed, 0.84 all; recall 1.00; SHD 0 directed, 3 all." |
| 0:16 | Point at the dashed pair. | "The dashed pair is vibration and risk sharing a hidden cause. Vibration is a symptom, not a cause of failure." |
| 0:24 | Point at the recommendation card. | "The search reads the learned model, never the simulator: one actuator at a time, k equals one. Valve plus 10 units, ₹10, predicted 8.5%, p95 17.9%." |
| 0:34 | Say the line, then press "Apply both to plant →". **Say nothing for three seconds.** Let them read the result. | "Apply is the only request that steps the simulator." |
| 0:37 | Point at the causal column. | "Predicted 8.5, p95 17.9. Realised 10.2, after 120 steps on a clone." |
| 0:44 | Point at the baseline column. | "The same call ran the correlation model's choice: valve to 100, ₹45, realised 0.006%." |
| 0:52 | Point at the cost ratio. | "4.5 times the cost. Its p95 is 0.013, so it certifies too — we win on cost, not on certification. Every number is seeded; the limitations are in the README." |
| 0:58 | Stop. Do not add a summary. | — |

## Judge Q&A

Each answer is two sentences. The artifact column names where to check it.

| # | Question | Answer | Artifact |
|---|---|---|---|
| 1 | Isn't this circular — you own the simulator? | The optimiser never reads the plant: `core/optimize.py` imports only a fitted model and the last observed row, and `tests/test_optimize.py::test_optimiser_never_imports_the_oracle` keeps `sim.plant` out of the file. The model is fitted on seed 27's fault trace while the displayed state is seed 7, and `/apply` is the only request that steps the oracle — it deep-copies the plant and runs the clone 120 times, so 10.2% is measured on a plant the model was not fitted on. | `core/optimize.py`, `app/api.py::apply_endpoint`, `tests/test_optimize.py` |
| 2 | Did you change the plant until discovery worked? | Yes, in part: version 3 scored 0.562 recall, and version 4 changed the plant — every observable edge lagged, a linear risk index, a white latent — not the 0.80 threshold. `docs/spike-lpcmci.md` keeps both the v3 NO-GO and the v4 PASS, and README limitation 1 states that precision 1.00 is partly a property of that design. | `docs/spike-lpcmci.md` §Results, `SPEC.md` §7 risk 5, `README.md` "What this does not do" |
| 3 | AC-7 fails — why should I trust the prediction? | Treat it as a measured, imperfect forecast: Δrisk relative error runs 0.152–0.509 across five held-out fit seeds, and the model is optimistic by ≈0.06. That is why acceptance uses the p95 and why the claimed criterion is AC-14: on seeds 21–25, all five recommended and all five stayed under τ (5/5); both tables are in `docs/spike-lpcmci.md`. | `docs/spike-lpcmci.md` §AC-7, `core/optimize.py` |
| 4 | Why does it ever refuse to act? | When no candidate clears τ at the 95th percentile, `search` returns ABSTAIN with an empty action and `/apply` will not run. On the demo fixture none abstain now that support covers the envelope; abstention still fires on a severe late-fault state where even valve 100 leaves the p95 above 0.05. The rule prefers a certified action to a cheaper one. | `core/optimize.py::search`, `tests/test_optimize.py::test_abstains`, `docs/spike-lpcmci.md` |
| 5 | Why PCMCI+ and not LPCMCI, if there is a latent confounder? | Every true edge is lagged, so causal sufficiency costs nothing here, and PCMCI+ scores SHD 0 directed in 0.9 s. LPCMCI runs as the latent contrast and returns `vibration ↔ risk_index` as bidirected, but tigramite marks it experimental, so it stays the contrast and not the primary. | `docs/spike-lpcmci.md` discovery tables, `GET /graph` |
| 6 | Is the countdown real? | It is a model forecast, not an oracle read: median 4:23 against a true 3:15, and 11 of 50 runs never cross within 10 minutes. The UI prints "model forecast … not an oracle read" beside it, and `/state` returns the draw count and the cap. | `app/static/index.html`, `app/api.py::_model_countdown`, `GET /state`, `sim/plant.py` (`failure_step` 495 at seed 7) |
| 7 | How do you know ₹10 is the cheapest? | Cost is declared before the search — ₹1 per valve unit and ₹6 per pump rpm from the nominal setpoints in `core/cost_model.py` — and the search enumerates every k = 1 candidate across the 19 valve and 13 pump levels. More than one action certifies at τ; ₹10 is the cheapest of them. Setting the valve cost to zero changes the chosen level, which is the test that proves the cost model decides. | `core/cost_model.py`, `core/optimize.py::search`, `tests/test_optimize.py::test_cost_model_changes_the_recommendation` |
| 8 | What isn't built, and does it work on a real plant? | One plant, one failure mode, one screen: no multi-plant, no persistence, no auth, and synthetic data only — the causRCA hardware tier was scoped out to keep the closed loop. README "What this does not do" lists all eight limits, and `SPEC.md` §6 is the scope. | `README.md`, `SPEC.md` §6 |

## Rubric map

| Criterion | Weight | Artifact | Where |
|---|---|---|---|
| Technical implementation | 25% | 5-box pipeline, the proof table, 16/16 observable edges, SHD 0 directed / 3 all, 81 passing tests | `README.md` "How it works" and "The proof"; `core/`; `tests/` |
| Innovation & originality | 20% | Intervention search on a learned model with p95 acceptance, explicit ABSTAIN, and a correlation-only baseline on the same grid | `README.md` red box; `core/optimize.py`; `RESEARCH.md` §3 |
| Problem solving & impact | 20% | Same plant, same 120 steps: 10.2% realised and **certified at p95 17.9%**, against the baseline's 0.006% at 4.5× the cost and also certified — the causal win is cost | `README.md` first screen; `POST /apply`; storyboard 40–68 s |
| User experience | 15% | One screen, no login or landing page, Apply returns both outcomes in place, what-if median under 200 ms | `app/static/index.html`; `tests/test_api.py::test_whatif_is_fast` |
| Scalability & feasibility | 10% | Discovery 0.9 s (PCMCI+) / 4.2 s (LPCMCI) at T = 4000 and 12 variables; one cached graph and model are read by all five endpoints; untested beyond one plant and 12 variables | `docs/spike-lpcmci.md` timing table; `app/api.py`; `README.md` limitation 7 |
| Presentation & demo | 10% | README first screen; this file's storyboard and script; the GIF slot at `docs/demo.gif` | `README.md`; `docs/DEMO.md` |
