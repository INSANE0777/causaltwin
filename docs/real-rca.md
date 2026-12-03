# Real-data RCA - attribution on causRCA fault runs

**Status:** complete, 3 Dec 2026. All 100 labelled fault runs scored; no blocked
step. Runtime is about 3 minutes on this machine.
**Script:** `scripts/real_rca.py`
**Data:** the same causRCA clone as `docs/tier2-causrca.md`, commit `d932ab7`
(2026-02-19), in `data/causrca/` (gitignored, not committed).

## Question

The synthetic plant scores 60/60 on the attribution step, but that is on faults
we generated and labelled ourselves. causRCA publishes a caused variable for
every fault run. Does the rule in `scripts/fault_rca.py` - per-channel mean
shift in pre-fault standard deviations, keep the channels above a z gate, reject
any with an anomalous ancestor, take the surviving root with the most anomalous
descendants - return that variable on real labelled data?

This is the last real-data experiment. It tests attribution with the expert
graph (the upper bound on the attribution step alone), with the graph our
PCMCI+ recovers (the full pipeline), and against a correlation-only baseline
(most anomalous channel, no graph).

## Labels, and how ambiguity was handled

The label is causRCA's `manipulatedVars` from `exp_*_description.json`. This is
the variable their own RCA evaluation scores: `eval/rca/rca_eval.py` sets
`ground_truth_vars = true_data["manipulatedVars"]`. It is not the diagnosis id,
and not the `variablesStates` block. `variablesStates` is a state description:
for probe it lists all four mutually exclusive position flags in every run, so
it cannot distinguish a cause from a state. Using it would inflate top-3 without
answering the question.

A run can label one, two or three variables:

| Subsystem | Runs | 1 label | 2 labels | 3 labels | Label instances | Not in scorable set | Below the gate |
|---|---:|---:|---:|---:|---:|---:|---:|
| Coolant | 25 | 0 | 19 | 6 | 56 | 0 | 0 |
| Hydraulic | 41 | 19 | 17 | 5 | 68 | 0 | 0 |
| Probe | 34 | 26 | 8 | 0 | 42 | 0 | 42 |
| **Total** | **100** | **45** | **44** | **11** | **166** | **0** | **42** |

Every labelled variable is present in the scorable set, so no run was dropped
for an absent cause. Multi-label runs are reported three ways: top-k hit if
**any** label is in the top k (the main table), MAP@k as causRCA computes it
(each true variable adds precision at its rank, divided by `min(len(true), k)`),
and a strict **all-labels-in-top-3** column. The single-label subset (45 runs)
is reported separately. That subset is probe-heavy (26 of 45), so it does not
flatter the rule.

## Protocol

* **Windows.** causRCA's 500 ms zero-order-hold grid, built with
  `tier2_causrca._resample`. The pre-fault window is the 60 s immediately before
  `cause_start_at`; the post window is at most 60 s ending at `diagnosis_at` and
  never starts before onset. `cause_start_at` and `diagnosis_at` come from
  `causes.json`. The 60 s choice covers the typical 40-100 s onset-to-diagnosis
  gaps; shorter gaps are truncated at onset. It was fixed before scoring, not
  tuned.
* **Anomaly score.** `|mean(post) - mean(pre)| / sd(pre)`, per channel. If the
  pre-fault channel is constant, any shift is `inf`; no shift is 0. The gate is
  `Z_MIN = 3.0` from `fault_rca`. The gate was not tuned.
* **Root rule.** The `fault_rca.graph_root` rule. On real data 68% of coolant
  and 98% of hydraulic channel-run scores saturate at `inf`, because most
  channels are binary flags that never move in the pre-window. Residual ties
  are broken by the number of anomalous descendants, then the earlier first
  change, then the channel name. This only resolves exact ties; it does not
  re-rank finite scores.
* **Top-3.** The same ordering truncated to three: gated roots by descendant
  mass, then the other gated channels, then the sub-gate channels by `|z|`.
  Top-1 is the rule's root, or nothing if it has no root. The tail lets top-3
  use all three slots, as causRCA's metric does. This is why top-3 is much less
  graph-specific than top-1.
* **Baseline tie-break.** The baseline ranks by `|z|` and breaks ties by the
  earlier first change, the same temporal tie-break the rule uses. This is the
  strongest neutral baseline: without it, every saturated alarm ties at `inf`
  and name order gives 0/66 top-1 on coolant/hydraulic. That variant is printed
  by the script and is not the headline.

## Graphs

| Subsystem | Expert edges | Normal-op PCMCI+ edges | All-data PCMCI+ edges |
|---|---:|---:|---:|
| Coolant | 11 | 0 | 4 |
| Hydraulic | 18 | 0 | 4 |
| Probe | 15 | 3 | 1 |

* **Expert** is `data/expert_graph/expert_graph.gml` restricted to the 17/17/11
  scorable variables. It differs from causRCA's per-subsystem coolant GML only
  by the two lubrication nodes and their one edge; no label touches them.
  Hydraulic and probe are identical.
* **Normal-op** is PCMCI+ on the ten `real_op` windows, majority-voted exactly
  as `tier2_causrca` does. This is the requested full pipeline. It is empty on
  coolant and hydraulic because the selected normal-operation windows contain
  only 3 and 1 varying channels after constant-channel removal; there is
  nothing for a conditional-independence test to condition on. A robustness
  check using the pre-onset segments of the fault runs (normal operation before
  injection) gives 1/0/0 edges, so this is not an artefact of the ten windows.
* **All-data** is PCMCI+ on the datasets `tier2_causrca` uses for its discovery
  row: digital-twin fault runs plus the ten normal windows, majority at
  causRCA's 0.6 threshold. It is the graph the transfer test actually scored,
  but it is **fault-contaminated**: the runs being attributed are also in its
  discovery set, as they are in causRCA's own CD evaluation. It is a diagnostic,
  not the leakage-free answer.

The all-data graph's directed edges:

- **Coolant:** `CLT_Level_lt_Min -> CLT_A_700310`,
  `HP_Pump_Ok -> HP_A_700304`, `LP_Pump_Ok -> LP_A_700301`,
  `LP_Pump_On -> HP_Pump_isOff`.
- **Hydraulic:** `Hyd_Filter_Ok -> Hyd_Pump_Ok`,
  `Hyd_Level_Ok -> Hyd_A_700205`, `Hyd_Pressure -> Hyd_A_700206`,
  `Hyd_Pump_isOff -> Hyd_A_700207`.
- **Probe:** `MPA_toWorkPos -> MPA_toInitPos`.

## Results

Top-1 is any-label hit at rank 1; top-3 is any-label hit in the first three;
MAP@3 is causRCA's average-precision metric; `all@3` requires every label of a
multi-label run to be in the top three.

| Subsystem | Method | n | top-1 | top-3 | MAP@3 | all@3 |
|---|---|---:|---:|---:|---:|---:|
| Coolant | expert | 25 | 1.000 | 1.000 | 0.993 | 1.000 |
| | discovered, normal-op | 25 | 0.840 | 1.000 | 0.580 | 0.320 |
| | discovered, all-data | 25 | 1.000 | 1.000 | 0.907 | 0.760 |
| | baseline | 25 | 0.840 | 1.000 | 0.580 | 0.320 |
| Hydraulic | expert | 41 | 1.000 | 1.000 | 0.943 | 0.878 |
| | discovered, normal-op | 41 | 0.659 | 0.976 | 0.638 | 0.610 |
| | discovered, all-data | 41 | 0.707 | 0.976 | 0.694 | 0.659 |
| | baseline | 41 | 0.659 | 0.976 | 0.638 | 0.610 |
| Probe | expert | 34 | 0.000 | 0.559 | 0.252 | 0.441 |
| | discovered, normal-op | 34 | 0.000 | 0.559 | 0.252 | 0.441 |
| | discovered, all-data | 34 | 0.000 | 0.559 | 0.252 | 0.441 |
| | baseline | 34 | 0.000 | 0.559 | 0.252 | 0.441 |
| **Pooled** | **expert** | **100** | **0.660** | **0.850** | **0.721** | **0.760** |
| | **discovered, normal-op** | **100** | **0.480** | **0.840** | **0.492** | **0.480** |
| | **discovered, all-data** | **100** | **0.540** | **0.840** | **0.597** | **0.610** |
| | **baseline** | **100** | **0.480** | **0.840** | **0.492** | **0.480** |

The headline is the `discovered, normal-op` row: on the requested protocol the
full pipeline **matches the correlation-only baseline on every metric in all
three subsystems**. PCMCI+ on normal-operation data recovered no usable edges,
so the graph contributes nothing. The expert graph shows the attribution rule
can work - 66% top-1, 85% top-3 - but that is the upper bound, not the pipeline.

The all-data graph recovers 4/4/1 edges. It adds 16 points on coolant (where it
contains the three label-to-alarm edges the rule needs) and 4.8 points on
hydraulic, for +6 points pooled over baseline. It is still 12 points below the
expert graph, and it is fault-contaminated. The 12 hydraulic failures track the
missing label-to-descendant edges: `Hyd_Temp_lt_70 -> Hyd_A_700203` (6 runs),
`Hyd_Pump_Ok -> Hyd_A_700208` (4), and `Hyd_Pressure -> Hyd_Valve_P_Up` /
`Hyd_Pressure -> Hyd_A_700202` (2). Where discovery finds the descendant edge,
the rule rejects the descendant and returns the label; where it does not, the
descendant is a root and wins.

The single-label subset (45 runs, 26 of them probe) is harsher:

| Method | n | top-1 | top-3 | MAP@3 |
|---|---:|---:|---:|---:|
| expert | 45 | 0.422 | 0.733 | 0.578 |
| discovered, normal-op | 45 | 0.244 | 0.711 | 0.470 |
| discovered, all-data | 45 | 0.289 | 0.711 | 0.493 |
| baseline | 45 | 0.244 | 0.711 | 0.470 |

On hydraulic's 19 single-label runs the expert graph is 19/19 and the all-data
graph is 13/19; on probe's 26 single-label runs every method is 0/26. The
single-label table is low because it is dominated by the probe failure, not
because multi-label scoring hides a win.

## Published comparison

The comparable column is MAP@3; causRCA's "AVG@3" is MAP@3, not hit@3. The runs,
the labels (`manipulatedVars`) and the metric are the same 100 runs used in
`eval/rca/rca_eval.py`. For the expert row the graph is the same up to the two
lubrication nodes, but their predictor ranks only the active alarms and their
direct graph parents at diagnosis, while ours ranks the full 17/17/11 scorable
set. The candidate sets therefore differ, and the comparison is indicative, not
exact. The attribution rule is different: ours is mean-shift plus ancestor
rejection, theirs is causal-prioritized time recency over active alarms. The
PCMCI row also changes the discovery algorithm, so it is a pipeline-level
comparison, not a controlled ablation.

| Pipeline | Coolant | Hydraulic | Probe | Pooled (run-weighted) | Macro |
|---|---:|---:|---:|---:|---:|
| ours, expert graph | 0.993 | 0.943 | 0.252 | **0.721** | 0.729 |
| causRCA TRUE-GRAPH | 1.000 | 0.744 | 0.583 | **0.753** | 0.776 |
| ours, all-data PCMCI+ graph | 0.907 | 0.694 | 0.252 | 0.597 | 0.618 |
| ours, normal-op PCMCI+ graph | 0.580 | 0.638 | 0.252 | 0.492 | 0.490 |
| causRCA PCMCI | 0.559 | 0.375 | 0.206 | 0.363 | 0.380 |

Our expert-graph rule is within 3 points of causRCA's true-graph rule on the
run-weighted pooled metric (0.721 vs 0.753), but the per-subsystem pattern is
the opposite: we are 20 points better on hydraulic and 33 points worse on
probe. The pooled number is comparable; the attribution behaviour is not. Our
full pipeline is better than their published PCMCI pipeline on this metric
(0.492 vs 0.363 even with an empty normal-op graph; 0.597 with the all-data
graph), but their PCMCI graph and our PCMCI+ graph are different algorithms and
their rule is different, so this is not evidence that our discovery is better.

## Worst subsystem: probe

Probe is the worst subsystem: 0/34 top-1 for every method. The confusion matrix
for the expert graph (the other three methods give the same probe metrics) is:

| True caused set (runs) | predicts `MPA_A_701124` | predicts `MPA_A_701125` |
|---|---:|---:|
| `MPA_InitPos` (14) | 8 | 6 |
| `MPA_InitPos`, `MPA_WorkPos` (8) | 8 | 0 |
| `MPA_WorkPos` (12) | 6 | 6 |

Every top-1 prediction is an analog position sensor, never a labelled position
state. The mechanism is visible in the graph: `MPA_A_701124` is a child of
`MPA_InitPos` and `MPA_WorkPos`. All 42 probe label instances are below the
gate, so the sensor has **no observed anomalous ancestor** and the rule treats
it as a root. A descendant whose true parent is merely sub-threshold is
indistinguishable from a source. The expert graph cannot fix a blind score.

The probe fault is not a single mechanism. In `exp_1` and `exp_2_3` the
position flag has already returned to its pre-fault state by diagnosis; in
`exp_4`-`exp_7` it stays faulted, but the pre-window already spends roughly
30-70% of its time in that state. A 0.2-0.5 occupancy shift on a binary channel
is at most about 1 pre-fault standard deviation, because the pre-fault SD of a
Bernoulli flag is near 0.5; the 3 SD gate is calibrated for analog mean shifts
and never fires. This is the central transfer failure: the score is blind to
binary state occupancy, not only to transients.

## Score sensitivity

The specified mean-shift score cannot see the probe faults: the pre-fault SD of
a binary flag is near 0.5, so a 0.2-0.5 occupancy change is at most about 1 SD,
below the 3 SD gate. To separate a score failure from a graph failure, a
post-hoc check scores binary channels by a two-proportion z of state occupancy
over the episode (onset to diagnosis) and continuous channels by the same mean
shift. It is not the specified protocol.

| Subsystem | expert top-1/top-3 | normal-op top-1/top-3 | all-data top-1/top-3 | baseline top-1/top-3 |
|---|---:|---:|---:|---:|
| Coolant | 1.000 / 1.000 | 0.600 / 1.000 | 1.000 / 1.000 | 0.600 / 1.000 |
| Hydraulic | 1.000 / 1.000 | 0.829 / 0.976 | 0.805 / 0.976 | 0.829 / 0.976 |
| Probe | 0.412 / 0.706 | 0.118 / 0.765 | 0.059 / 0.794 | 0.088 / 0.794 |
| **Pooled** | **0.800 / 0.900** | **0.530 / 0.910** | **0.600 / 0.920** | **0.520 / 0.920** |

With a score that sees transient faults, the expert graph reaches 41% top-1 on
probe instead of 0, but it still reaches only 70.6% top-3, and the full
pipeline's graph is **below the baseline** on probe (5.9% vs 8.8% top-1) and on
hydraulic (80.5% vs 82.9%). The graph's pooled +8 points over baseline is
driven entirely by coolant. Even with a better score, the discovered graphs do
not reliably beat correlation-only; the expert graph does (80% vs 52% top-1).
This confirms the negative result rather than rescuing it.

## What transfers to real machinery, and what does not

The ancestor-rejection step transfers when three conditions hold together: the
faulted variable is a persistent binary flag that crosses its pre-fault value;
its descendants are alarms or status flags; and the graph contains the
label-to-descendant edges. On coolant and hydraulic the expert graph then
returns a labelled variable in every run (100% top-1), and the all-data PCMCI+
graph keeps 100%/70.7%, losing runs where it missed
`Hyd_Temp_lt_70 -> Hyd_A_700203`, `Hyd_Pump_Ok -> Hyd_A_700208`, or
`Hyd_Pressure -> Hyd_Valve_P_Up` / `Hyd_A_700202`. In that regime the graph does
real work: it resolves the `inf` tie that leaves a correlation-only baseline at
84%/66%. What does not transfer is everything
else. A mean-shift score in pre-fault SDs is calibrated for analog shifts; on a
binary flag the pre-fault SD is near 0.5, so even a large occupancy change is
only about 1 SD and the 3 SD gate never fires. In two probe experiments the
flag has already returned by diagnosis; in the rest it stays faulted but the
pre-window already oscillates between the two states. All 42 probe labels are
below the gate, so the rule attributes to the analog sensor child because its
true parent is sub-threshold. Even when an occupancy score sees the probe
fault, the expert graph prefers the valve or transition ancestor over the
labelled position state (41% top-1), because causRCA labels the manipulated
state while our rule answers "which source best explains the anomaly" - a real
definition mismatch, not just a threshold. And the full pipeline's normal-operation graph
is empty on coolant and hydraulic: these are mostly binary, mostly constant
channels, so normal operation has almost no excitation for causal discovery.
On the requested protocol the full pipeline is therefore the baseline (48%
top-1, 0.492 MAP@3), 18 points below the expert graph on top-1 and only +1
point on top-3. The attribution rule is not the binding constraint on this
dataset; discovery is, and the score is a close second.

## Limitations

- The 100 fault runs are 19 experiment-level label sets repeated across runs;
  the effective number of distinct causes is much smaller than 100. Confidence
  intervals over runs understate the uncertainty over causes.
- The 60 s window and the `inf` tie-break are protocol choices, not tuned
  results. The hydraulic result is 98% saturated, so its top-1 number is mostly
  a statement about ancestry resolving ties, not about ranking magnitudes.
- The normal-operation graph uses causRCA's ten highest-variation windows.
  Using all 170 would add mostly constant windows, not excitation; it would not
  give PCMCI+ more to test.
- The all-data graph is fault-contaminated and cannot be read as a leakage-free
  full pipeline.
- The expert graph is a static DAG of machine logic; the fault labels are the
  manipulated variables, which are not always the graph source. The probe
  mismatch is the clearest case.

## Reproduce

```powershell
.\.venv\Scripts\python.exe scripts/real_rca.py data/causrca
.\.venv\Scripts\python.exe scripts/real_rca.py data/causrca --preonset
.\.venv\Scripts\python.exe scripts/real_rca.py data/causrca --json $env:TEMP\real-rca.json
```
