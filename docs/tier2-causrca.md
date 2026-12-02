# Tier 2 — transfer to causRCA

**Status:** complete, 2 Dec 2026. No blocked step.
**Script:** `scripts/tier2_causrca.py`
**Data:** shallow clone of `https://github.com/causalgraph/causRCA` at commit
`d932ab7` (2026-02-19), in `data/causrca/` (gitignored, not committed).
The Zenodo archive (`10.5281/zenodo.15876410`) was not needed.

## Question

The synthetic plant scores 16 of 16 observable edges with the correct
direction, precision 1.00, recall 1.00, SHD 0 directed. Does that harness
transfer to a real industrial dataset with an expert-derived graph?

## Dataset and selection

causRCA is a vertical lathe: 92 nodes, 104 expert edges, 170 normal-operation
recordings and 100 labelled fault runs from a hardware-in-the-loop twin. The
expert graph is a static DAG of machine logic (an alarm fires when its input
goes false; a pump is switched off when a level is low). It is not a lagged
graph.

We use the three subsystem configurations in `eval/cd/cd_eval.py`, the ones the
repository maps to paper Table 3. Selection is causRCA's own: all digital-twin
runs covering at least a third of the node list, plus the ten normal-operation
files with the highest `nodes_present × value_change_rate` score, with rows
pruned to the node list.

| Subsystem | Selected nodes | Scorable vars | Varying channels per run | T per run | Dig-twin runs | Real-op runs |
|---|---:|---:|---:|---:|---:|---:|
| Coolant | 21 | 17 | 3–9 (median 7) | 301–1180 (median 512) | 25 | 10 |
| Hydraulic | 17 | 17 | 1–10 (median 6) | 250–1200 (median 371) | 39 | 10 |
| Probe | 11 | 11 | 9–10 (median 10) | 211–1007 (median 372) | 34 | 10 |

`T` is after causRCA's 500 ms zero-order-hold resampling. The digital-twin
files contain only the channels of their own subsystem (coolant runs carry 7
of the 21 selected nodes); the normal-operation files supply the rest. Four
coolant nodes named in the config (`F_A_700311`, `F_Transport_Ok`,
`CLT_A_700309`, `CLT_Level_gt_Max`) occur in neither the data nor the expert
graph, so no prediction about them is scorable. That leaves 17 coolant
variables and 11 truth edges.

**Why the subsystem subset:** the paper's published benchmark is per subsystem,
and the full graph is 92 variables over 110 recordings. Running the full graph
would not be comparable to any published row and is not needed to answer the
transfer question. All three subsystems take 77.5 s together (162.5 s on the
first cold run), including both methods, so nothing was skipped for cost.

## Protocol

**Preprocessing.** causRCA's `discretize.py` uses `time_step_ms=500` and
`reindex(method="pad")`: each channel holds its last published value until the
next change. Their file cannot run on pandas 3 (it assigns floats into a string
column), so the script reimplements the same grid. This matters: reindexing
without `method="pad"` drops every change timestamp that is off the 0.5 s grid,
and the channels become constant.

**Our method.** PCMCI+ through `core.discover.run`: ParCorr, `tau_min=0`,
`tau_max=2`, `pc_alpha=0.05`. Constant channels are dropped because a partial
correlation with a zero-variance channel is undefined. This is the same
configuration used on the plant.

**Their method (replication only).** causRCA's `PCMCIModel`: PCMCI (not
PCMCI+), ParCorr, `tau_max=1`, `alpha=0.01`; every lag's p-value is collapsed
by taking the minimum over lags and thresholding at alpha. Constants are kept,
as in their code. Parameters and the 0.6 vote threshold are parsed from
`eval/cd/cd_eval.py`, not restated.

**Aggregation.** Per-dataset graphs are combined by majority voting, as in
their `CausalGraphLearner`: an edge is kept when it appears in at least 60% of
the datasets containing both endpoints. Denominator differences are stated
below.

**Metric convention.**

- *Skeleton* — direction ignored. A link at any lag counts once; a learned
  contemporaneous pair counts once even when both orientations are present.
- *Directed* — a tigramite `-->` link at any lag. `o->`/`x->` are skeleton
  claims even at a positive lag, matching `core/discover.py`'s rule that only
  `-->` is a directed claim. No lagged `o->`/`x->` appeared in these runs, so
  the choice does not move the numbers.
- `SHD_directed` = |predicted directed XOR truth directed|.
- `SHD_skeleton` = |predicted skeleton XOR truth skeleton|.

A prediction involving a variable absent from the expert graph is unscorable
and is dropped from both sides; it is not counted as a false positive.

## Results

`dir_n` and `skel_n` are the number of predicted edges. `rev` is the number of
directed predictions whose reverse is a truth edge. F1 is the harmonic mean of
the stated precision and recall.

| Subsystem | Method | dir_n | dir_P | dir_R | dir_F1 | SHD_d | skel_n | skel_P | skel_R | skel_F1 | SHD_s |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Coolant (11 truth edges) | ours PCMCI+ | 4 | 1.000 | 0.364 | **0.533** | 7 | 13 | 0.462 | 0.545 | **0.500** | 12 |
| | replicate PCMCI | 20 | 0.200 | 0.364 | 0.258 | 23 | 11 | 0.364 | 0.364 | 0.364 | 14 |
| Hydraulic (18) | ours PCMCI+ | 4 | 0.500 | 0.111 | **0.182** | 18 | 8 | 0.625 | 0.278 | **0.385** | 16 |
| | replicate PCMCI | 58 | 0.103 | 0.333 | 0.158 | 64 | 36 | 0.250 | 0.500 | 0.333 | 36 |
| Probe (15) | ours PCMCI+ | 1 | 0.000 | 0.000 | **0.000** | 16 | 4 | 0.750 | 0.200 | **0.316** | 13 |
| | replicate PCMCI | 54 | 0.185 | 0.667 | 0.290 | 49 | 33 | 0.303 | 0.667 | 0.417 | 28 |

Pooled over the 44 expert edges:

| Method | directed TP / predicted / truth | dir_P | dir_R | dir_F1 | skeleton TP / predicted | skel_P | skel_R | skel_F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ours PCMCI+ | 6 / 9 / 44 | 0.667 | 0.136 | 0.226 | 14 / 25 | 0.560 | 0.318 | 0.406 |
| replicate PCMCI | 20 / 132 / 44 | 0.152 | 0.455 | 0.227 | 23 / 80 | 0.288 | 0.523 | 0.371 |

The directed edges our method recovers:

- **Coolant:** `CLT_Level_lt_Min -> CLT_A_700310`,
  `HP_Pump_Ok -> HP_A_700304`, `LP_Pump_Ok -> LP_A_700301`,
  `LP_Pump_On -> HP_Pump_isOff`.
- **Hydraulic:** `Hyd_Filter_Ok -> Hyd_Pump_Ok`,
  `Hyd_Level_Ok -> Hyd_A_700205`.
- **Probe:** none; the single directed prediction is wrong and reversed.

## Their published number vs ours

The repository's README maps `eval/cd/results/evaluation_results.csv` to paper
Table 3. That table has one PCMCI row (`pcmci_default`), implemented with
`run_pcmci`, not `run_pcmciplus`. **There is no published PCMCI+ number to
replicate.** We therefore did two separate things: replicated their published
PCMCI row, then ran PCMCI+ under our own hyperparameters.

The replication is exact on every directed number:

| Subsystem | Published F1 | Ours (replicate) F1 | Published P / R | Ours P / R | Published nnz | Ours nnz |
|---|---:|---:|---:|---:|---:|---:|
| Coolant | 0.2581 | 0.2581 | 0.200 / 0.364 | 0.200 / 0.364 | 20 | 20 |
| Hydraulic | 0.1579 | 0.1579 | 0.103 / 0.333 | 0.103 / 0.333 | 58 | 58 |
| Probe | 0.2899 | 0.2899 | 0.185 / 0.667 | 0.185 / 0.667 | 54 | 54 |

This validates the preprocessing, selection, majority vote, and directed
scoring against their independent implementation. The residual differences are
method behaviour, not a harness bug.

**Their `shd` is direction-ignoring.** For coolant their own numbers imply
TP = 4, predicted = 20, truth = 11, so the directed SHD is
(20−4) + (11−4) = 23. They report 14. That is exactly the skeleton SHD in the
table above: predicted skeleton 11, truth 11, skeleton TP 4, so
(11−4) + (11−4) = 14. Hydraulic (reported 37, skeleton 36) and probe (reported
27, skeleton 28) are within one edge of the same convention; the one-edge gaps
are consistent with a NaN truth row in their truth-matrix reindexing, not with
a directed SHD (which would be 64 and 49). Their table therefore mixes a
directed F1 with a direction-ignoring SHD. We report both SHDs and do not
compare our directed SHD to their `shd`.

On the same selection and truth, PCMCI+ and their PCMCI land at almost the same
average: macro directed F1 0.238 vs 0.235 (pooled 0.226 vs 0.227). The
trade-off is different. Our method is precise and silent (precision 0.667,
recall 0.136); theirs is noisy and finds more (precision 0.152, recall 0.455).
On coolant and hydraulic ours has the higher directed F1; on probe it collapses
to zero.

The difference is not only the algorithm. Their PCMCI pools p-values across
lags with `min` and no multiple-testing correction, which inflates the edge
count (132 directed predictions for 44 truth edges). Our PCMCI+ uses a 5%
test and `tau_max=2`; it makes 9 directed predictions. A like-for-like
PCMCI+ run at their `tau_max=1, alpha=0.01` was not part of this protocol.

## What did not transfer

Directed recovery did not transfer: 6 of 44 expert edges came back with the
correct direction (pooled F1 0.226), against 16 of 16 on the synthetic plant,
and on the probe subsystem the one directed edge found was wrong. Skeleton
recovery transferred only partially (14 of 44, pooled F1 0.406) because most
expert edges are instantaneous binary control logic — an alarm fires on the
same timestamp as its cause, a pump is switched off in the same scan — which a
lag-based test can only leave unoriented. The fault runs are also
non-stationary (the fault is injected mid-run), the channels are binary rather
than linear-Gaussian, and a run carries only 3–10 varying channels, so
ParCorr's conditional-independence test is misspecified in three ways at once.
The one genuinely lagged coolant edge, `LP_Pump_On -> HP_Pump_isOff`, is
recovered; probe, which is almost entirely instantaneous, is not.

## Why this is not a tuning result

We did not tune on causRCA. The PCMCI+ hyperparameters are the plant's
(`tau_max=2`, `pc_alpha=0.05`, ParCorr), fixed before the run. The replication
row uses causRCA's own parameters, parsed from their config. The only
deliberate protocol differences are:

- **Constant channels.** We drop them per run; their PCMCI keeps them. A
  constant channel has no defined partial correlation. This makes our vote
  denominator the runs where an edge is testable; their denominator includes
  runs where a channel exists but never varies and therefore votes "no edge".
- **Direction at lag 0.** We do not turn an unoriented contemporaneous
  `o-o`/`x-x` into a directed claim. Their PCMCI thresholds a symmetric
  contemporaneous p-value and can emit both directions. This is why our
  precision is higher and our recall lower.
- **SHD convention.** We report the directed and skeleton SHD separately;
  their single `shd` column is direction-ignoring.

## Limitations

- The expert graph is a static DAG; PCMCI+ is a lagged time-series method.
  The comparison is a convention mismatch at the level of the graph, not only
  a method comparison. A method that outputs only lagged edges cannot recover
  a contemporaneous DAG's directions without additional assumptions.
- The 500 ms grid is finer than the published-change timestamps. Two events
  that the CNC publishes in the same scan land in the same sample; no method
  can order them from these data.
- The fault runs are non-stationary and short after resampling (211–1200
  samples, often with fewer than ten changes per channel). The effective
  sample size is much smaller than T.
- The digital-twin and real-operation files have different node coverage.
  Majority voting over heterogeneous node sets is inherited from causRCA and
  is part of why the denominator differs per edge.
- The paper's table reports PCMCI, not PCMCI+. Our PCMCI+ row is a new
  measurement, not a reproduction of a published PCMCI+ number.

## Reproduce

```bash
.\.venv\Scripts\python.exe scripts\tier2_causrca.py data/causrca
# or one subsystem:
.\.venv\Scripts\python.exe scripts\tier2_causrca.py data/causrca --subsystem coolant
```

Expected runtime on this machine: 77.5 s warm (162.5 s cold) for all three
subsystems, 128 datasets × 2 methods. The script prints the table above, the published row,
and the directed true positives. It requires `data/causrca/` to be a clone of
the repository with `data/` populated; the data are not committed.

## Code changed

- `core/discover.py`: optional `variables=` on `run`/`_series` and optional
  `unobservable=` / `confounded_truth=` on `score`. Defaults preserve every
  existing plant call.
- `tests/test_discover.py`: four tests for the explicit-variable path, the
  missing-variable error, the supplied-truth strip set, and the supplied
  confounded pair.
- `scripts/tier2_causrca.py`, this document, and the README section.
