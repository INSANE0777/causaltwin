# Real-data RCA - attribution on causRCA fault runs

**Status:** complete, 3 Dec 2026. All 100 labelled fault runs scored; no blocked
step. Runtime is about 3 minutes on this machine.
**Script:** `scripts/real_rca.py` (`--score type-aware` is the specified
protocol; `mean-shift` is the earlier one and still reproduces 0.721).
**Data:** the same causRCA clone as `docs/tier2-causrca.md`, commit `d932ab7`
(2026-02-19), in `data/causrca/` (gitignored, not committed).

**Headline.** The earlier mean-shift score is blind to flags: a 0.2-0.5
occupancy change on a Bernoulli channel is about one pre-fault standard
deviation, so the 3 sd gate never fires and all 42 probe label instances were
sub-threshold. The type-aware score fixes the statistic rather than the
threshold: flags are scored by an exact two-proportion test of occupancy,
converted to the equivalent normal z, and gated at the same nominal level as
the continuous mean shift. With the expert graph, pooled MAP@3 goes from
**0.721 to 0.762** against causRCA's published **0.753**; probe goes from
**0.252 to 0.485**, coolant pays 11 points because a few brief label blips are
correctly no longer significant, and the discovered-graph rows improve too
(normal-op 0.492 to 0.544, all-data 0.597 to 0.598).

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
(most anomalous channel, no graph). The first run used the mean shift and
scored 0.721 pooled; the `type-aware` score in the Protocol section is the fix
for the flag blindness it exposed, and the Results are that score.

## Labels, and how ambiguity was handled

The label is causRCA's `manipulatedVars` from `exp_*_description.json`. This is
the variable their own RCA evaluation scores: `eval/rca/rca_eval.py` sets
`ground_truth_vars = true_data["manipulatedVars"]`. It is not the diagnosis id,
and not the `variablesStates` block. `variablesStates` is a state description:
for probe it lists all four mutually exclusive position flags in every run, so
it cannot distinguish a cause from a state. Using it would inflate top-3 without
answering the question.

A run can label one, two or three variables:

| Subsystem | Runs | 1 label | 2 labels | 3 labels | Label instances | Not in scorable set | Below gate (mean-shift) |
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
* **Anomaly score, type-aware (specified protocol).** Each channel is
  classified from its own pre-fault window. More than two distinct values is
  continuous and keeps the mean-shift statistic
  `|mean(post) - mean(pre)| / sd(pre)`. At most two distinct values is a flag:
  the occupancy of its non-normal level (the pre-fault mode) is compared
  between the same two windows by Fisher's exact two-proportion test, and the
  two-sided p becomes the equivalent normal z, `norm.isf(p/2)`. Both scores
  are then evidence on one probability scale. A flag that is constant in the
  pre-window earns a finite score when it moves, instead of `inf`.
* **Gate, stated once.** `ALPHA = 2 * norm.sf(3.0) = 0.0027` two-sided - the
  nominal level that `Z_MIN = 3.0` already encodes. It is applied to all three
  subsystems. There is no per-subsystem threshold and nothing was selected on
  probe's accuracy. The conversion is exact (Fisher's p); there is no normal
  approximation of the two-proportion test.
* **Mean-shift mode.** `--score mean-shift` (the default) keeps the earlier
  protocol: `|mean(post) - mean(pre)| / sd(pre)` for every channel, with `inf`
  when the pre-window is constant and the mean moves.
* **Root rule.** The `fault_rca.graph_root` rule. In mean-shift mode 68% of
  coolant and 98% of hydraulic channel-run scores saturate at `inf`, because
  most channels are flags that never move in the pre-window; the type-aware
  score has no `inf` scores and breaks those ties on finite exact evidence.
  Residual ties are broken by the number of anomalous descendants, then the
  earlier first change, then the channel name. This only resolves exact ties;
  it does not re-rank finite scores.
* **Top-3.** The same ordering truncated to three: gated roots by descendant
  mass, then the other gated channels, then the sub-gate channels by `|z|`.
  Top-1 is the rule's root, or nothing if it has no root. The tail lets top-3
  use all three slots, as causRCA's metric does. This is why top-3 is much less
  graph-specific than top-1.
* **Baseline tie-break.** The baseline ranks by `|z|` and breaks ties by the
  earlier first change, the same temporal tie-break the rule uses. This is the
  strongest neutral baseline: in mean-shift mode, without it every saturated
  alarm ties at `inf` and name order gives 0/66 top-1 on coolant/hydraulic
  (0.760/0.756 in type-aware mode, where ties are finite). That variant is
  printed by the script and is not the headline.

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
multi-label run to be in the top three. All rows are the same 100 runs and
labels; `b -> a` is mean-shift (before) to type-aware (after).

| Graph | Subsystem | top-1 b -> a | top-3 b -> a | MAP@3 b -> a |
|---|---|---:|---:|---:|
| expert | Coolant | 1.000 -> 1.000 | 1.000 -> 1.000 | 0.993 -> 0.880 |
| expert | Hydraulic | 1.000 -> 1.000 | 1.000 -> 1.000 | 0.943 -> 0.919 |
| expert | Probe | 0.000 -> 0.441 | 0.559 -> 0.706 | 0.252 -> 0.485 |
| expert | **Pooled** | **0.660 -> 0.810** | **0.850 -> 0.900** | **0.721 -> 0.762** |
| discovered, normal-op | Coolant | 0.840 -> 0.840 | 1.000 -> 1.000 | 0.580 -> 0.518 |
| discovered, normal-op | Hydraulic | 0.659 -> 0.756 | 0.976 -> 1.000 | 0.638 -> 0.707 |
| discovered, normal-op | Probe | 0.000 -> 0.118 | 0.559 -> 0.765 | 0.252 -> 0.368 |
| discovered, normal-op | **Pooled** | **0.480 -> 0.560** | **0.840 -> 0.920** | **0.492 -> 0.544** |
| discovered, all-data | Coolant | 1.000 -> 1.000 | 1.000 -> 1.000 | 0.907 -> 0.780 |
| discovered, all-data | Hydraulic | 0.707 -> 0.732 | 0.976 -> 1.000 | 0.694 -> 0.692 |
| discovered, all-data | Probe | 0.000 -> 0.118 | 0.559 -> 0.824 | 0.252 -> 0.350 |
| discovered, all-data | **Pooled** | **0.540 -> 0.590** | **0.840 -> 0.940** | **0.597 -> 0.598** |

The correlation-only baseline moves from 0.580/0.638/0.252 (pooled 0.492) to
0.518/0.707/0.424 (pooled 0.563), so it rises with the score too. The current
expert-graph row, with the strict column the earlier report used:

| Subsystem | n | top-1 | top-3 | MAP@3 | all@3 |
|---|---:|---:|---:|---:|---:|
| Coolant | 25 | 1.000 | 1.000 | 0.880 | 0.760 |
| Hydraulic | 41 | 1.000 | 1.000 | 0.919 | 0.854 |
| Probe | 34 | 0.441 | 0.706 | 0.485 | 0.471 |
| **Pooled** | **100** | **0.810** | **0.900** | **0.762** | **0.700** |

The headline is still that discovery, not attribution, is the binding
constraint: the expert graph gains 4.1 pooled points from the score fix, the
normal-operation graph gains 5.2, and the fault-contaminated all-data graph
gains 0.1. The normal-op graph is now *below* the correlation-only baseline
(0.544 vs 0.563 pooled), because the score lifts the baseline faster than an
almost-empty graph. On probe the discovered graphs are 0.368 and 0.350 against
the 0.424 baseline. The all-data graph's 3.5-point pooled edge over the
baseline is still entirely coolant (`CLT_Level_lt_Min -> CLT_A_700310` and the
pump edges); it is 12 points below the expert graph.

The single-label subset (45 runs, 26 of them probe) moves the same way:

| Method | n | top-1 b -> a | top-3 b -> a | MAP@3 b -> a |
|---|---:|---:|---:|---:|
| expert | 45 | 0.422 -> 0.667 | 0.733 -> 0.778 | 0.578 -> 0.722 |
| discovered, normal-op | 45 | 0.244 -> 0.378 | 0.711 -> 0.822 | 0.470 -> 0.581 |
| discovered, all-data | 45 | 0.289 -> 0.356 | 0.711 -> 0.867 | 0.493 -> 0.581 |
| baseline | 45 | 0.244 -> 0.356 | 0.711 -> 0.867 | 0.470 -> 0.607 |

### Type classification audit

The classification is per channel per run, from the pre-fault window only.
Counts over all runs and scorable channels:

| Subsystem | Cells | Flag (<=2 distinct) | Continuous (>2) | Of the flags, constant (1 distinct) |
|---|---:|---:|---:|---:|
| Coolant | 176 | 176 | 0 | 126 |
| Hydraulic | 275 | 275 | 0 | 274 |
| Probe | 340 | 340 | 0 | 34 |

Every channel in the 17/17/11 scorable set is a flag or a regulator-held
constant inside the 60 s pre-fault window, so the continuous branch is never
selected on this dataset. Hydraulic's `Hyd_Pressure` is constant in normal
operation (274 of 275 pre-windows have one value); in the one window where it
moves it is still a two-level signal. This is a property of the data and the
scorable set, not a classification bug: the 48-channel runs do contain analog
channels (about 16-20% of all cells have more than two pre-fault values), but
none of them is scorable. The counts are printed and stored in the JSON
(`channel_types`) on every run.

Below the shared gate after the fix: 6/56 coolant label instances, 2/68
hydraulic, 2/42 probe (before: 0/56, 0/68, 42/42). There are no `inf` scores.

## Published comparison

The comparable column is MAP@3; causRCA's "AVG@3" is MAP@3, not hit@3. The runs,
the labels (`manipulatedVars`) and the metric are the same 100 runs used in
`eval/rca/rca_eval.py`. For the expert row the graph is the same up to the two
lubrication nodes, but their predictor ranks only the active alarms and their
direct graph parents at diagnosis, while ours ranks the full 17/17/11 scorable
set. The candidate sets therefore differ, and the comparison is indicative, not
exact. The attribution rule is different: ours is a mean-shift or exact
occupancy score plus ancestor rejection, theirs is causal-prioritized time
recency over active alarms. The PCMCI row also changes the discovery algorithm,
so it is a pipeline-level comparison, not a controlled ablation.

| Pipeline | Coolant | Hydraulic | Probe | Pooled (run-weighted) | Macro |
|---|---:|---:|---:|---:|---:|
| ours, expert graph | 0.880 | 0.919 | 0.485 | **0.762** | 0.761 |
| causRCA TRUE-GRAPH | 1.000 | 0.744 | 0.583 | **0.753** | 0.776 |
| ours, all-data PCMCI+ graph | 0.780 | 0.692 | 0.350 | 0.598 | 0.607 |
| ours, normal-op PCMCI+ graph | 0.518 | 0.707 | 0.368 | 0.544 | 0.531 |
| causRCA PCMCI | 0.559 | 0.375 | 0.206 | 0.363 | 0.380 |

**Against 0.753: we beat it pooled by 0.9 points (0.762), and we still trail on
probe by 9.8 points and on coolant by 12.0.** The pooled win is hydraulic's
(+17.5 points on 41 runs, 41% of the weight) outweighing the coolant loss. On
the unweighted macro mean we still trail by 1.5 points (0.761 vs 0.776),
because coolant is now below causRCA instead of level with it. This is a
run-weighted win on the same 100 runs and labels, not a per-subsystem win. Our
full pipeline also beats their published PCMCI pipeline (0.544 normal-op,
0.598 all-data, vs 0.363), but the graphs and rules differ, so that is not
evidence that our discovery is better.

## Worst subsystem: probe

Probe is still the worst subsystem, but it is no longer a blind one: top-1 goes
from 0/34 to 15/34 (0.441), top-3 from 0.559 to 0.706, MAP@3 from 0.252 to
0.485. The expert-graph top-1 confusion is:

| True caused set (runs) | `MPA_InitPos` | `MPA_toInitPos` | `MPA_WorkPos` | `MPC_close` |
|---|---:|---:|---:|---:|
| `MPA_InitPos` (14) | 10 | 4 | 0 | 0 |
| `MPA_InitPos`, `MPA_WorkPos` (8) | 4 | 4 | 0 | 0 |
| `MPA_WorkPos` (12) | 0 | 4 | 1 | 7 |

Every top-1 is now either a labelled state or one of its expert-graph ancestors.
The analog sensor children are rejected because the label they depend on is
above the gate; only 2 of 42 label instances are still below it, down from 42.
`MPA_toInitPos` is the transition command that drives both position states
(`toInitPos -> InitPos` and `toInitPos -> toWorkPos -> WorkPos`); `MPC_close`
is upstream through `MPC_isOpen -> MPA_toWorkPos`.

The residual is 0.485 against 0.583, 9.8 points. It splits cleanly:

* **8 of the 10 runs with AP@3 = 0 are the label-semantics mismatch.** The
  label is above the gate, but the root with the most anomalous descendants is
  an ancestor: `MPA_toInitPos` (4 runs) or `MPC_close` (4 runs). causRCA labels
  the manipulated state (the effect); the rule answers "which source explains
  the anomaly" and returns a genuine upstream source. Ancestor rejection does
  its job - it removes the sensor child - and then the mass criterion prefers
  the source over the state.
* **2 of the 10 are statistical power, not semantics.** In `exp_1` runs 2 and
  5 the occupancy change into the diagnosis window is not significant at the
  shared 0.0027 level (z 1.7 and 0.7): the flag returns before diagnosis and
  the change is about 0.05-0.10 over ~100 held samples. The gate correctly
  declines. Lowering it would buy these two runs and cost false positives
  elsewhere; it was not done.
* Of the 19 top-1 misses, 17 are ancestor-wins (12 `toInitPos`, 5 `MPC_close`)
  and 2 are sub-gate.

So the score fix moved probe from "the label is invisible" to "the label is
visible and the rule prefers its cause". That is the remaining cause: a
definition mismatch between the manipulated state and the explaining source,
not a threshold.

## Earlier sensitivity check (superseded)

The first attempt to separate a score failure from a graph failure scored flags
by a normal-approximation two-proportion z over the whole episode (onset to
diagnosis), with the mean shift for continuous channels. It is kept in the
script (`sensitivity`) as a historical check. It differs from the specified
mode in three ways: normal approximation instead of Fisher's exact test, the
whole episode instead of the same truncated post window as the continuous
score, and no conversion to a common z. Its pooled expert MAP@3 was 0.756
(probe top-1 0.412); the specified mode scores 0.762 with probe top-1 0.441.

| Subsystem | expert top-1/top-3 | normal-op top-1/top-3 | all-data top-1/top-3 | baseline top-1/top-3 |
|---|---|---:|---:|---:|---:|
| Coolant | 1.000 / 1.000 | 0.600 / 1.000 | 1.000 / 1.000 | 0.600 / 1.000 |
| Hydraulic | 1.000 / 1.000 | 0.829 / 0.976 | 0.805 / 0.976 | 0.829 / 0.976 |
| Probe | 0.412 / 0.706 | 0.118 / 0.765 | 0.059 / 0.794 | 0.088 / 0.794 |
| **Pooled** | **0.800 / 0.900** | **0.530 / 0.910** | **0.600 / 0.920** | **0.520 / 0.920** |

Even this first check showed the discovered graphs do not reliably beat
correlation-only; the specified exact mode confirms it (normal-op 0.544 vs
baseline 0.563 pooled).

## What transfers to real machinery, and what does not

The ancestor-rejection step transfers when three conditions hold together: the
faulted variable is a flag that changes occupancy; its descendants are alarms
or status flags; and the graph contains the label-to-descendant edges. On
coolant and hydraulic the expert graph then returns a labelled variable in
every run (100% top-1), and the all-data PCMCI+ graph keeps 100%/73.2%, losing
runs where it missed `Hyd_Temp_lt_70 -> Hyd_A_700203`,
`Hyd_Pump_Ok -> Hyd_A_700208`, or `Hyd_Pressure -> Hyd_Valve_P_Up` /
`Hyd_A_700202`. In that regime the graph does real work: it resolves the tie
that leaves a correlation-only baseline at 84%/66%.

What the type-aware score fixes is the central blindness: a flag with a 0.2-0.5
occupancy change now clears the gate, and the sensor child is rejected because
its parent is visible. What remains on probe is not the score but the question:
causRCA labels the manipulated position state, while the rule answers "which
source best explains the anomaly" and can return the transition command or the
clamp that drives the state. The full pipeline's normal-operation graph is
still empty on coolant and hydraulic: these are mostly flag and constant
channels, so normal operation has almost no excitation for causal discovery.
On the requested protocol the full pipeline is 0.544 MAP@3 (normal-op) and
0.598 (all-data, fault-contaminated), 22 and 16 points below the expert graph.
Discovery remains the binding constraint; the score is no longer a close
second.

## Limitations

- The 60 s window is a protocol choice, not tuned. In mean-shift mode the
  hydraulic result is 98% saturated at `inf`, so that top-1 number is mostly a
  statement about ancestry resolving ties, not about ranking magnitudes. The
  type-aware mode has no `inf` scores and ranks on finite exact evidence.
- Every channel in the scorable set is a flag or a regulator-held constant in
  the pre-fault window, so the continuous branch of the type-aware score is
  never exercised on this dataset. On this data the fix is entirely the exact
  occupancy test for flags.
- The 500 ms zero-order-hold grid makes samples inside a held state dependent.
  Fisher's exact test treats them as independent Bernoulli trials, so it
  overstates the evidence in a persistent state; the gate is nominal, not
  calibrated. Concretely, a flag that is constant in the pre-window needs 8-10
  held samples (4-5 s at the grid) to clear p < 0.0027.
- Coolant pays 11 MAP@3 points for the fix: 6 label instances are brief blips
  that the exact test calls non-significant at 0.0027, where the mean-shift
  score returned `inf` because the pre-window was constant. The earlier 0.993
  was inflated by that degeneracy, not earned by a better ranking.
- The 100 fault runs are 19 experiment-level label sets repeated across runs;
  the effective number of distinct causes is much smaller than 100. Confidence
  intervals over runs understate the uncertainty over causes.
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
.\.venv\Scripts\python.exe scripts/real_rca.py data/causrca --score type-aware
.\.venv\Scripts\python.exe scripts/real_rca.py data/causrca  # mean-shift, 0.721
.\.venv\Scripts\python.exe scripts/real_rca.py data/causrca --preonset
.\.venv\Scripts\python.exe scripts/real_rca.py data/causrca --json $env:TEMP\real-rca.json
```
