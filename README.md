![CausalTwin](design/causaltwin/shots/live-hero-1280.png)

*26.2% risk now → 10.1% after a ₹10.0 valve change, against a 30% ceiling. The twin certifies the ₹10 move at `p_upper` 2.01% (2/311, m=6); `Apply` then runs it and the correlation-only baseline on the plant: the cheap move realises 10.2%; the ₹45 valve-100 baseline realises 0.006%, but its model forecast is not a certificate.*

A causal digital twin that finds the cheapest change which stops a machine failing — and measures the result by applying it.

> **The claim is minimality, not safety.** On all 20 audit states it recommends a ₹10 valve move and abstains on none. The certificate is the twin's, not the model's: 311 rollouts per screened action, Clopper–Pearson, Holm over the six candidates, `p_upper = 2.01%` at the demo. Across 20 independent states, 0 of 20 certificates were false and the bound covered the fresh-validation estimate on 19 of 20. The correlation-only baseline opens the valve to 100, costs ₹45, and its model forecast is lower — but it is not the action the twin certified. **Minimal intervention means stopping at the ceiling, not at zero.** That gap is where correlation and intervention part company at the *decision* level, not just the graph: the baseline regresses risk on the observed covariates and therefore has no way to ask "what would this setpoint do", so it keeps opening the valve and pays 4.5× for the same certified standard. Causality buys the counterfactual, the counterfactual buys a cheaper proposal - it does not buy a better certificate or a lower realised risk, and both of those are stated below.

*One instance: model forecast 10.1% (p95 16.6%), `p_upper` 2.01% (2/311, m=6), realised 10.2%. The correlation-only model's ₹45 action has a lower forecast and realises 0.006%, but it is not in the six-action certified family; the old certified-vs-uncertified contrast was an artefact of fitting on a narrow dither band.*

```bash
uv run uvicorn app.api:app --port 8010
```

Live: **https://causaltwin-insane0777s-projects.vercel.app** — the same app on
Vercel. The first request after the instance sleeps rebuilds the startup cache
(~20 s) and then answers; later requests are milliseconds.

One page, one API. `/` and `/twin` serve the same file:

- The page shows the causal graph, the what-if input, the recommendation and the two-clone `Apply` result; every figure is served by `/state`, `/recommend`, `/whatif` or `/apply`.
- The static text in the file is only the `SNAPSHOT` fallback for `file://` and a dead API, and it carries the same numbers.

An optional `POST /explain` renders the finished decision as three sentences.
It is **outside the decision path** — `core/optimize.py`, `core/model.py`,
`core/discover.py` and `app/precompute.py` never import it, asserted by a test
that parses their imports — and with no key set it answers from a deterministic
template, so the endpoint never fails and nothing here depends on it. Configure
any OpenAI-compatible server with `OPENAI_API_KEY`/`OPENAI_BASE_URL`/`OPENAI_MODEL`
or the `RIVER_*` equivalents; see `docs/explain.md`.

---

## What it does

CausalTwin recovers the causal graph of a cooling loop from 3,000 steps of sensor data, using PCMCI+ with LPCMCI as the latent-confounder check. It fits a structural model on the recovered parents; the model **screens** the six cheapest actions whose forecast p95 is within 0.05 of the operator's 30% ceiling, then the **twin** rolls each screened action 311 times from the cached state and certifies the cheapest one whose Clopper–Pearson upper bound on `P(risk > τ)` clears 5%. The screen never sees a plant outcome and cannot make a false certificate; `predicted_risk` and its p95 are forecasts, not certificates. On the demo run it recommends a 10-unit valve change for ₹10, then applies that change and the correlation-only alternative to two clones of the plant for 120 steps and reports both realised risks.

## How it works

```mermaid
flowchart LR
  P["Plant<br/>18 declared edges · 1 latent"] -->|"3,000-step trace"| D["Discovery<br/>PCMCI+ · scored vs truth"]
  D -->|"recovered graph"| M["Learned model<br/>fit on recovered parents"]
  M -->|"model + last row"| S["Model screen<br/>k = 1 · p95 within τ + 0.05"]
  S -->|"≤ 6 candidates"| C["Twin certificate<br/>311 rollouts · CP + Holm"]
  C -->|"action"| A["Apply<br/>2 clones · 120 steps"]
  A -.->|"realised risk"| P
  linkStyle 2 stroke:#d62828,stroke-width:3px
  classDef split fill:#fff,stroke:#d62828,stroke-width:2px
  class S split
  class C split
```

The two outlined boxes are the split this project is built around. **The certificate itself is not new** — a one-sided Clopper–Pearson bound on a failure probability, multiplicity-corrected over a finite candidate set with an abstain option, is published robotics certification (Vincent, Feldman & Schwager, IEEE T-RO 2024, arXiv:2309.10874). What that work explicitly does **not** do is propose the candidates. The claim here is narrower and is measured: **in this pipeline the binding constraint on decision cost is the proposer's ability to generate the effective intervention, not the tightness of the certificate.** A model that can certify an action but cannot propose it yields no certified decision at all; the lag-aware baseline can certify its own action, but its forecast never proposes the ₹10 one, so the decision costs ₹15–20. Prior art and the full comparison: `RESEARCH.md` §17.

## The proof

| Claim | How it is verified |
|---|---|
| **Ground truth.** On the served seed: 16 of 16 observable edges, 0 false directed claims, SHD 0 directed / 3 all. **Across 20 seeds at T=4000: median precision 0.889, recall 1.000, mean SHD 2.3 (min precision 0.750), and 15 of 20 seeds clear the 0.80 gate** — seed 7 is one draw, not the distribution. | `core/discover.py` scores the graph against `GT_EDGES`, the simulator's declared 18-edge graph over 12 observed variables and 1 latent confounder. `tests/test_discover.py::test_recovers_truth` fails below precision or recall 0.80. The 3 in the all-edge SHD are unresolved links, not invented edges. The distribution comes from the relaxation ladder, `docs/relaxation-ladder.md`. |
| **Held-out prediction.** Δrisk relative error **0.028–0.046** at 120 steps across 5 fit seeds — all under the 0.25 bar. At the demo state the model is optimistic by ≈0.05; across 300 independently fitted states the mean bias is **−0.0001**. | The graph is recovered once on the seed-7 stationary trace; parameters are fitted on the identification sweep for seeds 21–25 and evaluated at seed 7, step 300. Per-seed table: `docs/spike-lpcmci.md`. The 300-state PIT: `docs/model-fixes.md`. |
| **Realised vs predicted.** 10.1% predicted (p95 16.6%), 10.2% realised on the seed-7 clone after 120 steps (14.9% over 100 noise seeds), for ₹10.0. | `POST /apply` steps a deep copy of the cached plant for 120 steps with the valve pinned and returns `predicted_risk`, `predicted_risk_p95` and `realised_risk` in one response. `tests/test_api.py` covers the endpoint. |
| **Baseline comparison.** Correlation-only opens the valve to 100 for ₹45.0 — 4.5× the cost — forecasting 0.0066% final risk (p95 0.0109%). Only the recommended action is twin-certified; the baseline's p95 is a forecast, not a certificate. On the plant it realises 0.006%. **Across 20 fit seeds:** both reach low risk, and the causal action remains the cheapest move that clears the same measured standard. | The same `/apply` response runs the baseline on a second clone and returns `baseline_realised_risk` and `cost_ratio`. The baseline is the argmin over the same candidate set of an unrestricted regression of risk on all observed variables (`core/optimize.py::_correlation_action`). |
| **Certificate.** Not the model's word: the **twin** runs 311 rollouts per screened action and reports a Clopper–Pearson upper bound with Holm across the 6 candidates. At the demo action `p_upper = 2.01%` against α = 5%. Across 20 independent states, **0 of 20 certificates were false** and the bound covered the fresh-validation estimate on 19 of 20 — the nominal 95%. | `core/optimize.py::certify`, `scripts/audit_certificate.py`, `docs/certification.md`. **The power claim needs a qualifier:** `n = 311` is pre-registered for 90% power at a true 2% exceedance *at the loosest Holm rank*. At rank 0 the same `n` has **57%** power, because the level tightens to `1 - 0.05/6`; the strict design for six actions is `n = 511, c = 14`. The certificate's validity is unaffected (FWER holds at every `n`) - what was overstated was the design's power, not its guarantee. `docs/certificate-budget-vs-m.md`. |
| **The certificate has teeth.** Re-run the audit with the old `p95 ≤ τ` rule as the certificate and it **fails at τ = 0.25, 0.20 and 0.18** — 6, 3 and 1 false certificates out of 20, with a worst true exceedance of **25.5% against a 5% claim**. It passes at τ = 0.30 only because the fitted model happens to be conservative there, and at τ = 0.15 because its forecast is wide enough that it skips valve 65 entirely. **Three of five ceilings catch it.** | The τ-sweep in `docs/certification.md` and `docs/certification-sweep.svg`; same states, same validation sample, both rules. |
| **Root cause, not the loudest symptom.** Three fault modes — filter clog, pump wear, pressure-sensor bias — perturb dynamics only and never change the graph. Attributing the root by rejecting anomalous channels that have an anomalous ancestor scores **60/60** over 20 seeds per fault; picking the most anomalous channel scores **40/60**, and is **0/20 on pump wear**, where the loudest effects are downstream (vibration 14.2σ, power 14.1σ) and the cause is 4.7σ. | `scripts/fault_rca.py`, `docs/fault-modes.md`, `tests/test_fault_modes.py`. The default `clog` trace is asserted bit-identical by hash. Separation is on pressure **direction**, not magnitude — clog +0.29 psi, wear −0.23 psi, bias +1.20 psi — together with `filter_clog`, vibration and power; any single channel alone is ambiguous. |
| **It serves from cache in ~2 s.** Startup computes the graph, model, countdown and certificate once and stores them behind a **SHA-256 fingerprint** over every source file and build parameter that determines them — including the cache module itself. A cold build measured **13.7 s** end-to-end (11.3 s warm thread); a cache hit loaded in **1.59 s**, and the process served `/state` **2.3 s** after launch; any mismatch rebuilds. The key is verified before unpickling, and the write is atomic. | `app/precompute.py`, `python -m app.precompute`, `tests/test_precompute.py`. Seven cache tests, including a content-not-mtime test, a corrupt-file miss and an exact-equality replay of every endpoint from a loaded cache. |
| **Twin fidelity is bounded, and one-sided.** The 5% certificate survives while the twin does **not understate** the plant's risk by more than ~5% — its supply and pressure weights within ~95% of the plant's, its risk-intercept magnitude within ~105%. Pessimism is free: at 30% overstatement the true exceedance is 0.000. Optimism is not: +10% on the weights gives 5.10% and −10% on the intercept gives 10.35%. A **refitted** twin refuses valve 65 *before* the frozen certificate becomes false, so refitting errs on the safe side. | `scripts/twin_fidelity.py`, `docs/twin-fidelity.md`. Twenty cells, one axis at a time, 2,000 fresh validation rollouts per cell on a disjoint seed block, and the plant's trace hash asserted unchanged after every cell. |
| **The proposer sets the price, not the certificate.** Across 47 proposer graphs × 10 fit traces (470 points, 469 finite), the certified action's cost rises with the proposer's Δrisk error at valve 65 — Spearman **0.91**; median cost, counting abstention as infinity: ₹10, 15, 15, 25, 30, 47.5, ∞. The ₹10 action is available only while that error is below about 0.10. **All 285 finite abstentions were empty screens (`m = 0`)** — the certificate never rejected a proposal — and **0 of 184** certified actions had a 2,000-draw validation exceedance above α. | `scripts/proposer_quality.py`, `docs/proposer-quality.md`. Every point is a measured Δrisk error, not an edge-drop fraction: removing 10% of edges can be worse than 20% if the 10% draw takes a risk-relevant edge. |
| **The certificate has a price, and it is not monotone.** The bound moves with the draw sequence: valve 65 has failures on draws 60, 306, 355 and 376, so the bound is 4.95% at n=59, **5.79% at n=80**, and 2.01% at the pre-registered n=311; at n=400 it *rises* to 2.27%. The smallest `n` that certifies (59) is a rule-of-three lottery with **30% power**; 311 buys 90% at the **loosest** Holm rank only, and 57% at rank 0. | `scripts/certification_budget.py`, `docs/certification-budget.md`, `docs/certificate-budget-vs-m.md`. |

**The nominal score is one draw, and the ladder says where it stops.** On seed 7 the gate is exact (precision 1.000, recall 1.000, SHD 0); over 20 seeds the median is precision 0.889 / recall 1.000 with 15/20 passing. Degrading one trace property at a time, the median holds through φ = 0.98, Student-t ν = 3, T = 500 and a true edge |partial correlation| of 0.10 — but only 10/20 seeds pass at |r| = 0.10, all-contemporaneous edges drop median recall to 0.781, and the one stated justification the ladder confirms is a white latent: φ = 0.98 in `maint_age` drops median precision to 0.762 (7/20). The 0.85 AR cap is therefore conservative, not measured. Full tables: `docs/relaxation-ladder.md`.

## Transfer to real data

We ran the same PCMCI+ configuration on [causRCA](https://github.com/causalgraph/causRCA), a public industrial dataset with an expert graph, and the directed claim does not transfer: skeleton F1 is 0.50 / 0.39 / 0.32 and directed F1 is 0.53 / 0.18 / 0.00 on coolant / hydraulic / probe, against 1.00 on the synthetic plant — while our replication of causRCA's published PCMCI row matches its F1 exactly (0.2581 / 0.1579 / 0.2899), so the gap is the method and the data, not the harness.

| Subsystem | Scorable vars | Expert edges | Ours skeleton F1 | Ours directed F1 | causRCA PCMCI F1 |
|---|---:|---:|---:|---:|---:|
| Coolant | 17 | 11 | 0.500 | 0.533 | 0.2581 |
| Hydraulic | 17 | 18 | 0.385 | 0.182 | 0.1579 |
| Probe | 11 | 15 | 0.316 | 0.000 | 0.2899 |

Protocol, SHD conventions, and the exact replication: `docs/tier2-causrca.md`.

### Root cause on 100 real labelled faults

causRCA ships a labelled caused variable per fault run, so the attribution rule — the one that scores 60/60 on the synthetic faults — can be tested against real machinery.

| pipeline | Coolant | Hydraulic | Probe | **Pooled MAP@3** | **Macro** |
|---|---:|---:|---:|---:|---:|
| ours, **expert** graph (source) | 0.993 | **0.882** | 0.627 | **0.823** | **0.834** |
| ours, expert graph (manipulated-state) | 0.903 | 0.900 | 0.627 | 0.808 | 0.810 |
| causRCA TRUE-GRAPH (published) | 1.000 | 0.744 | 0.583 | 0.753 | 0.776 |
| ours, **discovered** graph (all data) | 0.807 | 0.690 | 0.395 | 0.619 | 0.631 |
| ours, **discovered** graph (normal operation) | 0.518 | 0.707 | 0.326 | 0.530 | 0.517 |
| causRCA PCMCI (published) | 0.559 | 0.375 | 0.206 | 0.363 | 0.380 |

**Against their published PCMCI pipeline we win every cell**, with 95% clustered-bootstrap intervals that exclude zero everywhere (+0.46 pooled, +0.45 macro). **Against their oracle TRUE-GRAPH pipeline we win hydraulic significantly** (+0.138, CI [+0.041, +0.222]), **tie on coolant, probe, pooled and macro, and have no significant loss in any cell.** The pooled and macro leads are ties, not wins - the earlier 0.762-vs-0.753 headline was inside noise, and the honest word is "matches".

Three things made the difference. **Ranking replaced gating** - MAP@3 consumes ranks, so a significance gate threw away the ordering of six brief coolant blips. **A type-aware statistic** - flags are scored by an exact two-proportion test of occupancy rather than a mean-shift z, because a Bernoulli's pre-fault SD is ~0.5 and a large change is ~1 sigma. **Answering their question** - causRCA labels the *manipulated state*, our rule answers *which source explains the anomaly*; both conventions are reported and the source row is the method row.

The all-data graph we discover ourselves is fault-contaminated and scores 0.619 pooled. The leakage-free normal-operation pipeline scores **0.530** (macro 0.517), **below the 0.563 correlation-only baseline**, because ten normal-operation windows yield **0 / 0 / 3 edges** with 1-3 varying channels. That is a loss with an interval, reported as one.

**Probe on the expert graph** is **0.627** MAP@3, up from 0.485 and against their 0.583; top-1 is 0.529 (18/34). The earlier gap was the statistic, not the threshold: a probe label is a binary occupancy flag whose pre-fault SD is ~0.5, so a 0.2-0.5 change is ~1 sigma and the 3-sigma mean-shift gate never fired. Scoring flags by Fisher's exact two-proportion test of occupancy, converted to the equivalent normal z and ranked at the same nominal 0.0027 stated once for all three subsystems, puts 40 of 42 above the nominal level; the two that remain are genuinely sub-threshold. The residual is semantics: causRCA labels the **manipulated state**, while our rule answers "which source best explains the anomaly". The manipulated-state convention costs 9.0 coolant MAP@3 points (0.993 → 0.903) and gains 1.8 on hydraulic.

Protocol, label handling and the full confusion: `docs/real-rca.md`.

### A second real process falsifies the generalisation

Tennessee Eastman (Rieth et al., Harvard Dataverse, 52 continuous variables, 500 runs per fault) is the opposite fault shape from causRCA: analog, downstream, compensated. Our rule rejected any channel with an anomalous ancestor, and TEP's labels sit **inside a 38-node strongly connected component** - where every node has an ancestor, so the test is vacuous and rejected the true label by construction.

Two fixes, both pre-registered before the numbers: condense the graph into SCCs and apply ancestor rejection only **across** components, and score a **window at the fault onset** rather than at the end of the run. Onset is sample index 20, verified identical across 6,000 comparisons, window width fixed at 20 samples.

| protocol | rule | top-1 | top-3 | shortlist | MAP@3 |
|---|---|---:|---:|---:|---:|
| late window | hard ancestor rule | 0 | 0 | - | 0.000 |
| late window | **SCC** | 0 | 791 | 1,499 | 0.044 |
| **onset** | **SCC** | **88** | **1,606** | **1,801** | **0.113** |

**1.35% top-1** is not a success claim, and the failures are enumerated: step faults carry almost all of it (87 of 88), random faults give 1, and sticking faults give none. Nine of thirteen families fail because the label is rejected outside its SCC by a cross-component ancestor (IDV1, IDV7), the mapped sensor is normal while its actuator moves (IDV4, IDV11), or nothing clears the anomaly gate at onset (IDV3, 9, 10, 14, 15).

What this does establish: on a DAG every SCC is a singleton, so the rule is **bit-identical** to the old one - 200 comparisons on causRCA, 0 mismatches, MAP@3 unchanged at 0.823 - and the synthetic faults stay at **60/60**. The change is strictly better where the graph is cyclic and provably neutral everywhere else. `docs/tep-rca.md`, `docs/rca-scc.md`

## What this does not do

- **It needs two things we cannot supply.** The certificate is a statement about the **twin**, not the plant: 2 of 311 rollouts exceeded the ceiling *under this model*. So a deployment needs (a) a **designed excitation experiment** - real normal-operation data is nearly static, and ten causRCA windows yielded 0/0/3 edges - and (b) a **twin validated to roughly 5% one-sided**. We measured the sensitivity: a twin 30% too pessimistic is free, 10% too optimistic breaks the 5% claim. Both are prerequisites before any number here means anything on real equipment.
- **The plant was rebuilt to be discoverable:** every edge is lagged, the risk index is linear, and the latent is white. `precision 1.00` is partly a property of that design, not of the method alone. The relaxation ladder measures how much: the method holds at φ = 0.98 (median precision 0.842, zero reverse edges over 20 seeds — which **falsifies our earlier justification** for capping φ at 0.85), at T = 500, and down to a true edge's |partial correlation| of 0.10, but only 10 of 20 seeds pass at that last level. What *is* required: a white latent. At φ = 0.98 the latent drops median precision to 0.762 and passes 7 of 20.
- **It does not transfer to real machinery.** On causRCA the same pipeline recovers 6 of 44 expert edges with the right direction (pooled directed F1 0.226, skeleton 0.406) against 16 of 16 on the synthetic plant. Most of causRCA's expert edges are instantaneous control logic — an alarm and a pump trip in the same scan — which a lag-based linear test cannot orient. Our harness is not the problem: replicating causRCA's published PCMCI row matches its F1 to four decimals.
- **The certificate is prior art, not a contribution.** A one-sided Clopper–Pearson bound on a failure probability, multiplicity-corrected over a finite candidate set with an abstain option, is published robotics certification (Vincent, Feldman & Schwager, IEEE T-RO 2024, arXiv:2309.10874). What that work does not do is propose the candidates; that proposal step is what is measured here.
- **The leakage-free real-data pipeline is below the correlation baseline.** The normal-operation graph scores pooled MAP@3 **0.530** (macro 0.517) against **0.563** for the correlation-only baseline, because ten normal-operation windows yield **0/0/3 edges**. The all-data graph's 0.619 is fault-contaminated and is not the full-pipeline number.
- **Probe is the weakest expert-graph cell.** It scores 0.627 MAP@3 (top-1 0.529, 18/34) against the published 0.583; the remaining gap is the label convention (manipulated state versus source), not the occupancy statistic. The discovered-graph probe cells are lower still: 0.395 all-data, 0.326 normal-operation.
- **The graph is recovered once and held fixed.** The windowed strength panel is a diagnostic over the declared edge set, not evidence that the graph changes under a fault; no dynamic-graph claim is made.
- **The confounder changes the graph, not the recommendation.** `vibration ↔ risk_index` is contemporaneous (lag 0), and the structural model consumes only lagged recovered edges, so PCMCI+ and LPCMCI produce an identical model and an identical action. Exposing the latent is a discovery result that a judge can verify; it does not alter the decision. Claiming otherwise would be false.
- **A lag-aware baseline is safer; it just never proposes the cheap action.** In the separate `docs/certification-budget.md` study, a lag-aware unrestricted VAR's proposed actions certify 10/10 seeds under the same twin certificate at ₹15–20 and realise a **lower** validation exceedance (0.00% vs 1.30–2.00%) and a lower mean final risk (2.0–5.8% vs 14.8–15.1%). Its cost disadvantage is *proposal-stage conservatism*: it cannot do the counterfactual, so its forecast for valve 65 is 47% (median), far above the ceiling, and it moves to a stronger action. **The certificate applies to the action, not the model** — if the lag-aware VAR had proposed valve 65, the same 2.01% bound would have certified it. What causality buys here is a better counterfactual forecast, which lets a cheaper action be proposed; it does not buy a better certificate. `docs/certification-budget.md`
- **The proposer curve has a named exception.** An unrestricted no-graph fit at seed 21 is wrong by 0.398 in Δrisk and still proposes valve 65, which the twin certifies at `p_upper` 2.010% against a validation exceedance of 1.70%. The proposer sets the price in the typical case, not in every case: including that family drops the Spearman from 0.91 to 0.53.
- **The audit cannot distinguish the certificate from the old rule at τ = 0.30.** Both pass 20/20 there; the model-p95 rule fails at τ = 0.25, 0.20 and 0.18 — 6, 3 and 1 false certificates out of 20, with a worst true exceedance of 25.5% against a 5% claim. At 0.30 the fitted model happens to be conservative, which is exactly why "it passed at the demo" is not evidence. The twin certificate is honest at every τ tested.
- **The six-candidate screen is load-bearing, and the certificate's power claim was overstated.** Holm certifies at `1 - δ/(m - rank)`, so a family of `m` pays `n_m × m` rollouts: **1,866** at the shipped `m = 6`, **21,080** at `m = 31` (11.3×), **220,818** at the k=2 grid's 247. Widening can also *lose* a certificate - a `k_a = 6` that passes at `m = 6` fails at `m = 31` because rank 0 tightens from `k ≤ 6` to `k ≤ 5`. And `n = 311` was solved at `δ = 0.05`, which is the **last** rank's level; at rank 0 the same `n` has **57%** power, not 90%. FWER still holds - the bound is valid, the power statement was not. `docs/certificate-budget-vs-m.md`
- **Twenty replications cannot prove a 5% rate.** The Clopper-Pearson upper bound on 0 of 20 is 13.9%. What the audit does establish is that the bound covers the validation estimate on 19 of 20 states, and that the negative control fails where it should - an audit with no power would pass both rules everywhere.
- **AC-7 passes, and it is a fix rather than a threshold change.** Δrisk relative error is 0.028–0.046 across five fit seeds at 120 steps (was 0.152–0.509). The old failure had two causes, both defects in our code: the ensemble divided its innovation by √H, leaving the residual term 7× too narrow, and every equation carried a self-lag, so `filter_clog` held its observed level while the fault kept ramping. The 300-state PIT is calibrated — 90% coverage 0.883 (target 0.86–0.94), KS p 0.197, median 90% width 0.93× the plant's own band — and the population bias is −0.0001. The demo state is still 4.8 points optimistic because its clog sits 0.036 below the ramp and the model re-anchors the trend at the observed state; that is a state-specific deviation, not a population bias.
- **The demo state is not the distribution.** The seed-7 state is a low-clog state: its ensemble is 0.63× the plant's band, inside a population where the median is 0.93×. Every headline number should be read as "at this state", which is why the 300-state PIT exists.
- **Interior accuracy improved but is still weakest in the mid-range.** Error at valve 55 is 0.106 absolute (was 0.166) and at 65 0.048 (was 0.064). The bilinear flow equation and the clog trend removed most of the mid-range penalty that one average linear coefficient produced.
- **The support now covers the search envelope.** The model is fitted on valve 10–100 and pump 1800–2400; the recommendation (65) and the correlation baseline (100) are both inside support, extrapolation factor 1.0. At valve 100 the correlation-only baseline forecasts 0.0066% and the plant realises 0.006%; the learned model's p95 there is 0.0109%. There is no in-envelope action left to clip, so the old 11.7%-versus-0.006% contradiction is gone.
- **A lag-aware baseline is a much stronger opponent.** An unrestricted VAR with lags 0–2 proposes actions that certify on **every** seed: 20/20 under the older p95 rule, and 10/10 under the twin certificate at ₹15–20. In the older 20-seed study it beats this model on realised risk on **11 of 20**, loses on 3 and ties on 6 (median difference −0.065); in the newer fixed-state study it is lower on 10 of 10, typically at valve 70 for ₹15. AC-8's claim belongs to the *correlation-only* baseline specifically, and even there only to the old narrow fit.
- **Abstention fires at the boundary, not where it used to.** With the corrected model the severe late-fault state is saveable — valve 85 clears τ = 0.05 (plant 200-seed p95 0.041) — so the old abstention demo no longer abstains. Abstention is still exercised at τ = 0.001, where even valve 100 is unsafe (plant p95 0.0016).
- **The countdown is a model forecast, not an oracle read:** median 4:23 against a true 3:15, and 11 of 50 runs never cross within 10 minutes. The UI labels it "not an oracle read".
- **LPCMCI is marked experimental** in tigramite's own documentation. It is used only as the latent-confounder contrast; PCMCI+ is primary.
- **The confounder is white noise by construction.** A persistent latent puts a directed lagged proxy into the observed projection that no latent-aware method can distinguish from a cause, so the confounding demo holds for a memoryless latent only.
- **One plant, one failure mode, one page (`/` and `/twin`).** No multi-plant, no persistence, no auth.
- **The closed loop is synthetic.** The causRCA transfer test is reported above and in `docs/tier2-causrca.md`; it does not reproduce the synthetic graph-recovery numbers.
- **Discovery is cubic-ish in the number of channels, and its precision can be controlled.** On synthetic VARs of the same family, `t = c·N^3.39` (R² 0.997): 0.84 s at 12 variables, 11.1 s at 24, 92.3 s at 48, and 96 does not finish in 300 s. At `pc_alpha = 0.05` precision is already marginal at **N = 12** (median 0.792) and fails on every seed at **N = 24** (0.731), with recall 1.000 - the failure is false positives, not missed edges. **Benjamini-Hochberg on the MCI p-values fixes most of that**: median precision **0.880 at 12, 0.884 at 24, 0.817 at 48**, SHD 14→5 and 64→19, recall 1.000, at no measurable time cost, and the plant's 16-edge graph is **edge-for-edge identical** at T=3000 and T=4000. It ships as an opt-in (`run(..., fdr_method='fdr_bh')`) rather than the default because the weak-signal check says so: BH is free on the nominal, Student-t, latent and all-lag-0 rungs (recall 1.000, deltas zero) but starts deleting true edges at a true |partial correlation| of 0.20 (6 of 20 seeds), 0.15 (11 of 20) and 0.10 (**18 of 20**; median recall 0.875 → 0.750 and the pass rate falls 10/20 → 7/20). Precision is the binding side above that, so BH is the right knob when precision dominates and the wrong one when a real weak edge is the thing you are trying to keep. Stability selection ties it at 24, is worse at 48, costs 8-18x and loses a plant edge - rejected. `docs/discovery-scaling.md`, `docs/discovery-fdr.md`, `docs/relaxation-ladder-bh.md`
- **The certificate's price is superlinear in the candidate family.** Holm certifies at `1 - delta/(m - rank)`, so a family of `m` pays `n_m × m` rollouts: **1,866** at the shipped `m = 6`, **21,080** at `m = 31` (11.3×), **220,818** at 247. Widening the search can also *lose* a certificate already held - a `k_a = 6` that passes at `m = 6` fails at `m = 31`. `docs/certificate-budget-vs-m.md`
- **Root-cause attribution answers with a shortlist inside a cycle.** It scores 60/60 on the synthetic faults and 0.823 pooled on causRCA. On Tennessee Eastman - labels inside a 38-node SCC - a pre-registered onset window plus the SCC rule reaches **88 of 6,500 top-1 (1.35%)**, 1,606 top-3 and 1,801 shortlists, carried almost entirely by step faults; nine of thirteen families still fail for reasons stated per family. A single node is not identifiable inside a cycle, the shortlist is the honest output, and on DAGs the rule is bit-identical to the old one. `docs/tep-rca.md`, `docs/rca-scc.md`
- **A dead sensor degrades the graph more than the advice, and the policy is uneven.** Masking any of the 12 channels leaves 32 of 36 cells recommending the same certified action; the graph's SHD rises to as much as 16 with up to 40 spurious edges, and it is the **twin certificate, measured on the unmasked plant**, that keeps the advice safe. Losing `coolant_flow` moves the recommendation to valve 75 at 2× the cost; losing the outcome channel abstains while no-action risk is 49.7%; losing an actuator used to return 503 and now returns `ABSTAIN`. A channel that is 30% missing is mean-imputed and **not flagged**. `docs/missing-channel.md`
- **Event data is ingested but not adopted.** `core.discover.run(events=...)` turns plant events into lagged step indicators; on the only trace where events fire they add four edges the declared graph scores as false and no declared edge, costing precision 0.609 → 0.519 and SHD 11 → 15, so discovery stays on channels. The event step's lag-1 autocorrelation is 0.9957, giving ~9 effective observations, so those edges are weak evidence either way. `docs/heterogeneous-ingestion.md`

## Reproduce

Python 3.12. Install once from the repo root with `uv sync` (creates `.venv` from
`uv.lock`); every command below is then prefixed with `uv run`. Every trace,
bootstrap draw, countdown and ensemble uses a fixed seed. Run from the repo root.

```bash
# 1. Nominal calibration -> calib.json (seed 11, two 300-step passes)
uv run python -m sim.calibrate                  # 0.2 s

# 2. Serve. State seed 7, discovery seed 7 (3,000 steps), fit seed 27 on the
#    identification sweep, countdown seed 0.
uv run uvicorn app.api:app --port 8010
# a cache hit serves /state and /graph in ~2 s; the cold warm thread measured 11.3 s
# (screen + 6 x 311 twin rollouts; /apply measured 2.6 ms)

# 3. The recommendation
curl -s -X POST http://127.0.0.1:8010/recommend
# status RECOMMEND · valve_pos 65.0 · predicted_risk 0.100866 · p95 0.165668
# p_upper 0.020104 · n 311 · m 6 · k_a 2 · cost 10.0

# 4. The closed loop: recommendation and correlation baseline, 120 steps each
curl -s -X POST http://127.0.0.1:8010/apply -H "Content-Type: application/json" -d '{}'
# realised_risk 0.102412 · baseline_realised_risk 0.00006 · cost_ratio 4.5

# 5. Discovery score (PCMCI+ 0.9 s, LPCMCI 4.2 s at T=4000, 12 variables, tau_max=2)
uv run pytest tests/test_discover.py -q         # 14 passed, ~9 s

# 6. All 140 tests
uv run pytest -q                                # 140 passed, ~63 s
```

## Stack

Python 3.12 · numpy/scipy · tigramite 5.2.10.1 (PCMCI+, LPCMCI) · FastAPI + uvicorn · vanilla JS/SVG.

Licensed GPL-3.0 because `tigramite` is GPL-3.0.
