# Model fixes: ensemble scale, self-lag selection, bilinear flow

Status: **done**. 92 tests pass (`pytest tests/ -q`). The 300-state PIT passes
all three acceptance criteria. Files changed: `core/model.py`,
`scripts/check_calibration.py`, `tests/test_model.py`, `tests/test_optimize.py`,
this file. `sim/`, `app/`, `README.md`, `SPEC.md`, `core/discover.py`,
`scripts/relaxation_ladder.py` and `tests/test_discover.py` were not touched.

## The three defects

### 1. The ensemble divided the innovation by sqrt(H)

`ensemble` injected `N(0, resid * factor / sqrt(steps))` at every step. For a
mean-reverting channel the horizon variance is
`s^2 (1 - rho^(2H)) / (1 - rho^2)`, not `H * (s/sqrt(H))^2 = H s^2 / H`. In
words, dividing the per-step innovation by `sqrt(H)` divides the horizon
standard deviation by `sqrt(H)`, about 11 at H=120. The fitted one-step
residual is already the right per-step innovation: `_run` accumulates it
through each equation's own dynamics. The division made the residual component
7x too narrow (residual-only sd 0.0086 against the plant's 0.0601).

Fix: the per-step residual is the fitted innovation, unscaled; `_run` does the
accumulation. `_EXTRAP_CAP`, `n` and the bootstrap block length are unchanged.

### 2. A self-lag was fitted where none exists

`_design` unconditionally emitted `[1, y_(t-1), parents...]`. The ground-truth
`risk_index` equation has no self term, and fitting a lagged dependent variable
on serially correlated regressors absorbs their explanatory power and
attenuates the coefficients (Achen 2000; Keele & Kelly 2006). On the deployed
trace the damage was in `filter_clog`: the fitted level AR(1) had rho 0.9997
and a near-zero intercept, so a 120-step rollout *held the current level*
(0.42) while the plant ramped to 0.66. That alone under-predicted risk by about
5-6 points.

Fix, per equation, on a held-out tail:

* fit `none` and `ar`; keep the AR only when it lowers the held-out one-step
  error by more than 2%;
* fit `ecm`, an AR(1) around a **local** linear trend, and adopt it only when
  it lowers the mean 120-step rollout error at four rolling origins by more
  than 2%. The ECM is fitted in two steps (detrend the last 240 rows, then AR
  on the residual) because a joint fit leaves trend and rho nearly collinear
  on a ramp. At rollout time the trend is re-anchored at the observed state,
  and it stops at the edge of the fitted range so a clamped channel cannot
  walk past its physical limit;
* a pure difference form was measured and rejected: it tracks the ramp but its
  innovation accumulates as a random walk, 6x the plant's saturated band on a
  channel whose noise is a stationary AR around the ramp.

Kept the AR term: `ambient_temp`, `compressor_duty`, `load`, `pump_rpm`,
`valve_pos` (5). Trending ECM: `filter_clog` (1). No state term:
`coolant_flow`, `power_draw`, `pressure`, `risk_index`, `supply_temp`,
`vibration` (6). Before, all 12 carried an AR term.

### 3. `coolant_flow` is bilinear

The plant is `0.55*(pump/1000)*(1 - 0.6*clog)*(0.35 + 0.65*valve/100)`. One
linear valve coefficient averages across the window; the true valve
coefficient moves about 2.1x across it.

Fix: for every equation, pairs of its parents are candidate columns
`parent_a * parent_b`, each at its own lag. A pair is kept only when it lowers
the held-out one-step error by more than 10% (the true bilinear terms buy
17-97%; a 2% bar admitted noise columns on the linear equations). `coolant_flow`
keeps all three: `filter_clog x valve_pos`, `filter_clog x pump_rpm`,
`valve_pos x pump_rpm`. Its residual falls from 0.0338 to 0.0063; the plant's
own jitter on that window is 0.0051.

`do()` stays valid. A pinned factor is read at the pinned value, so an
interaction becomes a known coefficient times the remaining free variable (or
a constant if both factors are pinned). `_run` evaluates the product of known
values and never silently drops the term; a test constructs `y = a + 3ab`,
pins `b`, and checks the exact affine result. Interactions reference only
fitted parents, so a `do()` target with no equation still raises at the guard.

### Bootstrap

The iid regression-row bootstrap is replaced by a circular moving-block
bootstrap: blocks of 12 consecutive regression rows are drawn with a seeded
RNG and concatenated to the sample length. The block preserves the serial
dependence inside it, so the coefficient draws carry the
`(1 + 2*sum(rho_k))` variance inflation that an iid resample ignores. A
collinear resample is skipped and counted; more than 20% dropped still raises.

## Measured results

PIT protocol (`scripts/check_calibration.py --pit-only`): for 300 seeds s,
take `last` from `simulate(300, seed=s)`, fit on
`simulate(600, fault_rate=0.0016, drift=True, sweep=True, seed=s)`,
`ensemble(..., 120, n=200, seed=s)`, deep-copy that plant, run 120 steps under
the same `do(valve=65)` (pump pinned at its observed setting), and record
`u = F_ens(realised)`. A calibrated forecast has u ~ U(0,1).

| metric | before | after |
|---|---|---|
| PIT 90% coverage (n=300) | 0.9033 | **0.8833** |
| PIT KS p (D) | 0.0000 (0.2267) | **0.1973 (0.0617)** |
| PIT median 90% width / plant band | 1.069x | **0.927x** |
| PIT mean predicted / realised | 0.1281 / 0.1499 | **0.1497 / 0.1499** |
| PIT bias | -0.0218 | **-0.0001** |
| predicted vs mean realised at valve 65 (seed 7, 100 oracle seeds) | 0.0848 / 0.1486 = -6.4 pts | 0.1009 / 0.1486 = **-4.8 pts** |
| absolute error at valve 55 / 65 (seed 7, 100 oracle seeds) | 0.166 / 0.064 | **0.106 / 0.048** |
| Δrisk relative error, 5 fit seeds (120 steps) | 0.152-0.509 | **0.028-0.046** |
| equations that kept a level AR term | all 12 | **5 (plus 1 ECM; 6 none)** |
| negative control: `do(valve)` effect on vibration | 0.0 | **0.0 (bit-identical)** |
| seed-7 ensemble sd / oracle sd, valve 65 | 0.718 | 0.627 |
| seed-7 ensemble width / oracle width, valve 65 | 0.761 | 0.634 |
| ensemble parameter share of variance, valve 65 | 0.958 | 0.028 |

The last three rows are the single-state measurement 1, not the acceptance.
The seed-7 state is a low-clog state and its ensemble is narrower than the
300-state median; the PIT row is the acceptance number and it passes.

### PIT histogram

After (300 seeds, uniform = 30 per bin):

```
[0.0,0.1) 33   [0.1,0.2) 32   [0.2,0.3) 24   [0.3,0.4) 30   [0.4,0.5) 25
[0.5,0.6) 26   [0.6,0.7) 28   [0.7,0.8) 26   [0.8,0.9) 35   [0.9,1.0) 41
```

Before: `6, 8, 20, 28, 30, 28, 35, 37, 48, 60`. The before histogram is a
right-skewed J: the old model put too many realisations above the ensemble.
After, the histogram is close to uniform. The two end bins carry a mild excess
(33 and 41 against 30); it is not a statistically significant U (KS p=0.20),
but it is the expected signature of the unobserved `maint_age` shock and, at
the decision state, of the unobserved initial clog deviation. If a future fit
shows a clear U, that light-tailed innovation justifies a CAViaR layer; it is
not forced to uniform here.

### Δrisk, 5 fit seeds

Same protocol as `docs/spike-lpcmci.md` §AC-7: graph recovered once on the
seed-7 stationary trace, parameters fitted on the sweep for seeds 21-25, the
H=60 search picks valve 60 on all five, and Δrisk is evaluated at 120 steps at
the seed-7 t=300 state. The realised drop over 100 plant noise seeds is
0.2503 (the docs' earlier 0.2455 used a different oracle set; both are the same
plant action). Per seed: 0.038, 0.028, 0.046, 0.043, 0.038. Before: 0.152,
0.370, 0.171, 0.267, 0.509.

## Which fix moved the bias

The bias mover is **fix 2, the `filter_clog` ECM**. At the seed-7 state, the
fixed model predicts 0.1009 at valve 65; replace only the `filter_clog`
equation with the AR(1) variant and the same model predicts 0.0013. The ECM
continues the ramp (+0.19 clog over 120 steps) instead of holding the observed
0.42; pressure and supply_temp carry that to risk. Fix 3 sharpened the flow
equation (residual 0.0338 -> 0.0063) and is what keeps the interval at 0.93x
instead of the ~1.7x that fix 1 alone would produce. Fix 1 corrected the noise
scale and made the parameter share fall from 95.8% to 2.8%: the interval is now
process uncertainty, which is what a forecast interval should be.

The seed-7 state remains 4.8 points optimistic because its observed clog is
0.036 below the deterministic ramp, and the ECM re-anchors the trend at the
observed level (the rollout is given `last`, not the history, so the deviation
is not separated from the trend). The plant mean-reverts that deviation, the
model does not. Across 300 states the deviation averages zero and the bias is
-0.0001. This is a state-specific latent offset, not a population bias, and it
is the source of the mild PIT tails. Do not widen the noise to cover it.

## Negative control

`do(valve=65)` and `do(valve=80)` from the same state, pump pinned at its
observed setting, produce a bit-identical vibration path over 120 steps (the
test asserts `< 1e-12`; measured difference is 0.0). Vibration's only fitted
parent is `pump_rpm`; there is no valve path and no leakage through the
confounder. The intervention is not vacuous: the risk paths differ.

## Tests restated on the new measurement (not weakened)

* `test_model_keeps_state_during_rollout`: `filter_clog` is now an ECM, so its
  `ar` is the residual mean reversion (the plant's 0.85), not a level self-lag.
  The test now asserts `form == "ecm"`, a positive drift, `0.75 < ar < 0.95`,
  and the same state-retention threshold (`after > mean + 0.10`). Stronger than
  the old `ar > 0.9`, which the ECM representation cannot satisfy.
* `test_ensemble_interval_is_stable_at_the_default_n`: one pair of draws is
  now a noisy comparison (per-seed spread measured 6-21%) because the residual
  term carries most of the width. It compares the expected width over five
  seeds; the 10% bar is unchanged.
* `test_abstains_when_nothing_clears_tau`: the old severe state no longer
  abstains, because the plant itself clears it (valve 85, 200-seed p95 0.041).
  The test now asserts the save at τ=0.05 and the abstain path at τ=0.001,
  where even valve 100 is unsafe for the plant (p95 0.0016). Same assertions,
  restated on the measured boundary.
* New: `test_do_on_valve_does_not_move_vibration` (negative control),
  `test_flow_fit_contains_the_bilinear_terms`,
  `test_interaction_is_evaluated_with_a_pinned_factor`.

## Proposed README/SPEC edits (not applied; another agent owns those files)

### README `## The proof`, row "Held-out prediction"

```markdown
| **Held-out prediction.** Δrisk relative error 0.028–0.046 at 120 steps across 5 fit seeds. At the demo state the model is optimistic by ≈0.05; across 300 independently fitted states the mean bias is −0.0001. | The graph is recovered once on the seed-7 stationary trace; parameters are fitted on the identification sweep for seeds 21–25 and evaluated at seed 7, step 300. The per-seed table is `docs/spike-lpcmci.md` §Sweep-fit identification; the 300-state PIT is `docs/model-fixes.md`. |
```

### README `## The proof`, row "Realised vs predicted"

```markdown
| **Realised vs predicted.** 10.1% predicted (p95 16.6%), 10.2% realised on the seed-7 clone after 120 steps (14.9% over 100 noise seeds), for ₹10.0. | `POST /apply` steps a deep copy of the cached plant for 120 steps with the valve pinned and returns `predicted_risk`, `predicted_risk_p95` and `realised_risk` in one response. `tests/test_api.py` covers the endpoint. |
```

### README `## What this does not do`, replacing the AC-7 and 6.4-point bullets

```markdown
- **AC-7 now passes.** Δrisk relative error is 0.028–0.046 across five fit seeds at 120 steps (was 0.152–0.509); all five are under 0.25. The old failure had two causes, both fixed: the ensemble divided its innovation by √H (the residual term was 7× too narrow) and every equation carried a self-lag, so `filter_clog` held its observed level while the fault ramped. The 300-state PIT is calibrated: 90% coverage 0.883 (target 0.86–0.94), KS p 0.197, median 90% width 0.93× the plant’s own band. The demo state is still 4.8 points optimistic because its clog sits 0.036 below the ramp and the model re-anchors the trend at the observed state; the population bias is −0.0001. See `docs/model-fixes.md`.
- **The sweep fit is sharp mid-range now.** Prediction error at valve 55 is 0.106 absolute (was 0.166) and at 65 0.048 (was 0.064); at 100 the model still says 0.0001 against the plant’s 0.00009. The bilinear flow equation (pump×valve, valve×clog, pump×clog) and the clog trend removed the mid-range penalty that one average linear coefficient produced.
```

### README `## What this does not do`, replacing the abstention bullet

```markdown
- **Abstention fires at the boundary, not at τ=0.05.** With the corrected model the severe late-fault state is saveable: valve 85 clears τ=0.05 (plant 200-seed p95 0.041). Abstention is still exercised at τ=0.001, where even valve 100 is unsafe (plant p95 0.0016).
```

### SPEC AC-7

```markdown
| AC-7 | Predictions are honest | **PASSES.** Δrisk relative error across 5 held-out fit seeds on the sweep fit: 0.028–0.046 at 120 steps (was 0.152–0.509); all five are under 0.25. The 300-state PIT at do(valve=65) is calibrated: 90% coverage 0.883, KS p 0.197, median 90% width 0.93× the plant’s band. The seed-7 demo state remains 4.8 points optimistic because its observed clog deviation is unobserved; the population bias is −0.0001. See `docs/model-fixes.md` |
```

### SPEC AC-9

```markdown
| AC-9 | Abstention works | at `τ = 0.001` under a severe late fault → `status == "ABSTAIN"`, `action == {}`. At τ=0.05 the corrected model finds a safe valve move and the plant confirms it (valve 85, 200-seed p95 0.041); at τ=0.001 even valve 100 is unsafe (plant p95 0.0016) |
```

### SPEC AC-14

```markdown
| AC-14 | The recommendation is sound | **When `status == "RECOMMEND"`, realised risk ≤ τ — 98 of 100 times, not always.** Over 100 plant noise realisations of the same action, 2 exceed τ (realised sd 0.0585, mean 0.1486 against predicted 0.1009). The guarantee is strong, not absolute; the two failures are the honest bound |
```

### New SPEC row (if a calibration criterion is wanted)

```markdown
| AC-15 | The ensemble is calibrated | 300-state PIT at do(valve=65): 90% band coverage in [0.86, 0.94], KS p > 0.05, median 90% width ≤ 1.15× the plant’s own band. Measured: 0.883, p=0.197, 0.927×. `scripts/check_calibration.py --pit-only` |
```

## Reproduce

```powershell
.\.venv\Scripts\python.exe scripts\check_calibration.py --pit-only
.\.venv\Scripts\python.exe scripts\check_calibration.py
.\.venv\Scripts\python.exe -m pytest tests/ -q
```
