# CausalTwin Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Recover a plant's causal graph from sensor data, prove it against ground truth, and recommend the cheapest intervention that clears the risk ceiling — then apply it and show the realised drop.

**Architecture:** A deterministic simulator owns the ground truth (19 declared edges, one latent confounder). LPCMCI recovers the graph from the trace; PCMCI+ runs as the deliberately-wrong baseline. DoWhy estimates effects and refutes them. An exhaustive cost-aware search over a discretised actuator grid produces the recommendation. A single-page FastAPI UI drives it all.

**Tech Stack:** Python 3.12, numpy, tigramite (LPCMCI/PCMCI+), dowhy, FastAPI + uvicorn, pytest, vanilla HTML/JS.

**Spec:** `SPEC.md` — the plan argues from the spec; read both.

## Global Constraints

- Python 3.12; dependencies limited to numpy, tigramite, dowhy, pandas, fastapi, uvicorn, pytest.
- **No LLM in the causal path.** Discovery, estimation and optimisation must be deterministic code.
- Every number reproducible from a seed; no unseeded randomness anywhere.
- At most 2 actuators may be touched in a recommendation (`k=2`).
- Risk ceiling `τ = 0.30`; per-actuator limits `MAX_VALVE_DELTA=45`, `MAX_PUMP_DELTA=300`.
- The pipeline must run fully offline.
- Do not rename `GT_EDGES`, `OBSERVED`, `HIDDEN`, `simulate`, `cost` — other tasks consume them.

## Review Focus

Inputs the spec implies but no task's tests currently cover. Each line's test is added to the
task that owns the code.

1. **No admissible intervention reaches τ** — the system must *abstain* and say so, never return the least-bad option as if it were a recommendation. (Task 5)
2. **A constant channel** — `std == 0` makes the z-score divide by zero and silently poison risk. (Task 1)
3. **Lag convention mismatch** — tigramite lags are "past→present" with `tau_min=0`; `GT_EDGES` uses `lag n = t−n`. An off-by-one makes SHD meaningless. (Task 3)
4. **Zero-cost action** — `action == base` must cost 0, not crash or divide by zero in cost-per-risk. (Task 5)
5. **API down** — the UI must render the last known state, not white-screen. (Task 7)

---

### Task 1: Calibrate the risk model so the plant's economics hold

**Files:**
- Modify: `sim/plant.py` (risk equation, constants)
- Create: `sim/calibrate.py`
- Test: `tests/test_plant_economics.py`

**Interfaces:**
- Consumes: `simulate`, `cost`, `NOMINAL`, `GT_EDGES` from `sim/plant.py`
- Produces: `calibrate(steps:int=300, seed:int=11) -> dict[str, dict[str, float]]` returning
  `{var: {"mean": float, "std": float}}`; writes `calib.json` at repo root; `Plant` loads it if
  present. Risk uses z-scored process variables so the operating point cannot drift.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_plant_economics.py
from sim.plant import simulate, cost, FAIL_THRESHOLD

def test_nominal_is_safe():                      # AC-1
    _, rows = simulate(150, seed=1)
    assert max(r["failure_risk"] for r in rows) < 0.15

def test_fault_reaches_failure():                # AC-2
    plant, rows = simulate(600)
    assert rows[-1]["failure_risk"] >= 0.85
    assert plant.failure_step is not None

def test_valve_is_effective():                   # AC-3
    _, base = simulate(420, action_at=300)
    _, valve = simulate(420, action_at=300, action={"valve_pos": 100.0})
    assert base[-1]["failure_risk"] - valve[-1]["failure_risk"] >= 0.30

def test_pump_is_the_trap():                     # AC-4
    _, valve = simulate(420, action_at=300, action={"valve_pos": 100.0})
    _, pump = simulate(420, action_at=300, action={"pump_rpm": 2400.0})
    assert pump[-1]["failure_risk"] - valve[-1]["failure_risk"] >= 0.15
    assert cost({"pump_rpm": 2400.0}) >= 5 * cost({"valve_pos": 100.0})

def test_constant_channel_does_not_break_risk(): # Review Focus 2
    from sim.calibrate import zscore
    calib = {"ambient_temp": {"mean": 22.0, "std": 0.0}}
    assert zscore("ambient_temp", 22.0, calib) == 0.0
```

- [ ] **Step 2: Run them and confirm they fail**

Run: `python -m pytest tests/test_plant_economics.py -v`
Expected: `test_nominal_is_safe` FAILS (~0.596), `test_constant_channel_does_not_break_risk` FAILS import.

- [ ] **Step 3: Implement `sim/calibrate.py` and switch risk to z-scored inputs**

`calibrate()` runs 300 steps at seed 11 with no fault, computes mean/std per observed variable,
writes `calib.json`. Risk becomes:

```
z = B0 + sum(w_i * (x_i - mean_i) / max(std_i, EPS)) + w_m * maint_age
```

with `EPS = 1e-6` and `w` at least for `supply_temp`, `pressure`, `vibration`, `maint_age`.
Choose `B0` so that the nominal 150-step run sits near risk 0.03, then verify AC-1..AC-4 hold.
Do not hand-tune beyond `B0` and the four weights; if the assertions cannot be met, adjust the
*plant* dynamics (valve authority), not the risk weights.

- [ ] **Step 4: Run the tests**

Run: `python -m pytest tests/test_plant_economics.py -v`
Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add sim/plant.py sim/calibrate.py tests/test_plant_economics.py calib.json
git commit -m "fix(sim): z-scored risk model; plant economics now asserted by tests"
```

---

### Task 2: Deterministic trace export

**Files:**
- Create: `sim/export.py`
- Test: `tests/test_export.py`

**Interfaces:**
- Consumes: `simulate` from `sim/plant.py`
- Produces: `export(rows, path) -> str` writing JSON and returning its SHA-256 hex digest.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_export.py
from sim.plant import simulate
from sim.export import export

def test_same_seed_same_hash():                  # AC-10
    _, a = simulate(120, seed=3)
    _, b = simulate(120, seed=3)
    assert export(a, "t1.json") == export(b, "t2.json")

def test_different_seed_differs():
    _, a = simulate(120, seed=3)
    _, b = simulate(120, seed=4)
    assert export(a, "t3.json") != export(b, "t4.json")
```

- [ ] **Step 2: Run to confirm failure** — `python -m pytest tests/test_export.py -v` → ImportError.

- [ ] **Step 3: Implement `export`** — round floats to 4 dp before serialising, `sort_keys=True`,
  no timestamps in the payload (they would break the hash).

- [ ] **Step 4: Run to confirm pass**, then **Step 5: Commit** — `feat(sim): deterministic trace export with hash`.

---

### Task 3: Causal discovery with LPCMCI, and the PCMCI+ baseline

**Files:**
- Create: `core/discover.py`
- Test: `tests/test_discover.py`

**Interfaces:**
- Consumes: `simulate`, `GT_EDGES` from `sim/plant.py`
- Produces: `GraphResult` and `run(rows, method="lpcmci") -> GraphResult`,
  `score(found, truth) -> GraphResult` exactly as declared in `SPEC.md` §5.1.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_discover.py
from sim.plant import simulate, GT_EDGES
from core.discover import run, score

def _data(n=2000):
    _, rows = simulate(n)
    return rows

def test_lpcmci_recovers_truth():                # AC-5
    r = score(run(_data(), "lpcmci"), GT_EDGES)
    assert r.precision >= 0.80 and r.recall >= 0.80

def test_pcmci_invents_the_confounded_edge():    # AC-6
    naive = run(_data(), "pcmci")
    assert ("vibration", "failure_risk", 0) in naive.edges
    smart = run(_data(), "lpcmci")
    assert not (smart.edges and ("vibration", "failure_risk", 0) in smart.edges
                and ("vibration", "failure_risk") not in smart.confounded)
```

- [ ] **Step 2: Run to confirm failure** → ImportError.

- [ ] **Step 3: Implement `run`** — build a `(T, N)` array of `OBSERVED` columns, run
  `tigramite.pcmci.PCMCI` with `PCMCIplus` for `"pcmci"` and `LPCMCI` for `"lpcmci"`, `tau_max=3`.
  **Convert lags explicitly**: `GT_EDGES` lag `n` = `t−n`; tigramite reports `tau` for the same
  relation, so map `tau == n` directly and assert it in a comment. Contemporaneous (`tau=0`)
  links are undirected in PCMCI+ — record them, and for LPCMCI record bidirected pairs in
  `confounded`.

- [ ] **Step 4: Implement `score`** — lag-aware matching against truth; SHD counts missing +
  extra edges; `f1` from precision/recall. Add the Review Focus 3 test: a deliberately shifted
  lag must not score as a match.

- [ ] **Step 5: Run** → all pass, then **Step 6: Commit** — `feat(core): LPCMCI discovery with PCMCI+ baseline and lag-aware SHD`.

---

### Task 4: Effect estimation with refutation

**Files:**
- Create: `core/estimate.py`
- Test: `tests/test_estimate.py`

**Interfaces:**
- Consumes: trace rows; `GraphResult` from Task 3
- Produces: `Effect` and `estimate(rows, treatment, value) -> Effect` per `SPEC.md` §5.1.

- [ ] **Step 1: Write the failing tests**

```python
from sim.plant import simulate
from core.estimate import estimate

def test_effect_has_interval_and_refutations():
    _, rows = simulate(600)
    e = estimate(rows, "valve_pos", 100.0)
    assert e.estimate < 0                      # opening the valve lowers risk
    assert e.ci[0] < e.estimate < e.ci[1]
    assert {"placebo", "random_cause"} <= set(e.refutations)

def test_refutation_placebo_is_null():
    _, rows = simulate(600)
    e = estimate(rows, "valve_pos", 100.0)
    assert abs(e.refutations["placebo"]) < abs(e.estimate) / 2
```

- [ ] **Step 2: Run → fail.** **Step 3: Implement** using `dowhy.CausalModel` with the graph
  edges from Task 3, `identify_effect`, `estimate_effect` (backdoor, linear regression), then
  `refute_estimate(..., "placebo_treatment_refuter")` and `"random_common_cause"`.
  **Step 4: Run → pass. Step 5: Commit** — `feat(core): DoWhy effect estimation with refutation`.

---

### Task 5: Cost-aware minimal intervention search

**Files:**
- Create: `core/optimize.py`
- Test: `tests/test_optimize.py`

**Interfaces:**
- Consumes: `simulate`, `cost`, `MAX_VALVE_DELTA`, `MAX_PUMP_DELTA` from `sim/plant.py`
- Produces: `Recommendation` and `search(rows, tau=0.30, k=2) -> Recommendation`.

- [ ] **Step 1: Write the failing tests**

```python
from sim.plant import simulate
from core.optimize import search

def test_beats_pump_only_on_cost():              # AC-8
    _, rows = simulate(420)
    r = search(rows, tau=0.30)
    assert r.predicted_risk <= 0.30
    assert r.cost <= 0.30 * r.baseline_cost

def test_abstains_when_nothing_works():          # Review Focus 1
    _, rows = simulate(600, fault_rate=0.010)
    r = search(rows, tau=0.05)
    assert r.action == {} and r.predicted_risk > 0.05

def test_zero_cost_when_unchanged():             # Review Focus 4
    from sim.plant import cost, NOMINAL
    assert cost({"valve_pos": NOMINAL["valve_pos"],
                 "pump_rpm": NOMINAL["pump_rpm"]}) == 0.0
```

- [ ] **Step 2: Run → fail. Step 3: Implement** — grid: `valve_pos ∈ base + {-45..+45 step 5}`,
  `pump_rpm ∈ base + {-300..+300 step 50}`; evaluate each candidate by cloning the plant at the
  decision point and running 120 steps with the action pinned; keep those with
  `risk ≤ tau`; pick min cost; build the Pareto `frontier`. If none qualify, return an empty
  action with the best achievable risk. **Step 4: Run → pass. Step 5: Commit** — `feat(core): budgeted minimal-intervention search with abstention`.

---

### Task 6: HTTP API

**Files:**
- Create: `app/api.py`
- Test: `tests/test_api.py`

**Interfaces:**
- Produces: `GET /state`, `GET /graph`, `POST /whatif`, `POST /recommend`, `POST /apply`.
  Each returns JSON; `/state` returns the current trace tail plus the risk countdown.

- [ ] **Step 1: Write the failing test** with `fastapi.testclient.TestClient`:
  `/state` → 200 with `risk` and `steps_to_failure`; `/recommend` → 200 with `action`,
  `predicted_risk`, `cost`; `/apply` → 200 with `realised_risk`; response time < 200 ms (AC-9).
- [ ] **Step 2: Run → fail. Step 3: Implement** with a module-level cached plant so `/apply`
  mutates a copy and re-runs. **Step 4: Run → pass. Step 5: Commit** — `feat(api): state, graph, what-if, recommend, apply`.

---

### Task 7: The one screen

**Files:**
- Create: `app/static/index.html`
- Modify: `app/api.py` (mount static)

**Interfaces:**
- Consumes: the five endpoints from Task 6.

- [ ] **Step 1:** Build one screen, no navigation: failure countdown, graph with the
  recommendation path highlighted, three what-if sliders, a recommendation card
  (action, Δrisk, cost, confidence), and an **Apply** button that shows predicted vs realised.
- [ ] **Step 2:** Add the Review Focus 5 behaviour — if a fetch fails, keep the last state and
  show a stale badge; never clear the screen.
- [ ] **Step 3:** Verify manually at 1280×720 and 1920×1080; screenshot both.
- [ ] **Step 4: Commit** — `feat(ui): single-screen causal twin with apply loop`.

---

### Task 8: Demo assets and submission text

**Files:**
- Create: `README.md`, `docs/DEMO.md`
- Modify: `RESEARCH.md` §13 (mark calibration resolved)

- [ ] **Step 1:** README first screen: money-shot GIF placeholder, one sentence, the one number,
  the run command.
- [ ] **Step 2:** `docs/DEMO.md`: 90-second storyboard and the 60-second live script from
  `SNH26-ps-research.md` §8.9–8.10, adapted to the actual numbers.
- [ ] **Step 3:** "What this does not do" — five bullets.
- [ ] **Step 4: Commit** — `docs: submission assets and demo script`.

---

## Execution notes

- Tasks 1–2 are **blocking**: nothing downstream is meaningful until the plant's economics are
  asserted. Tasks 3–5 can proceed in parallel only after Task 2.
- Tasks 6–7 depend on 3–5. Task 8 depends on everything.
- If AC-5 cannot be met, do not lower the threshold — report the honest number and note the
  gap in the README. A weak recovery table that is real beats a strong one that is not.
