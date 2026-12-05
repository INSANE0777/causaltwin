# Spike - LPCMCI feasibility

**Record of 1-2 Dec 2026.** The numbers below are what was measured then and are
kept as an audit trail; where they disagree with `README.md`, the README is
current. The 8.5% and p95 17.9% figures in the later sections predate the model
fix that made AC-7 pass - the shipped values are 10.1% predicted and 16.6% p95.

**Date:** 1 Dec 2026 · **Machine:** Windows, CPython 3.12.16, uv venv
**Script:** `scripts/spike_discover.py` (throwaway)

## Question

Does LPCMCI recover a 12-variable time series fast enough to sit inside the 30-second
pipeline budget? A reviewer predicted it would not.

## Measured

| T | vars | tau_max | PCMCI+ | LPCMCI | Verdict |
|---|---|---|---|---|---|
| 400 | 12 | 2 | 0.9 s | **2.3 s** | GO |
| 2000 | 12 | 3 | 2.2 s | **11.2 s** | GO |

Scaling is roughly linear in T, as expected: the number of conditional-independence tests is
fixed by variables × lags, and each test costs O(T).

## Decision

**GO on speed.** The reviewer's concern that LPCMCI "likely breaks the 30-second requirement"
is **rejected** — measured at 11.2 s for the exact configuration the plan specifies.

## Still open

**Recall is unmeasured.** This spike ran on the v1 plant, whose trace is non-stationary, has
constant actuators, and contains a true `vibration → failure_risk` edge. The recovery number
from this run would be meaningless.

Recall can only be measured after **Task 1** (plant v3) lands: stationary, `fault_rate=0`,
`drift=False`, `excite=True`.

## Secondary finding

tigramite's own documentation marks LPCMCI **EXPERIMENTAL**:

> "LPCMCI is an algorithm for causal discovery in large-scale time series that allows for
> latent confounders ... This method is still EXPERIMENTAL."

That is a real risk to the claim, and it belongs in the README's limitations section either
way. Mitigation if recall disappoints: FCI via `causal-learn`, reported honestly.

## Gate status

- Speed: **PASS** (11.2 s)
- Recall: **BLOCKED on Task 1**

## Results — stationary plant v3

Plant v3 landed, so recall is now measurable. Trace:
`simulate(2000, fault_rate=0.0, drift=False, excite=True)`, 12 observed variables
(`maint_age` excluded), `tau_min=0`, `tau_max=3`, `pc_alpha=0.05`, tigramite 5.2.10.1.
Scored against the 16 `GT_EDGES` whose endpoints are both observed; SHD is the
symmetric difference of directed edges. Self-links are excluded because the ground
truth declares no cross-variable self edges.

| Method | Precision | Recall | F1 | SHD | Runtime |
|---|---|---|---|---|---|
| PCMCI+ | 0.600 | 0.562 | 0.581 | 13 | 4.7 s |
| LPCMCI | 0.348 | 0.500 | 0.410 | 23 | 18.5 s |

*v3 predates the PAG-mark split above: `o->` was counted as a directed claim there, so the
v3 precision/recall are not directly comparable to the v4 table.*

`vibration → failure_risk` did **not** behave as predicted: PCMCI+ did not admit it
(p = 0.17 in the full-system MCI test), LPCMCI did not admit it either, and LPCMCI
did not mark the pair as confounded. The hidden `maint_age` is strongly autocorrelated
(AR(1) φ = 0.98), so the lagged self-links appear to absorb the common driver.

Other notable failures: the strong true edges `pressure → failure_risk`,
`coolant_flow → pressure`, and `filter_clog → pressure` were lost or returned as
bidirected (`<->`) by LPCMCI, and several contemporaneous edges were oriented
backwards (`compressor_duty → power_draw` became `power_draw → compressor_duty` under
PCMCI+). Determinism holds: a second run on the same rows returned an identical graph.

## Gate verdict

**NO-GO.** Recall is 0.500 for the primary method (and 0.562 for the baseline),
both below the 0.80 threshold in AC-5. Speed is not the problem (18.5 s < 120 s);
recovery quality is. Per the plan, do not lower the threshold: the fallback is FCI
via `causal-learn`, or a plant/trace change that restores signal, reported honestly.

## Results — plant v4 (all observable edges lagged)

The v3 numbers measured an unanswerable question. Sixteen of the eighteen truth edges
were contemporaneous, and a direction that exists only inside one time step cannot be
recovered by any CI-based method; the sigmoid outcome also violated ParCorr's
linear-Gaussian assumption, and `maint_age` at AR(1) φ = 0.98 cut the effective sample
size to roughly 80. v4 changes the plant, not the threshold: every observable parent is
read at t−1 or t−2, the outcome is the linear `risk_index` (`failure_risk` stays as the
sigmoid display channel), all φ ≤ 0.85, and every true edge is required to clear a 0.10
partial-correlation floor (`tests/test_identifiability.py`).

Trace: `simulate(4000, fault_rate=0.0, drift=False, excite=True)`, 12 observed variables,
`tau_min=0`, `tau_max=2` (the plant's maximum transport delay), `pc_alpha=0.05`.

PAG marks are scored by claim strength. `-->` is a directed claim and the only kind that can
be a directed true positive. `o->`/`x->` are skeleton claims: they count toward
skeleton-inclusive recall, never toward directed precision or recall. `o-o`/`x-x` are
indeterminate and count as errors in `precision_including_indeterminate`. `<->` claims
latent confounding, scored against the single declared pair. `shd_directed` is the
symmetric difference of directed edges; `shd_all` also charges for indeterminate links and
for skeleton claims that are not true edges.

| Method | precision_directed | precision_including_indeterminate | precision_skeleton | recall | recall_directed | F1 | shd_directed | shd_all | confounded_precision | Runtime | Role |
|---|---|---|---|---|---|---|---|---|---|---|---|
| PCMCI+ | **1.000** | **0.889** | 1.000 (0 claims) | **1.000** | **1.000** | **1.000** | **0** | **2** | 0.000 (0 claims) | 0.9 s | primary |
| LPCMCI | 1.000 | 1.000 | 0.333 | 1.000 | 0.938 | 0.968 | 1 | 3 | 0.500 (1 TP, 1 FP) | 4.2 s | confounder contrast |

PCMCI+'s two indeterminate pairs are `vibration ↔ risk_index` (`x-x`) and
`compressor_duty ↔ filter_clog` (`o-o`); counting them as errors costs the 1.000 → 0.889
precision. Its `shd_directed` is 0 but `shd_all` is 2, so the unoriented claims are no
longer free. LPCMCI has no indeterminate links, but three skeleton (`o->`) claims: the true
`pump_rpm → coolant_flow@2` and two false extras, `compressor_duty → filter_clog@0` and
`filter_clog → vibration@1`. That is why its directed recall is 15/16 while its
skeleton-inclusive recall is 16/16, why `precision_skeleton` is 1/3, and why `shd_all` is
3: the missing directed `pump_rpm → coolant_flow@2` plus the two false skeleton claims.
An empty skeleton set scores `precision_skeleton = 1.000` — no wrong claim is perfect
precision, and the old 0.000 read as a failure beside the directed 1.000.

**Gate: PASS.** PCMCI+ is promoted to primary per SPEC risk 1 ("fall back to PCMCI+ and
say so"): with no contemporaneous edges to orient, its causal-sufficiency assumption costs
nothing here, and the same run is 5× faster than LPCMCI. AC-5 now refers to PCMCI+.

AC-6 reports the actual outcome: LPCMCI returns the pair `(vibration, risk_index)` as
bidirected (`<->`) at lag 0, i.e. it exposes the latent `maint_age`; PCMCI+ leaves the pair
unresolved (`x-x`) and does not admit a directed edge. LPCMCI also invents one lagged
bidirected pair, `compressor_duty ↔ vibration@2`, so confounded precision is 0.500 rather
than 1.000. The contrast depends on the latent shock being memoryless: at φ = 0.85 LPCMCI
orients the pair as directed at both lags 0 and 1, because a persistent confounder leaves a
*directed* lagged proxy (`vibration@t−1 → risk@t`) in the observed projection. That is why
`MAINT_AR` has φ = 0 with the stationary variance preserved; the slow drift ramp still ages
the plant in the demo trace.

AC-11: on `simulate(2400, fault_rate=0.0016, drift=True, excite=True)`, the declared
`pressure → risk_index@1` edge weakens from |MCI| = 0.718 in the first 800-step window to
0.326 in the last (relative change 0.55), so the windowed graph reports a real strength
change rather than a changed edge set.

## AC-7 — parameter uncertainty, robust acceptance, and the horizon

> **Pre-v5 fit.** The tables below were measured with parameters fitted on
> `excite=True`. The deployed fit now uses `sweep=True` (an identification
> trace spanning the actuator envelope); the re-measurement is in
> §Sweep-fit identification (v5) at the end of this document.

Three changes were measured together. `fit` now bootstraps the regression rows:
50 seeded resamples of the lag-aligned design, refitted with the same recovered
parents. The resampled unit is the regression row (response plus its own `t-1`
and parent-lag values), not a raw time row: resampling raw rows pairs `y_t` with
a `t-1` value from an unrelated step and refits a near-zero `ar`, which turns
the parameter draws into a mean-reverting model the data do not support. A
collinear resample is skipped and counted; more than 20% dropped is a fit
failure. None of the five fits below dropped a draw.

`search` now accepts an action when the **95th percentile** of its predicted
horizon risk clears τ = 0.30, not the mean. `predicted_risk` (the mean) is still
reported and `confidence` is unchanged. On the five fits the rule recommends a
valve move on three seeds and abstains on two.

### AC-7 protocol

The graph is recovered once by PCMCI+ on the stationary seed-7 trace
(`simulate(3000, fault_rate=0.0, drift=False, excite=True)`). Parameters are
fitted on `simulate(600, fault_rate=0.0016, drift=True, excite=True,
seed=21+i)`. Evaluation starts at seed 7, step 300. The intervention is held
fixed across horizons at the H=60 cost-aware minimum, the only horizon where all
five seeds act; applying the same intervention at both horizons makes the
horizon the only changed variable. That action is reproduced by setting
`core.optimize.HORIZON = 60` for the search; the committed constant remains 120.
Δrisk is the `failure_risk` drop from no-action to the intervention; the
relative error is |Δpred − Δreal| / Δreal. The plant is applied at t=300
(`action_at=300`), as in the earlier table.

### AC-7 results

| fit seed | valve | Δpred 60 | Δreal 60 | rel 60 | Δpred 120 | Δreal 120 | rel 120 |
|---|---|---|---|---|---|---|---|
| 21 | 57.52 | 0.0701 | 0.0790 | 0.114 | 0.0898 | 0.1327 | 0.323 |
| 22 | 57.57 | 0.1049 | 0.0802 | 0.309 | 0.1323 | 0.1348 | 0.019 |
| 23 | 58.39 | 0.1131 | 0.1000 | 0.131 | 0.1444 | 0.1746 | 0.173 |
| 24 | 56.46 | 0.0367 | 0.0492 | 0.254 | 0.0462 | 0.0783 | 0.410 |
| 25 | 58.19 | 0.1078 | 0.0954 | 0.130 | 0.1375 | 0.1650 | 0.167 |
| **min / median / max** | | | | **0.114 / 0.131 / 0.309** | | | **0.019 / 0.173 / 0.410** |

**Neither horizon clears 0.25 on all five.** At 60, seeds 22 (0.309) and 24
(0.254) miss; at 120, seeds 21 (0.323) and 24 (0.410) miss. **60 is not
adopted**: the gate is the five-seed bound, and it fails there. The deployed
horizon stays 120.

### Recommendation with p95 acceptance (H=120)

| fit seed | status | action | cost | predicted mean | p95 | realised | realised ≤ τ | Δrel @120 |
|---|---|---|---|---|---|---|---|---|
| 21 | ABSTAIN | — | 0 | 0.1481 | 0.3142 | 0.4968 | no | — |
| 22 | ABSTAIN | — | 0 | 0.1582 | 0.3353 | 0.4968 | no | — |
| 23 | RECOMMEND | valve 62.77 | 7.77 | 0.1574 | 0.2786 | 0.1560 | yes | 0.116 |
| 24 | RECOMMEND | valve 60.77 | 5.77 | 0.1649 | 0.2818 | 0.2213 | yes | 0.235 |
| 25 | RECOMMEND | valve 62.93 | 7.93 | 0.1465 | 0.2815 | 0.1514 | yes | 0.125 |

*ABSTAIN keeps its old semantics: `action` is empty and the mean/p95 columns are
the best achievable on the grid, not a recommendation. The realised column for
an abstention is the no-action plant outcome.*

| realised risk after the action, 5 seeds | 0.1514 / 0.2213 / 0.4968 (min / median / max) |
|---|---|
| seeds with realised risk ≤ τ | **3 / 5** |
| seeds with p95 ≤ τ | **3 / 5** |

The two rows agree on all five seeds: the rule recommends on exactly the seeds
where the plant stays under τ, and abstains on the two where it does not. No
recommendation now misses the ceiling.

The abstentions are conservative, not free. On seeds 21 and 22 the
best-achievable action (valve 62.52 / 62.08, cost 7.52 / 7.08) would have
realised 0.163 / 0.177, i.e. it would have cleared τ, but its p95 was 0.314 /
0.335, so the rule refused to certify it. Parameter uncertainty in the
ill-conditioned `risk_index` equation (its intercept and slopes are strongly
anti-correlated) is what pushes p95 over the ceiling. The rule prefers a
certified action to a cheaper or more effective one; where it cannot certify,
it says so.

### Gate

AC-7 remains **FAIL** as a five-seed point-prediction metric: the fixed
intervention misses the 0.25 bound on two seeds at each horizon. The failure is
no longer the optimistic one. At H=120 the point prediction is still low for the
fixed (weaker) intervention, but the acceptance rule requires the p95 and the
resulting recommendations clear τ in reality on all three seeds where they are
made; the other two are abstentions, not unsafe recommendations. The horizon
decision is **120**; 60 was measured and rejected above.

## AC-8 — how often the contrast holds

> **Pre-v5 fit.** The table below is the `excite=True` measurement (6/20
> contrast). The current `scripts/measure_ac8.py` fits on `sweep=True`; the
> re-measured contrast is **0/20** because the baseline's valve-100 action is
> now scored at 100 and certifies. See §Sweep-fit identification (v5).

AC-8's fixture claim was cited from seed 27, which was selected because it shows the
contrast. `scripts/measure_ac8.py` repeats the configuration `app/api.py` runs — graph
recovered once by PCMCI+ on the stationary seed-7 trace
(`simulate(3000, fault_rate=0.0, drift=False, excite=True)`), parameters fitted on
`simulate(600, fault_rate=0.0016, drift=True, excite=True, seed=S)`, decision at t=300
of the seed-7 fault trace — for fit seeds 1–20. Acceptance is `p95 <= tau = 0.30` on
both sides, because that is the statistic the optimiser certifies on. Realised risk is
a clone of the seed-7 plant stepped 120 steps with the same clog injection, as
`/apply` does. An abstention realises the no-action outcome, so its `realised` column
is what holding the loop produces, not the outcome of an action.

Command: `uv run python scripts/measure_ac8.py --seeds 20 --workers 6` (≈ 2 min).

| seed | status | action | cost | p95 | certified | baseline action | baseline cost | baseline p95 | baseline certified | realised | baseline realised | contrast |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | ABSTAIN | - | 0.00 | 0.3807 | no | valve_pos=100.00 | 45.00 | 0.4287 | no | 0.4968 | 0.0001 | no |
| 2 | ABSTAIN | - | 0.00 | 0.3314 | no | valve_pos=100.00 | 45.00 | 0.4049 | no | 0.4968 | 0.0001 | no |
| 3 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.1819 | yes | valve_pos=100.00 | 45.00 | 0.2015 | yes | 0.1024 | 0.0001 | no |
| 4 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.2575 | yes | valve_pos=100.00 | 45.00 | 0.3243 | no | 0.1024 | 0.0001 | yes |
| 5 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.2301 | yes | pump_rpm=2400.00 | 1800.00 | 0.6646 | no | 0.1024 | 0.5699 | yes |
| 6 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.2493 | yes | valve_pos=100.00 | 45.00 | 0.3262 | no | 0.1024 | 0.0001 | yes |
| 7 | ABSTAIN | - | 0.00 | 0.3269 | no | pump_rpm=1800.00 | 1800.00 | 0.6910 | no | 0.4968 | 0.4239 | no |
| 8 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.2981 | yes | valve_pos=100.00 | 45.00 | 0.3010 | no | 0.1024 | 0.0001 | yes |
| 9 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.2617 | yes | valve_pos=100.00 | 45.00 | 0.2805 | yes | 0.1024 | 0.0001 | no |
| 10 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.2186 | yes | valve_pos=100.00 | 45.00 | 0.2437 | yes | 0.1024 | 0.0001 | no |
| 11 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.2146 | yes | pump_rpm=2400.00 | 1800.00 | 0.6213 | no | 0.1024 | 0.5699 | yes |
| 12 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.2465 | yes | valve_pos=100.00 | 45.00 | 0.2830 | yes | 0.1024 | 0.0001 | no |
| 13 | ABSTAIN | - | 0.00 | 0.3478 | no | valve_pos=100.00 | 45.00 | 0.4060 | no | 0.4968 | 0.0001 | no |
| 14 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.2610 | yes | valve_pos=100.00 | 45.00 | 0.2844 | yes | 0.1024 | 0.0001 | no |
| 15 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.2219 | yes | valve_pos=100.00 | 45.00 | 0.2455 | yes | 0.1024 | 0.0001 | no |
| 16 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.2012 | yes | valve_pos=100.00 | 45.00 | 0.2449 | yes | 0.1024 | 0.0001 | no |
| 17 | ABSTAIN | - | 0.00 | 0.3163 | no | valve_pos=100.00 | 45.00 | 0.3471 | no | 0.4968 | 0.0001 | no |
| 18 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.2801 | yes | valve_pos=100.00 | 45.00 | 0.3149 | no | 0.1024 | 0.0001 | yes |
| 19 | RECOMMEND | valve_pos=65.00 | 10.00 | 0.2445 | yes | valve_pos=100.00 | 45.00 | 0.2792 | yes | 0.1024 | 0.0001 | no |
| 20 | ABSTAIN | - | 0.00 | 0.3948 | no | valve_pos=100.00 | 45.00 | 0.4488 | no | 0.4968 | 0.0001 | no |

- recommendations: **14 / 20**
- contrast (recommendation certified, baseline uncertified): **6 / 20** — seeds 4, 5, 6, 8, 11, 18
- baseline won on realised risk: **18 / 20** — every seed except 5 and 11, where it chased the pump
- cost ratio baseline/causal where both move: **median 4.50, range 4.50–180.00** (n = 14; only two values, because the causal side is always `valve_pos=65` at cost 10 and the baseline is either `valve_pos=100` at 45 or `pump_rpm=2400` at 1800)

**The contrast holds on 6 of 20 seeds, fewer than half.** The demo may claim AC-8 on the
seeds where it is demonstrated, not as a property of the fixture. The 20 split three ways:
8 seeds have *both* sides certified (3, 9, 10, 12, 14, 15, 16, 19 — no contrast, but no
naive failure either), 6 have *neither* side certified (1, 2, 7, 13, 17, 20), and only
6 exhibit the contrast. Seed 27, the cited demo seed, is not in this sample; seeds 1–20
were used because the request fixed the range.

Two details that the table alone would hide. First, the causal recommendation is a single
action on every recommending seed: the cheapest in-envelope grid step above the observed
valve position is `valve_pos=65` from ≈55, which costs 10 and certifies on 14 of 20 fits.
The fit seed changes the *certificate*, not the action, so `realised` is the same 0.1024
on all 14 rows — it measures the action, not the fit. Second, the baseline reaches a lower
realised risk on 18 of 20 seeds (0.0001 against 0.1024 on the valve-widening seeds). The
disclosure AC-8 already carries — the naive baseline wins on realised risk by brute force
— is the normal case, not an artefact of seed 27. What fails for the baseline is the
certificate (`p95 > tau`), and only on 6 seeds does that failure separate it from the
causal action.

## AC-5 at the app's discovery length (T=3000)

The spike table above and AC-5 in `SPEC.md` were measured at `simulate(4000, ...)`, but
`app/api.py` sets `DISCOVERY_STEPS = 3000`. The shorter trace is the one the demo runs,
so the recovery numbers should be reported there too. Same protocol otherwise: PCMCI+,
`fault_rate=0.0`, `drift=False`, `excite=True`, `tau_max=2`, `pc_alpha=0.05`, scored
against `GT_EDGES`; `precision` is directed, `recall` is skeleton-inclusive (the fields
the AC-5 test asserts).

Command: `uv run python scripts/measure_ac8.py --ac5`.

| seed | precision (directed) | precision incl. indeterminate | recall | recall directed | SHD directed | SHD all |
|---|---|---|---|---|---|---|
| 1 | 0.9412 | 0.8000 | 1.0000 | 1.0000 | 1 | 4 |
| 2 | 0.8333 | 0.7143 | 0.9375 | 0.9375 | 4 | 7 |
| 3 | 1.0000 | 0.8421 | 1.0000 | 1.0000 | 0 | 3 |
| 4 | 0.8421 | 0.7619 | 1.0000 | 1.0000 | 3 | 5 |
| 5 | 0.7895 | 0.7143 | 0.9375 | 0.9375 | 5 | 7 |
| 6 | 0.9412 | 0.8889 | 1.0000 | 1.0000 | 1 | 2 |
| 7 | 1.0000 | 0.8421 | 1.0000 | 1.0000 | 0 | 3 |
| 8 | 0.8889 | 0.7273 | 1.0000 | 1.0000 | 2 | 6 |
| 9 | 1.0000 | 0.8421 | 1.0000 | 1.0000 | 0 | 3 |
| 10 | 0.8333 | 0.7143 | 0.9375 | 0.9375 | 4 | 7 |

- precision: min 0.7895, median 0.9150, max 1.0000
- recall: min 0.9375, median 1.0000, max 1.0000
- below 0.80 on either metric: **1 / 10** (seed 5, precision 0.7895)

At the length the app actually uses, AC-5's bars hold on 9 of 10 seeds: recall never
falls below 0.9375, and only seed 5 dips under 0.80 precision. This is a different seed
set from AC-5's seeds 7–16, so it neither confirms nor contradicts the "3 of 10 fail"
wording — it measures the app's configuration rather than the spike's. The seed-7 graph
the app serves is precision 1.000, skeleton-inclusive recall 1.000, `shd_directed` 0,
`shd_all` 3 at T=3000, against 1.000 / 1.000 / 0 / 2 at T=4000 in the v4 table: the
shorter trace adds one indeterminate link, which `shd_all` charges and the AC-5 bars do
not.

## Interval calibration and a lag-aware baseline

> **Pre-v5 fit.** The numbers below use the `excite=True` fit. Re-measured on
> the sweep fit, the recommendation's interval is now **under-dispersed**
> (sd ratio 0.72, p95 17.9% against the plant's 26.0%) while AC-14 still holds
> at 2/100 over noise seeds. See §Sweep-fit identification (v5).

Two reviewer measurements, run on the deployed fixture. Scripts:
`scripts/check_calibration.py` and `scripts/baseline_lag_aware.py`. Neither
changes `core/`, `sim/`, `app/` or the tests; both use the committed model and
plant.

### Is the 120-step ensemble interval calibrated?

Model fitted on seed 27's fault trace, state at t=300 of seed 7,
`do(valve=65)` with the pump held at its observed setting. The ensemble is
n=200; the oracle is 200 reruns of the same plant state with only the future
noise RNG reseeded.

| quantity, valve 65 | ensemble | oracle (plant) | ratio |
|---|---|---|---|
| mean final risk | 0.1133 | 0.1510 | |
| sd | 0.0750 | 0.0601 | 1.25 |
| 5-95 interval | 0.0429-0.2578 | 0.0733-0.2603 | width 1.15 |

The interval is **not under-dispersed at valve 65**: it is 25% wider in sd and
15% wider in 5-95 width than the plant. Its centre is 3.8 risk points too low,
but the upper tail coincides with the plant's (p95 0.258 against 0.260). The
residual-only component is small (sd 0.0117, 5.1x narrower than the plant's
0.0601); 97.5% of the ensemble variance is bootstrap coefficient variance. The
reviewer's mechanism is right - the residual is scaled to about 9% of its
one-step value, and the interval is almost entirely parameter uncertainty - but
the total width is adequate.

At `do(valve=100)` the interval is not a forecast of valve 100 at all.
`ensemble` clips the action to the fitted edge (64.75) and inflates the residual
by 2.84, giving mean 0.1165 and 5-95 0.0352-0.3030; the plant at 100 realises
0.000094 (5-95 0.00004-0.00018). The sd ratio is 1834 and the width ratio 1947,
but that is an 11.6-point mean error, not dispersion: the model's mean never
extrapolates, so the interval answers a different question. The reviewer's
"gap widens" is true, and the cause is clipping, not a narrower interval.

### Is AC-7 model bias or measurement?

Over the first 100 oracle noise seeds at valve 65, paired with no-action:

| quantity | mean | sd | 5-95 | runs > tau |
|---|---|---|---|---|
| valve 65 | 0.1486 | 0.0585 | 0.0733-0.2534 | 2/100 |
| no action | 0.5817 | 0.1061 | 0.4092-0.7477 | 100/100 |
| drop (no action - valve) | 0.4331 | 0.0519 | | |

Predicted means are 0.1133 (valve 65) and 0.4605 (no action); the drop is
predicted 0.3472 against 0.4331. Bias is -0.0353 absolute (-23.8%) on
valve 65, -0.1212 (-20.8%) on no action, and -0.0858 (-19.8%) on the drop. The
bias is stable (standard error 0.0058) and is 0.60 oracle sd; the 0.1024 clone
AC-7 uses is 0.79 sd below the mean.

**Measurement-dominated, with a real model bias underneath.** The run-to-run sd
(0.0585) is 1.7x the bias, so the fixed 0.1024 is one noise path and AC-7's
spread across fit seeds measures the fit, not the plant. The mean is still
stably optimistic by 3.5 risk points. On the drop, the single seed-7 path's
relative error is 12.0%, under the 0.25 bound; the mean-bias error is 19.8%,
also under it. AC-7's documented 0.41 failures are on other fit seeds and
actions, not this valve-65 fixture.

### Lag-aware baseline

`scripts/baseline_lag_aware.py` builds the baseline in the script: every one of
the 12 observed channels is regressed on all other channels at lag 0 and all
channels at lags 1-2 (own lag 0 excluded, or the equation fits itself); `do()`
pins both actuators and solves the contemporaneous block each step. It uses the
same 31-point grid, cost model, `p95 <= tau` rule, fit seeds 1-20, and seed-7
clone as `measure_ac8.py`. It uses point coefficients plus correlated residual
innovations, without coefficient bootstrap, so its p95 is narrower than a
bootstrap would make it and its certification count is an upper bound for the
lag-aware baseline. Realised risk is the same clone /apply runs, so an
abstention realises the no-action outcome (0.4968).

| seed | lag action | cost | p95 | certified | realised | causal realised |
|---|---|---|---|---|---|---|
| 1 | valve 65 | 10 | 0.0395 | yes | 0.1024 | 0.4968 |
| 2 | valve 70 | 15 | 0.1091 | yes | 0.0373 | 0.4968 |
| 3 | valve 65 | 10 | 0.2666 | yes | 0.1024 | 0.1024 |
| 4 | valve 75 | 20 | 0.1742 | yes | 0.0130 | 0.1024 |
| 5 | valve 70 | 15 | 0.1201 | yes | 0.0373 | 0.1024 |
| 6 | valve 60 | 5 | 0.2469 | yes | 0.2513 | 0.1024 |
| 7 | pump 2350 | 1500 | 0.2949 | yes | 0.5579 | 0.4968 |
| 8 | valve 65 | 10 | 0.2558 | yes | 0.1024 | 0.1024 |
| 9 | valve 70 | 15 | 0.1631 | yes | 0.0373 | 0.1024 |
| 10 | valve 65 | 10 | 0.0767 | yes | 0.1024 | 0.1024 |
| 11 | valve 85 | 30 | 0.2075 | yes | 0.0015 | 0.1024 |
| 12 | valve 65 | 10 | 0.0430 | yes | 0.1024 | 0.1024 |
| 13 | valve 70 | 15 | 0.2297 | yes | 0.0373 | 0.4968 |
| 14 | valve 65 | 10 | 0.0821 | yes | 0.1024 | 0.1024 |
| 15 | valve 65 | 10 | 0.2401 | yes | 0.1024 | 0.1024 |
| 16 | valve 70 | 15 | 0.2403 | yes | 0.0373 | 0.1024 |
| 17 | valve 60 | 5 | 0.1854 | yes | 0.2513 | 0.4968 |
| 18 | valve 75 | 20 | 0.1980 | yes | 0.0130 | 0.1024 |
| 19 | valve 60 | 5 | 0.2624 | yes | 0.2513 | 0.1024 |
| 20 | valve 65 | 10 | 0.0503 | yes | 0.1024 | 0.4968 |

- lag-aware certified: **20/20** (20 RECOMMEND, 0 no-action, 0 abstain)
- causal certified: **14/20**
- lag-aware median cost: **10.00** (recommendations only: 10.00; range 5-1500)
- lag-aware beats causal on realised risk: **11/20** - seeds 1, 2, 4, 5, 9, 11, 13, 16, 17, 18, 20
- causal beats lag-aware: **3/20** - seeds 6, 7, 19
- ties: **6/20** - seeds 3, 8, 10, 12, 14, 15
- median realised difference (lag - causal): **-0.0651**; mean -0.1035
- certified but realised > tau: lag **1/20** (seed 7, pump 2350, 0.5579); causal 0/14
- lag VAR spectral radius: 0.99906-1.00040

**The lag-aware baseline certifies every seed and beats the causal model on
realised risk on 11 of 20, with a -0.065 median difference; it loses on 3 and
ties on 6.** The six seeds where the causal model abstains are all certified by
the lag-aware baseline, and five of those realisations clear tau (seed 7 is the
failure). On the 14 seeds where both act, the lag-aware baseline is not
uniformly better: on 6 and 19 it buys cheaper valve moves and realises 0.2513
against 0.1024. On seed 7, where the causal model abstains, it chases the pump
and realises 0.5579 against the 0.4968 hold. Its certificate is not free, but
the AC-8 claim that the naive baseline cannot certify does not survive a
lag-aware baseline, and neither does a claim that it necessarily loses on
realised risk.

## Sweep-fit identification (v5) — before/after

Discovery needs stationarity, so the `excite=True` dither trace is unchanged.
Identification needs range coverage, so every *fit* trace now uses `sweep=True`:
a random-dwell multi-level sequence (block length uniform 8-20 steps, drawn from
the plant RNG; valve levels 10/25/40/55/70/85/100; pump levels
1800/1950/2100/2250/2400; each actuator draws independently). Levels are held
within a block, so measurement error does not bias the regression, and the
random dwell breaks lag collinearity. `simulate(600, seed=7, excite=True)` is
byte-identical to the pre-change trace (hash
`770bb47e7fc5...5315d75a`), and `calib.json` is unchanged
(SHA-256 `c7970393a6c1...9e8e364d`).

All "after" numbers below fit on `simulate(600, fault_rate=0.0016, drift=True,
sweep=True, seed=27)` unless stated; `app/api.py`, `scripts/measure_ac8.py`,
`scripts/check_calibration.py` and `scripts/baseline_lag_aware.py` were changed
together.

| | before | after |
|---|---|---|
| fitted valve range | 45.6-64.75 | **10.0-100.0** |
| fitted pump range | 2007.5-2207.6 | **1800-2400** |
| extrapolation factor, recommendation | 1.013 | **1.000** |
| extrapolation factor, baseline action | 2.84 | **1.000** |
| recommendation action / cost | valve 65 / 10.0 | valve 65 / 10.0 |
| predicted / realised risk | 11.3% / 10.2% | **8.5% / 10.2%** |
| baseline action / cost / realised | valve 100 / 45 / 0.006% | valve 100 / 45 / 0.006% |
| model prediction at valve 100 vs plant | 11.7% vs 0.006% | **0.005% vs 0.006%** |
| AC-14, 100 plant noise seeds, exceed tau | 2/100 | 2/100 |
| AC-8 contrast over 20 fit seeds | 6/20 | **0/20** |

The support now covers the search grid exactly: the model's range is
`valve_pos (10, 100)` and `pump_rpm (1800, 2400)`, the optimiser's axes, and
both the recommendation and the baseline score with factor 1.0. The clipping
artefact is gone: at valve 100 the model predicts 0.0055% against the plant's
0.0092% (100-seed mean) instead of 11.7% against 0.006%.

### Interior accuracy

Ensemble mean at 120 steps against the plant mean over the first 100 oracle
noise seeds from the seed-7 t=300 state, pump held at its observed setting.

| valve | model before | model after | plant mean | error before | error after |
|---|---|---|---|---|---|
| 40 | 0.8430 | 0.9385 | 0.9706 | 0.1276 | **0.0321** |
| 55 | 0.4605 | 0.4154 | 0.5817 | 0.1212 | **0.1663** |
| 65 | 0.1133 | 0.0848 | 0.1486 | 0.0353 | **0.0639** |
| 80 | 0.1143 | 0.0039 | 0.0070 | 0.1073 | **0.0031** |
| 100 | 0.1165 | 0.000055 | 0.000092 | 0.1164 | **0.000037** |

The trade-off is explicit: coverage of the valve's upper travel improves
sharply (80 and 100) and the low end improves, but the mid-range got worse.
At valve 55 the absolute error is 0.166, above the 0.10 bar, and it was already
0.121 before; at 65 it moves from 0.035 to 0.064. Widening the fit bought edge
accuracy at the cost of the region around the recommended move. That is a
property of fitting one linear structural model across the whole envelope, not
a test failure: AC-14 still holds because acceptance is on p95, and the p95 at
the recommendation is 0.179 against a 0.30 ceiling.

### Interval calibration at the recommendation

Same protocol as §Interval calibration, re-run on the sweep fit. Valve 65 with
the pump held at its observed setting, ensemble n=200, oracle n=200.

| quantity, valve 65 | ensemble | oracle (plant) | ratio |
|---|---|---|---|
| mean final risk | 0.0848 | 0.1510 | |
| sd | 0.0431 | 0.0601 | **0.72** |
| 5-95 interval | 0.0367-0.1790 | 0.0733-0.2603 | width 0.76 |

The interval is now **under-dispersed** (before it was 1.25x over-dispersed).
The point mean is 6.4 risk points optimistic (before 3.5), the p95 no longer
covers the plant's upper tail (0.179 against 0.260), and 95.8% of the ensemble
variance is still bootstrap coefficient variance; the residual-only sd is
0.0086 against the plant's 0.0601, 7.0x too narrow. AC-14 remains at 2/100
because the action and the plant are unchanged and the ceiling is 0.30; a
stricter tau would expose the under-dispersion. This is the cost of the wider
fit, and it is the honest number to quote.

At valve 100 the ensemble mean is 0.000055 and the plant 0.000092; sd ratio
0.70 and width ratio 0.75. The interval is small in absolute terms because the
sigmoid compresses near zero, but the mean now tracks the plant.

### AC-7 re-measured

Protocol unchanged: graph recovered once on the stationary seed-7 trace,
parameters fitted on the sweep for seeds 21-25, evaluation at seed 7 step 300,
the H=60 cost-aware minimum held fixed across horizons. With the sweep fit the
H=60 search picks valve 60 on all five seeds, so the realised drop is the same
0.1321 (60 steps) / 0.2455 (120 steps) on every row; only the prediction moves.

| fit seed | valve | dpred 60 | dreal 60 | rel 60 | dpred 120 | dreal 120 | rel 120 |
|---|---|---|---|---|---|---|---|
| 21 | 60.00 | 0.2008 | 0.1321 | 0.520 | 0.2082 | 0.2455 | 0.152 |
| 22 | 60.00 | 0.1581 | 0.1321 | 0.197 | 0.1546 | 0.2455 | 0.370 |
| 23 | 60.00 | 0.2752 | 0.1321 | 1.084 | 0.2875 | 0.2455 | 0.171 |
| 24 | 60.00 | 0.2713 | 0.1321 | 1.054 | 0.3110 | 0.2455 | 0.267 |
| 25 | 60.00 | 0.1288 | 0.1321 | 0.024 | 0.1206 | 0.2455 | 0.509 |
| **min / median / max** | | | | **0.024 / 0.520 / 1.084** | | | **0.152 / 0.267 / 0.509** |

AC-7 still **fails**: three of five seeds exceed 0.25 at 120, and the 60-step
spread is much worse than the pre-v5 table's. The sweep fit is tuned for
envelope coverage, not for the fault ramp's trajectory, so this is the same
trade-off seen in the interior table. The deployed recommendation is still
AC-14-safe because acceptance is on p95.

### AC-8 re-measured

`scripts/measure_ac8.py --seeds 20 --workers 6`, now fitting on the sweep:

- recommendations: **20/20** (was 14/20); every one is valve 65, cost 10.
- baseline certified: **20/20** (was 8/20); every one is valve 100, cost 45.
- contrast (causal certified, baseline uncertified): **0/20** (was 6/20).
- baseline won on realised risk: **20/20** (was 18/20).
- cost ratio: **4.50** on all 20 (was median 4.50, range 4.50-180).
- certified-but-realised-above-tau: causal 0/20, baseline 0/20.

The contrast was an artefact of the dither-band fit: clipping valve 100 to
64.75 made the baseline look far riskier than it is. Full support removes the
claim, not by weakening the test but by scoring the action the baseline
actually chooses. The causal model still wins on cost (10 against 45); it does
not win on realised risk, and it no longer wins on certification.

### Lag-aware baseline re-measured

Both models now fit on the sweep. `scripts/baseline_lag_aware.py --seeds 20`:

- lag-aware certified: **20/20**; causal: **20/20**.
- lag-aware median cost: **15.00** (was 10.00); 19 seeds choose valve 70, seed
  3 chooses valve 75.
- lag-aware beats causal on realised risk: **20/20** (was 11/20, ties 6, loses
  3); median difference -0.0651.
- certified but realised > tau: lag **0/20**, causal 0/20 (was lag 1/20).

The stronger baseline still dominates on realised risk. What changed is that
the causal model now also certifies every seed, so the AC-8 story cannot be
told as "the naive model cannot certify" at all.
