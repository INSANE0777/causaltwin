# Proposer quality, not certificate tightness, sets decision cost

Status: **measured**. One script (`scripts/proposer_quality.py`), one fixed
certificate, one fixed demo state, 47 proposer graphs x 10 fit traces = 470
points. The only thing that changes between points is the graph given to
`core.model.fit`. The certificate is built once, from the same twin, with the
same `n = 311`, `CERT_SEED = 0`, `tau = 0.30`, `alpha = delta = 0.05` and Holm
adjustment the product uses.

**False certificates: none.** 184 certified actions were checked against a
fresh 2,000-draw validation block; 0 had a validation exceedance above
`alpha = 0.05`. The tightest margin is the cheapest action, valve 65:
`p_upper = 2.010%` against validation `p_a = 1.70%`.

## What is fixed

| item | value |
|---|---|
| demo state | `simulate(300, seed=7)`: valve 55, pump 2100, risk 26.24% |
| certificate | `n = 311`, `CERT_SEED = 0`, 120 steps, final `failure_risk`, Clopper-Pearson + Holm, `alpha = delta = 0.05` |
| ceiling | `tau = 0.30` |
| search | `core.optimize.search`, 31-action `k=1` grid, screen `k=6`, margin 0.05 |
| estimator | `core.model.fit` defaults (50 moving-block bootstrap draws, block 12, seed 0) |
| fit trace | `simulate(600, fault_rate=0.0016, drift=True, sweep=True, seed=s)`, `s = 21..30` |
| graph recovery | `simulate(3000, fault_rate=0, drift=False, excite=True)`, PCMCI+, seed 7: 16 edges, precision 1.000, recall 1.000 |
| twin rollout | one deep-copied plant per draw, `random.Random(0 + i)`, 120 steps, clog fault at 0.0016; exactly `app/precompute.py::twin_rollouts`, which `app/api.py::_search_recommendation` passes to `search` |

The twin draw list for a given action is identical in every row; the script
builds the 31 x 311 table once. The valve-65 certificate is 2/311,
`p_upper = 2.010%`, matching the product number in
`docs/certification-budget.md`. The Holm-adjusted `p_upper` can still move with
the screened family's size and rank: in this run valve 65 has two values,
2.010% (rank 5) and 2.586% (rank 0, the no-graph seed-21 exception), while the
other seven actions have one. Both values are far below `alpha`. The cost
differences between points are therefore proposal differences, not certificate
differences: the certificate's twin counts are fixed, and its only movement is
the valve-65 Holm bound between 2.010% and 2.586%.

## What changes

The recovered graph is the seed-7 graph (16 directed edges, precision and recall
1.000). The full graph and three degradation families are fitted with the same
estimator on the same sweep trace:

| variant | graph given to `fit` | edges | edge recall | edge precision | edge F1 |
|---|---|---|---|---|---|
| full | recovered graph | 16 | 1.000 | 1.000 | 1.000 |
| edge-drop 10% | 14 kept edges, 5 draws | 14 | 0.875 | 1.000 | 0.933 |
| edge-drop 20% | 13 kept edges, 5 draws | 13 | 0.812 | 1.000 | 0.897 |
| edge-drop 30% | 11 kept edges, 5 draws | 11 | 0.688 | 1.000 | 0.815 |
| edge-drop 40% | 10 kept edges, 5 draws | 10 | 0.625 | 1.000 | 0.769 |
| edge-drop 50% | 8 kept edges, 5 draws | 8 | 0.500 | 1.000 | 0.667 |
| edge-drop 60% | 6 kept edges, 5 draws | 6 | 0.375 | 1.000 | 0.545 |
| edge-drop 70% | 5 kept edges, 5 draws | 5 | 0.312 | 1.000 | 0.476 |
| edge-drop 80% | 3 kept edges, 5 draws | 3 | 0.188 | 1.000 | 0.316 |
| shuffled-lag | 16 edges, lag redrawn from {1, 2}, 5 draws | 16 | 0.438-0.625 | 0.438-0.625 | 0.438-0.625 |
| no-graph | every observed variable on every other, lags 1-2 | 264 | 1.000 | 0.061 | 0.114 |

The edge-drop draws remove exactly `round(r/100 * 16)` edges, sampled without
replacement with a fixed RNG seed (`GRAPH_SEED = 0`). The shuffled-lag draws
redraw each edge's lag independently from {1, 2}. A self-loop
`(actuator, actuator, 1)` is added only when edge loss removes an actuator from
the fitted variable set; `fit` ignores self-loops in the equations, and the loop
merely keeps the lever in `model.range` so the optimiser can search it. Without
it the search raises rather than abstains, which would measure an API guard.

## Definitions

* **Predicted Δrisk at valve 65** is the model ensemble mean at valve 65 minus
  its ensemble mean at hold, both at the 120-step horizon, 200 draws, seed 0.
* **True Δrisk at valve 65** is the validation mean final risk at valve 65
  minus the validation mean at hold, on a fresh block of 2,000 rollouts. The
  block is seeds 10,000,000-10,001,999, disjoint from the certificate's 0-310,
  and is applied to every action. Sharing the block across points makes the
  comparison paired; it does not reduce the 2,000 draws behind any point. A
  total of 31 actions x 2,000 = 62,000 validation rollouts were run, not
  470 x 2,000.
* **Δrisk error** is `abs(predicted Δrisk - true Δrisk)`. The true value is
  -0.4355 (valve 65 mean 0.1502, hold mean 0.5857).
* **Cost** is `core.cost_model.cost(action, last)`; valve 65 costs Rs 10, valve
  70 Rs 15, and so on to valve 100 at Rs 45. An abstention is treated as more
  expensive than valve 100 and is written `inf` in the curve.
* **False certificate** is a certified action whose 2,000-draw validation
  exceedance `p_a = P(L > tau)` is above `alpha = 0.05`.
* **Non-finite** is a point whose ensemble forecast was not finite. One
  no-graph fit (seed 26) produced a non-finite ensemble forecast: the point
  rollout was finite, but at least one bootstrap draw overflowed the 120-step
  rollout. `search` screened nothing and abstained. It is counted as an
  abstention, excluded from the error axis, and reported rather than dropped.

## Headline

**The claim holds as a monotone curve, not as a universal law.**

Across 469 finite points, the cost of the certified action rises with the
proposer's Δrisk error: Spearman **0.914** with abstention top-coded above
valve 100, and **0.878** among certified points only. The binned median cost
(abstention = infinity) is **Rs 10, 15, 15, 25, 30, 47.5, infinity, infinity,
infinity** as the error rises. The cheapest Rs 10 decision is available only
while the error is below about 0.10: 54/58 points in the lowest bin land it,
8/26 in the next, and 0/16 from 0.10-0.15 onward.

The mechanism is the screen, not the certificate. **Every one of the 285
finite abstentions is an empty screen (`m = 0`):** the proposer produced no
action whose own p95 was within 0.05 of `tau`, so the certificate was never
asked. (The 286th abstention is the no-graph seed-26 point, whose ensemble
forecast was non-finite; it also returned `ABSTAIN` with an empty screen.) There
is no point in the run where the screen proposed an action and the certificate
rejected it. The proposer is the binding constraint; the certificate is the
safety check that never has to do cost work.

There is one named exception. A no-graph fit at seed 21 is wrong by 0.398 in
Δrisk (it predicts -0.038 against a plant -0.4355) yet still proposes valve 65,
because its p95 at valve 65 is 0.037. The twin certifies the action
(`p_upper = 2.010%`, validation `p_a = 1.70%`), so the decision costs Rs 10. The
proposer was wrong about the effect and right about the action being safe; the
certificate did the safety work. This is the one high-error point that still
lands the cheap action, and it is why the claim is a trend rather than a law.

## The three curves

The table is the three curves in one place. `median cost` is over certified
points; `median cost (inf)` treats an abstention as more expensive than valve
100 and is the cost-curve statistic. `cost=10` counts the points that landed
the cheapest certified action, valve 65.

| Δrisk error at valve 65 | n | median cost | median cost (inf) | cost IQR | cost=10 | certified | abstain | false cert | median p95@65 |
|---|---|---|---|---|---|---|---|---|---|
| 0.00-0.05 | 58 | 10 | 10 | 10-10 | 54/58 | 58/58 | 0/58 | 0 | 0.266 |
| 0.05-0.10 | 26 | 15 | 15 | 10-15 | 8/26 | 26/26 | 0/26 | 0 | 0.356 |
| 0.10-0.15 | 16 | 15 | 15 | 15-15 | 0/16 | 16/16 | 0/16 | 0 | 0.445 |
| 0.15-0.20 | 50 | 25 | 25 | 15-25 | 0/50 | 50/50 | 0/50 | 0 | 0.812 |
| 0.20-0.25 | 28 | 30 | 30 | 25-31.2 | 0/28 | 28/28 | 0/28 | 0 | 0.893 |
| 0.25-0.30 | 10 | 40 | 47.5 | 40-45 | 0/10 | 5/10 | 5/10 | 0 | 0.987 |
| 0.35-0.40 | 15 | 10 | inf | 10-10 | 1/15 | 1/15 | 14/15 | 0 | 0.999 |
| 0.40-0.45 | 260 | - | inf | - | 0/260 | 0/260 | 260/260 | 0 | 1.000 |
| >= 0.45 | 6 | - | inf | - | 0/6 | 0/6 | 6/6 | 0 | 1.000 |

The 0.30-0.35 bin is empty. The 0.35-0.40 row is not a cheap row: 14 of its 15
points abstain, and the single certified point is the no-graph seed-21
exception. Its median certified cost is Rs 10, but its median cost with
abstention top-coded is infinity. The 0.40-0.45 row is the dead-proposer
cluster: 260 points with a predicted Δrisk near zero and no screened action.

### Curve 1 - cost vs proposer quality

The cost curve is the `median cost (inf)` and `cost=10` columns. It rises
monotonically across the populated bins, from Rs 10 at error <0.05 to Rs 47.5
at 0.25-0.30 and infinity above 0.30. The Spearman correlation is 0.914 across
all finite points and 0.878 among certified points.

The edge-drop *fraction* is not a quality axis. Ten percent removal has a
higher median error (0.134) and median cost (Rs 15) than twenty percent
removal (error 0.046, cost Rs 10), because one 10% draw removed a
risk-relevant edge while the 20% draws happened to remove less important ones.
Which edge is removed matters more than how many. The curve is therefore drawn
against the measured Δrisk error, not against `r` or against edge recall.

Edge recall alone is also insufficient. The no-graph graph has recall 1.000 and
precision 0.061; its cost ranges from Rs 10 to Rs 25 or abstention. Recall
cannot distinguish a graph that contains every true edge from one that contains
every true edge plus 248 false ones. The Δrisk error is the measured quality the
claim is about.

### Curve 2 - certification rate vs proposer quality

The certification curve is the `certified` and `false cert` columns. It is
100% until the error reaches 0.25, then 5/10 at 0.25-0.30, 1/15 at 0.35-0.40,
and 0/266 above 0.40. The product has no "recommend but uncertified" state:
`search` returns `RECOMMEND` only when an action certified, and `ABSTAIN`
otherwise. Certification and abstention are therefore exact complements in
this run; the informative part of the certification curve is the false-cert
count, which is zero at every quality level.

The eight distinct certified actions are all valve moves at the observed pump:

| action | cost | certified points | k_a | p_upper | validation p_a | covered |
|---|---|---|---|---|---|---|
| valve 65 | 10 | 63 | 2 | 2.010% | 1.70% | yes |
| valve 70 | 15 | 52 | 0 | 1.528% | 0.00% | yes |
| valve 75 | 20 | 9 | 0 | 1.528% | 0.00% | yes |
| valve 80 | 25 | 29 | 0 | 1.470% | 0.00% | yes |
| valve 85 | 30 | 20 | 0 | 1.399% | 0.00% | yes |
| valve 90 | 35 | 5 | 0 | 1.308% | 0.00% | yes |
| valve 95 | 40 | 4 | 0 | 1.179% | 0.00% | yes |
| valve 100 | 45 | 2 | 0 | 0.959% | 0.00% | yes |

`k_a` is the twin count above `tau`, `p_upper` is the Holm-adjusted
Clopper-Pearson bound, and `p_a` is the fresh 2,000-draw validation estimate.
The bound covers the validation estimate on all eight actions. The tightest
margin is valve 65: 2.010% vs 1.70%. Valve 65 has a second Holm value, 2.586%,
at the no-graph seed-21 point, where it is rank 0 in the family; the table
shows the rank-5 value that covers the other 62 points. Both values cover the
same validation estimate.

A Clopper-Pearson bound on 0/184 false certificates, treating the 184 checks as
independent, would be about 1.6%. They are not independent: the same action
recurs across points and the same validation block is used. The sharper
statement is the per-action table above; the 20-state audit in
`docs/certification.md` remains the formal rate over states.

### Curve 3 - abstention rate vs proposer quality

The abstention curve is the `abstain` column, the mirror of certification. It
is 0% through 0.25, 50% at 0.25-0.30, 93% at 0.35-0.40, and 100% above 0.40.
All 285 finite abstentions have `m = 0`; the screen was empty before the
certificate was asked. The 286th, the no-graph seed-26 point, is a non-finite
forecast: `search` still returned `ABSTAIN` with an empty screen, but the cause
is a numerical failure, not a finite p95 above the screen's margin. The "max
cost = infinity" end of the curve is therefore not a certificate failure. It is
the proposer failing to generate any action whose own p95 is within 0.05 of
`tau`.

## Summary by proposer

| proposer | graphs | points | median Δrisk error | IQR | median edge recall | median p95@65 | median cost | certified | abstain | false | non-finite |
|---|---|---|---|---|---|---|---|---|---|---|---|
| full | 1 | 10 | 0.038 | 0.028-0.043 | 1.000 | 0.205 | 10 | 10/10 | 0/10 | 0 | 0 |
| edge-drop 10% | 5 | 50 | 0.134 | 0.063-0.180 | 0.875 | 0.450 | 15 | 40/50 | 10/50 | 0 | 0 |
| edge-drop 20% | 5 | 50 | 0.046 | 0.033-0.151 | 0.812 | 0.346 | 10 | 40/50 | 10/50 | 0 | 0 |
| edge-drop 30% | 5 | 50 | 0.404 | 0.202-0.435 | 0.688 | 1.000 | 25 | 20/50 | 30/50 | 0 | 0 |
| edge-drop 40% | 5 | 50 | 0.431 | 0.404-0.435 | 0.625 | 1.000 | - | 0/50 | 50/50 | 0 | 0 |
| edge-drop 50% | 5 | 50 | 0.435 | 0.404-0.435 | 0.500 | 1.000 | 25 | 10/50 | 40/50 | 0 | 0 |
| edge-drop 60% | 5 | 50 | 0.435 | 0.435-0.435 | 0.375 | 1.000 | 15 | 10/50 | 40/50 | 0 | 0 |
| edge-drop 70% | 5 | 50 | 0.435 | 0.435-0.435 | 0.312 | 1.000 | - | 0/50 | 50/50 | 0 | 0 |
| edge-drop 80% | 5 | 50 | 0.435 | 0.435-0.435 | 0.188 | 1.000 | - | 0/50 | 50/50 | 0 | 0 |
| shuffled-lag | 5 | 50 | 0.192 | 0.068-0.217 | 0.562 | 0.887 | 25 | 46/50 | 4/50 | 0 | 0 |
| no-graph | 1 | 10 | 0.208 | 0.039-0.253 | 1.000 | 0.210 | 10 | 8/10 | 2/10 | 0 | 1 |

Cost is the median over certified points; abstentions are excluded from that
median and counted in their own column.

The no-graph family is bimodal, not uniformly bad. Four seeds (22, 24, 28, 29)
are accurate (Δrisk error 0.020-0.048) and land valve 65 at Rs 10. Seeds 23, 27
and 30 are conservative (error 0.208-0.254, p95@65 0.795-0.963) and pay
Rs 25, Rs 20 and Rs 15. Seed 25 abstains. Seed 26 is the non-finite point. Seed
21 is the outlier: error 0.398, p95@65 0.037, valve 65 at Rs 10. The family's
median cost of Rs 10 is a mixture of four good fits and one lucky one, not
evidence that a consistently bad proposer is cheap. Its Spearman is 0.529 with
seed 21 and 0.862 without it; the structural-degradation families
(edge-drop + shuffled-lag) have Spearman 0.907 over 450 points.

## What this establishes

1. **The decision cost is set at the proposal stage.** The top-coded cost
   curve rises monotonically with measured proposer error, and every finite
   abstention is an empty screen (the one non-finite point also returned an
   empty screen). When the proposer loses the risk-relevant structure, its p95
   at valve 65 rises above `tau + 0.05`, the cheap action leaves the screen,
   and the best remaining certified action costs more or nothing. The
   certificate's tightness is not the variable: the twin counts for a given
   action are fixed, and the only Holm-bound movement is valve 65's 2.010% to
   2.586%, both far below `alpha`.

2. **A degraded proposer cannot make a false certificate.** 0/184 certified
   actions had validation `p_a > alpha`; the certificate is measured on the
   twin, not proposed by the model. The cheapest action is the tightest case
   (`p_upper = 2.010%`, `p_a = 1.70%`) and still covers. This is the
   model-as-proposer property: the model can lose power, but it cannot
   invalidate the guarantee.

3. **The claim is a trend, not a law.** The one high-error, cheap-action point
   (no-graph seed 21) shows that an overconfident proposer can be wrong about
   the counterfactual and still propose a safe cheap action; the certificate
   then carries the safety claim. The proposer sets the price in the typical
   case, not in every case. A reader should not quote "proposer quality sets
   cost" as a deterministic implication.

4. **The original single comparison was not enough.** An unrestricted
   "regress on everything" proposer is not uniformly conservative. With the
   same estimator, its 10 fit traces range from accurate (error 0.020-0.048,
   Rs 10) to conservative (Rs 15-25) to abstention. The earlier single
   comparison picked one draw from that mixture. The curve reports the mixture
   and names the exception.

## Limits

* **One state, one plant.** The state is seed 7, t=300; the plant is the twin.
  This is a curve over proposer graphs and fit traces at one operating point,
  not a rate over states. The 20-state audit in `docs/certification.md` is the
  state-level evidence.
* **The base graph is perfect.** The seed-7 recovered graph has precision and
  recall 1.000. The curve measures the effect of losing recovered edges, not
  the natural recovery error across seeds. A naturally imperfect graph would
  sit somewhere on the same curve; its position is not measured here.
* **The degradation families are stress tests, not a model of realistic
  proposer error.** Edge-drop and shuffled-lag are structural perturbations.
  They establish that the mechanism exists and is monotone in measured error;
  they do not estimate how often a real proposer fails that way.
* **No-graph is the same estimator, not the lag-aware VAR class.** It is
  `core.model.fit` with every edge, not
  `scripts/baseline_lag_aware.LagAwareVar`. The earlier head-to-head's specific
  conservatism is not reproduced; the curve replaces that anecdote with the
  estimator-matched unrestricted case.
* **Validation is shared per action.** The 2,000-draw block is applied to each
  of the 31 actions, not independently to each of the 470 points. The
  per-point check is still 2,000 draws, and the block is fresh relative to the
  certificate, but the 184 false-cert checks are dependent. The per-action
  table is the sharper statement.
* **The twin is the plant.** Twin-fidelity error is out of scope; see
  `docs/twin-fidelity.md`.

## Reproduce

```powershell
.\.venv\Scripts\python.exe scripts\proposer_quality.py --workers 8
```

Defaults: `--seeds 21-30`, `--validation 2000`, JSON to
`docs/proposer-quality.json`, SVG to `docs/proposer-quality.svg`. The run takes
about 430 s on the shared 12-core machine with 8 workers (0.8 s graph recovery,
10.3 s certificate table, 66.2 s validation table, 352.2 s for the 470 points).
The JSON has every row: variant, draw, seed, edges, recall, precision, F1,
predicted and true Δrisk, error, p95 at valve 65 and hold, status, action, cost,
`p_upper`, `k_a`, `m`, validation `p_a`, false-certificate flag, and timings.

## README sentences (not applied)

> Across 47 proposer graphs x 10 fit traces at the demo state, the certified
> action's cost rises with the proposer's Δrisk error at valve 65 (Spearman
> 0.91; median cost with abstention counted as infinity: Rs 10, 15, 15, 25,
> 30, 47.5, then infinity), and the cheapest Rs 10 decision is available only
> while that error is below about 0.10. Every one of the 285 finite abstentions
> was an empty screen (`m = 0`): the certificate was never the thing that
> rejected a proposal, and 0 of 184 certified actions had a 2,000-draw
> validation exceedance above alpha. The curve has one named exception - an
> unrestricted no-graph fit at seed 21 is wrong by 0.398 in Δrisk yet still
> proposes valve 65, which the twin certifies at `p_upper` 2.010% and validation
> `p_a` 1.70% - so the proposer sets the price in the typical case, not in
> every case.

## Appendix - every point, every seed

Cells are the chosen action's cost in rupees; `A` is abstention, `x` is a
fit/search error. Rows are graph draws, columns fit seeds.

### Full recovered graph

| graph | 21 | 22 | 23 | 24 | 25 | 26 | 27 | 28 | 29 | 30 |
|---|---|---|---|---|---|---|---|---|---|---|
| full | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 |

### No graph

| graph | 21 | 22 | 23 | 24 | 25 | 26 | 27 | 28 | 29 | 30 |
|---|---|---|---|---|---|---|---|---|---|---|
| nograph | 10 | 10 | 25 | 10 | A | A | 20 | 10 | 10 | 15 |

(The seed-26 cell is the non-finite forecast: `search` returned `ABSTAIN`.)

### Edge-drop

| graph | 21 | 22 | 23 | 24 | 25 | 26 | 27 | 28 | 29 | 30 |
|---|---|---|---|---|---|---|---|---|---|---|
| drop10-d0 | 15 | 15 | 15 | 15 | 15 | 15 | 15 | 15 | 15 | 15 |
| drop10-d1 | 10 | 10 | 15 | 15 | 15 | 15 | 15 | 15 | 15 | 15 |
| drop10-d2 | A | A | A | A | A | A | A | A | A | A |
| drop10-d3 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 |
| drop10-d4 | 25 | 25 | 25 | 25 | 25 | 30 | 30 | 25 | 25 | 30 |
| drop20-d0 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 |
| drop20-d1 | A | A | A | A | A | A | A | A | A | A |
| drop20-d2 | 15 | 15 | 15 | 15 | 15 | 15 | 15 | 15 | 20 | 15 |
| drop20-d3 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 |
| drop20-d4 | 15 | 10 | 10 | 10 | 15 | 15 | 10 | 10 | 15 | 10 |
| drop30-d0 | A | A | A | A | A | A | A | A | A | A |
| drop30-d1 | A | A | A | A | A | A | A | A | A | A |
| drop30-d2 | A | A | A | A | A | A | A | A | A | A |
| drop30-d3 | 25 | 30 | 30 | 30 | 25 | 30 | 30 | 25 | 25 | 25 |
| drop30-d4 | 20 | 25 | 20 | 25 | 25 | 25 | 25 | 20 | 25 | 25 |
| drop40-d0 | A | A | A | A | A | A | A | A | A | A |
| drop40-d1 | A | A | A | A | A | A | A | A | A | A |
| drop40-d2 | A | A | A | A | A | A | A | A | A | A |
| drop40-d3 | A | A | A | A | A | A | A | A | A | A |
| drop40-d4 | A | A | A | A | A | A | A | A | A | A |
| drop50-d0 | A | A | A | A | A | A | A | A | A | A |
| drop50-d1 | A | A | A | A | A | A | A | A | A | A |
| drop50-d2 | A | A | A | A | A | A | A | A | A | A |
| drop50-d3 | 20 | 20 | 20 | 25 | 25 | 30 | 25 | 20 | 25 | 30 |
| drop50-d4 | A | A | A | A | A | A | A | A | A | A |
| drop60-d0 | A | A | A | A | A | A | A | A | A | A |
| drop60-d1 | A | A | A | A | A | A | A | A | A | A |
| drop60-d2 | 15 | 15 | 15 | 15 | 15 | 15 | 15 | 15 | 15 | 15 |
| drop60-d3 | A | A | A | A | A | A | A | A | A | A |
| drop60-d4 | A | A | A | A | A | A | A | A | A | A |
| drop70-d0 | A | A | A | A | A | A | A | A | A | A |
| drop70-d1 | A | A | A | A | A | A | A | A | A | A |
| drop70-d2 | A | A | A | A | A | A | A | A | A | A |
| drop70-d3 | A | A | A | A | A | A | A | A | A | A |
| drop70-d4 | A | A | A | A | A | A | A | A | A | A |
| drop80-d0 | A | A | A | A | A | A | A | A | A | A |
| drop80-d1 | A | A | A | A | A | A | A | A | A | A |
| drop80-d2 | A | A | A | A | A | A | A | A | A | A |
| drop80-d3 | A | A | A | A | A | A | A | A | A | A |
| drop80-d4 | A | A | A | A | A | A | A | A | A | A |

### Shuffled-lag

| graph | 21 | 22 | 23 | 24 | 25 | 26 | 27 | 28 | 29 | 30 |
|---|---|---|---|---|---|---|---|---|---|---|
| shuffle-d0 | 40 | 45 | 40 | A | 40 | A | A | 40 | A | 45 |
| shuffle-d1 | 25 | 30 | 30 | 35 | 30 | 35 | 35 | 30 | 35 | 30 |
| shuffle-d2 | 25 | 25 | 25 | 35 | 25 | 30 | 30 | 30 | 30 | 30 |
| shuffle-d3 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 |
| shuffle-d4 | 15 | 15 | 15 | 15 | 15 | 15 | 15 | 15 | 15 | 15 |
