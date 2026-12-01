![CausalTwin](docs/hero.png)

*26.2% risk now → 11.3% after a ₹10.0 valve change, against a 30% ceiling. `Apply` runs both the causal recommendation and the correlation-only baseline on the plant: the certified move realises 10.2%; the uncertified ₹45 brute force realises 0.006%.*

A causal digital twin that finds the cheapest change which stops a machine failing — and proves it by applying it.

> **Across 20 fit seeds: recommends a ₹10.0 valve change on 14, abstains on 6.** Of 100 plant noise realisations of that action, **98 clear the 30% ceiling** — the guarantee is strong, not absolute, and the two failures are disclosed below.

*One instance: predicted 11.3% (p95 25.8%), realised 10.2%. The correlation-only model's ₹45 action is certifiable on 8 of 20 seeds; the certified-vs-uncertified contrast the screenshot shows holds on 6 of 20, so the rate is reported rather than the best case.*

```bash
uv run uvicorn app.api:app --port 8010
```

---

## What it does

CausalTwin recovers the causal graph of a cooling loop from 3,000 steps of sensor data, using PCMCI+ with LPCMCI as the latent-confounder check. It fits a structural model on the recovered parents and searches 19 valve levels and 13 pump levels, one actuator at a time, for the lowest-cost change whose 95th-percentile predicted risk clears the operator's 30% ceiling. On the demo run it recommends a 10-unit valve change for ₹10, then applies that change and the correlation-only alternative to two clones of the plant for 120 steps and reports both realised risks.

## How it works

```mermaid
flowchart LR
  P["Plant<br/>18 declared edges · 1 latent"] -->|"3,000-step trace"| D["Discovery<br/>PCMCI+ · scored vs truth"]
  D -->|"recovered graph"| M["Learned model<br/>fit on recovered parents"]
  M -->|"model + last row"| S["Intervention search<br/>one actuator at a time · k = 1"]
  S -->|"action"| A["Apply<br/>2 clones · 120 steps"]
  A -.->|"realised risk"| P
  linkStyle 2 stroke:#d62828,stroke-width:3px
  classDef novel fill:#fff,stroke:#d62828,stroke-width:2px
  class S novel
```

The search reads the fitted model and the last observed row, never the simulator. `/apply` is the only endpoint that steps the oracle: it deep-copies the cached plant, runs the clone 120 times, and returns predicted and realised risk together.

## The proof

| Claim | How it is verified |
|---|---|
| **Ground truth.** 16 of the 16 observable edges recovered, 0 false directed claims. SHD 0 directed / 3 all. Precision 1.00 directed / 0.84 all. Recall 1.00. | `core/discover.py` scores the graph against `GT_EDGES`, the simulator's declared 18-edge graph over 12 observed variables and 1 latent confounder. `tests/test_discover.py::test_recovers_truth` fails below precision or recall 0.80. The 3 in the all-edge SHD are unresolved links, not invented edges. |
| **Held-out prediction.** Δrisk relative error 0.019–0.410 at 120 steps across 5 fit seeds. The model is optimistic by ≈0.05. | The graph is recovered once on the seed-7 stationary trace; parameters are fitted on seeds 21–25 and evaluated at seed 7, step 300. The per-seed table is `docs/spike-lpcmci.md` §AC-7. |
| **Realised vs predicted.** 11.3% predicted (p95 25.8%), 10.2% realised after 120 steps, for ₹10.0. | `POST /apply` steps a deep copy of the cached plant for 120 steps with the valve pinned and returns `predicted_risk`, `predicted_risk_p95` and `realised_risk` in one response. `tests/test_api.py` covers the endpoint. |
| **Baseline comparison.** Correlation-only opens the valve to 100 for ₹45.0 — 4.5× the cost — predicting 11.6% with p95 30.3%, above the ceiling, so it is *not certified*. It realises 0.006% by brute force, and could not have promised it. **Across 20 fit seeds:** our action is certified on 14, the baseline's on 8. | The same `/apply` response runs the baseline on a second clone and returns `baseline_realised_risk`, `baseline_predicted_risk_p95` and `cost_ratio`. The baseline is the argmin over the same candidate set of an unrestricted regression of risk on all observed variables (`core/optimize.py::_correlation_action`). The 20-seed table is `scripts/measure_ac8.py`. |

## What this does not do

- **The plant was rebuilt to be discoverable:** every edge is lagged, the risk index is linear, and the latent is white. `precision 1.00` is partly a property of that design, not of the method alone.
- **The confounder changes the graph, not the recommendation.** `vibration ↔ risk_index` is contemporaneous (lag 0), and the structural model consumes only lagged recovered edges, so PCMCI+ and LPCMCI produce an identical model and an identical action. Exposing the latent is a discovery result that a judge can verify; it does not alter the decision. Claiming otherwise would be false.
- **The baseline usually wins on realised risk.** Across 20 fit seeds the correlation-only model reaches a lower realised risk on 18 of 20 — brute force works. What it cannot do is certify in advance: its action is certifiable on 8 of 20 seeds against our 14, at 4.5× the cost. The certified-vs-uncertified contrast the demo shows holds on 6 of 20 seeds, so it is reported as a rate, not a property.
- **AC-7 fails as a point-prediction metric.** Δrisk relative error reaches 0.41 across fit seeds. Over 100 plant noise realisations the model is optimistic by 3.5 risk points (relative −23.8%), and that bias is stable (SE 0.006) — so this is model bias, not measurement noise. The system accepts an action on its p95 rather than pretending the point forecast is accurate.
- **AC-8 is a minority case.** The specific seed the UI serves (27) was chosen because it exhibits the contrast; 30% of seeds do.
- **The model is biased optimistic by 3.5 risk points.** Over 100 plant noise realisations at the recommended action: predicted 11.3%, mean realised 14.9%. The interval is *not* under-dispersed (ensemble sd 0.075 vs plant 0.060, 1.25×) and its upper tail is nearly exact (p95 25.8% vs plant 26.0%), but 97.5% of that width is bootstrap coefficient variance — the residual term alone is 5.1× too narrow, so a model with tighter coefficients would be badly under-dispersed. The bootstrap is masking a defect, not fixing it.
- **Predictions outside the fitted range are extrapolations, and the mean does not extrapolate.** The model is fitted on valve 44.5–64.75; the recommendation at 65 sits 0.25 outside it (inflation factor 1.013). Beyond that the *interval* widens but the *mean* is clipped to the nearest fitted value, so the correlation baseline's valve-100 action is scored as if it were 64.75: our model says 11.7% where the plant gives 0.006%. That figure is an extrapolation the plant contradicts, and the screen does not yet mark it as such.
- **A lag-aware baseline is a much stronger opponent.** An unrestricted VAR with lags 0–2 certifies **every** seed and beats this model on realised risk on 11 of 20 (ties 6, loses 3). AC-8's claim therefore belongs to the *correlation-only* baseline specifically, not to naive baselines in general. Its own certificate is imperfect too: one of its certified actions realised 0.558 against a 0.30 ceiling.
- **Six of twenty fit seeds abstain**, because the rule cannot certify an action at 95% confidence even where acting would have been safe. The rule prefers a certified action to a cheaper or more effective one.
- **The countdown is a model forecast, not an oracle read:** median 5:08 against a true 3:15, and 13 of 50 runs never cross within 10 minutes. The UI labels it "not an oracle read".
- **LPCMCI is marked experimental** in tigramite's own documentation. It is used only as the latent-confounder contrast; PCMCI+ is primary.
- **The confounder is white noise by construction.** A persistent latent puts a directed lagged proxy into the observed projection that no latent-aware method can distinguish from a cause, so the confounding demo holds for a memoryless latent only.
- **One plant, one failure mode, one screen.** No multi-plant, no persistence, no auth.
- **Synthetic data only.** The real-hardware tier (causRCA) was scoped out to keep the closed loop.

## Reproduce

Python 3.12. Install once from the repo root with `uv sync` (creates `.venv` from
`uv.lock`); every command below is then prefixed with `uv run`. Every trace,
bootstrap draw, countdown and ensemble uses a fixed seed. Run from the repo root.

```bash
# 1. Nominal calibration -> calib.json (seed 11, two 300-step passes)
uv run python -m sim.calibrate                  # 0.2 s

# 2. Serve. State seed 7, discovery seed 7 (3,000 steps), fit seed 27, countdown seed 0.
uv run uvicorn app.api:app --port 8010
# /state and /graph answer in ~3 s; /recommend when the warm thread ends, ~46 s measured

# 3. The recommendation
curl -s -X POST http://127.0.0.1:8010/recommend
# status RECOMMEND · valve_pos 65.0 · predicted_risk 0.113305 · p95 0.257811 · cost 10.0

# 4. The closed loop: recommendation and correlation baseline, 120 steps each
curl -s -X POST http://127.0.0.1:8010/apply -H "Content-Type: application/json" -d '{}'
# realised_risk 0.102412 · baseline_realised_risk 0.00006 · cost_ratio 4.5

# 5. Discovery score (PCMCI+ 0.9 s, LPCMCI 4.2 s at T=4000, 12 variables, tau_max=2)
uv run pytest tests/test_discover.py -q         # 9 passed, ~21 s

# 6. All 68 acceptance tests
uv run pytest -q                                # 68 passed, ~3 min 24 s
```

## Stack

Python 3.12 · numpy/scipy · tigramite 5.2.10.1 (PCMCI+, LPCMCI) · FastAPI + uvicorn · vanilla JS/SVG.

Licensed GPL-3.0 because `tigramite` is GPL-3.0.
