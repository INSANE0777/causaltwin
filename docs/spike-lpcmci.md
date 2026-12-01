# Spike — LPCMCI feasibility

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
| PCMCI+ | **1.000** | **0.889** | 0.000 (0 claims) | **1.000** | **1.000** | **1.000** | **0** | **2** | 0.000 (0 claims) | 0.9 s | primary |
| LPCMCI | 1.000 | 1.000 | 0.333 | 1.000 | 0.938 | 0.968 | 1 | 3 | 0.500 (1 TP, 1 FP) | 4.2 s | confounder contrast |

PCMCI+'s two indeterminate pairs are `vibration ↔ risk_index` (`x-x`) and
`compressor_duty ↔ filter_clog` (`o-o`); counting them as errors costs the 1.000 → 0.889
precision. Its `shd_directed` is 0 but `shd_all` is 2, so the unoriented claims are no
longer free. LPCMCI has no indeterminate links, but three skeleton (`o->`) claims: the true
`pump_rpm → coolant_flow@2` and two false extras, `compressor_duty → filter_clog@0` and
`filter_clog → vibration@1`. That is why its directed recall is 15/16 while its
skeleton-inclusive recall is 16/16, why `precision_skeleton` is 1/3, and why `shd_all` is
3: the missing directed `pump_rpm → coolant_flow@2` plus the two false skeleton claims.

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

## AC-7 — held-out seed distribution

Task 4's protocol, held out across five parameter seeds: the graph is recovered once by
PCMCI+ on the stationary seed-7 trace (`simulate(3000, fault_rate=0.0, drift=False,
excite=True)`); the parameters are fitted on a fault-excited trace
(`simulate(600, fault_rate=0.0016, drift=True, excite=True, seed=21+i)`) and evaluated on
seed 7 at step 300, over the 120-step horizon (t = 300 → 420). The recommendation reports
the `ensemble` mean; AC-7 scores the `rollout` point estimate, the same estimator as
`tests/test_model.py`. The action is the cost-aware minimum from `search(..., tau=0.30)`;
it is a valve move, with the pump held at 2100 rpm. The recovered `risk_index` parents are
lag-1 only, so the corrected step-1 lag handling in `rollout` leaves these predictions
unchanged. The optimiser did move, because `ensemble` now divides the per-step residual by
`sqrt(steps)` instead of compounding the extrapolation factor. The level column was
re-measured from scratch; the earlier table's level values did not reproduce on its own
commit either.

| fit seed | valve | cost | predicted risk | realised risk | no-action pred | no-action realised | level rel. error | Δrisk pred | Δrisk realised | Δrisk rel. error |
|---|---|---|---|---|---|---|---|---|---|---|
| 21 | 58.36 | 3.36 | 0.2795 | 0.3237 | 0.4067 | 0.4968 | 0.181 | 0.1266 | 0.1732 | 0.269 |
| 22 | 58.32 | 3.32 | 0.2758 | 0.3254 | 0.4418 | 0.4968 | 0.111 | 0.1654 | 0.1714 | 0.035 |
| 23 | 58.39 | 3.39 | 0.2980 | 0.3223 | 0.4431 | 0.4968 | 0.108 | 0.1444 | 0.1746 | 0.173 |
| 24 | 57.33 | 2.33 | 0.2860 | 0.3741 | 0.3720 | 0.4968 | 0.251 | 0.0853 | 0.1227 | 0.305 |
| 25 | 58.19 | 3.19 | 0.2941 | 0.3318 | 0.4322 | 0.4968 | 0.130 | 0.1375 | 0.1650 | 0.167 |
| **min / median / max** | | | | | | | **0.108 / 0.130 / 0.251** | | | **0.035 / 0.173 / 0.305** |

**Gate: FAIL.** The no-action level is inside 0.25 on four seeds and 0.251 on seed 24;
Δrisk misses the bound on seed 21 (0.269) and seed 24 (0.305). The predicted risk after
the action clears τ = 0.30 on all five (0.276–0.298), but the realised risk clears it on
none (0.322–0.374). The corrected ensemble is informative but under-covers: it carries the
one-step residual at the horizon and ignores parameter and accumulated-horizon
uncertainty, so the search stops at a smaller valve move than the realised plant
justifies. That is the honest cost of fixing the extrapolation saturation, not a threshold
change.

