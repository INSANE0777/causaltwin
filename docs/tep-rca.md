# TEP root-cause attribution - does the causRCA rule transfer?

**Status:** complete, 5 Dec 2026. Data loaded from Harvard Dataverse, all 6,500
scored runs processed, no blocked step.
**Script:** `scripts/tep_rca.py`.
**Data:** Rieth et al. (2017), Harvard Dataverse `doi:10.7910/DVN/6C3JR1`,
training files in `data/tep/` (gitignored, not committed).

**Headline.** On 6,500 TEP runs from 13 fault families, the specified graph rule
returns the mapped sensor **0 times in the top 1 and 0 times in the top 3**. The
no-graph baseline returns it **4 times in the top 1 and 33 times in the top 3**.
The rule is not merely uninformative; it is worse than ignoring the graph. The
cause is structural, not the continuous analog fault shape: PCMCI+ on normal
TEP yields a **38-node strongly connected component** that contains eight of
the nine labelled sensors, and every label has at least 44 ancestors. The
ancestor test rejects the labels by construction and returns a source node,
most often reactor pressure (`xmeas_7`). The continuous source score that
causRCA actually uses also gets **0/6,500 top-1**; its 501 top-3 hits are
500/500 on IDV(1), where the mapped sensor is normal at the scoring window,
plus one on IDV(12). TEP has no ground-truth graph, so discovery
cannot be scored for precision, recall or SHD; qualitatively, it fails to
support the rule.

## Question

causRCA's faults are binary occupancy flags and instantaneous control logic.
Its attribution rule worked on a sparse expert graph whose labels were graph
roots. TEP is 52 continuous analog variables, 21 classic fault scenarios, and a
closed-loop control system. Does the same rule transfer, or did the causRCA
result depend on the binary, root-labelled shape of its faults?

This report answers that with the rule exactly as specified: reject any channel
with an anomalous ancestor, then pick the surviving channel with the most
anomalous descendants.

## 1. Data provenance

The dataset is Rieth, Amsel, Tran and Cook, "Additional Tennessee Eastman
Process Simulation Data for Anomaly Detection Evaluation", Harvard Dataverse,
DOI [10.7910/DVN/6C3JR1](https://doi.org/10.7910/DVN/6C3JR1), version 1,
released 2017-07-06. The two training files were downloaded from the Dataverse
access API and parsed with `pyreadr` 0.5.9 (no R installation):

| File | Dataverse file id | Bytes | MD5 (Dataverse) | SHA-256 (local) |
|---|---|---:|---|---|
| `TEP_FaultFree_Training.RData` | 3031241 | 24,678,017 | `ec126484534331f85001d8c4ebce6d17` | `12D1055B852763FAC09EF36BD7C9612A800C8BF7B6F75F344D12119206F9E940` |
| `TEP_Faulty_Training.RData` | 3031242 | 494,063,194 | `c5f594d54c47e620ff877feb58407fda` | `058DF8BD90C5F575F44D2F6085BDD3BC3662E3E9CC25A50E34AF42BE3748952B` |

Direct URLs actually used:

- `https://dataverse.harvard.edu/api/access/datafile/3031241`
- `https://dataverse.harvard.edu/api/access/datafile/3031242`

Both MD5s matched the Dataverse metadata; the SHA-256 values are the local
hashes. The classic Downs & Vogel `d00.dat` / `d01_*.dat` mirror was not used
for any number in this report.

**What was used.** The fault-free training file has **500 runs x 500 samples**
(250,000 rows) and the faulty training file has **500 runs for each of
IDV(1)..IDV(20)** (5,000,000 rows), sampled every 3 minutes. Runs are
independent simulations with non-overlapping seeds. The training fault is
introduced at `t = 0`; each run is 25 h long. The scored window is the **last 60
samples (samples 441-500, 22-25 h after onset)**.

- **Normal reference and discovery:** the first six fault-free training runs
  concatenated, `T = 3000`, 52 variables. The seams are at samples 500, 1000,
  ..., 2500. This is a stated deviation forced by the data: a single training
  run has only 500 samples, and the specified `T = 3000` cannot be reached from
  one training run. The six runs are independent stationary normal operation,
  so the concatenation is not synthetic data, but the seams are real
  discontinuities.
- **Attribution:** all 500 runs of each included fault, 13 faults = **6,500
  runs**. No run was subsampled.
- **Variables:** `xmeas_1..xmeas_41` (41 measured variables) and
  `xmv_1..xmv_11` (11 manipulated variables), 52 columns. In this dataset
  `xmeas_7` is reactor pressure, `xmeas_8` reactor level, `xmeas_9` reactor
  temperature, `xmeas_21` reactor cooling water outlet temperature, `xmeas_22`
  separator cooling water outlet temperature.
- **Not used:** the 960-sample testing files (837 MB faulty, 47 MB fault-free).
  They have the same 500-runs-per-fault design but a fault onset at 8 h; the
  training files already give the 500-run design at 500 samples per run. This
  is a protocol choice, not a claim that testing and training are equivalent.
- **Absent:** IDV(21) is not in the Rieth training files, which cover IDV(1-20)
  only. The classic 21st fault is therefore not scored.

## 2. Discovery on normal operation

PCMCI+ with ParCorr, `tau_min=0`, `tau_max=2`, `pc_alpha=0.05`, on the
52-variable, `T=3000` normal series. The uncapped 52-variable PC phase was still
testing conditioning sets of 14 variables after 14 minutes, and a first capped
attempt still regressed on 53 predictors because tigramite adds all lagged
parents. The reported run uses `max_conds_dim=3` and
`max_conds_py=max_conds_px=max_conds_px_lagged=3`. Those caps are runtime
concessions, not attribution parameters; they are the one place the discovery
protocol departs from `core.discover.run`'s defaults.

| Quantity | Value |
|---|---:|
| Variables | 52 |
| Samples | 3,000 |
| Directed edges | **255** |
| Edges by lag | 43 at lag 0, 107 at lag 1, 105 at lag 2 |
| Unique directed node pairs | 204 |
| Reciprocal pairs | 24 (26 nodes) |
| Non-trivial SCCs | 2 (sizes 38 and 2) |
| Nodes on a cycle | 40 / 52 |
| Graph density (directed) | 0.077 |
| Wall time | **828.4 s (13.8 min)** |

The graph is not empty. It is dense and cyclic: two non-trivial strongly
connected components (38 and 2 nodes) put 40 of the 52 nodes on cycles.
There are three source nodes with in-degree 0 and 43-44 descendants:
`xmeas_7` (reactor pressure), `xmeas_26` (reactor feed composition D) and
`xmeas_40` (product composition G). Eight of the nine distinct labelled
sensors (`xmeas_1`, `xmeas_4`, `xmeas_21`, `xmeas_22`, `xmeas_23`, `xmeas_24`,
`xmv_10`, `xmv_11`) are in the 38-node component, each with 44 nodes that can
reach it, including itself. The ninth, `xmeas_2` (D feed flow), is in the
2-node component and has 46 ancestors. Every label therefore has at least 44
ancestors; in a graph with this much feedback the hard ancestor test has almost
no chance to leave a label standing.

Top 20 edges by `|val_matrix|` (partial correlation; all admitted by the MCI
test at `pc_alpha=0.05`):

| Source | Target | Lag | Strength |
|---|---|---:|---:|
| `xmeas_30` | `xmv_6` | 2 | 0.9741 |
| `xmeas_30` | `xmeas_10` | 2 | 0.9660 |
| `xmeas_7` | `xmeas_13` | 0 | 0.9412 |
| `xmeas_26` | `xmv_1` | 2 | 0.7817 |
| `xmeas_26` | `xmeas_2` | 2 | 0.7609 |
| `xmeas_27` | `xmeas_3` | 2 | 0.6659 |
| `xmeas_27` | `xmv_2` | 2 | 0.6611 |
| `xmv_6` | `xmeas_10` | 1 | 0.5582 |
| `xmeas_10` | `xmv_6` | 1 | 0.5492 |
| `xmv_6` | `xmeas_10` | 2 | 0.5114 |
| `xmeas_10` | `xmv_6` | 2 | 0.5019 |
| `xmeas_9` | `xmv_10` | 0 | 0.4711 |
| `xmv_6` | `xmeas_10` | 0 | 0.4228 |
| `xmeas_26` | `xmeas_21` | 2 | 0.3772 |
| `xmeas_5` | `xmv_5` | 0 | 0.3705 |
| `xmeas_1` | `xmv_3` | 2 | 0.3701 |
| `xmeas_11` | `xmeas_18` | 0 | 0.3450 |
| `xmv_3` | `xmeas_1` | 2 | 0.3373 |
| `xmv_9` | `xmeas_19` | 1 | 0.3157 |
| `xmeas_19` | `xmv_9` | 1 | 0.2939 |

The top edges are plausible process/control links: purge-gas composition drives
the purge valve, reactor pressure drives separator pressure, feed composition
drives feed flow. But the graph is a summary of conditional dependence under
feedback, not a fault-propagation DAG. Pairs such as `xmv_6 -> xmeas_10` and
`xmeas_10 -> xmv_6` at several lags are control loops. The source nodes are
process variables (pressure, composition), not the inputs the faults manipulate.

**Can discovery be scored?** No. TEP has no published ground-truth graph for the
52-variable closed-loop data, so precision, recall and SHD are undefined. What
can be said is qualitative and negative for this rule: the graph's ancestor
relation is not a causal order (40/52 nodes are on cycles), the labels are not
roots, and the roots are not labels. That is a failure to support the rule, not
a measured discovery error.

## 3. The mapping: fault ID to the sensor that observes the manipulated input

TEP fault descriptions name a manipulated stream, composition, temperature or
valve. Most of those quantities are not measured directly. The table maps each
fault to the single sensor that most directly observes the named input, with
the alternative a reviewer is most likely to prefer. **Twelve of the thirteen
mappings are marked arguable.** Only IDV(6), a loss of A feed measured by A feed
flow, is a direct measurement.

| IDV | Process description | Mapped sensor | Sensor description | Arguable? | Why / alternative |
|---:|---|---|---|---:|---|
| 1 | A/C feed ratio, B composition constant (stream 4) | `xmeas_23` | reactor feed composition A | yes | Stream 4 has no composition analyzer; A in reactor feed is the nearest single analyzer. `xmeas_25` (C) and `xmeas_4` (stream 4 flow) are equally defensible. |
| 2 | B composition, A/C ratio constant (stream 4) | `xmeas_24` | reactor feed composition B | yes | B is measured in reactor feed, downstream of stream 4 mixing. `xmeas_4` is the alternative. |
| 3 | D feed temperature (stream 2) | `xmeas_2` | D feed flow | yes | No temperature sensor on stream 2; the flow of the affected stream is the nearest measurement. `xmeas_9` (reactor temperature) is the effect-side alternative. |
| 4 | Reactor cooling water inlet temperature | `xmeas_21` | reactor cooling water outlet temperature | yes | The inlet temperature is not measured; the outlet is the only sensor on that stream. `xmv_10` is the valve command. |
| 5 | Condenser cooling water inlet temperature | `xmeas_22` | separator cooling water outlet temperature | yes | The inlet temperature is not measured; the outlet is the only sensor on that stream. `xmv_11` is the valve command. |
| 6 | A feed loss (stream 1) | `xmeas_1` | A feed flow | no | Direct measurement of stream 1. |
| 7 | C header pressure loss, reduced stream 4 availability | `xmeas_4` | A and C feed flow | yes | The header pressure is not measured; stream 4 flow is the nearest observable. `xmeas_6` (reactor feed rate) is downstream. |
| 9 | D feed temperature, random variation (stream 2) | `xmeas_2` | D feed flow | yes | Same mapping and caveat as IDV(3). |
| 10 | C feed temperature, random variation (stream 4) | `xmeas_4` | A and C feed flow | yes | No stream 4 temperature sensor; the stream 4 flow is the nearest measurement. |
| 11 | Reactor cooling water inlet temperature, random variation | `xmeas_21` | reactor cooling water outlet temperature | yes | Same mapping and caveat as IDV(4). |
| 12 | Condenser cooling water inlet temperature, random variation | `xmeas_22` | separator cooling water outlet temperature | yes | Same mapping and caveat as IDV(5). |
| 14 | Reactor cooling water valve sticking | `xmv_10` | reactor cooling water flow valve command | yes | `xmv_10` is the valve command, not the measured valve position. `xmeas_21` is the effect-side alternative. |
| 15 | Condenser cooling water valve sticking | `xmv_11` | condenser cooling water flow valve command | yes | `xmv_11` is the valve command, not the measured valve position. `xmeas_22` is the effect-side alternative. |

Excluded faults and why:

| IDV | Reason |
|---:|---|
| 8 | A, B and C feed composition vary together (stream 4). The input is a three-vector; no single analyzer observes it. |
| 13 | Reaction kinetics drift is a rate parameter, not a stream or valve; no sensor observes it directly. |
| 16-20 | Undisclosed faults; no defensible mapping. |
| 21 | Valve position fixed at steady state; not present in the Rieth et al. training files (IDV 1-20 only). |

The mapping is the main uncertainty in this experiment. A reviewer who maps an
IDV to an effect-side sensor (reactor temperature for a D feed temperature
fault, separator pressure for a condenser fault) will get different numbers.
The reported result is therefore a test of **input-side** attribution, which is
what the task specifies, not a claim that TEP cannot be diagnosed at all.

## 4. Protocol

- **Anomaly score.** For each channel, `z = |mean(last 60 samples of the fault
  run) - mean(normal reference)| / sd(normal reference)`. This is
  `scripts/real_rca.py`'s mean-shift statistic with the normal run as the
  reference window; `Z_MIN = 3.0` is imported from `real_rca` unchanged. No
  gate is applied to the ranking; `z >= 3` is the nominal level used by the
  rules.
- **Graph rule (specified).** All channels start as candidates. A channel with
  an anomalous ancestor (any `z >= 3` channel that can reach it in the directed
  graph with lags collapsed) is rejected. A survivor is retained only if it is
  itself anomalous or has an anomalous descendant; a normal channel with no
  anomalous descendant is not a causal claim. Survivors are ranked by the
  number of anomalous descendants, then by own `z`, then by name. Rejected
  channels are not eligible for top-3. If no channel is anomalous, or every
  retained candidate is rejected, the rule abstains and the run is a miss.
- **Baseline.** Rank every channel by `z`, no graph, ties by name. It always
  returns an answer, even when nothing clears the nominal level; that is the
  point of the comparison.
- **Metrics.** Top-1 is the mapped sensor at rank 1; top-3 is the mapped sensor
  anywhere in the first three. AP@3 is causRCA's `calculate_apk` with a single
  true variable, so it is `1/rank` for a rank-1..3 hit and 0 otherwise; it is
  reported as a ranking-sensitive secondary. Ties and abstentions are misses.
- **No tuning.** The 60-sample window and `Z_MIN` were fixed before scoring.
  No per-fault threshold, no per-family window, no label-specific swap. The
  only computational concession is the discovery conditioning cap in section 2.

## 5. Results

### Per fault

Counts are runs out of 500. "label z>=3" is the fraction of runs where the
mapped sensor itself clears the nominal level; "label rejected" is the fraction
where it has an anomalous ancestor (which can be true even when the label is
normal); "abstain" is the graph rule returning nothing.

| IDV | sensor | arg | label z>=3 | label rejected | graph top-1 | graph top-3 | base top-1 | base top-3 | abstain |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | `xmeas_23` | yes | 0/500 | 500/500 | 0/500 | 0/500 | 0/500 | 0/500 | 0/500 |
| 2 | `xmeas_24` | yes | 0/500 | 500/500 | 0/500 | 0/500 | 0/500 | 0/500 | 0/500 |
| 3 | `xmeas_2` | yes | 0/500 | 0/500 | 0/500 | 0/500 | 0/500 | 0/500 | 500/500 |
| 4 | `xmeas_21` | yes | 0/500 | 500/500 | 0/500 | 0/500 | 0/500 | 0/500 | 0/500 |
| 5 | `xmeas_22` | yes | 0/500 | 0/500 | 0/500 | 0/500 | 0/500 | 0/500 | 500/500 |
| 6 | `xmeas_1` | no | 500/500 | 500/500 | 0/500 | 0/500 | 0/500 | 0/500 | 0/500 |
| 7 | `xmeas_4` | yes | 0/500 | 500/500 | 0/500 | 0/500 | 0/500 | 5/500 | 0/500 |
| 9 | `xmeas_2` | yes | 0/500 | 0/500 | 0/500 | 0/500 | 0/500 | 1/500 | 500/500 |
| 10 | `xmeas_4` | yes | 0/500 | 104/500 | 0/500 | 0/500 | 2/500 | 14/500 | 396/500 |
| 11 | `xmeas_21` | yes | 0/500 | 108/500 | 0/500 | 0/500 | 0/500 | 0/500 | 392/500 |
| 12 | `xmeas_22` | yes | 48/500 | 446/500 | 0/500 | 0/500 | 1/500 | 8/500 | 54/500 |
| 14 | `xmv_10` | yes | 0/500 | 0/500 | 0/500 | 0/500 | 1/500 | 5/500 | 500/500 |
| 15 | `xmv_11` | yes | 0/500 | 0/500 | 0/500 | 0/500 | 0/500 | 0/500 | 500/500 |

### Per family and pooled

| Family | Faults | Runs | Graph top-1 | Graph top-3 | Baseline top-1 | Baseline top-3 |
|---|---|---:|---:|---:|---:|---:|
| Step | 1-7 | 3,500 | 0 | 0 | 0 | 5 |
| Random | 9-12 | 2,000 | 0 | 0 | 3 | 23 |
| Sticking | 14-15 | 1,000 | 0 | 0 | 1 | 5 |
| **Pooled** | **13** | **6,500** | **0** | **0** | **4** | **33** |

Pooled rates: graph rule **0.000 / 0.000** (top-1 / top-3); baseline
**0.0006 / 0.0051**. Pooled AP@3: graph 0.0000, baseline 0.0024. The baseline's
four top-1 hits are IDV(10) two, IDV(12) one and IDV(14) one; its 33 top-3 hits
are IDV(7) five, IDV(9) one, IDV(10) fourteen, IDV(12) eight and IDV(14) five.

### What the graph rule actually returns

The graph rule's modal answer is a small set of graph sources and hubs, not the
fault inputs:

- `xmeas_7` (reactor pressure) is the top-1 answer in 166/500 IDV(1) runs,
  193/500 IDV(4), **500/500 IDV(6)**, 212/500 IDV(7), 38/500 IDV(11) and
  311/500 IDV(12).
- `xmeas_26` (reactor feed composition D) is the answer in 498/500 IDV(2) runs.
- `xmeas_40` and `xmeas_39` (product compositions G and F) take most of the
  rest of IDV(1), IDV(4), IDV(7), IDV(10), IDV(11) and IDV(12).
- The rule abstains in **500/500** runs for IDV(3), IDV(5), IDV(9), IDV(14) and
  IDV(15), and in 396/500, 392/500 and 54/500 for IDV(10), IDV(11) and
  IDV(12) respectively.

This is the mechanism in one place: the labelled sensors are inside the SCCs
(eight in the 38-node component, one in the 2-node component), so the hard
ancestor test rejects them whenever an anomalous channel can reach them; the
survivors are the source nodes outside, and the source with the most anomalous
descendants is reactor pressure. The rule is answering "which graph source has the largest
anomalous cone?", not "which sensor was manipulated?".

### Sensitivity: the continuous source score

The discrete rejection rule above is not the continuous score that
`real_rca._rank` uses. Re-running the same scores and graph through that score
(no gate, all channels ranked) gives:

| Method | Top-1 | Top-3 |
|---|---:|---:|
| Specified hard graph rule | 0/6,500 | 0/6,500 |
| Continuous source score (`real_rca._rank`) | 0/6,500 | 501/6,500 |
| Baseline | 4/6,500 | 33/6,500 |

The continuous score's 501 top-3 hits are **500/500 on IDV(1)** plus one on
IDV(12). On IDV(1) the mapped sensor `xmeas_23` is normal at the scoring window
(label z>=3 in 0/500 runs); it reaches the top three through the graph's
descendant term, because its children are anomalous. That is a right answer for
the wrong reason: the rule would send an operator to a sensor that is not
anomalous. The continuous score does not recover the manipulated input as the
top cause in any family.

### Window sensitivity

The last window is the specified protocol, but five families have no channel
clearing `z=3` by 22-25 h (the controller has compensated them, or the effect
is transient), so the graph abstains. To
check that the low rates are not only a late-window artefact, the same baseline
was computed on earlier 60-sample windows (exploratory, not the protocol): at
samples 20-80 after onset, only IDV(7) (top-3 0.770) and IDV(12) (0.104) exceed
3%; every other family is at or below 2.8%. At samples 60-120, IDV(12) is 0.050
and every other family is at or below 2.6%. The mapped sensors are not top-3
even early for most families; the late window lowers the absolute rates but
does not create the conclusion.

## 6. Comparison to causRCA: does the rule transfer, and at what cost?

**It does not transfer, and the cost is total.** On causRCA's expert graph the
continuous source rule reached pooled top-1 0.840 / top-3 0.950 / MAP@3 0.823,
against a correlation-only baseline of MAP@3 0.563; the graph was worth about
26 MAP@3 points. On TEP's discovered graph the specified graph rule reaches
**0/6,500 top-1 and 0/6,500 top-3**, against a baseline of 4/6,500 and 33/6,500.
The rule does not just fail to add value; it removes the baseline's few hits.
The mechanism is visible in the diagnostics: the labels sit inside strongly
connected components (eight in a 38-node component, one in a 2-node
component), so the ancestor test rejects them whenever anything in the
component is anomalous, and the survivors are graph sources with 43-44
descendants. The
rule then returns reactor pressure in 500/500 IDV(6) runs, where the labelled A
feed flow is anomalous in 500/500 runs. The fault is continuous, strongly
visible and correctly measured, and the rule still answers a different
question.

**causRCA was special because its labels were graph roots, not because its
faults were binary.** Its `manipulatedVars` were pump/filter flags and position
commands in a sparse, acyclic expert graph (11/18/15 edges); the source rule's
ancestor rejection was built for exactly that shape, where the label is the
upstream node and the effects are its descendants. TEP's manipulated inputs are
mostly unmeasured feed compositions, cooling-water inlet temperatures and valve
commands; the sensor that observes the input is downstream of the controller
and often driven back to normal. The discovered graph is the opposite of the
expert graph: 255 lagged edges, 40/52 nodes on cycles, and source nodes that
are reactor pressure and compositions rather than fault inputs. The
binary-versus-continuous distinction is not the explanation: IDV(6) is a
continuous step, its sensor is anomalous at `z ~ 8` in every run, and the rule
still fails because the label is not a graph root, while IDV(1) is the one
family where the continuous score gets top-3 hits in bulk and the label is
normal. The
boundary condition is the graph's orientation and the label's position, not the
fault's analog shape.

## 7. What this does and does not establish

**Does establish:**

- With a 52-variable PCMCI+ graph learned from normal TEP and the specified
  hard ancestor rule, sensor-level attribution of TEP's manipulated inputs
  fails: 0/6,500 top-1 and 0/6,500 top-3, worse than the 4/6,500 and 33/6,500
  no-graph baseline.
- The failure is structural. The graph has a 38-node SCC containing eight of
  the nine labelled sensors and a 2-node SCC containing the ninth; every label
  has at least 44 ancestors. The rule's survivors are graph sources with 43-44
  descendants; the modal answer is reactor pressure. The labels are rejected
  before their own anomaly is considered.
- The continuous source score does not rescue it: 0/6,500 top-1, and 500 of
  its 501 top-3 hits are on a family where the mapped sensor is normal at the
  scoring window.
- The binary-versus-continuous fault shape is not the blocker. The one family
  with a strongly anomalous mapped sensor (IDV(6), continuous step, 500/500
  anomalous) is still rejected 500/500.

**Does not establish:**

- That TEP cannot be diagnosed or attributed by any method. The test is one
  rule, one mapping and one discovered graph.
- That PCMCI+ is a bad discovery method on TEP. There is no ground truth, so
  precision, recall and SHD are undefined; the graph may be a reasonable
  summary of conditional dependence and still be unusable as a fault graph.
- That an effect-side mapping would fail. A reviewer who maps IDV(1) to
  `xmeas_4`, or a temperature fault to its downstream temperature, is testing a
  different question.
- That the rates generalize beyond these 13 families and this one normal
  reference. The 6,500 runs are a census of the available runs, not a
  probability sample of TEP faults; the families are not independent.
- That the hard discrete rule is equivalent to causRCA's continuous score. The
  continuous sensitivity is reported separately; it also has 0 top-1 hits.

## 8. Limitations

- **The mapping is the largest uncertainty.** Twelve of thirteen mappings are
  arguable. TEP's manipulated inputs are mostly unmeasured disturbances; the
  mapped sensor is a proxy, often downstream of the controller. The reported
  result is input-side attribution, as specified, not a claim about
  effect-side diagnosis.
- **The normal reference is six concatenated runs.** `T=3000` cannot be reached
  from one 500-sample training run. The seams are discontinuities, and the
  normal SD includes between-run variation. A within-run SD would inflate the
  z-scores and could change individual rankings; it would not fix the SCC or
  the label-position problem.
- **The last window is a protocol choice, and it is late.** Five families have
  no channel clearing `z=3` by 22-25 h (the controller has compensated them, or
  the effect is transient); the graph abstains in every run. The
  exploratory early-window baseline shows the labels are still mostly not
  top-3, but the absolute rates would be higher for IDV(7) and IDV(12) with an
  onset window. The window was not tuned to the result.
- **Discovery is capped.** `max_conds_dim=3` and the three lagged-parent caps
  are runtime concessions. The uncapped run did not finish in 14 minutes. The
  graph may be denser or differently oriented than an uncapped run; the SCC
  structure is the property that matters for the rule, and the caps do not
  create cycles by themselves.
- **No ground truth for discovery.** TEP cannot be scored for precision,
  recall or SHD. The discovery section is qualitative: 255 edges, 38-node SCC,
  source nodes that are not labels.
- **The graph rule's hard rejection is not causRCA's soft subtraction.** The
  task specifies the hard rule; the continuous score is a sensitivity, not the
  primary. The hard rule's abstention behaviour (five families at 500/500) is
  part of the specified comparison.
- **Training files, not testing files.** The 960-sample testing files were not
  used. The training fault is active from `t=0`; the scored window is 22-25 h
  after onset. A testing-file protocol with an 8 h onset would be a different
  experiment.
- **IDV(21) is absent and eight faults are excluded.** Thirteen of the classic
  21 scenarios are scored; the rest have no defensible single sensor, are
  undisclosed, or are not in the dataset.

## 9. Reproduce

```powershell
# once, in the repo venv
uv pip install --python .venv\Scripts\python.exe pyreadr

# place the two RData files under data\tep\; see section 1 for URLs/checksums
.\.venv\Scripts\python.exe scripts/tep_rca.py --mapping

# attribution using the cached discovery (fast, <1 min plus data load)
.\.venv\Scripts\python.exe scripts/tep_rca.py `
    --edges data/tep/discovery.json --json $env:TEMP\tep-rca.json

# full run, including the 52-variable PCMCI+ discovery (~14 min)
.\.venv\Scripts\python.exe scripts/tep_rca.py --json $env:TEMP\tep-rca.json
```

`data/tep/` is gitignored; the discovery JSON and RData files are local cache,
not part of the commit. The script verifies the two MD5s before loading.
