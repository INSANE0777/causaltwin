# CausalTwin Implementation Plan (v2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Recover a plant's causal graph from sensor data, learn a predictive model from that graph, recommend the cheapest intervention that clears the risk ceiling, and verify the prediction against the plant.

**Architecture:** A deterministic simulator owns the ground truth (18 edges, one latent confounder). LPCMCI recovers a PAG; PCMCI+ runs as the causal-sufficiency baseline. A structural model is fitted on the *recovered* parents and rolled forward under `do()`. The optimiser searches that learned model — never the simulator. The simulator is used only in `/apply`, as the oracle.

**Tech Stack:** Python 3.12 under `uv`, numpy, pandas, scipy, tigramite, dowhy, FastAPI, pytest, vanilla HTML/JS.

**Spec:** `SPEC.md` v2 — read both; v2 supersedes v1.

## Global Constraints

- Dependencies limited to numpy, pandas, scipy, scikit-learn, tigramite, dowhy, fastapi, uvicorn, pytest, httpx.
- **No LLM in the causal path.** No network call in discovery, fitting, or optimisation.
- **The optimiser must never import `sim.plant`.** Enforce with a test that greps `core/optimize.py` for `sim.plant`.
- Every number reproducible from a seed.
- `k = 1` actuator per recommendation. `τ = 0.30`. `MAX_VALVE_DELTA = 45`, `MAX_PUMP_DELTA = 300`.
- Do not rename `GT_EDGES`, `OBSERVED`, `HIDDEN`, `simulate`, `cost`.

## Review Focus

Uncovered inputs the spec implies; each line's test is added to the owning task.

1. **No intervention meets τ** → must return `status="ABSTAIN"`, never the least-bad option (Task 5).
2. **Zero change must cost zero and must not divide by zero** in cost-per-risk (Task 5).
3. **Lag off-by-one** — tigramite `tau` vs `GT_EDGES` `lag n = t−n`; a silent shift makes SHD meaningless (Task 3).
4. **Constant channel** — `std == 0` poisons every z-score (Task 1).
5. **API down** — UI keeps last state with a stale badge, never white-screens (Task 8).
6. **Model extrapolation** — an action far outside the fitted range must widen the interval or be refused, not silently predicted (Task 4).

---

### Task 1: Plant v3 — make the ground truth match the claim

**Files:**
- Modify: `sim/plant.py`
- Create: `sim/calibrate.py`
- Test: `tests/test_plant_economics.py`

**Interfaces:**
- Consumes: nothing
- Produces: `simulate(steps, *, fault_rate, fault_from, drift, excite, action_at, action, seed) -> (Plant, rows, events)`;
  `calibrate(steps=300, seed=11) -> {var: {mean, std}}` writing `calib.json`.

**Why these changes (all verified defects in v1):**

| Defect | Evidence | Fix |
|---|---|---|
| `vibration → failure_risk` is a true edge, so "false edge" is false | `GT_EDGES` contains `('vibration','failure_risk',0,1.6)` and risk adds `1.6*(vibration−1.29)` | delete the edge and the term; keep `maint_age → vibration` (the symptom) |
| Discovery trace is non-stationary | `simulate(150, seed=1)` → `max risk 0.668`, `clog 0.207` | add `drift` flag; discovery uses `drift=False, fault_rate=0.0` |
| Actuators are constant, so their outgoing edges are unlearnable | valve pinned at 55 | `excite=True` applies a bounded random walk to both actuators |
| `failure_risk` is a deterministic function of its parents | no noise term | add `N(0, 0.01)` observation noise, clamp to [0,1] |
| Risk constants hand-tuned | v1 produced 0.596 nominal | z-scored risk; `calibrate()` supplies mean/std |

Also add: `ambient_temp` updates every 5th step (a 0.2 Hz channel), and an `events` list of
`{"t": int, "type": str}` with three types — `valve_adjusted`, `pump_adjusted` (on a real
setpoint change) and `filter_changed` (emitted when the clog fault begins or the filter is
replaced). A default `simulate(600)` run must return at least one event; an event channel that
is always empty is not a channel.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_plant_economics.py
from sim.plant import simulate, cost, GT_EDGES, NOMINAL, OBSERVED

def test_vibration_is_not_a_cause():             # AC-6 precondition
    assert not any(s == "vibration" and d == "failure_risk" for s, d, _, _ in GT_EDGES)

def test_nominal_is_safe():                      # AC-1
    _, rows, _ = simulate(150, seed=1, fault_rate=0.0)
    assert max(r["failure_risk"] for r in rows) < 0.15

def test_discovery_trace_is_stationary():
    _, rows, _ = simulate(1200, fault_rate=0.0, drift=False, excite=True)
    first = [r["failure_risk"] for r in rows[:400]]
    last  = [r["failure_risk"] for r in rows[-400:]]
    assert abs(sum(first)/len(first) - sum(last)/len(last)) < 0.05

def test_actuators_move_when_excited():
    _, rows, _ = simulate(600, fault_rate=0.0, drift=False, excite=True)
    assert max(r["valve_pos"] for r in rows) - min(r["valve_pos"] for r in rows) > 5
    assert max(r["pump_rpm"] for r in rows) - min(r["pump_rpm"] for r in rows) > 50

def test_fault_reaches_failure():                # AC-2
    plant, rows, _ = simulate(600)
    assert rows[-1]["failure_risk"] >= 0.85 and plant.failure_step is not None

def test_valve_is_effective():                   # AC-3
    _, a, _ = simulate(420, action_at=300)
    _, b, _ = simulate(420, action_at=300, action={"valve_pos": 100.0})
    assert a[-1]["failure_risk"] - b[-1]["failure_risk"] >= 0.30

def test_pump_is_dominated():                    # AC-4, AC-10
    _, v, _ = simulate(420, action_at=300, action={"valve_pos": 100.0})
    _, p, _ = simulate(420, action_at=300, action={"pump_rpm": 2400.0})
    assert p[-1]["failure_risk"] - v[-1]["failure_risk"] >= 0.15
    assert cost({"pump_rpm": 2400.0}) >= 5 * cost({"valve_pos": 100.0})
    assert cost({"valve_pos": NOMINAL["valve_pos"], "pump_rpm": NOMINAL["pump_rpm"]}) == 0.0

def test_constant_channel_does_not_poison_zscore():   # Review Focus 4
    from sim.calibrate import zscore
    assert zscore(22.0, {"mean": 22.0, "std": 0.0}) == 0.0
```

- [ ] **Step 2: Run and confirm failure** — `python -m pytest tests/test_plant_economics.py -v`
  Expected: `test_vibration_is_not_a_cause` FAILS; `test_nominal_is_safe` FAILS (~0.67).

- [ ] **Step 3: Implement**

`calibrate()` → 300 steps, `fault_rate=0.0, drift=False`, per-variable mean/std, `std` floored at
`1e-6`, writes `calib.json`. Risk becomes
`z = B0 + Σ wᵢ·(xᵢ−meanᵢ)/stdᵢ + w_m·maint_age` over `supply_temp`, `pressure` and `maint_age`
only. Solve `B0` so the nominal run sits near 0.03. If AC-3/AC-4 cannot be met, change the
**plant's valve authority**, never the risk weights.

- [ ] **Step 4: Run all tests** → 8 passed.
- [ ] **Step 5: Commit** — `feat(sim): plant v3 — vibration is a symptom, stationary excited trace, z-scored risk`

---

### Task 2: LPCMCI feasibility spike — **DECISION GATE**

> **Speed already resolved** — see `docs/spike-lpcmci.md`: 11.2 s at T=2000, 12 vars,
> `tau_max=3`. The reviewer's prediction that LPCMCI would break the 30-second budget is
> measured and rejected. **Only recall remains open, and it is blocked on Task 1.**

**Files:** `docs/spike-lpcmci.md`, `scripts/spike_discover.py` (throwaway)

**Interfaces:** Consumes `simulate`. Produces a decision, not code.

- [ ] **Step 1:** Generate `simulate(2000, fault_rate=0.0, drift=False, excite=True)`; build the
  `(T, 12)` frame of `OBSERVED` columns.
- [ ] **Step 2:** Run `tigramite.lpcmci.LPCMCI` with `ParCorr`, `tau_max=3`, and time it.
  (tigramite's own docs mark LPCMCI **experimental**.)
- [ ] **Step 3:** Score against `GT_EDGES` with a throwaway lag-aware matcher; record
  precision, recall, wall-clock.
- [ ] **Step 4:** Write `docs/spike-lpcmci.md` with the numbers and one of three verdicts:
  - **GO** — recall ≥ 0.80 and runtime < 120 s.
  - **GO-SLOW** — recall ≥ 0.80 but runtime ≥ 120 s → cache the graph, run discovery once at build time, ship a static graph plus the windowed frames precomputed offline.
  - **NO-GO** — recall < 0.80 → switch primary to FCI (`causal-learn`) and say so in the README; do not silently lower the threshold.
- [ ] **Step 5: Commit** — `docs: LPCMCI feasibility spike and decision`

---

### Task 3: Discovery module

**Files:** `core/discover.py`, `tests/test_discover.py`

**Interfaces:** `GraphResult`, `run(rows, method)`, `score(found, truth)`, `windowed(rows, size, stride)` per `SPEC.md` §4.1.

- [ ] **Step 1: Failing tests**

```python
def test_lag_convention():                        # Review Focus 3
    # synthetic 2-var system: A at t-2 -> B at t
    rows = synth_two_var(lag=2)
    g = run(rows, "pcmci")
    assert any(s == "A" and d == "B" and lag_ == 2 for s, d, lag_ in g.edges)
    shifted = [(s, d, lag_ - 1) for s, d, lag_ in g.edges]
    assert score_f1(shifted) < score_f1(g.edges)

def test_recovers_truth():                        # AC-5
    _, rows, _ = simulate(2000, fault_rate=0.0, drift=False, excite=True)
    assert score(run(rows, "lpcmci"), GT_EDGES).recall >= 0.80

def test_methods_disagree_on_vibration():         # AC-6, report-only
    _, rows, _ = simulate(2000, fault_rate=0.0, drift=False, excite=True)
    naive, causal = run(rows, "pcmci"), run(rows, "lpcmci")
    assert naive_depends_on(naive, "vibration") != causal_depends_on(causal, "vibration")

def test_graph_changes_over_time():               # AC-11
    _, rows, _ = simulate(900)
    wins = windowed(rows, size=400, stride=250)
    assert len(wins) >= 2
```

- [ ] **Step 2: Run → fail.**
- [ ] **Step 3: Implement.** `PCMCI(...).run_pcmciplus(tau_max=3)`; `LPCMCI(...).run_lpcmci(tau_max=3)`.
  Map `tau == lag` explicitly with a comment and the test above proving it. LPCMCI bidirected
  links → `confounded`.
- [ ] **Step 4: Run → pass. Step 5: Commit** — `feat(core): LPCMCI discovery, lag-aware SHD, windowed graph`

---

### Task 4: Learned structural model

**Files:** `core/model.py`, `tests/test_model.py`

**Interfaces:** `StructuralModel`, `fit(rows, graph)`, `rollout(m, last, action, steps)`, `ensemble(m, last, action, steps, n=25)`.

- [ ] **Step 1: Failing tests**

```python
def test_fit_uses_recovered_parents_only():
    m = fit(rows, graph_with_parents({"supply_temp": [("coolant_flow", 0)]}))
    assert set(m.parents["supply_temp"]) == {("coolant_flow", 0)}

def test_rollout_pins_the_actuator():             # do() semantics
    m = fit(rows, graph)
    a = rollout(m, last, {"valve_pos": 100.0}, 60)
    b = rollout(m, last, {"valve_pos": 60.0}, 60)
    assert a[-1]["valve_pos"] == 100.0 and b[-1]["valve_pos"] == 60.0

def test_ensemble_widens_outside_fitted_range():  # Review Focus 6
    lo, hi = ensemble(m, last, {"valve_pos": 100.0}, 60)[1]
    far_lo, far_hi = ensemble(m, last, {"valve_pos": 400.0}, 60)[1]  # outside training range
    assert (far_hi - far_lo) >= (hi - lo)
```

- [ ] **Step 2: Run → fail. Step 3: Implement** linear regression per variable on its recovered
  parents (lag-shifted columns), residual std stored; `rollout` applies `do()` by pinning the
  actuator; `ensemble` samples residuals, returns mean risk + 90% CI; outside-range actions get
  inflated residual variance (linear extrapolation is untrustworthy).
- [ ] **Step 4: Run → pass. Step 5: Commit** — `feat(core): learned structural model with do() rollout and ensemble intervals`

---

### Task 5: Optimiser on the learned model

**Files:** `core/optimize.py`, `tests/test_optimize.py`

**Interfaces:** `Recommendation`, `search(model, last, tau=0.30, k=1)`.

- [ ] **Step 1: Failing tests**

```python
def test_optimiser_never_imports_the_oracle():    # the whole point
    src = open("core/optimize.py", encoding="utf-8").read()
    assert "sim.plant" not in src and "import sim" not in src

def test_abstains():                              # AC-9, Review Focus 1
    r = search(model, last, tau=0.05)
    assert r.status == "ABSTAIN" and r.action == {}

def test_naive_baseline_is_worse():               # AC-8
    r = search(model, last, tau=0.30)
    assert r.status == "RECOMMEND"
    assert r.baseline["action"] != r.action

def test_zero_cost():                             # AC-10, Review Focus 2
    assert cost_of({}) == 0.0
```

- [ ] **Step 2: Run → fail. Step 3: Implement** the 19×13 grid, evaluate each with
  `ensemble()`, keep `predicted ≤ τ`, pick min cost, build the Pareto frontier, compute
  `confidence` from the ensemble CI. Naive baseline = the correlation-only action (targeting
  `vibration` via pump), evaluated on the same learned model.
- [ ] **Step 4: Run → pass. Step 5: Commit** — `feat(core): cost-aware search on learned model with abstention and naive baseline`

---

### Task 6: DoWhy estimation and refutation

**Files:** `core/estimate.py`, `tests/test_estimate.py`

- [ ] **Step 1: Failing test** — effect is negative for valve→100; CI brackets the estimate;
  `refutations` has `placebo` and `random_cause`; placebo magnitude < half the estimate.
- [ ] **Step 2 → 4:** Convert the recovered PAG to a DAG, adding `maint_age` as an unobserved node
  for every bidirected pair; flatten lagged columns; `CausalModel` → `identify_effect` →
  `estimate_effect(backdoor.linear_regression)` → both refuters.
- [ ] **Step 5: Commit** — `feat(core): DoWhy estimation with refutation on converted PAG`

---

### Task 7: HTTP API

**Files:** `app/api.py`, `tests/test_api.py`

- [ ] **Step 1: Failing test** — `/state` returns `risk` + `steps_to_failure`; `/recommend`
  returns `status`, `action`, `predicted_risk`, `confidence`, `cost`, `baseline`; `/apply`
  returns `realised_risk`; `/whatif` < 200 ms (AC-13).
- [ ] **Step 2 → 4:** Cache the fitted graph and model at startup; `/recommend` reads cache;
  `/apply` deep-copies the plant and re-runs 120 steps with the action pinned, then computes
  `predicted` vs `realised`.
- [ ] **Step 5: Commit** — `feat(api): cached graph/model, recommend and oracle-verified apply`

---

### Task 8: One screen

**Files:** `app/static/index.html`, `app/api.py` (mount static)

- [ ] **Step 1:** Single screen: failure countdown, graph with the recommended path highlighted,
      three what-if sliders, recommendation card (`status`, action, Δrisk, cost, confidence,
      baseline comparison), **Apply** button showing predicted vs realised.
- [ ] **Step 2:** Review Focus 5 — on fetch failure keep the last state and show a stale badge.
- [ ] **Step 3:** Verify at 1280×720 and 1920×1080; screenshot both.
- [ ] **Step 4: Commit** — `feat(ui): single-screen causal twin with apply loop`

---

### Task 9: Submission assets

**Files:** `README.md`, `docs/DEMO.md`, `RESEARCH.md` §13

- [ ] **Step 1:** README first screen: money-shot GIF, one sentence, the one number, run command.
- [ ] **Step 2:** `docs/DEMO.md`: 90 s storyboard + 60 s live script, using the real numbers.
- [ ] **Step 3:** "What this does not do" — five bullets, including the LPCMCI experimental status
      if the spike says so.
- [ ] **Step 4:** Fix `RESEARCH.md` §13: 19 → 18 edges; τ = 0.25 → 0.30; note the vibration change.
- [ ] **Step 5: Commit** — `docs: submission assets and demo script`

---

## Execution notes

- Task 2 is a **gate**: do not implement Tasks 3–5 before it returns GO or GO-SLOW.
- Task 5 must not be started before Task 4 lands, because the optimiser's only input is the model.
- Tasks 5 and 6 are independent once Task 4 is green.
- If AC-7 fails, report the error. Do not tune the plant until the prediction matches.
