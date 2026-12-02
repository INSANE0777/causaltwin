# Certification: the twin certifies, the model proposes

Status: **done**. The displayed certificate is now a finite-sample upper bound
on `P(L > tau)` measured by rolling the twin, not a statement about the fitted
ensemble. `confidence` is gone from the payload and the UI. 101 tests pass
(`pytest tests/ -q`); the audit is `docs/certification.json`.

Files changed: `core/optimize.py`, `app/api.py`, `app/static/index.html`,
`tests/test_optimize.py`, `tests/test_api.py`, `scripts/audit_certificate.py`,
this file, and the raw audit `docs/certification.json`. `README.md`, `SPEC.md`,
`sim/`, `core/model.py`, `core/discover.py` and the ladder scripts were not
touched.

Scope note: the legacy research scripts `scripts/measure_ac8.py` and
`scripts/baseline_lag_aware.py` still call the old model-only `search` and now
raise the explicit `ValueError` ("requires a twin rollout") until updated. They
are not on the API or test path; the audit supersedes their p95 certificate.
They were left alone because the requested change was the product path plus the
new audit, not a rewrite of the historical AC-8 evidence.

## The defect

The old payload computed

```
confidence = Phi((tau - mean) / sd),   sd = (hi - lo) / (2 * 1.6449)
```

from the model ensemble's 5-95% interval. Under the symmetry that formula
assumes, `confidence >= 0.95` and `p95 <= tau` are the same statement. Under
skew they can disagree, and the old acceptance rule could display high
confidence on an action whose realised exceedance is above `alpha`. Worse, the
whole statement was computed from the model's own draws: it described the
ensemble, not the plant. A model cannot certify itself.

## The procedure

1. **Model screens.** `score_grid` scores the same k=1 grid as before.
   `screen` keeps the `k_screen = 6` cheapest actions whose model p95 is within
   `SCREEN_MARGIN = 0.05` of `tau`. The screen never sees a plant outcome; a
   bad screen can lose power but cannot make a false certificate.
2. **Twin certifies.** `certify` runs `n = 311` iid rollouts of each screened
   action from the same state. In the app each rollout is a deep copy of the
   cached plant with `rng = random.Random(CERT_SEED + i)`; the audit uses
   disjoint seed blocks. It counts `k_a = #{L > tau}` at H=120 and forms the
   Clopper-Pearson upper bound
   `p_upper = BetaInv(1 - delta/(m - rank), k_a + 1, n - k_a)`.
3. **Holm.** Actions are ordered by `k_a` (equivalently by the one-sided
   p-value; the CP bound is monotone in the count). At rank `i` the level is
   `1 - delta/(m - i)`; the first failure stops the sequence. This controls
   `P(exists certified a : p_a > alpha) <= delta` without an independence
   assumption.
4. **Accept.** An action is accepted iff `p_upper <= alpha`; the cheapest
   accepted action wins, tie-broken by `(cost, forecast p95, action)`. If the
   accepted action is the current setpoint the status is
   `NO_ACTION_REQUIRED`; if nothing is accepted it is `ABSTAIN`.

`predicted_risk` and `predicted_risk_p95` remain in the payload as model
forecasts. They are labelled as forecasts; they are not certificates.

## Pre-registered design

The sample size was fixed before the audit. The requirement is: certify an
action whose true exceedance is 2% at 95% confidence with ~90% power. With
`alpha = 0.05`, `delta = 0.05`, `p_target = 0.02`, `power = 0.90`, the exact
one-sided binomial design is the smallest `n` with a critical value `c` such
that

```
P(Bin(n, 0.05) <= c) <= 0.05      (size)
P(Bin(n, 0.02) <= c) >= 0.90      (power)
```

The search in `core/optimize.py::design_n` gives:

| n | c | size | power |
|---|---|---|---|
| 310 | 8 | 0.0259 | 0.8279 |
| 310 | 9 | 0.0509 | — (size fails) |
| **311** | **9** | **0.0497** | **0.9022** |

So `N_ROLLOUTS = 311`, `DESIGN_CRITICAL = 9`. `design_n()` re-solves this and
`tests/test_optimize.py::test_design_n_matches_the_pre_registration` asserts
the answer.

The counterfactual at `n = 59` (the old zero-failure rule-of-three design):
`c = 0`, size `0.0485`, but power at a true 2% is only `0.98^59 = 0.304`. The
first 59 certification seeds happened to give `k_a = 0` and would certify at
`p_upper = 4.95%`; with 1 failure the bound is 7.79%, with 2 it is 10.29%.
That is exactly why the design does not use 59: 30% power is not a certificate
procedure.

## The demo recommendation at tau = 0.30

At the deployed state (seed 7, t=300) and fit seed 27, the screen keeps six
actions (valve 65..90). The twin measures each with 311 rollouts; the cheapest
certified action is valve 65 at cost 10.0:

| action | cost | forecast mean | forecast p95 | k_a / n | Holm rank | level | p_upper | accepted |
|---|---|---|---|---|---|---|---|---|
| valve 65 | 10.0 | 0.1009 | 0.1657 | 2 / 311 | 5 | 0.9500 | 0.0201 | yes |
| valve 70 | 15.0 | 0.0372 | 0.0632 | 0 / 311 | 0 | 0.9917 | 0.0153 | yes |
| valve 75 | 20.0 | 0.0130 | 0.0224 | 0 / 311 | 1 | 0.9900 | 0.0147 | yes |
| valve 80 | 25.0 | 0.0045 | 0.0077 | 0 / 311 | 2 | 0.9875 | 0.0140 | yes |
| valve 85 | 30.0 | 0.0015 | 0.0026 | 0 / 311 | 3 | 0.9833 | 0.0131 | yes |
| valve 90 | 35.0 | 0.0005 | 0.0009 | 0 / 311 | 4 | 0.9750 | 0.0118 | yes |

`status = RECOMMEND`, `action = {valve_pos: 65.0, pump_rpm: 2100.0}`,
`cost = 10.0`, `p_upper = 0.0201 <= alpha`, `n = 311`, `m = 6`, `delta = 0.05`.
The model forecast for the same action is 10.1% mean and 16.6% p95; the twin's
2/311 count is lower than the forecast's 2% target draw, which is why this
particular sample certifies with room to spare. The audit below uses
independent seeds and reports the distribution rather than this one draw.

## Audit

Protocol (`scripts/audit_certificate.py`): 20 independent paired seeds
21-40. For seed `s`, the state is `simulate(300, seed=s)` and the model is
fitted on `simulate(600, fault_rate=0.0016, drift=True, sweep=True, seed=s)`;
the graph is recovered once on the seed-7 stationary trace. Certification uses
`CERT_BASE + s * 100000 + i`; validation uses
`VALID_BASE + s * 1000000 + action_index * 10000 + i`, with 2,000 rollouts per
certified action. Certification and validation seeds never overlap. A
certificate is false when the validation estimate of `p_a = P(L > tau)` is
above `alpha`.

### Replication at tau = 0.30

All 20 states certified an action; the cheapest certified action was valve 65
at cost 10.0 on every state. The twin's `k_a` ranged 0-9 out of 311, so
`p_upper` ranged 1.53%-4.996%, all at or below `alpha`. The validation
exceedance of the chosen action was 1.00%-2.25% (median 1.65%), never above
`alpha`:

| quantity | result |
|---|---|
| states with a certified action | 20 / 20 |
| certified actions with `p_a > alpha` (chosen) | 0 / 20; CP upper 13.9% |
| states with any certified action above `alpha` | 0 / 20; CP upper 13.9% |
| `p_upper >= p_a` (bound coverage) | 19 / 20 (95%; one miss, seed 40, by 0.17 points) |
| median / max validation `p_a` | 1.65% / 2.25% |
| median cost | 10.0 (range 10.0-10.0) |

The Clopper-Pearson upper bound on a 0/20 false rate is 13.9%: 20
replications cannot prove the family-wise rate is at most 5%, only that the
audit saw no violation. The bound-coverage result is the sharper check: 19/20
= 95%, the nominal level. The single miss is seed 40, whose twin sample had
`k_a = 0` and `p_upper = 1.53%` while the 2,000-rollout validation estimated
`p_a = 1.70%`; a 95% bound is expected to miss about one time in twenty.

### tau-sweep

`new certified` is the twin certificate. `p95` is the old rule, re-run on the
same states: every action whose model p95 clears `tau` is certified, and the
cheapest one is compared with the same fresh validation sample. `p_a` is
`P(L > tau)` estimated from 2,000 rollouts.

| tau | new certified | new false (chosen) | new false (any) | new median p_a | new max p_a | new median cost | p95 certified | p95 false (chosen) | p95 false (any) | p95 median p_a | p95 max p_a |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0.15 | 20/20 | 0/20 | 0/20 | 0.45% | 0.65% | 15.0 | 20/20 | 0/20 | 0/20 | 0.45% | 0.65% |
| 0.18 | 20/20 | 0/20 | 0/20 | 0.10% | 0.20% | 15.0 | 20/20 | 1/20 | 1/20 | 0.10% | 25.45% |
| 0.20 | 20/20 | 0/20 | 0/20 | 0.05% | 0.10% | 15.0 | 20/20 | 3/20 | 3/20 | 0.05% | 17.30% |
| 0.25 | 20/20 | 0/20 | 0/20 | 0.00% | 0.05% | 15.0 | 20/20 | 10/20 | 10/20 | 5.15% | 6.20% |
| 0.30 | 20/20 | 0/20 | 0/20 | 1.65% | 2.25% | 10.0 | 20/20 | 0/20 | 0/20 | 1.65% | 2.25% |

The new certificate tracks the diagonal from below at every `tau`: its chosen
action's realised exceedance is never above `alpha`, and the bound covers the
validation estimate on 99/100 state-tau cells (the single miss above). At
`tau = 0.18-0.25` the twin rejects valve 65 and certifies valve 70 at cost 15;
valve 65's true exceedance there is 5.2-25.5%, which is why the cheaper action
is not certifiable. At `tau = 0.30` valve 65's realised exceedance is 1-2.25%,
so the cheap action is certified.

![Certificate audit: p_upper against fresh-validation p_a, and the model-p95
negative control](certification-sweep.svg)

The left panel plots every certified action: x is the reported `p_upper`, y is
the 2,000-rollout validation estimate of `p_a`; points below the dashed diagonal
are covered bounds. The right panel is the negative control, counted on the same
states and the same validation sample. Regenerate the SVG with
`scripts/plot_certificate.py`.

### Negative control: the model-p95 rule

| tau | p95 rule false (chosen) | p95 rule false (any) | CP upper on false rate | max p_a of a p95-certified action | verdict |
|---|---|---|---|---|---|
| 0.30 | 0/20 | 0/20 | 13.9% | 2.25% | passes (conservative here) |
| 0.25 | 10/20 | 10/20 | 69.8% | 6.20% | **fails** |
| 0.20 | 3/20 | 3/20 | 34.4% | 17.30% | **fails** |
| 0.18 | 1/20 | 1/20 | 21.6% | 25.45% | **fails** |
| 0.15 | 0/20 | 0/20 | 13.9% | 0.65% | passes (skips valve 65) |

The negative control **fails the audit at tau = 0.25, 0.20 and 0.18**: on those
states the p95 rule certifies valve 65, whose validation exceedance is
5.2-25.5%, above `alpha = 5%`. It passes at `tau = 0.30` because the fitted
model is conservative there: valve 65's model p95 is 0.17-0.29, its true
exceedance is 1-2.25%, so `p95 <= tau` happens to be a correct statement. It
also passes at `tau = 0.15`, where valve 65's p95 no longer clears the ceiling
and the rule skips to valve 70, whose true exceedance is <1%. This is reported
rather than suppressed: a mandatory control that must fail at every `tau` would
be rigged. The audit has power because it separates the two rules exactly where
they disagree, and it catches the p95 rule at three of the five design points.

One further detail from the per-seed results: at seeds 31, 33 and 36 the p95
rule chose valve 70 (valve 65's model p95 was 0.30-0.35), while the twin
certified valve 65 with `p_upper` 3.4-4.2% and validation `p_a` 0.95-1.35%.
The model screen with its 0.05 margin proposed the cheaper action; the twin,
not the forecast, decided it was safe.

### Coverage

At `tau = 0.30` coverage is 20/20 states, cost 10.0 on every state. At the
lower `tau` values coverage is also 20/20, with the twin moving to valve 70 at
cost 15.0. The screen never emptied.

## Startup and /apply timings

Measured on the deployed cache (seed-7 state, fit seed 27):

| phase | seconds |
|---|---|
| build (demo trace + PCMCI+) | 0.87 |
| fit | 0.39 |
| countdown (50 draws x 600 steps) | 1.87 |
| search + certification (31-action screen + 6 x 311 twin rollouts) | 51.87 |
| warm thread total | 73.26 |

The screen's 31-action ensemble costs ~43 s of the 51.9 s search; the twin's
6 x 311 x 120 plant steps cost ~8 s. `/recommend` is cached: five calls on the
warm cache had a median below 50 ms. `/apply` for the certified action reuses
the cached forecast and steps two plant clones; measured 7.9 ms inside the
endpoint (11-13 ms including the HTTP round trip). A custom what-if still gets
its own 200-member forecast and is marked uncertified.

## Tests restated on the new rule (not weakened)

* `tests/test_optimize.py` now uses a real plant twin for the fitted-model
  tests and a deterministic stand-in for hand-built models. The old
  p95-acceptance assertions are replaced by certificate assertions:
  `p_upper <= alpha`, `n == 311`, `delta == 0.05`, `m == len(certificates)`,
  `k_a` in range, and the cheapest certified action.
* `test_twin_can_accept_an_action_the_forecast_p95_rejects`: a hand-built
  model whose p95 is 0.336 > tau is certified by a twin with 0/311
  exceedances. This is the model-as-proposer property.
* `test_twin_abstains_even_when_the_forecast_says_safe`: the forecast mean is
  below tau but every screened action has 20/311 exceedances, so the CP bound
  is above alpha and the result is ABSTAIN.
* `test_tie_break_is_cost_then_p95_not_mean`: two actions at the same cost;
  the lower forecast p95 wins although its mean is higher.
* `test_correlation_baseline_forecast_is_not_a_certificate`: the baseline's
  p95 still clears tau, but its label is a forecast; the twin did not certify
  it.
* `tests/test_api.py` asserts `"confidence" not in rec`, the per-action
  `p_upper/n/delta/m/k_a` fields, the cached `/recommend` latency, the
  `/apply` latency, and the startup timing fields.

## Proposed README / SPEC edits (not applied; another agent owns those files)

Replace the "confidence" language with the certificate:

> **Certificate.** The recommendation is certified by the twin, not by the
> model. The model screens the six cheapest actions whose forecast p95 is
> within 0.05 of tau; the twin rolls each action 311 times from the cached
> state and forms the Clopper-Pearson upper bound on `P(risk > tau)`. Holm
> across the six screened actions controls the family-wise error at
> `delta = 0.05`; an action is accepted iff `p_upper <= alpha = 0.05`. At the
> demo state the valve-65 move is accepted at `p_upper = 2.0%`, `k_a = 2/311`,
> `m = 6`. The old `confidence` field was the model's own `Phi((tau-mean)/sd)`
> and is removed.

For SPEC FR-6 / FR-8, replace "confidence" with "the twin certificate
`p_upper` (Clopper-Pearson, Holm-adjusted over the screened set)"; state that
`predicted_risk` and `predicted_risk_p95` are model forecasts, not
certificates.

For AC-14, the soundness criterion becomes:

> When `status == "RECOMMEND"`, the action's `p_upper` is at most `alpha` under
> the pre-registered design (`n = 311`, `delta = 0.05`, `m <= 6`). The audit
> (`scripts/audit_certificate.py`) reports the realised exceedance on fresh
> rollouts and the negative control; see `docs/certification.md`.

Add a new AC row if wanted:

> **AC-16 | The certificate is finite-sample and honest.** At `tau = 0.30` the
> audit over 20 independent states certifies 20/20 states, the validation
> exceedance of every certified action is at most `alpha`, and `p_upper` covers
> `p_a` on 19/20 states (95%). The model-p95 negative control fails at
> `tau = 0.25, 0.20, 0.18` (10/20, 3/20 and 1/20 false certificates); it is
> conservative at `0.30` and `0.15`, which is reported rather than hidden.

## Reproduce

```powershell
.\.venv\Scripts\python.exe scripts\audit_certificate.py --seeds 21-40 --validation 2000 --jobs 4
.\.venv\Scripts\python.exe -m pytest tests\ -q
```
