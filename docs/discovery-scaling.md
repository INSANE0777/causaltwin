# Discovery scaling: 12 to 96 variables on a known lagged DAG

Status: **measured**, 2026-12-05, base revision `9f92a71`. The rubric's
scalability line currently rests on "12 variables". This sweep measures how
the shipped discovery step behaves as the variable count grows, without
touching `sim/plant.py` (the answer key for every published plant number).

Raw results: `docs/discovery-scaling.json`. Chart:
`docs/discovery-scaling.svg`. Generator and sweep:
`scripts/discovery_scaling.py`.

## Setup

`sim/plant.py` is not a scalable benchmark: its 18 declared edges are the
answer key, and widening it would invalidate the published scores. Instead the
sweep generates a linear-Gaussian VAR with a known DAG -- the same estimator
family the plant belongs to -- at N in {12, 24, 48, 96}, with three seeds
(11, 22, 33) per width.

- **Graph.** Random DAG over the N variables, expected in-degree 1.5. Pairs
  are drawn only in a random topological order, with probability
  `3/(N-1)`, so `E[edges] = 1.5 N`. Each edge gets lag 1 (75%) or lag 2 (25%)
  and a coefficient of sign `+/-` with magnitude `U(0.4, 0.8)`. Every edge is
  lagged, as in the plant, so direction is identifiable.
- **Trace.** `T = 3000`, 500 burn-in rows, unit-variance Gaussian
  innovations. There are no AR self-loops: a self-loop is autocorrelation,
  not a ground-truth edge in `core.discover`'s scorer either. With every edge
  lagged and the variable graph acyclic, the space-time graph is acyclic and
  the VAR companion is nilpotent; the computed spectral radius is `0.000` on
  every draw, below the required 0.9. In other words, stability is structural
  here, not a tuned coefficient scale.
- **Discovery.** The shipped `core.discover.run(rows, variables=names)`
  unchanged: `PCMCI+`, `ParCorr`, `tau_min = 0`, `tau_max = 2`,
  `pc_alpha = 0.05`. The scorer is the shipped
  `core.discover.score(found, truth, unobservable=set(),
  confounded_truth=set())`. No tigramite call is reimplemented.
- **Timing.** Only the `run` call is timed. Generation, row building and
  scoring are outside the timer. BLAS is pinned to one thread
  (`OMP_NUM_THREADS=1`), so these are single-core latencies; threading can
  reduce the constant, not the exponent. Each call runs in a spawned child
  and is killed at 300 s; a killed row's time is the parent's elapsed wall
  clock and includes about a second of process startup.
- **Metrics.** `precision` and `recall` are the directed scores
  (`precision`, `recall_directed`). `SHD` is directed SHD. The shipped
  scorer's skeleton-inclusive `recall` was also 1.000 at every completed
  width; the JSON records both.

**API reuse.** `core.discover` was reusable as-is. The module docstring
states that `variables=` overrides the plant-specific strip and that
`score(..., unobservable=..., confounded_truth=...)` scores an external
graph, so no fallback to a direct tigramite `PCMCI` call was needed and the
numbers describe the shipped code path.

**Limitation.** The synthetic systems are random and uncalibrated, and they
omit the plant's AR drivers. Absolute scores at N = 12 are therefore not
comparable to the plant's gate trace, which scores precision 1.000 on its
calibrated 12-variable graph. The evidence here is the *trend* with N, not
the height of any single point.

The generator, seeds, 0.80 gate and timeout were fixed before the reported
sweep and were not retuned against the scores.

## Results

Medians, with [min-max] where the value varies, over three seeds. `edges` is
the number of true lagged edges in the generated graph.

| N | edges | seconds | precision | recall | SHD |
|---:|---:|---:|---:|---:|---:|
| 12 | 19 [14-22] | 0.84 [0.73-0.88] | 0.792 [0.700-0.846] | 1.000 | 5 [4-6] |
| 24 | 38 [38-47] | 11.10 [10.32-12.61] | 0.731 [0.613-0.770] | 1.000 | 14 [14-24] |
| 48 | 84 [74-85] | 92.34 [72.14-103.70] | 0.570 [0.503-0.618] | 1.000 | 64 [52-73] |
| 96 | 144 [134-156] | 301.6 [301.3-301.7] (killed) | not measured | not measured | not measured |

N = 96 is censored, not dropped: its graph statistics and kill time are
reported, but no accuracy score exists. Per-seed rows are in the JSON. A
pilot with a 600 s cap also failed to finish two N = 96 calls, so the 300 s
cap is not the only reason the row is censored.

## Where it breaks

Using the same 0.80 precision/recall gate as the relaxation ladder:

- **Precision breaks first, and early.** The median is already 0.792 at
  N = 12 (1 of 3 seeds reaches 0.80), 0.731 at N = 24 (0 of 3), and 0.570 at
  N = 48 (0 of 3). The first width where no seed is usable is **N = 24**;
  N = 12 is borderline rather than comfortable. The trend is monotone.
- **Recall never breaks in the measured range.** It is 1.000 at 12, 24 and
  48. This is not a success of orientation: the method finds every true edge
  and also adds many false ones. At N = 48 it returns 136-149 directed edges
  against 74-85 true edges, for precision 0.57 and SHD 52-73.
- **Wall time crosses 30 s at N = 48** (72-104 s). N = 24 is 10-13 s and
  stays under the budget. N = 96 was killed at 301.3-301.7 s (3/3); it did
  not finish in 5 min.
- **No width passes the combined P >= 0.80 and R >= 0.80 gate on its
  median.** N = 12 passes on one seed; N >= 24 passes on none.

So: a 30 s budget supports at most N = 24; a 5 min budget reaches N = 48, but
only at precision 0.57; N = 96 is outside a 5 min budget and unmeasured.

## Scaling observation

Measured wall time grows as **`t = c * N^3.39`** (least-squares fit on the
three completed widths, `R^2 = 0.997` on log-log axes). A 4x width increase
costs 110x time (0.84 s to 92.3 s). This is between cubic and quartic, not
quadratic:

| step | time ratio | local exponent |
|---|---:|---:|
| 12 -> 24 | 13.2x | 3.72 |
| 24 -> 48 | 8.3x | 3.06 |

The exponent is descriptive, not a law: three points fit two parameters, and
the local exponent drifts from 3.7 to 3.1. The fit predicts about 17 min for
N = 96, consistent with that row being censored at 300 s. It is not used to
invent an N = 96 score.

## What this means for a real plant with hundreds of tags

Extrapolating the same fit (order of magnitude only): N = 300 is about
**14 hours per discovery call**, and N = 500 about **78 hours**, single-core.
Even a large constant-factor speedup from threading does not change the
verdict, and precision is already 0.57 at N = 48, so a wider graph is both
slower and less trustworthy. Whole-plant PCMCI+ is not a feasible online step.

The "12 variables" line is defensible for time (sub-second) and recall
(1.000), but not as a claim of comfortable accuracy: on a random graph the
median precision at 12 is 0.792, only 0.008 below the gate, with one of three
seeds passing. The plant's precision 1.000 comes from a calibrated, sparse,
verified graph, not from the method being easy at 12 variables in general.

What would have to change:

1. **Discover per domain group, then a coarse graph.** Partition tags into
   subsystems of at most 12-24 (thermal, hydraulic, electrical, ...), run
   discovery inside each, and test only a shortlist of cross-group candidate
   edges. This keeps N where precision is measurable and wall time is seconds.
   The answer key becomes group-level, which is a modelling decision, not a
   free lunch.
2. **Reduce dimensions before the CI tests.** Select or aggregate tags
   (physics-based aggregates, PCA/latent factors) down to a small set. Score
   at the aggregate level, because aggregation changes the estimand; do not
   score aggregate discovery against tag-level truth.
3. **Constrain the search.** `ParCorr` is already the cheapest standard CI
   test. Capping the conditioning-set size, using `tau_max = 1` where the
   transport delay allows, and parallelising over targets buy constants, not
   the exponent. They make N = 48 tolerable; they do not make N = 96 cheap.
4. **Put a wall-clock budget in CI.** A three-seed gate at N = 12 costs about
   2.5 s; at N = 24 about 33 s; at N = 48 about 4.6 min. Gate at 12 or 24 and
   assert both the score floor and the wall-clock budget, so a future change
   that worsens the exponent fails visibly instead of silently making the
   suite slow.
5. If whole-plant discovery is still required, run it offline as a candidate
   generator and prune the output with held-out conditional-independence
   tests or intervention data before publishing a graph. Report precision
   after pruning, not the raw PCMCI+ output.

## Reproduce

Base revision `9f92a71`, Windows, Python 3.12.16, numpy 2.5.5,
tigramite 5.2.10.1.

```
.venv\Scripts\python.exe scripts\discovery_scaling.py
```

The script writes `docs/discovery-scaling.json` and
`docs/discovery-scaling.svg`. It takes about 20 min when N = 96 hits the
300 s cap on every seed.
