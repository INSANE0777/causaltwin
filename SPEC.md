# SPEC — CausalTwin (v2)

**Status:** draft for review · **Owner:** Afjal · **Track:** AI (01SNH-AI-01) · **Build window:** 1–6 Dec 2026

v2 changes (after technical review): the optimiser now runs on a **learned** model, not the
simulator; `vibration` is no longer a true cause of failure; discovery runs on a stationary,
excited trace; the recommendation carries a `status` and a confidence.

---

## 1. Purpose

A system that (a) recovers the causal structure of a running plant from sensor data alone,
(b) **learns a predictive model from that recovered structure**, and (c) recommends the
**cheapest intervention** that brings failure risk under an operator-set ceiling — then proves
the recommendation against the real plant.

### 1.1 What this is not

- Not a correlation dashboard.
- Not an LLM wrapper. No language model touches discovery, estimation or optimisation.
- Not an oracle-driven demo. The optimiser must never query the simulator.

### 1.2 Three independent proofs

1. **Recovery** — the simulator declares its true graph (18 edges). Discovery sees data only;
   the graph is scored against truth (SHD / precision / recall).
2. **Prediction** — a model fitted on the *recovered* graph forecasts the effect of an
   intervention. Its error is measured, and it can be wrong.
3. **Intervention** — the recommendation is applied to the plant and the realised risk drop is
   compared with the prediction.

Proof 2 is what stops this from being circular. **The optimiser must never read the
simulator's internal state, its hidden variable, or its dynamics.** It receives the last
observed row and a fitted model.

---

## 2. Functional requirements

| ID | Requirement | PS capability |
|---|---|---|
| FR-1 | Ingest heterogeneous input: 1 Hz process stream, a 0.2 Hz sensor, and a discrete event channel | heterogeneous ingest |
| FR-2 | Discover a directed, lagged graph **in the presence of a latent confounder** | discover |
| FR-3 | Re-run discovery on a sliding window and show an edge's strength changing over time | *dynamic* causal graph |
| FR-4 | Score the recovered graph against truth and display SHD / precision / recall | separate correlation from causation |
| FR-5 | Fit a structural model on the **recovered** parents; roll it forward under `do(X=x)` | what-if |
| FR-6 | Produce a prediction interval from an ensemble, and a calibrated confidence | confidence |
| FR-7 | Search admissible interventions for minimum cost meeting `risk ≤ τ`, `k=1` actuator | smallest intervention |
| FR-8 | Explain: causal path, predicted Δrisk, cost, confidence, and why alternatives lost | explanation |
| FR-9 | Apply against the plant and report predicted vs realised | closed loop |
| FR-10 | Abstain explicitly when no admissible intervention meets τ | honesty |

### 2.1 Binding algorithm decisions

- **Discovery is PCMCI+.** Every plant edge is lagged (no contemporaneous truth), so PCMCI+
  needs no contemporaneous orientation; it is primary and LPCMCI runs alongside as the
  latent-confounder contrast. Both are scored against `GT_EDGES` (see `docs/spike-lpcmci.md`).
- **`vibration` is not a cause of failure.** It is a symptom of the hidden `maint_age`, which
  drives both vibration and risk. This is the confounder the demo exists to expose. Verified
  defect in v1: the risk equation contained a direct `vibration` term, which made the "false
  edge" claim false.
- **The estimation step was dropped.** A DoWhy effect estimate (with refutation on synthetic data)
  was the original plan; it is not in the build. Instead the structural model fitted on the recovered
  parents supplies the prediction, and effect verification applies the intervention to the plant and
  compares realised with predicted risk. This is a deliberate substitution, recorded rather than
  deleted: a structural model plus an oracle check is stronger evidence than a DoWhy estimate with
  refutation on data the plant generated.
- **Optimisation is exhaustive** over a discretised grid (19 valve levels × 13 pump levels = 247)
  evaluated on the **learned model**, never on the simulator.
- **Risk is z-scored** against a nominal calibration run produced by `sim/calibrate.py`.
- **`k = 1`.** With two actuators, `k = 2` permits everything and encodes nothing.

---

## 3. Acceptance criteria

| ID | Criterion | Test |
|---|---|---|
| AC-1 | Nominal operation is safe | `simulate(150, seed=1, fault_rate=0.0)` → `max(risk) < 0.15` — note this is statistical, not absolute: across 100 seeds the p90 is **0.1154** and **3 of 100** exceed 0.15 — corrected after measurement; the draft claimed 0.127 and ~5% |
| AC-2 | The clog fault reaches failure | `simulate(600)` → `risk[-1] ≥ 0.85`, `failure_step` set — **margin is thin: 0.888 measured** |
| AC-3 | Valve is the effective control | valve→100 at t=300 → risk drops ≥ 0.30 |
| AC-4 | Pump is dominated | pump→2400 improves ≥ 0.15 less than valve **and** costs ≥ 5× more |
| AC-5 | Discovery recovers the truth | **PARTIAL — the bar holds most of the time, not always.** PCMCI+ (primary) on stationary excited data, precision & recall ≥ 0.80. Seeds 7-16 at T=4000: precision 1.000, 0.889, 1.000, 0.833, 0.750, 0.833, 0.833, 0.889, 0.789, 0.762 — **3 of 10 below the bar**, median 0.833, minimum 0.750. Over the ladder's 20 seeds at T=4000: **median precision 0.889, recall 1.000, 15/20 pass, 7/20 perfect**. The served seed (7) is one draw. The UI must show the median and the minimum, not the best seed. Full ladder: `docs/relaxation-ladder.md` |
| AC-6 | The confounder is exposed | LPCMCI returns the `vibration ↔ risk_index` pair as **bidirected** (confounded); PCMCI+ leaves it indeterminate. Neither claims vibration is a cause. The behavioural proof is AC-8. Seed-dependent: LPCMCI fails to mark the pair on 2 of 10 seeds (5, 10). **Confounded pairs are scored** — an invented bidirected edge counts against precision |
| AC-7 | Predictions are honest | **PASSES.** Δrisk relative error across 5 held-out fit seeds on the sweep fit: **0.028–0.046** at 120 steps (was 0.152–0.509); all five under the 0.25 bar. The 300-state PIT at `do(valve=65)` is calibrated: 90% coverage 0.883, KS p 0.197, median 90% width 0.93× the plant's band. The seed-7 demo state remains 4.8 points optimistic because its observed clog deviation is unobserved; the population bias is −0.0001. See `docs/model-fixes.md` |
| AC-14 | The recommendation is sound | **When `status == "RECOMMEND"`, realised risk ≤ τ — 98 of 100 times, not always.** Over 100 plant noise realisations of the same action, 2 exceed τ (realised sd 0.0585, mean 0.1486 against predicted 0.1009). The guarantee is strong, not absolute; the two failures are the honest bound |
| AC-15 | The ensemble is calibrated | 300-state PIT at `do(valve=65)`: 90% band coverage in [0.86, 0.94], KS p > 0.05, median 90% width ≤ 1.15× the plant's own band. **Measured: 0.883, p = 0.197, 0.927×.** `scripts/check_calibration.py --pit-only` |
| AC-8 | The correlation-only baseline cannot certify | **FAILS — the contrast was an artefact of the narrow fit.** With the sweep fit the correlation-only baseline's valve-100 action is scored at 100, predicts 0.005% (plant 0.006-0.009%) and **certifies on 20 of 20 seeds**; the causal action also certifies 20/20, and the contrast holds on **0 of 20**. The causal action is still the cheapest certified one (valve 65, ₹10) against the baseline's ₹45. The old 6/20 contrast came from clipping valve 100 to the 64.75 dither edge, where the model said 11.7% against a plant 0.006%. This does not extend to lag-aware baselines either: an unrestricted VAR with lags 0–2 certifies 20/20 and beats the causal model on realised risk 20/20 |
| AC-9 | Abstention works | at `τ = 0.001` under a severe late fault → `status == "ABSTAIN"`, `action == {}`. At τ = 0.05 the corrected model finds a safe valve move and the plant confirms it (valve 85, 200-seed p95 0.041); at τ = 0.001 even valve 100 is unsafe (plant p95 0.0016) |
| AC-10 | No actuator change costs zero | `cost(base) == 0.0` |
| AC-11 | The graph is dynamic | edge **strength** (not only presence) differs between an early and a late window, measured on an excited trace |
| AC-12 | Reproducible | same seed → identical trace hash |
| AC-13 | UI answers fast | what-if round-trip < 200 ms |

---

## 4. Architecture

```
sim/plant.py        oracle: SCM, GT_EDGES, dither, identification sweep, events, slow sensor, cost model
sim/calibrate.py    nominal mean/std -> calib.json
core/discover.py    LPCMCI (PAG) + PCMCI+ baseline; sliding window; SHD scoring
core/model.py       LEARNED structural model: fit on recovered parents, roll forward, ensemble
core/optimize.py    exhaustive search on the learned model; abstention; naive baseline
app/api.py          /state /graph /whatif /recommend /apply
app/static/index.html
```

Data flow: `plant` → trace → `discover` → graph → `model` → `optimize` → recommendation →
UI → `/apply` → `plant` (oracle) → realised.

### 4.1 Interfaces (binding)

```python
# sim/plant.py
simulate(steps=600, *, fault_rate=0.0016, fault_from=120, drift=True, excite=False,
         sweep=False, action_at=None, action=None, seed=7)
    -> tuple[Plant, list[dict], list[dict]]
    # returns (plant, rows, events); drift=False + fault_rate=0 gives a stationary trace
    # excite = stationary dither for discovery/demo; sweep = random-dwell
    # multi-level identification trace spanning the actuator envelope

# sim/calibrate.py
calibrate(steps=300, seed=11) -> dict[str, dict[str, float]]     # writes calib.json

# core/discover.py
@dataclass
class GraphResult:
    edges: list[tuple[str, str, int]]
    confounded: list[tuple[str, str]]
    shd: int; precision: float; recall: float; f1: float

run(rows, method="pcmci") -> GraphResult
score(found, truth) -> GraphResult     # directed links only; `o->` is not a TP
windowed(rows, size=800, stride=400) -> list[GraphResult]     # FR-3

# core/model.py
@dataclass
class StructuralModel:
    parents: dict[str, list[tuple[str, int]]]
    coef: dict[str, dict[str, float]]
    resid: dict[str, float]

fit(rows, graph: GraphResult) -> StructuralModel
rollout(m, last: dict[str, float], action: dict[str, float], steps: int) -> list[dict]
ensemble(m, last, action, steps, n=25) -> tuple[float, tuple[float, float]]   # mean, CI

# core/optimize.py
@dataclass
class Recommendation:
    status: str            # "RECOMMEND" | "ABSTAIN" | "NO_ACTION_REQUIRED"
    action: dict[str, float]
    predicted_risk: float
    confidence: float
    cost: float
    baseline: dict         # naive correlation-only alternative: action, predicted, cost
    frontier: list[tuple[float, float]]

search(model, last, tau=0.30, k=1) -> Recommendation
```

---

## 5. Non-functional requirements

- Determinism: every number reproducible from a seed.
- No LLM in the causal path.
- Full pipeline (discover → fit → optimise) is a one-off cold start and is cached, not re-run per
  request. **Measured 46.9 s** from process start to a recommendation on the demo seed; the earlier
  30 s target did not reproduce and is corrected after measurement.
- Offline-capable demo.
- Python 3.12 under `uv`; `.venv` is not committed.

---

## 6. Out of scope

Real hardware data (later tier), sensor-dropout robustness (stretch), auth, persistence,
multi-plant.

---

## 7. Risks

| # | Risk | Mitigation |
|---|---|---|
| 1 | **tigramite marks LPCMCI "EXPERIMENTAL"** in its own docs | time-boxed spike on day 1; fall back to PCMCI+ **and say so**, or to FCI via causal-learn |
| 2 | LPCMCI too slow for 12 vars × 2000 samples | cache the graph; reduce `tau_max` to 2; report timing honestly |
| 3 | Learned linear model too weak for AC-7 | add per-variable lag features; report the error rather than tune the plant |
| 4 | 6 days insufficient | tasks ordered by demo value; closed loop before dynamic graph |
| 5 | **The plant was rebuilt to be discoverable** (every edge lagged, linear risk channel, white latent), so `P = 1.000` is partly a property of that design | disclose it in the README limitations; report the seed spread; the behavioural confounding proof (AC-8) does not depend on it |
