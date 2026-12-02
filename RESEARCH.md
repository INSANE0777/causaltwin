# RESEARCH.md — CausalTwin (01SNH-AI-01)

Deep research for SNH'26 AI track. Started 1 Dec 2026.
Scope: everything needed to build a *defensible* causal digital twin in six days, and to know
what is already solved so we don't rebuild it.

Every claim below marked **[verified]** was checked against the live source during this research.
ArXiv identifiers are given so they can be re-checked.

---

## 1. TL;DR — five findings that change the plan

1. **The term "Causal Digital Twin" is already taken, and there is a canonical origin.**
   PG Madhavan, *Structural & Granger CAUSALITY for IoT Digital Twin*, arXiv:2203.04876 (2022),
   defines the "Causal Digital Twin" as an SVAR model + Kalman filter + ICA, rendered as a
   "fence graph", validated on NASA bearing data. **[verified]** We are not inventing the term;
   we must be explicit about how we differ (we add intervention *search* under a cost budget).

2. **Our simulator contains a latent confounder, so PCMCI+ alone is invalid.**
   PCMCI+ assumes "no hidden variables". Our `maint_age` drives both `vibration` and
   `failure_risk` and is unobserved. The correct algorithm class is **LPCMCI** (latent
   confounders, arXiv:2007.01884) or **J-PCMCI+**. **[verified]** This is the single most
   important technical decision in the build — get it wrong and the recovered graph is
   systematically wrong in exactly the way the demo is supposed to disprove.

3. **"Smallest intervention under a cost constraint" is a named research problem: budgeted
   causal bandits.** Key papers: *Causal Bandits* (arXiv:1606.03203), *Budgeted and
   Non-budgeted Causal Bandits* (arXiv:2012.07058), *Active Learning for Optimal Intervention
   Design* (arXiv:2209.04744), *Confounded Budgeted Causal Bandits* (arXiv:2401.07578). **[verified]**
   Using this vocabulary in the submission converts an improvised optimiser into a
   positioned contribution.

4. **There is a published head-to-head benchmark of causal vs. correlation AI for predictive
   maintenance** (arXiv:2512.01149, 2025). **[verified]** That is a ready-made framing and an
   evaluation protocol — and the exact claim the judges are being asked to believe.

5. **DoWhy, causal-learn, tigramite and gCastle already exist and are mature.** **[verified]**
   The build is integration + intervention design + UI, not algorithm invention. Budget
   accordingly: two thirds of the six days is *not* machine learning.

---

## 2. What the problem statement actually asks for

Decomposed into seven testable capabilities. Each must have an artifact in the submission.

| # | Capability | Test question | Artifact |
|---|---|---|---|
| 1 | Ingest heterogeneous time series | Does it handle lagged, noisy, multi-rate input? | ingest log + schema |
| 2 | Discover causal relations | Does the recovered graph match truth? | SHD / precision / recall table |
| 3 | Separate correlation from intervention | Does it reject a strong-but-spurious edge? | the confounder experiment |
| 4 | Simulate what-if interventions | Does `do(X=x)` produce a credible trajectory? | fan chart / rollout |
| 5 | Predict downstream effect | Is the predicted effect close to the realised one? | effect-error table |
| 6 | Recommend the *smallest* intervention | Is it cheaper than brute force and still sufficient? | cost vs. risk-reduction plot |
| 7 | Explain with confidence | Can a human see why, and how sure? | graph + path highlight + interval |

Capability 6 is the one nobody else will build properly. Capabilities 1–5 are table stakes;
they are what a "causal dashboard" does. **The differentiator is 6, and 3 is the proof
that 2 is real.**

---

## 3. Term lineage — who already owns "Causal Digital Twin"

| Work | Year | What it does | Why we are different |
|---|---|---|---|
| Madhavan, *Structural & Granger Causality for IoT Digital Twin*, arXiv:2203.04876 | 2022 | SVAR + Kalman + ICA → "fence graph"; counterfactuals indicated, not built | No intervention *search*; no cost constraint; no UI |
| *From prediction to intervention: causal digital twins for personalised clinical decision support*, DOI 10.1186/s12967-026-07895-8 | 2026 | SCM + potential outcomes + RL, clinical | Different domain; RL policy, not minimal-change recommendation |
| *Causal Digital Twins for Cyber-Physical Security*, arXiv:2510.09616 | 2025 | Anomaly detection in ICS | Detection, not intervention recommendation |
| Nokia Bell Labs `causal-digital-twin` repo | 2021 | Repro code for a 5G fault-mimicking model | Research repro, not a system |

**Positioning sentence for the submission:**
> Prior causal digital twins stop at detection or effect estimation. This one answers a
> different question — *what is the cheapest change that clears the risk?* — which is a
> budgeted intervention-search problem, not an inference problem.

---

## 4. Theory the build must respect

- **Structural Causal Model (SCM):** a DAG plus structural equations plus exogenous noise.
  Our simulator *is* an SCM, which is why ground truth is available.
- **The ladder of causation** (Pearl): association → intervention → counterfactual.
  A model that only answers rung 1 is a correlator. The PS is explicitly asking for rung 2
  and 3.
- **`do(X=x)`** = remove incoming edges to X, set X to x, propagate. Implemented in our
  simulator by overriding the actuator value before propagation (`Plant.fixed`).
- **Backdoor / frontdoor adjustment:** how an effect is identified from observational data.
  DoWhy automates identification and, crucially, **refutation** (placebo treatment,
  random common cause, subset validation). Refutation is what makes a claim believable to
  a sceptical reviewer — include the refutation results, not just the estimate.
- **Faithfulness and causal sufficiency** are the two assumptions that most often break in
  practice. Ours break deliberately: the simulator has a latent confounder, so we must use a
  method that tolerates it and *say so*.

---

## 5. Discovery — algorithm menu and the one we must use

> **Superseded by §15 (measured 1 Dec): PCMCI+ is primary and LPCMCI is the contrast. Do not act on the recommendation below.**

From the tigramite documentation table **[verified]**, plus causal-learn's method index.

| Method | Key assumption | Handles latent confounders | Output |
|---|---|---|---|
| Granger / VAR | no instantaneous effects, linear | **no** | lagged edges |
| PC | causal sufficiency, faithfulness | no | CPDAG |
| FCI | **allows latent confounders** | **yes** | PAG |
| GES | causal sufficiency, score-based | no | CPDAG |
| NOTEARS / GOLEM | linear, acyclic, continuous | no | weighted DAG |
| LiNGAM / VAR-LiNGAM | linear, non-Gaussian | no | ordered DAG |
| PCMCI | stationarity, no contemporaneous links | no | lagged + undirected contemporaneous |
| **PCMCI+** | stationarity, **no hidden variables** | no | time-series CPDAG |
| **LPCMCI** | stationarity only | **yes** | time-series PAG |
| J-PCMCI+ | multiple datasets, context confounding | partly | joint CPDAG |
| RPCMCI | regime-dependent | no | per-regime graphs |

**Decision (superseded by §15): LPCMCI (arXiv:2007.01884) was the intended primary. It is not.
See §15 for the measured result and the revised choice.**

The comparison is the demo. Run both on the same data:

- PCMCI+ (assumes no hidden variables) will attribute part of `maint_age`'s effect to
  `vibration` — a **false edge** into `failure_risk`.
- LPCMCI (permits latent confounders) should mark that relation as confounded (a bidirected
  edge) rather than direct.

Showing "the naive method invents an edge, ours doesn't" is a four-second visual and it is
the literal subject of the problem statement. **That is the money shot for the AI track.**

Supporting papers **[verified]**:
- Runge, *Discovering contemporaneous and lagged causal relations...*, arXiv:2003.03685 (PCMCI+)
- Runge et al., *High-recall causal discovery for autocorrelated time series with latent
  confounders*, arXiv:2007.01884 (LPCMCI)
- Gerhardus & Runge, *Causal discovery for time series from multiple datasets with latent
  contexts*, arXiv:2306.12896 (J-PCMCI+)
- Moraffah et al., *Causal inference for time series analysis: problems, methods and
  evaluation* — the standard survey for evaluation practice

---

## 6. Estimation and refutation

**DoWhy** (py-why/dowhy) **[verified]** is the end-to-end library: model → identify →
estimate → refute. It supports backdoor, frontdoor, IV, and gives `do(x)`-style intervention
queries through `dowhy.interpreter` / `gcm` (graphical causal model) for counterfactuals.

**EconML / causal-learn** for heterogeneous effect estimation if we need per-regime effects.

We use DoWhy for the **estimation** path and our own simulator for the **counterfactual
rollout**, because the simulator is the only thing that can propagate an intervention
forward in time with feedback. DoWhy estimates the effect; the simulator shows the
trajectory. Both numbers must agree — that agreement is a second piece of evidence.

---

## 7. Minimal intervention — the actual differentiator

This is the capability the PS asks for and the literature calls **budgeted causal bandits** /
**optimal intervention design**.

| Paper | ID | Relevance |
|---|---|---|
| *Causal Bandits: Learning Good Interventions via Causal Inference* | arXiv:1606.03203 | formalises choosing interventions to maximise a reward via causal graph |
| *Budgeted and Non-budgeted Causal Bandits* | arXiv:2012.07058 | **the cost constraint** — exactly "smallest intervention" |
| *Active Learning for Optimal Intervention Design in Causal Models* | arXiv:2209.04744 | which intervention to probe to find the optimum |
| *Confounded Budgeted Causal Bandits* | arXiv:2401.07578 | budget + latent confounding — our exact setting |

**Our formulation (write it this way in the submission):**

```
minimise   cost(Δ)  +  λ · risk(Δ)
subject to risk(Δ) ≤ τ        τ = 0.25 (operator-set risk ceiling)
           Δ ∈ admissible actuator deltas
           |Δ|_0 ≤ k          (at most k actuators touched: "smallest")
```

Three properties that make this defensible:
- **cost(Δ)** is declared up front (energy, downtime, wear), not invented after the fact.
- **|Δ|₀ ≤ k** encodes "smallest" as *fewest actuators changed*, which is the operationally
  meaningful reading — a plant manager will accept one valve change, not six coordinated ones.
- **τ** is the operator's risk appetite, so the output is a frontier, not a single answer.

Solve by exhaustive search over a discretised delta grid (the space is small: 2 actuators ×
~9 levels = trivial), which means **the result is globally optimal and exactly reproducible** —
no hand-waving about convergence. Report brute-force cost as the baseline it beats.

---

## 8. Prior art in adjacent domains (what judges may compare us to)

- **Manufacturing:** *Prescriptive maintenance with causal machine learning* (arXiv:2206.01562);
  *PriMa-Causa* (arXiv:2610.31147, 2026); *Integrating a Causal Foundation Model into a
  Prescriptive Maintenance Framework for OEE* (arXiv:2512.00969).
- **The killer benchmark:** *A Benchmark of Causal vs. Correlation AI for Predictive
  Maintenance* (arXiv:2512.01149, 2025) **[verified]** — published evidence that causal models
  beat correlational ones for maintenance decisions. Cite it; it is our thesis, already
  peer-reviewed.
- **Microservices / cloud:** *Root Cause Analysis for Microservice Systems based on Causal
  Inference: How Far Are We?* (arXiv:2408.13729); *CausalRCA* (arXiv:2209.02500); *Neural
  Granger RCA* (arXiv:2402.01140).
- **LLM-assisted discovery:** *CausalBN-Bench* (arXiv:2404.06349), *HOLOGRAPH*
  (arXiv:2512.24478), *Realizing LLMs' Causal Potential Requires Science-Grounded, Novel
  Benchmarks* (arXiv:2510.16530). **Do not** build the project on an LLM guessing the graph;
  the benchmarks show that is still unreliable. Optional garnish only.

---

## 9. Datasets and benchmarks

| Source | What it is | Use |
|---|---|---|
| **Our simulator** (`sim/plant.py`) | SCM with declared ground truth, hidden confounder, controllable actuators | primary; the only source with a *known* answer key |
| **causRCA** — github.com/causalgraph/causrca, Zenodo 15876410 | real machinery dataset for causal discovery + RCA, CIRPe 2025 | optional second validation on real data |
| **Tennessee Eastman Process** | classic 52-variable chemical benchmark with fault scenarios | optional credibility if time permits |
| **DoTime** (arXiv:2607.27263) | synthetic generator for interventional + counterfactual time series | reference for evaluation design |

Only the simulator gives us *both* ground-truth edges *and* the ability to actually apply an
intervention. causRCA gives realism but no intervention loop. Use causRCA to show the method
isn't simulator-only, if day 3–4 has slack.

---

## 10. Evaluation protocol

Report all four. A submission with two of these looks like a demo; with four it looks like a
result.

| Metric | Definition | Target |
|---|---|---|
| **SHD** (structural Hamming distance) | edge insertions + deletions + reversals vs. truth | ≤ 3 of 18 true edges |
| **Precision / recall / F1** on edges | lag-aware matching | F1 ≥ 0.85 |
| **Effect error** | \|predicted Δrisk − realised Δrisk\| / realised, from `do()` rollout | ≤ 15% |
| **Intervention cost ratio** | cost(recommended) / cost(brute-force optimum), same risk target | ≤ 0.30 |

`dodiscover.metrics.structure_hamming_dist` **[verified]** implements SHD if we don't want to
write it. Write it anyway — it's 15 lines and it lets us report lag-aware matching.

**Report the confounder experiment explicitly:**
> PCMCI+ inserts `vibration → failure_risk` as a direct edge (false positive, latent
> confounding). LPCMCI marks it as confounded. Ground truth: it is confounded.

---

## 11. Stack: reuse vs. build

| Layer | Decision | Library |
|---|---|---|
| Simulation | **build** | numpy only — it is our ground truth and must be ours |
| Discovery | **reuse** | `tigramite` (PCMCI+, LPCMCI) — the only mature implementation |
| Cross-check discovery | reuse | `causal-learn` (FCI/GES) as a second opinion |
| Effect estimation + refutation | **reuse** | `dowhy` |
| Counterfactual rollout | **build** | our simulator, driven by `do()` |
| Intervention optimiser | **build** | exhaustive over a discretised grid |
| Graph rendering | reuse | a force/ dag layout in the browser |
| UI | **build** | one page, one screen |

Rule for the six days: **nothing in the "build" row may be replaced by an LLM call.** The
submission's whole claim is that the maths is real.

---

## 12. Trap list

1. **PCMCI+ with a latent confounder.** Use LPCMCI. If the recovered graph has a direct
   `vibration → risk` edge, we have failed the PS's central requirement.
2. **Correlation dressed as causation.** A heatmap is not a graph. Plot directed, lagged
   edges with arrowheads and lag labels.
3. **Over-large graphs.** 12 observable variables is plenty. A 52-variable graph demos badly.
4. **Unvalidated effect estimates.** DoWhy's `refute_estimate` is not optional; a placebo test
   that "fails to fail" is the evidence.
5. **Simulator that is too easy.** If interventions work trivially, the optimiser has nothing
   to solve. The valve-vs-pump tradeoff must be real (see §13).
6. **Explaining the DAG before showing the failure.** Judges meet the problem first, the
   maths second.
7. **Claiming "novel method".** We are not inventing LPCMCI. Claim the *system* and the
   *intervention formulation*, both of which are genuinely new in combination.

---

## 13. Current state of the build

> **Superseded by §15 (measured 1 Dec) for the algorithm choice and calibration narrative; read §15 before acting on this section.**

`sim/plant.py` v3 exists: 12 observed variables, **18** ground-truth edges (19 before
`vibration → failure_risk` was deleted), one hidden confounder (`maint_age`), two controllable
actuators, deterministic with a seed. Calibration lives in `calib.json`.

**v1 defects found by review, all verified, all fixed in the plan:**

1. **`vibration → failure_risk` was a true edge.** The risk equation contained
   `+1.6·(vibration − 1.29)`. That makes the intended "PCMCI+ invents a false edge" claim false,
   because the edge is real. v3 deletes it: vibration becomes a pure symptom of `maint_age`,
   which is the confounder the demo exists to expose.
2. **Nominal window was contaminated.** `simulate(150, seed=1)` injects the fault from t=120,
   so a "nominal" run reached risk 0.668. v3 adds `drift` and requires `fault_rate=0.0`.
3. **Actuators were constant**, so no algorithm could learn the edges out of `valve_pos` or
   `pump_rpm`. v3 adds bounded excitation (`excite=True`) for the discovery trace.
4. **`failure_risk` was deterministic** in its parents, which degenerates conditional
   independence testing. v3 adds observation noise.
5. **Risk constants were hand-tuned**, which produced the 0.596 failure. v3 z-scores the risk
   inputs against a calibrated nominal run.

Risk ceiling is **τ = 0.30** (not 0.25 as written in §7 of this document); `k = 1` actuator,
because with two actuators `k = 2` excludes nothing.

---

## 14. References

**Term origin and causal digital twins**
- https://arxiv.org/abs/2203.04876 — Structural & Granger Causality for IoT Digital Twin
- https://doi.org/10.1186/s12967-026-07895-8 — Causal digital twins for clinical decision support
- https://arxiv.org/abs/2510.09616 — Causal Digital Twins for Cyber-Physical Security
- https://github.com/Nokia-Bell-Labs/causal-digital-twin

**Discovery**
- https://arxiv.org/abs/2003.03685 — PCMCI+ (contemporaneous + lagged)
- https://arxiv.org/abs/2007.01884 — LPCMCI (latent confounders) ← **the one we use**
- https://arxiv.org/abs/2306.12896 — J-PCMCI+ (multiple datasets, latent contexts)
- https://github.com/jakobrunge/tigramite
- https://github.com/py-why/causal-learn
- https://gcastle.readthedocs.io — gCastle

**Estimation**
- https://github.com/py-why/dowhy
- https://www.pywhy.org/dowhy — documentation, identification + refutation

**Intervention design**
- https://arxiv.org/abs/1606.03203 — Causal Bandits
- https://arxiv.org/abs/2012.07058 — Budgeted and Non-budgeted Causal Bandits
- https://arxiv.org/abs/2209.04744 — Active Learning for Optimal Intervention Design
- https://arxiv.org/abs/2401.07578 — Confounded Budgeted Causal Bandits

**Prescriptive maintenance**
- https://arxiv.org/abs/2512.01149 — Benchmark of Causal vs. Correlation AI for Predictive Maintenance
- https://arxiv.org/abs/2512.00969 — Causal foundation model for OEE
- https://arxiv.org/abs/2610.31147 — PriMa-Causa
- https://arxiv.org/abs/2206.01562 — Prescriptive maintenance with causal ML

**Root cause (cloud)**
- https://arxiv.org/abs/2408.13729 — RCA for microservices: how far are we
- https://arxiv.org/abs/2209.02500 — CausalRCA
- https://arxiv.org/abs/2402.01140 — Neural Granger RCA

**Benchmarks / datasets**
- https://github.com/causalgraph/causrca — causRCA dataset
- https://zenodo.org/records/15876410 — causRCA (Zenodo)
- https://arxiv.org/abs/2607.27263 — DoTime synthetic benchmark generator

**Metrics**
- https://www.pywhy.org/dodiscover/dev/generated/dodiscover.metrics.structure_hamming_dist.html — SHD
- https://fentechsolutions.github.io/CausalDiscoveryToolbox/html/metrics.html — SHD variants

---

## 9b. Missing-data causal discovery (added 1 Dec)

Relevant if a sensor channel drops out mid-run — which is a realistic failure mode for a plant
twin and a likely judge question. This is **not** a second problem statement; it is a
robustness property of the discovery stage, and it belongs under capability 7 (confidence).

- **Causal Discovery in the Presence of Missing Data** — arXiv:1807.04010 (2018). Establishes
  that test-wise deletion / imputation choices bias the recovered graph, and that the bias is
  systematic rather than random noise.
- **MissDAG** — arXiv:2205.13869 (2022). Continuous additive noise models with missing data;
  EM-style recovery of the graph under MAR/MNAR.
- **COKE: Causal Discovery with Chronological Order and Expert Knowledge in High Proportion of
  Missing Manufacturing Data** — arXiv:2407.12254 (2024). Manufacturing-specific, high missing
  rate. Closest published setting to ours.
- **Multiple imputation and test-wise deletion for causal discovery with incomplete cohort
  data** — PMID 35908775 (2022). Practical comparison of the two standard remedies.

**Design that uses this without diluting the project:** mask one channel for 30% of the window,
re-run discovery, and report (a) SHD degradation, (b) whether edges incident on the missing
channel are flagged lower-confidence, (c) whether the recommender **abstains** instead of
recommending off a damaged graph. Abstention is the honest behaviour and it is a strong demo
beat: a system that says "I cannot answer, a sensor is missing" is more trustworthy than one
that guesses.

---

## 15. Addendum — the discovery gate, measured (1 Dec)

This section supersedes the algorithm decision in §5 and the calibration narrative in §13.

### Result

On `simulate(4000, fault_rate=0, drift=False, excite=True)` against the 16 ground-truth edges
whose endpoints are observed:

| method | precision | recall | F1 | SHD | seconds |
|---|---|---|---|---|---|
| **PCMCI+** | **1.000** | **1.000** | **1.000** | **0** | 0.8 |
| LPCMCI | 0.889 | 1.000 | 0.941 | 2 | 4.1 |

Across seeds 7–11: PCMCI+ precision 0.833–1.000, recall 0.938–1.000; LPCMCI precision
0.762–0.889, recall 1.000 throughout.

### Why the first attempt failed, and what it taught

The first pass scored PCMCI+ at 0.600 / 0.562 and LPCMCI at 0.348 / 0.500. The cause was not the
algorithm:

1. **Most ground-truth edges were contemporaneous (lag 0).** No method can *orient* a
   contemporaneous link without extra assumptions; PCMCI+ can only report it undirected. The
   plant was asking for a direction that was not in the data.
2. **The outcome was `sigmoid(linear)`** while ParCorr assumes linear-Gaussian. Substituting the
   logit raised LPCMCI precision from 0.348 to 0.526 — same algorithm, correctly specified input.
3. **Autocorrelation φ=0.98** cut the effective sample size to ~80 and produced reverse edges
   such as `power_draw → load`.

Fixes: every structural edge now carries a lag ≥ 1; discovery runs on a linear `risk_index`
with `failure_risk = sigmoid(risk_index)` kept for display; φ ≤ 0.85; T = 4000.

### Consequences for the write-up

- **PCMCI+ is primary, not LPCMCI.** With every edge lagged, causal sufficiency costs nothing, and
  PCMCI+ is both exact and 4.5× faster. This reverses §5.
- **The latent is white, not persistent.** `MAINT_AR` φ = 0. With memory in the latent, the
  observed projection contains a *directed* lagged proxy (`vibration_{t−1} → risk_t`) that no
  latent-aware method can distinguish from a cause, making the confounder claim unachievable in
  principle. Persistence lives in the degradation ramp, not in the innovation.
- **AC-6 is seed-dependent.** LPCMCI returns the `vibration ↔ risk_index` pair bidirected on 4 of
  5 seeds; it orients it on one. Report the rate rather than hiding it. The trustworthy proof of
  confounding is behavioural: intervening on the pump does not deliver the risk reduction a
  correlation-only model predicts.
- **Identifiability is now tested, not assumed.** `tests/test_identifiability.py` requires every
  ground-truth edge to have |partial correlation| ≥ 0.10 given its other parents. The weakest is
  `pump_rpm → vibration` at 0.175; it measured 0.075 before the vibration gain was raised in the
  plant. This test catches weak edges but **not aliasing** — `compressor_duty` was an exact copy
  of `supply_temp` until it was given its own innovation.

## 16. The excitation/confounding trade-off - a negative result (2 Dec)

**Question.** Can the plant demonstrate that causal structure beats correlation, by making a *controllable* variable confounded? The mechanism tried was `maint_age -> pump_rpm`: operators push the pump as the bearing wears, so `pump_rpm` acquires a confounded association with `risk_index` on top of its genuine causal path `pump -> flow -> pressure -> risk`.

`scripts/spike_confounded_actuator.py` sweeps the coupling `C` and reports the observational slope, the causal slope, the identifiability floor, and the discovery scores.

**On an unexcited fault trace the reversal exists - but only for negative `C`.** Pump's causal effect on risk is *positive* (+0.68 logit per 1000 rpm at t=600; the pressure term beats the supply-temperature term), so a positive wear->pump association reinforces it. A reversal requires operators to *ease off* the pump as wear rises (`C < 0`), which is the mirror of the realistic story. At `C = -0.1` the observational slope is -31.8/1000 against a causal +0.68.

**It does not survive the fit protocol.** Both the causal model and the baselines are fitted on `simulate(600, fault_rate=0.0016, drift=True, sweep=True)`, which randomises the pump over 1800-2400 rpm. On that trace the pump's sd is 216 rpm while the wear offset is 6-30 rpm - about 1%. The confounded covariance that dominates an unexcited trace is divided by the sweep variance and vanishes:

| C | pump slope on the fit trace | valve slope |
|---|---|---|
| +0.0 | +0.42 +/- 2.59 | -0.1838 +/- 0.0025 |
| +0.5 | +0.55 +/- 2.53 | -0.1838 +/- 0.0025 |
| -0.5 | +0.29 +/- 2.54 | -0.1839 +/- 0.0025 |

No significant reversal at any coupling in the grid. Forcing one needs |C| ~ 2, i.e. a 1200+ rpm swing per unit wear - outside the pump's envelope - and discovery collapses there (precision 0.71-0.75).

**Discovery degrades at every nonzero coupling.** `vibration -> pump_rpm` at lags 0 and 1 appears, the reverse of the true `pump -> vibration@1`, because making the latent drive an actuator turns a latent common cause into observed confounding that PCMCI+ cannot represent. Precision falls 1.00 -> 0.88 at |C| = 0.1 and to 0.79 at C = -0.5. A scalar 0.80 threshold hides a *reversed actuator edge*, which is precisely the error the benchmark exists to punish.

**Conclusion - the trade-off is structural.** Identification needs an excitation strong enough to span the operating envelope; demonstrating a confounder needs the confounder to dominate the actuator's variance. Those requirements are opposed. The stronger the experiment, the less any realistic confounder can bias the fit. A benchmark cannot be simultaneously a good identification experiment and a good confounding demonstration.

**Consequence for the claims.** Causality's contribution in this system is identification, interpretability, and the abstention policy - not beating a correlational baseline on this plant. Do not claim otherwise; the measurement says a lag-aware VAR beats us 20/20 on realised risk, and the confound that would have punished it is not demonstrable here.

## 17. Prior art and what we may claim (3 Dec)

A deliberate adversarial search for work that would make our claims false. The
headline: **the certificate is not novel, and the proposal is not either; the
measured difference between them is.**

### Element by element

| element | status | closest prior art |
|---|---|---|
| learned causal model proposes ranked `do(X=x)` | established | causal bandits (Lattimore et al. 2016, arXiv:1606.03203; Yabe et al. 2021, arXiv:2012.07058) |
| twin samples `n` iid rollouts per candidate | established | Vincent, Feldman & Schwager, IEEE T-RO 2024, arXiv:2309.10874; Campi & Garatti 2008 |
| one-sided Clopper-Pearson bound on `P(L>τ)`, multiplicity-corrected, certify-or-abstain | **established, near-verbatim** | Vincent et al. 2024, Thms 4-5 and Sec. VIII (they use Sidak; we use Holm) |
| `n` pre-registered from a power requirement | established | Wilson & Farrow, Technometrics 63:523 (2021); Kalra & Paddock 2016 |
| certificate non-monotone in `n` | known consequence | anytime-valid inference, Ramdas et al. 2023, doi:10.1214/23-sts894 |
| twin-fidelity budget the certificate depends on | structure established | Vincent et al. 2024 Sec. VI-VII (symmetric shift); Cornish et al., JMLR, arXiv:2301.07210 |
| **proposer quality, not certificate tightness, sets decision cost** | **no prior art found** | nearest: Jin & Candes 2022, arXiv:2210.01408 (selection efficiency depends on model score) |

### The claim we can defend

> We do not propose a new statistical certificate. We show that a known
> finite-sample certificate can be attached to interventions generated by an
> identified causal model, and that in this pipeline the binding constraint on
> decision cost is the **proposer's recall of the effective intervention, not the
> tightness of the certificate**: a model that can certify an action but cannot
> propose it yields no certified decision. We quantify, for this gate, how the
> certificate degrades under a one-sided twin-fidelity budget and how it behaves
> as the pre-registered `n` grows.

### Claims that must not be made

Novel certificate; novel CP+Holm; novel propose-then-verify; novel power-based
sample size; novel digital-twin certification; non-monotonicity as a discovery;
"first to statistically certify causal interventions".

### Three attacks, and where we stand

1. **Dependence across candidates.** Common random numbers across actions break
   Sidak (as Vincent et al. note). **Holm is valid under arbitrary dependence**
   (Holm 1979), which is why we use it: the same seed list is used for every
   action, so the draws are paired and the guarantee survives.
2. **Holm after screening.** FWER control needs the candidate set fixed
   independently of the twin data. Ours is: the screen reads only the fitted
   model's forecast, never a plant outcome, so `m` cannot depend on the rollouts.
3. **Power against what alternative.** `n = 311` is fixed by `p_target = 0.02`
   at 90% power; the alternative is stated, not implied (`core/optimize.py::design_n`).

### Missing citations to add

Vincent et al. 2024; Cornish et al. 2025 (a twin cannot be *certified* from
observational data, only falsified — our fidelity budget is therefore an
assumption to be measured, which is exactly what `docs/twin-fidelity.md` does);
Jin & Candes 2022; Wilson & Farrow 2021; Hanley & Lippman-Hand 1983 (rule of
three); Clopper & Pearson 1934; Holm 1979.
