# Real-data RCA - attribution on causRCA fault runs

**Status:** complete, 3 Dec 2026. All 100 labelled fault runs scored; no blocked
step. Runtime is about 4 minutes including the 10,000-replicate cluster
bootstrap.
**Script:** `scripts/real_rca.py` (`--score type-aware` is the specified
protocol; `mean-shift` is the earlier, degenerate score).
**Data:** the same causRCA clone as `docs/tier2-causrca.md`, commit `d932ab7`
(2026-02-19), in `data/causrca/` (gitignored, not committed).

**Headline.** The hard z gate is gone. MAP@k consumes ranks, so setting a
sub-threshold channel's score to zero threw away ordering information; every
scorable channel now gets a continuous source score and participates. The
expert-graph source row moves **0.880 / 0.919 / 0.485 (pooled 0.762, macro
0.761)** to **0.993 / 0.882 / 0.627 (pooled 0.823, macro 0.834)**. Against
causRCA TRUE-GRAPH that is a win on hydraulic (+0.138, 95% CI +0.041 to
+0.222) and a tie on coolant (-0.007), probe (+0.044), pooled (+0.070) and
macro (+0.059); no cell in the expert rows is a significant loss. The pooled
and macro intervals still straddle zero, so the 7.0- and 5.9-point advantages
are **not significant** with 19 clusters. A second, benchmark-aligned
*manipulated-state* convention is reported alongside: 0.903 / 0.900 / 0.627
(pooled 0.808, macro 0.810). It gives up 9.0 coolant MAP@3 points (top-1
1.000 -> 0.800) and gains 1.8 hydraulic MAP@3 points; probe is unchanged. The
discovered graphs do not improve; their losses are traced to reversed edges
below.

## Question

The synthetic plant scores 60/60 on the attribution step, but that is on faults
we generated and labelled ourselves. causRCA publishes a caused variable for
every fault run. Does an attribution rule return that variable on real labelled
data, and how much of any gap is the rule versus the graph?

This is the last real-data experiment. It tests attribution with the expert
graph (the upper bound on the attribution step alone), with the graph our
PCMCI+ recovers (the full pipeline), and against a correlation-only baseline.
The first version gated at `z >= 3` and scored 0.721 pooled; the type-aware
score fixed flag blindness and scored 0.762. This revision removes the gate and
reports both answer conventions.

## Labels, and how ambiguity was handled

The label is causRCA's `manipulatedVars` from `exp_*_description.json`. This is
the variable their own RCA evaluation scores: `eval/rca/rca_eval.py` sets
`ground_truth_vars = true_data["manipulatedVars"]`. It is not the diagnosis id,
and not the `variablesStates` block. `variablesStates` is a state description:
for probe it lists all four mutually exclusive position flags in every run, so
it cannot distinguish a cause from a state. Using it would inflate top-3
without answering the question.

A run can label one, two or three variables:

| Subsystem | Runs | 1 label | 2 labels | 3 labels | Label instances | Not in scorable set | Below nominal |
|---|---:|---:|---:|---:|---:|---:|---:|
| Coolant | 25 | 0 | 19 | 6 | 56 | 0 | 6 |
| Hydraulic | 41 | 19 | 17 | 5 | 68 | 0 | 2 |
| Probe | 34 | 26 | 8 | 0 | 42 | 0 | 2 |
| **Total** | **100** | **45** | **44** | **11** | **166** | **0** | **10** |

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
  are evidence on one probability scale. A flag that is constant in the
  pre-window earns a finite score when it moves, instead of `inf`.
* **No gate; one abstention rule.** `Z_MIN = 3.0` from `fault_rca`
  (`ALPHA = 2 * norm.sf(3.0) = 0.0027` two-sided) is kept as the nominal level,
  but it does not zero a channel. If no channel clears it, the output is empty.
  Otherwise every scorable channel is ranked. MAP@k consumes ranks, so the
  ordering below the level is information a gate would discard.
* **Source ranking (convention a).** Each channel gets

      score(c) = min(z(c), CAP)
               - max(min(z(a), CAP) for a in ancestors(c))
               + sum(max(min(z(d), CAP) - Z_MIN, 0) for d in children(c))

  The first term is its own evidence. The second subtracts the most anomalous
  ancestor: a channel whose shift is explained by a stronger upstream channel is
  demoted, the continuous form of "reject any with an anomalous ancestor". The
  third adds the anomaly its **immediate** children carry above the nominal
  level, the continuous form of the root's descendant mass. The hinge
  `max(z - Z_MIN, 0)` is deliberate: a child at the level adds nothing and one
  above it adds its excess, with no step. Children, not the whole cone, because
  a chain A -> B -> C would otherwise count C's shift once in A and again in B,
  and a high-degree ancestor would dominate by depth rather than evidence.
  `CAP = 1e6` keeps `inf - inf` finite in mean-shift mode. Ties fall to `z`,
  then the earlier first change, then name order. Every scorable channel
  appears in the list.
* **Manipulated-state ranking (convention b).** causRCA asks which variable was
  *manipulated*; the source convention answers which *source* explains the
  anomaly and can prefer an ancestor (the transition command, the clamp). These
  are different questions. The manipulated-state convention keeps the same
  ranking, but when the highest-ranked channel is an anomalous graph **root**
  (a command with no modelled driver) and has exactly one anomalous descendant
  that is not an Alarm channel, it moves that descendant to the front. A root is
  the structural proxy for a command; an Alarm is an observation of an effect,
  not a state that can be manipulated. Both conventions are reported for every
  graph, not picked per cell.
* **First change** is used only as a tie-break: for a flag it is the first
  sample at or after onset that leaves the pre-fault mode; for a continuous
  channel it is the first sample beyond 3 pre-fault SDs.
* **Uncertainty.** The 100 runs are not independent: labels repeat across the
  runs of one experiment, and there are 19 experiments (15 distinct label
  tuples). A run-level bootstrap would treat correlated runs as independent and
  produce a falsely narrow interval. The interval is a percentile bootstrap over
  the 19 experiment clusters, resampling clusters within each subsystem so the
  4/9/6 design is preserved; each drawn cluster contributes all its runs.
  10,000 replicates, seed 0. The reported interval is for our MAP@3 minus the
  published MAP@3 in the same cell; it straddles zero exactly when the cell is a
  tie.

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
  as `tier2_causrca` does. It is empty on coolant and hydraulic because the
  selected normal-operation windows contain only 3 and 1 varying channels after
  constant-channel removal; there is nothing for a conditional-independence
  test to condition on. A robustness check using the pre-onset segments of the
  fault runs gives 1/0/0 edges, so this is not an artefact of the ten windows.
* **All-data** is PCMCI+ on the datasets `tier2_causrca` uses for its discovery
  row: digital-twin fault runs plus the ten normal windows, majority at
  causRCA's 0.6 threshold. It is **fault-contaminated**: the runs being
  attributed are also in its discovery set. It is a diagnostic, not the
  leakage-free answer.

The all-data graph's directed edges:

- **Coolant:** `CLT_Level_lt_Min -> CLT_A_700310`,
  `HP_Pump_Ok -> HP_A_700304`, `LP_Pump_Ok -> LP_A_700301`,
  `LP_Pump_On -> HP_Pump_isOff`.
- **Hydraulic:** `Hyd_Filter_Ok -> Hyd_Pump_Ok`,
  `Hyd_Level_Ok -> Hyd_A_700205`, `Hyd_Pressure -> Hyd_A_700206`,
  `Hyd_Pump_isOff -> Hyd_A_700207`.
- **Probe:** `MPA_toWorkPos -> MPA_InitPos`.

The probe normal-op graph's three edges are
`MPA_InitPos -> MPC_isOpen`, `MPC_open -> MPC_close`,
`MP_Inactive -> MPA_WorkPos`.

## Results

Top-1 is any-label hit at rank 1; top-3 is any-label hit in the first three;
MAP@3 is causRCA's average-precision metric; `all@3` requires every label of a
multi-label run to be in the top three.

### Before -> after

`before` is commit `17ed604` (the gated type-aware score). The manipulated-state
row was not in that report; its before column is the committed gated ranking
with the same manipulated-state swap, computed from the same run scores, so the
row is a like-for-like before/after.

| | coolant | hydraulic | probe | pooled | macro |
|---|---|---|---|---|---|
| ours, expert graph, source | 0.880 -> **0.993** | 0.919 -> **0.882** | 0.485 -> **0.627** | 0.762 -> **0.823** | 0.761 -> **0.834** |
| ours, expert graph, manipulated-state | 0.589 -> **0.903** | 0.925 -> **0.900** | 0.485 -> **0.627** | 0.691 -> **0.808** | 0.666 -> **0.810** |
| ours, all-data discovered graph | 0.780 -> **0.807** | 0.692 -> 0.690 | 0.350 -> **0.395** | 0.598 -> **0.619** | 0.607 -> **0.631** |
| ours, normal-op discovered graph | 0.518 -> 0.518 | 0.707 -> 0.707 | 0.368 -> **0.326** | 0.544 -> **0.530** | 0.531 -> **0.517** |
| causRCA TRUE-GRAPH (published) | 1.000 | 0.744 | 0.583 | 0.753 | 0.776 |
| causRCA PCMCI (published) | 0.559 | 0.375 | 0.206 | 0.363 | 0.380 |

Both conventions, every graph (after, MAP@3). The target matrix's four rows are
the source/manipulated expert rows and the two source discovered rows; this
table also gives the two discovered manipulated rows so no convention is
withheld.

| Graph | Convention | coolant | hydraulic | probe | pooled | macro |
|---|---|---|---|---|---|---|
| expert | source | 0.993 | 0.882 | 0.627 | 0.823 | 0.834 |
| expert | manipulated | 0.903 | 0.900 | 0.627 | 0.808 | 0.810 |
| all-data | source | 0.807 | 0.690 | 0.395 | 0.619 | 0.631 |
| all-data | manipulated | 0.807 | 0.703 | 0.395 | 0.624 | 0.635 |
| normal-op | source | 0.518 | 0.707 | 0.326 | 0.530 | 0.517 |
| normal-op | manipulated | 0.518 | 0.707 | 0.265 | 0.509 | 0.496 |

### After, with 95% clustered interval on the difference

Cell format: value, then `ours - published [95% CI]`, then win / tie / loss.
The interval is on the difference, not on the value.

**Against TRUE-GRAPH**

| row | coolant | hydraulic | probe | pooled | macro |
|---|---|---|---|---|---|
| expert source | 0.993 -0.007 [-0.021, 0.000] tie | 0.882 +0.138 [+0.041, +0.222] **win** | 0.627 +0.044 [-0.167, +0.262] tie | 0.823 +0.070 [-0.010, +0.153] tie | 0.834 +0.059 [-0.017, +0.138] tie |
| expert manipulated | 0.903 -0.097 [-0.302, 0.000] tie | 0.900 +0.157 [+0.059, +0.244] **win** | 0.627 +0.044 [-0.167, +0.262] tie | 0.808 +0.055 [-0.034, +0.147] tie | 0.810 +0.035 [-0.060, +0.127] tie |
| all-data source | 0.807 -0.193 [-0.354, -0.090] **loss** | 0.690 -0.054 [-0.196, +0.105] tie | 0.395 -0.189 [-0.310, -0.106] **loss** | 0.619 -0.134 [-0.218, -0.052] **loss** | 0.631 -0.145 [-0.228, -0.072] **loss** |
| normal-op source | 0.518 -0.482 [-0.500, -0.458] **loss** | 0.707 -0.037 [-0.186, +0.113] tie | 0.326 -0.257 [-0.430, -0.104] **loss** | 0.530 -0.223 [-0.309, -0.141] **loss** | 0.517 -0.259 [-0.338, -0.186] **loss** |

**Against PCMCI**

| row | coolant | hydraulic | probe | pooled | macro |
|---|---|---|---|---|---|
| expert source | 0.993 +0.434 [+0.420, +0.441] **win** | 0.882 +0.507 [+0.410, +0.591] **win** | 0.627 +0.422 [+0.211, +0.639] **win** | 0.823 +0.460 [+0.380, +0.543] **win** | 0.834 +0.454 [+0.379, +0.533] **win** |
| expert manipulated | 0.903 +0.344 [+0.139, +0.441] **win** | 0.900 +0.526 [+0.429, +0.613] **win** | 0.627 +0.422 [+0.211, +0.639] **win** | 0.808 +0.445 [+0.356, +0.537] **win** | 0.810 +0.431 [+0.336, +0.523] **win** |
| all-data source | 0.807 +0.248 [+0.087, +0.351] **win** | 0.690 +0.316 [+0.173, +0.474] **win** | 0.395 +0.189 [+0.068, +0.272] **win** | 0.619 +0.256 [+0.172, +0.338] **win** | 0.631 +0.251 [+0.168, +0.324] **win** |
| normal-op source | 0.518 -0.041 [-0.059, -0.017] **loss** | 0.707 +0.332 [+0.184, +0.482] **win** | 0.326 +0.120 [-0.052, +0.273] tie | 0.530 +0.167 [+0.081, +0.249] **win** | 0.517 +0.137 [+0.058, +0.210] **win** |

The coolant upper bound of 0.000 is not a rounding artefact: the best possible
score is 1.000, so a replicate that drops the one imperfect run has a
difference of exactly zero. It is a boundary tie. The probe interval is wide
because the six probe clusters have average AP from 0 to 1; the data cannot
distinguish 0.627 from 0.583.

### Detail, expert graph

| Convention | Subsystem | n | top-1 | top-3 | MAP@1 | MAP@3 | all@3 |
|---|---|---:|---:|---:|---:|---:|---:|
| source | Coolant | 25 | 1.000 | 1.000 | 1.000 | 0.993 | 1.000 |
| source | Hydraulic | 41 | 1.000 | 1.000 | 1.000 | 0.882 | 0.780 |
| source | Probe | 34 | 0.529 | 0.853 | 0.529 | 0.627 | 0.706 |
| source | **Pooled** | **100** | **0.840** | **0.950** | **0.840** | **0.823** | **0.810** |
| manipulated | Coolant | 25 | 0.800 | 1.000 | 0.800 | 0.903 | 0.960 |
| manipulated | Hydraulic | 41 | 0.976 | 1.000 | 0.976 | 0.900 | 0.805 |
| manipulated | Probe | 34 | 0.529 | 0.853 | 0.529 | 0.627 | 0.706 |
| manipulated | **Pooled** | **100** | **0.780** | **0.950** | **0.780** | **0.808** | **0.810** |

The single-label subset (45 runs, 26 of them probe) is 0.733 top-1 / 0.889
top-3 / 0.807 MAP@3 under both conventions; the old gated rule was 0.667 /
0.778 / 0.722.

### Baseline

The correlation-only baseline is 0.518 / 0.707 / 0.424 pooled 0.563. The expert
source row is +0.260 over it. The normal-op graph is 0.033 **below** it and the
all-data graph is +0.056 above it. On probe the discovered graphs are 0.326 and
0.395 against 0.424: the edges still do not earn their keep on probe. The
all-data graph's pooled edge is mostly coolant; its hydraulic cell is slightly
below baseline and its probe cell is 2.9 points below.

## Which cells win, lose, or tie

Against **TRUE-GRAPH** (the expert row's reference):

* **Win:** expert source and expert manipulated on hydraulic.
* **Tie:** expert source on coolant, probe, pooled, macro; expert manipulated on
  coolant, probe, pooled, macro. The probe point estimate is now *above*
  published (+0.044) but the interval is wide; pooled +0.070 and macro +0.059
  also include zero. The clustered bootstrap says the pooled/macro advantage is
  inside noise. That was the suspicion in the brief and it is confirmed.
* **Loss:** normal-op source on coolant, probe, pooled, macro; all-data source
  on coolant, probe, pooled, macro. Hydraulic is a tie for both discovered rows.
* **No significant loss in either expert row.** The expert graph removes the
  significant coolant and probe losses; it does not turn them into wins.

Against **PCMCI** (the discovered rows' reference):

* **Win:** both expert rows on all five cells; all-data source on all five;
  normal-op source on hydraulic, pooled, macro.
* **Tie:** normal-op source on probe.
* **Loss:** normal-op source on coolant, by 0.041 [-0.059, -0.017]. A
  four-point deficit is small, but the interval excludes zero; this is a real
  loss, not a tie.

## Every number that got worse

* **Expert source hydraulic, 0.919 -> 0.882 (-0.037 vs our previous protocol).**
  The hinge gives less mass to a source than the old gated sum, and it flips a
  few close rank-2/rank-3 orderings: `exp_10` runs 2 and 4 drop `Hyd_Temp_lt_80`
  from rank 2/3 to rank 3 (AP 1.000 -> 0.833); `exp_18` runs 1, 4 and 5 drop
  `Hyd_Pump_Ok` out of the top three (one 1.000 -> 0.500, two 0.833 -> 0.500).
  This is still +0.138 over causRCA TRUE-GRAPH, but it is a real cost of the
  hinge, not a win over our own previous score.
* **Expert source strict@3 hydraulic, 0.854 -> 0.780 (-0.074).** The same
  rank-3 boundary: MAP@3 stays high because one label is usually in the top
  three, but the strict all-labels column loses runs where `Hyd_Temp_lt_80` or
  `Hyd_Pump_Ok` sits at rank 4.
* **Expert manipulated hydraulic, 0.925 -> 0.900 (-0.025 vs the reconstructed
  gated+convention protocol).** The convention moves a state above its command;
  on hydraulic the state is often already rank 2, and the move can push the
  command out of the top three. The row is still +0.157 over TRUE-GRAPH.
* **Manipulated-state coolant, 0.993 -> 0.903 (-0.090 vs the source row).** The
  convention moves the unique non-Alarm descendant of a root command above it.
  On coolant the labelled pump/filter flags are roots whose single state
  descendant is an `*_isOff` flag, so the convention returns the driven state
  instead of the labelled pump. Five `exp_22` runs swap: runs 3-6 go from 1.000
  to 0.583, and run 2 from 0.833 to 0.250. This is the benchmark-specific trade
  described below, not a regression of the source ranking.
* **Normal-op probe, 0.368 -> 0.326 (-0.042).** The normal-op probe graph has
  three edges, one of them reversed relative to the expert graph:
  `MP_Inactive -> MPA_WorkPos`. The continuous ancestor subtraction reads that
  edge literally and demotes `MPA_WorkPos` below `MP_Inactive`; the old gate
  used ancestry only to reject active roots, so a reversed edge could not
  subtract from the label's own score. Example: `exp_2_3/run_7` goes from AP
  0.500 (`MPC_open, MPA_InitPos, MP_Inactive`) to 0.000
  (`MPA_A_701124, MPC_open, MP_Inactive`); `exp_4/run_4` goes 0.500 -> 0.333.
  Some runs gain (`exp_5` 0.333 -> 0.500), so the net is -0.042. This is a
  score-on-a-wrong-graph failure, not a ranking failure. It also moves
  normal-op probe top-3 from 0.765 to 0.706 and pooled top-3 from 0.920 to
  0.900, and the normal-op single-label subset from 0.822 to 0.778 top-3 /
  0.581 to 0.574 MAP@3.
* **All-data hydraulic, 0.692 -> 0.690 (-0.002).** Essentially flat, but not
  uniformly. The all-data graph has `Hyd_Pump_isOff -> Hyd_A_700207`, reversed
  relative to the expert graph's `Hyd_Filter_Ok -> Hyd_A_700207`. In
  `exp_20/run_3` the new score returns `Hyd_Filter_Ok, Hyd_Pump_isOff,
  Hyd_Pump_On` (AP 0.500) where the old rule had `Hyd_Pump_Ok` in the top three
  (AP 0.833); `exp_20/run_2` gains 0.250 -> 0.500, leaving the cell flat.
* **Normal-op pooled/macro, 0.544 -> 0.530 and 0.531 -> 0.517.** The probe
  loss above; coolant and hydraulic are unchanged at 0.518 and 0.707.
* **All-data probe, 0.350 -> 0.395 (+0.045)** and **all-data coolant, 0.780 ->
  0.807 (+0.027)** are improvements, not losses; the all-data hydraulic cell is
  the only one of that row that fails to improve. The all-data row is still
  fault-contaminated and is not the leakage-free answer.
* **Top-1 probe is 0.441 -> 0.529.** That is an improvement, not a loss, but
  it is worth noting that top-1 is still the hard probe cell: 18/34 hits. The
  old gated rule had 15/34; the hinge recovers three.
* **Mean-shift mode is not comparable.** It saturates: 120/176 coolant and
  34/340 probe cells are `inf`, so its pooled number is a tie-breaking
  artefact. The type-aware row is the protocol.

## Benchmark-specific conventions, stated plainly

* **(b) manipulated-state is benchmark-aligned by construction.** It answers
  causRCA's question ("which variable was manipulated"), not ours ("which
  source explains the anomaly"). The expert source row is the method row; the
  manipulated row is the convention that matches their labels. It costs 9.0
  coolant MAP@3 points and gains 1.8 hydraulic MAP@3 points relative to source;
  probe is unchanged. The earlier expectation that it would fix probe did not
  survive contact with the graph: the swap fires on none of the 34 probe runs,
  because the top source is usually a state with a modelled driver, and when it
  is a root command it drives more than one position state. It fires on 5
  coolant and 6 hydraulic runs.
* **The Alarm exclusion and the graph-root condition are part of (b).** They
  are structural (an Alarm observes an effect; a root has no modelled driver),
  not derived from labels, but they exist to make the manipulated-state
  question well posed. They are not claimed as improvements to the source rule.
* **The source ranking itself is not benchmark-specific.** "Own anomaly minus
  the strongest ancestor's, plus the immediate children's excess over nominal;
  rank all; abstain only if nothing clears nominal" is a statement about any
  fault attribution problem. The immediate-children choice is an
  anti-double-counting choice: a full-cone sum counts a chain's tail once per
  hop and lets a high-degree ancestor win on depth. The hinge is the continuous
  replacement for the gated mass, not a per-cell choice.
* **The near-perfect coolant cell is partly the benchmark's label choice.**
  causRCA labels upstream pump/filter flags, which are graph roots. A benchmark
  that labelled effects would not see 0.993 from this rule. The rule is still
  the same rule; the cell is not evidence that it transfers to effect labels.
* **Nothing was selected on probe's accuracy.** There is no per-subsystem
  threshold, no per-subsystem window, and no probe-specific swap. The 60 s
  window and `Z_MIN` were fixed before scoring. The probe result is what the
  rule does, not a targeted fix.

## Worst subsystem: probe

Probe MAP@3 moves 0.485 -> 0.627, top-1 0.441 -> 0.529, top-3 0.706 -> 0.853.
The expert source top-1 confusion is:

| True caused set (runs) | `MPA_InitPos` | `MPA_WorkPos` | `MPA_toInitPos` | `MPC_close` |
|---|---:|---:|---:|---:|
| `MPA_InitPos` (14) | 8 | 0 | 6 | 0 |
| `MPA_InitPos`, `MPA_WorkPos` (8) | 4 | 0 | 4 | 0 |
| `MPA_WorkPos` (12) | 1 | 6 | 1 | 4 |

18 of 34 are top-1 hits. Of the 16 misses, 15 are ancestor-wins:
`MPA_toInitPos` (11) and `MPC_close` (4) are genuine upstream commands; one is
the other position state. The residual probe gap is mostly the question, not
the score: the label is the manipulated state, the source convention returns
the command that drove it. The manipulated-state convention was supposed to fix
that, but it changes no probe run: the commands that top the source ranking have
more than one anomalous non-Alarm descendant (both position states, or a state
plus a downstream state), so the conservative swap does not fire.

Two label instances remain genuinely sub-threshold: `exp_1` runs 2 and 5, where
the occupancy change into the diagnosis window is z 1.7 and 0.7. Ranking instead
of gating does not manufacture evidence for them; it only stops the cliff from
discarding the channels that are close.

## Earlier sensitivity check (superseded)

The first attempt to separate a score failure from a graph failure scored flags
by a normal-approximation two-proportion z over the whole episode. It is kept in
the script (`sensitivity`) as a historical check and is not the protocol. Its
expert pooled MAP@3 was 0.756 in the old version. The current script's
sensitivity block uses the same new ranking and is printed for continuity; it is
not used for any claim.

## Limitations

- The 60 s window is a protocol choice, not tuned. In mean-shift mode the
  scores saturate at `inf`; the type-aware mode has no `inf` scores and is the
  protocol.
- Every channel in the 17/17/11 scorable set is a flag or a regulator-held
  constant in the pre-fault window, so the continuous branch of the type-aware
  score is never exercised on this dataset. The fix is entirely the exact
  occupancy test for flags.
- The 500 ms zero-order-hold grid makes samples inside a held state dependent.
  Fisher's exact test treats them as independent Bernoulli trials, so it
  overstates the evidence in a persistent state; the nominal level is not
  calibrated. This affects the score's magnitude, not the ranking rule.
- The continuous ancestor subtraction is only as good as the graph. On the
  discovered graphs, a single reversed edge can demote the true label; the
  probe and hydraulic losses above are that failure. The expert graph is an
  upper bound, not a deployable graph.
- The 100 fault runs are 19 experiment-level label sets (15 distinct tuples)
  repeated across runs. The clustered interval still has only 19 clusters, and
  four coolant clusters make the coolant interval narrow while six probe
  clusters with very different APs make the probe interval wide. The pooled and
  macro intervals include zero; the honest reading is a tie, not a win.
- The all-data graph is fault-contaminated and cannot be read as a
  leakage-free full pipeline.
- The expert graph is a static DAG of machine logic; the fault labels are the
  manipulated variables, which are not always the graph source. The probe
  mismatch is the clearest case.
- The manipulated-state convention is benchmark-aligned and costs coolant
  points; it is reported as a convention, not as the method's headline.

## Reproduce

```powershell
.\.venv\Scripts\python.exe scripts/real_rca.py data/causrca --score type-aware
.\.venv\Scripts\python.exe scripts/real_rca.py data/causrca --score type-aware --json $env:TEMP\real-rca.json
.\.venv\Scripts\python.exe scripts/real_rca.py data/causrca --score type-aware --no-bootstrap
.\.venv\Scripts\python.exe scripts/real_rca.py data/causrca --preonset
.\.venv\Scripts\python.exe scripts/real_rca.py data/causrca --score mean-shift  # degenerate, see above
```

The JSON contains `matrix` (per-cell point estimates), `bootstrap` (per-cell
intervals against TRUE-GRAPH and PCMCI), `published_rows`, and `run_scores`
(per-run AP@1/AP@3 for every method and convention, tagged with the experiment
cluster). `run_scores` is the input to the clustered bootstrap, so the interval
can be recomputed without rerunning discovery.
