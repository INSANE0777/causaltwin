# SPEC — CausalTwin

**Status:** draft for review · **Owner:** Afjal · **Track:** AI (01SNH-AI-01) · **Build window:** 1–6 Dec 2026

---

## 1. Purpose

A system that (a) recovers the causal structure of a running plant from sensor data alone,
(b) proves it did so against ground truth, and (c) recommends the **cheapest intervention**
that brings failure risk under an operator-set ceiling — then proves the intervention works by
applying it.

### 1.1 What this is not

- Not a correlation dashboard. No heatmap may be presented as a causal graph.
- Not an LLM wrapper. No language model participates in discovery, estimation or optimisation.
  (An LLM may write narration text in the UI; it may not produce a number.)
- Not a general platform. Exactly one plant, one failure mode, one recommendation screen.

### 1.2 Why the claim is credible

Two independent proofs, which is one more than any competing submission will have:

1. **Recovery proof** — the simulator declares its true graph (`GT_EDGES`, 19 edges). Discovery
   runs on data only, then the recovered graph is scored against the truth (SHD / F1).
2. **Intervention proof** — the recommendation is applied to the simulator,* and the realised
   risk drop is compared against the predicted one.

\* The simulator is ours, so `do()` is real: actuators are pinned and the system is re-run.

---

## 2. Users and context

| Actor | Needs |
|---|---|
| Judge (3 minutes, often muted) | One screen; a failure countdown; a recommendation; a visible drop |
| Plant operator (persona: shift engineer) | "What do I change, by how much, what does it cost, how sure are you" |
| Reviewer checking honesty | Ground-truth table, refutation results, limitations list |

The submission is also a hiring artifact: it must be explainable in an interview for an
AI Engineer Intern role, so the maths must be real and the author must be able to defend it.

---

## 3. Functional requirements

| ID | Requirement | Traces to PS capability |
|---|---|---|
| FR-1 | Ingest a lagged, noisy, multi-channel time series at 1 Hz | ingest |
| FR-2 | Discover a directed, lagged causal graph from data with a **latent confounder present** | discover |
| FR-3 | Score the recovered graph against ground truth (SHD, precision, recall) and display it | separate correlation from causation |
| FR-4 | Estimate the effect of `do(X=x)` with an identification strategy and at least two refutation tests | estimate |
| FR-5 | Roll a counterfactual forward through the simulator and show the trajectory with an interval | what-if |
| FR-6 | Search admissible interventions for the **minimum-cost** action meeting `risk ≤ τ`, subject to per-actuator delta limits and at most 2 actuators touched | smallest intervention |
| FR-7 | Explain a recommendation: causal path highlighted, expected Δrisk, cost, confidence, and why alternatives lost | confidence/explanation |
| FR-8 | Apply the recommended intervention live and show predicted vs realised | closed loop |

### 3.1 Algorithm decisions (binding)

- **Discovery must be LPCMCI** (latent confounders permitted). PCMCI+ runs alongside as the
  deliberately-wrong baseline, because it assumes causal sufficiency and will insert a false
  `vibration → failure_risk` edge. That contrast is the demo.
- **Estimation uses DoWhy** (identification + refutation). No hand-rolled estimator.
- **Optimisation is exhaustive** over a discretised grid (2 actuators × ~10 levels). The
  result is globally optimal and exactly reproducible; no convergence claims.
- **Risk is z-scored.** `failure_risk` is computed from process variables standardised against
  a nominal calibration run (`calib.json`), so the model does not drift when the operating
  point moves. Constants are produced by a calibration script, not hand-tuned.

---

## 4. Acceptance criteria

All must pass before submission. Each is a test, not a claim.

| ID | Criterion | Test |
|---|---|---|
| AC-1 | Nominal operation is safe | 150 steps, seed 1 → `max(risk) < 0.15` |
| AC-2 | The clog fault degrades to failure | 600 steps → `risk[-1] ≥ 0.85` and `failure_step` set |
| AC-3 | Valve is the effective control | valve→100 at t=300 → risk drops ≥ 0.30 vs no action |
| AC-4 | Pump is the intuitive trap | pump→2400 improves ≥ 0.15 less than valve, and costs ≥ 5× more |
| AC-5 | Discovery recovers the truth | LPCMCI on 2000 samples → precision ≥ 0.80, recall ≥ 0.80 |
| AC-6 | The confounder is exposed | PCMCI+ inserts `vibration→failure_risk`; LPCMCI marks it confounded |
| AC-7 | Effects are predicted correctly | \|predicted − realised Δrisk\| / realised ≤ 0.15 |
| AC-8 | The recommendation is economical | chosen cost ≤ 30% of the pump-only alternative reaching the same risk |
| AC-9 | The UI answers fast | what-if round-trip < 200 ms locally |
| AC-10 | Runs are reproducible | same seed → identical trace hash |

---

## 5. Architecture

```
sim/plant.py          ground-truth SCM, GT_EDGES, cost model        (pure numpy)
sim/calibrate.py      measures nominal mean/std, writes calib.json
core/discover.py      LPCMCI (+PCMCI+ baseline) -> GraphResult
core/estimate.py      DoWhy identification + refutation -> Effect
core/optimize.py      exhaustive budgeted search -> Recommendation
app/api.py            FastAPI: /state /graph /whatif /recommend /apply
app/static/index.html single screen: graph, countdown, what-if, recommendation
tests/                pytest, one file per core module
```

Data flow: `plant` → trace (JSON) → `discover` → graph → `optimize` → recommendation →
`api` → UI → `/apply` → `plant` re-run → realised Δrisk.

### 5.1 Interfaces (binding)

```python
# sim/plant.py
simulate(steps:int=600, *, fault_rate:float=0.0016, fault_from:int=120,
         action_at:int|None=None, action:dict[str,float]|None=None,
         seed:int=7) -> tuple[Plant, list[dict[str,float]]]
cost(action:dict[str,float], base:dict[str,float]|None=None) -> float

# sim/calibrate.py
calibrate(steps:int=300, seed:int=11) -> dict[str, dict[str,float]]   # {var: {mean, std}}
# writes calib.json

# core/discover.py
@dataclass
class GraphResult:
    edges: list[tuple[str, str, int]]      # (src, dst, lag), lag 0 = same step
    confounded: list[tuple[str, str]]      # bidirected pairs
    shd: int; precision: float; recall: float; f1: float

run(rows: list[dict[str,float]], method: str = "lpcmci") -> GraphResult
score(found: GraphResult, truth: list[tuple[str,str,int,float]]) -> GraphResult

# core/estimate.py
@dataclass
class Effect:
    treatment: str; value: float
    estimate: float            # Δrisk
    ci: tuple[float, float]
    refutations: dict[str, float]

estimate(rows, treatment:str, value:float) -> Effect

# core/optimize.py
@dataclass
class Recommendation:
    action: dict[str,float]
    predicted_risk: float
    cost: float
    baseline_risk: float
    baseline_cost: float
    frontier: list[tuple[float, float]]    # (cost, risk) Pareto points

search(rows, tau:float=0.30, k:int=2) -> Recommendation
```

---

## 6. Non-functional requirements

- **Determinism.** Every number must be reproducible from a seed. No unseeded randomness.
- **No LLM in the causal path.** Enforced by review, stated in the README.
- **Offline-capable demo.** The API must run with no network; only the UI may import CDN assets,
  and a local fallback must exist.
- **Runtime.** Full pipeline (discover → estimate → optimise) under 30 s on CPU.
- **Max 2 actuators.** Encodes "smallest" operationally.

---

## 7. Out of scope

- Real hardware data (deferred; planned as a second validation tier after the core is green).
- Sensor-dropout robustness (documented in RESEARCH.md §9b; stretch goal only).
- Multi-plant, multi-tenant, authentication, persistence.
- Any real customer data.

---

## 8. Riskiest assumptions

| # | Assumption | If wrong | Mitigation |
|---|---|---|---|
| 1 | LPCMCI recovers ≥16/19 edges on 2000 samples | AC-5 fails, whole claim weakens | raise sample count; tune `tau_max`; fall back to reporting PCMCI+ vs truth honestly |
| 2 | The z-scored risk model reproduces the intended economics | AC-3/AC-4 fail | calibration script solves constants, not hand-tuning |
| 3 | 6 days is enough for 8 requirements | unfinished submission | order tasks by demo value; the closed loop ships before the real-data tier |
| 4 | Judges read a graph as evidence | the demo lands as a dashboard | money shot is the countdown + drop, not the graph |
