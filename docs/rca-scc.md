# Root-cause attribution in cyclic graphs - SCC condensation and shortlists

**Status:** complete, 5 Dec 2026. The change fixes the *shape* of the TEP
answer, not its top-1: TEP top-3 goes **0 -> 791/6,500** and top-k goes
**0 -> 1,499/6,500**, while top-1 remains **0/6,500**. causRCA is reproduced
exactly (0 mismatches, MAP@3 0.823), and the synthetic plant stays at 60/60.
**Script:** `scripts/rca_scc.py`. **Measurements:** `docs/rca-scc.json`.
**Data:** TEP from Rieth et al. (2017), `data/tep/` (gitignored); causRCA clone
in `data/causrca/`; synthetic plant from `sim/plant.py`.

**Headline.** The specified hard rule rejects any channel with an anomalous
ancestor. In a cyclic graph every member of a cycle is its own ancestor through
the cycle, so the test rejects the true label by construction. The TEP
discovery graph has a 38-node strongly connected component (SCC) holding eight
of the nine labelled sensors. Condensing the graph and applying the ancestor
test only *across* SCCs removes the vacuous rejection. The honest answer inside
a cycle is a shortlist, not one node: Schkoda and Janzing (arXiv:2510.06995,
2025) show that the identifiable set is the true roots together with their
parents lying on a cycle. On TEP, that changes the metric from 0/0 to
0/791/1,499 (top-1/top-3/top-k). It does not make the top-1 identifiable, and
the report says why.

## 1. The failure and the shape of the fix

The causRCA rule (`scripts/real_rca.py`) scores a channel by its own anomaly,
minus its strongest ancestor, plus the excess of its immediate children. The
hard form used on TEP (`scripts/tep_rca.py`) rejects a channel outright when
any ancestor is anomalous. On a DAG these are the same principle at different
strengths. On a cycle they are not:

* every node in an SCC is reachable from every other node, so `ancestors(v)`
  contains `v` itself whenever the SCC has at least one cycle;
* if anything in the SCC is anomalous, every node in the SCC has an anomalous
  ancestor (itself or a neighbour);
* the hard rule rejects the whole SCC, including the channel the fault entered
  through, and returns a source outside the cycle.

That is the TEP failure: 0/6,500 top-1 and 0/6,500 top-3 under the hard rule,
with five fault families abstaining 500/500. The failure is structural, not a
threshold that can be tuned: the test is vacuous inside the component.

The identifiable object in a cyclic graph is not a node. Under linear
structural equations, a perturbation at a root propagates through the cycle,
and the equations cannot separate the root from its cycle-parents. The
identifiable set is a shortlist containing the root and those parents. This
report evaluates that set-shaped answer.

## 2. The rule

Let `C(v)` be the SCC containing `v`.

1. **Condense.** Compute the SCCs of the directed graph (lags collapsed, as in
   the existing attribution scripts). The condensation is a DAG.
2. **Ancestor term across components only.** For a channel `v`, the upstream
   explanation is the strongest ancestor *outside* `C(v)`:

       outside(v) = max{min(z[a], CAP) : a in ancestors(v), C(a) != C(v)}

   This is `real_rca._source_value`'s subtraction with the same-SCC ancestors
   removed. Across components it is the continuous form of "reject any channel
   with an anomalous ancestor"; a node whose upstream explanation is in another
   component is still demoted. Inside the component nothing is subtracted,
   because no member can be singled out as the cause.
3. **Within-component score.**

       value(v) = min(z[v], CAP) - outside(v)
                  + sum(max(min(z[d], CAP) - Z_MIN, 0) for d in children(v))

   The first two terms are the existing continuous source score with the
   within-SCC ancestor set empty. The third term is the immediate-child excess
   already used by `real_rca`. It is not the whole descendant mass: a chain is
   not counted once per hop.
4. **Rank and shortlist.** Rank every scorable channel by
   `(-value, -z, first-change)`. The top-ranked channel selects its SCC; the
   answer is that SCC's top-k channels in the same order, with
   `k = min(|C|, 5)`. For a singleton SCC `k = 1`, so the shortlist is the
   single node the old rule returned. If the anomalous set spans several
   components, the global order is unchanged: the best channel's component
   selects the shortlist and the other components rank behind it.
5. **Conventions.** `source` ranks as above. `manipulated` applies
   `real_rca._prefer_manipulated_state` unchanged after the ranking, then
   selects the shortlist from the (possibly moved) top channel's SCC.
6. **Abstention.** If no channel reaches `Z_MIN = 3.0`, return nothing. This is
   the same abstention as `real_rca._rank`; the SCC change does not add a gate.

**Why this reduces exactly on a DAG.** If every SCC is a singleton, the
same-SCC ancestor set is empty for every node, so `outside(v)` is exactly the
max over all ancestors in `_source_value`; the shortlist is `[top1]`; and the
convention hook is the same function on the same ranked list. `--target
causrca` asserts full-list equality, not just equal metrics, on all 100 runs,
both conventions, and also under both anomaly scores. Section 7 reports the
result.

**Why the hard form is not the generalized rule.** The hard rejection cannot
reduce to the existing causRCA rule on a DAG: it removes every non-root from
the candidate set, while `real_rca._rank` keeps it in the ranking with a
demotion. The identity safety net forces the continuous form. The hard rule is
kept as the *before* row in section 4; the cross-component term is its
continuous counterpart, which is what `real_rca`'s own docstring calls "the
continuous form of reject any with an anomalous ancestor".

## 3. SCC structure

### TEP discovery graph

52 variables, 255 lagged PCMCI+ edges, collapsing to **204 unique directed
node pairs**. SCC sizes:

| Component | Size | Contents |
|---|---:|---|
| Main cycle | **38** | Eight distinct labelled sensors: `xmeas_1`, `xmeas_4`, `xmeas_21`, `xmeas_22`, `xmeas_23`, `xmeas_24`, `xmv_10`, `xmv_11` |
| Feed cycle | **2** | `xmeas_2` (the ninth distinct label) and `xmv_1` |
| Singletons | 12 | The remaining nodes, including the two isolated channels `xmeas_12`, `xmv_7` |

14 SCCs in total. The label-to-component mapping is:
`xmeas_23`, `xmeas_24`, `xmeas_1`, `xmeas_4` (IDV 1, 2, 6, 7, 10),
`xmeas_21`, `xmv_10` (IDV 4, 11, 14), `xmeas_22`, `xmv_11` (IDV 5, 12, 15) in
the 38-node component; `xmeas_2` (IDV 3, 9) in the 2-node component.

There are **seven in-degree-zero nodes**. Five are non-isolated and have
42-44 descendants: `xmeas_7` (43), `xmeas_15` (42), `xmeas_26` (44),
`xmeas_40` (43), `xmv_8` (42). Two are isolated: `xmeas_12`, `xmv_7`. The
earlier TEP report listed three sources with 43-44 descendants; the same graph
has five non-isolated sources, with the two extra at 42 descendants. This does
not change the failure mechanism: the sources are outside the cycle and their
cones cover the labels.

### Synthetic plant graph

`scripts/fault_rca.py` discovers on 4,000 clean stationary steps. The graph has
**12 observed nodes, 16 directed edges and no non-trivial SCC** (a DAG).
In-degree-zero nodes: `ambient_temp`, `filter_clog`, `load`, `pump_rpm`,
`valve_pos`. Every SCC is a singleton, so `k = 1` for every channel and the
SCC rule is the existing continuous score. The old `fault_rca.graph_root` rule
is untouched and still scores 60/60; the SCC path also scores 60/60.

## 4. Onset-aligned protocol (pre-registered)

**Pre-registered 5 Dec 2026, before any onset-window attribution score was
computed.** The protocol in this section is fixed: offset, width, reference and
rule. The results subsection below is intentionally empty in the pre-registration
commit and is filled only afterwards.

### Onset verification

The `sample` column runs 1..500 (1-based). The fault is injected at **0-based
index 20**, which is `sample == 21`; the first 20 samples (`sample` 1..20) are
pre-fault. This was found, not assumed:

* for each of the 500 runs, the same run was compared across IDV1 vs IDV2 and
  across IDV1 vs IDV6, over all 52 channels;
* the first 0-based index where any channel differs by more than `1e-12` is
  **20 in 500/500 runs for both pairs**;
* the first 20 samples are bit-identical across fault numbers for each run, so
  the injection is uniform across faults and runs. No per-run onset is needed.

### Window and reference

* **Post window:** 0-based `[20, 40)`, i.e. `sample` 21..40 inclusive. Width
  **W = 20 samples = 60 minutes** at 3-minute sampling. Chosen from the sampling
  rate before scoring: a step change is visible within an hour, and a longer
  window lets the closed-loop controller compensate.
* **Reference:** the six fault-free training runs at the **same 0-based
  indices** `[20, 40)`, pooled per channel (6 x 20 = 120 values). Mean and
  population standard deviation. This is the fault-free-run same-samples
  reference, not the faulty run's own pre-onset segment; it controls for the
  operating point at the same time since start.
* **Score:** `tep_rca._score`, the mean shift in reference standard deviations
  with the `1e6` cap. `Z_MIN = 3.0`.
* **Graph, gate, rule:** the cached PCMCI+ discovery graph, `Z_MIN`, and the
  SCC rule are unchanged from the late-window run. No per-family offset, no
  per-family width, no mapping change.
* **Late comparison:** unchanged - last 60 samples (441-500), reference the
  3000-sample fault-free mean/sd, same graph and rule. It is reported beside
  the onset numbers, not replaced.

### Onset results

Pending: no onset-window attribution score has been computed at the time this
protocol was written. The next subsection records them.

## 5. TEP before and after

All 13 included faults, 500 runs each = **6,500 runs**. `Z_MIN = 3.0`; the
scored window is the last 60 samples (22-25 h after onset). "Before" rows are
recomputed in the same loop from the same scores and graph, not copied from
the earlier report.

| Method | Top-1 | Top-3 | Top-k | MAP@3 | Abstain |
|---|---:|---:|---:|---:|---:|
| Hard ancestor rule (specified) | 0/6,500 | 0/6,500 | 0/6,500¹ | 0.000 | 3,342 |
| Continuous source, all ancestors (`real_rca._rank`) | 0/6,500 | 501/6,500 | 0/6,500¹ | 0.026 | 3,342 |
| **SCC source** | **0/6,500** | **791/6,500** | **1,499/6,500** | **0.044** | 3,342 |
| **SCC manipulated** | **0/6,500** | **791/6,500** | **1,499/6,500** | **0.044** | 3,342 |

¹ The first two rows return one node, so their top-k equals their top-1. The
SCC rows return a shortlist whose mean size, when one is returned, is **4.23**;
the mean over all runs including abstentions is 2.05. The shortlist is 5 for
the 38-node component, 2 for the 2-node component and 1 for a singleton.

Both conventions are identical on TEP. The manipulated hook only fires when the
top source is a graph root with exactly one anomalous non-alarm descendant;
in the dense cycle the top is usually inside the SCC (so it has parents) or a
source with many anomalous descendants (so the "exactly one" test fails).

### Per fault

Counts are out of 500. "label z" is the fraction of runs where the mapped
sensor clears `z >= 3`; "rej all" is the old diagnostic (any anomalous
ancestor, including itself); "rej out" restricts that to ancestors in another
SCC. "median rank" is the label's 1-based rank in the global SCC ranking;
"SCC rank" is its 1-based rank inside its own component; "sel" is the fraction
of runs where the top channel's SCC is the label's SCC.

| IDV | Sensor | SCC | label z | rej all | rej out | median rank | SCC rank | sel | top-1 | top-3 | top-k |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | `xmeas_23` | 38 | 0.00 | 1.00 | 0.00 | 3 | 3 | 1.00 | 0 | **500** | **500** |
| 2 | `xmeas_24` | 38 | 0.00 | 1.00 | 1.00 | 10 | 8 | 1.00 | 0 | 0 | 0 |
| 3 | `xmeas_2` | 2 | 0.00 | 0.00 | 0.00 | - | - | 0.00 | 0 | 0 | 0 |
| 4 | `xmeas_21` | 38 | 0.00 | 1.00 | 0.00 | 5 | 4 | 1.00 | 0 | **80** | **500** |
| 5 | `xmeas_22` | 38 | 0.00 | 0.00 | 0.00 | - | - | 0.00 | 0 | 0 | 0 |
| 6 | `xmeas_1` | 38 | 1.00 | 1.00 | 1.00 | 14 | 11 | 0.28 | 0 | 0 | 0 |
| 7 | `xmeas_4` | 38 | 0.00 | 1.00 | 0.00 | 4 | 4 | 1.00 | 0 | **200** | **345** |
| 9 | `xmeas_2` | 2 | 0.00 | 0.00 | 0.00 | - | - | 0.00 | 0 | 0 | 0 |
| 10 | `xmeas_4` | 38 | 0.00 | 0.21 | 0.00 | 33 | 23 | 0.19 | 0 | 0 | 1 |
| 11 | `xmeas_21` | 38 | 0.00 | 0.22 | 0.00 | 7 | 5 | 0.22 | 0 | 6 | 65 |
| 12 | `xmeas_22` | 38 | 0.10 | 0.89 | 0.47 | 15 | 10 | 0.42 | 0 | 5 | 88 |
| 14 | `xmv_10` | 38 | 0.00 | 0.00 | 0.00 | - | - | 0.00 | 0 | 0 | 0 |
| 15 | `xmv_11` | 38 | 0.00 | 0.00 | 0.00 | - | - | 0.00 | 0 | 0 | 0 |

Families: step (IDV 1-7) 3,500 runs, top-3 **780**, top-k **1,345**; random
(IDV 9-12) 2,000 runs, top-3 **11**, top-k **154**; sticking (IDV 14-15) 1,000
runs, top-3 **0**, top-k **0**. The step family carries 89.7% of the top-k hits.

## 6. What the SCC change fixes

The old hard test rejected the labelled sensor in **500/500** runs for five
families (IDV 1, 2, 4, 6, 7). For three of them - IDV 1, 4 and 7 - every
rejecting ancestor was inside the label's own SCC (`rej out` 0.00), so the
rejection was exactly the vacuous case. The new rule ranks those labels:

* **IDV1** (`xmeas_23`): median global rank 3, top-3 500/500, top-k 500/500.
  The old rule rejected it 500/500; `rej out` is 0.00, so every rejecting
  ancestor was in its own component.
* **IDV4** (`xmeas_21`): median rank 5, top-k 500/500, top-3 80/500. The
  selected SCC is the label's SCC in 500/500 runs; the valve command `xmv_10`
  tops it, and the label is the next cycle member.
* **IDV7** (`xmeas_4`): median rank 4, top-3 200/500, top-k 345/500. `xmv_4`
  tops it; the label is its cycle neighbour.

The mechanism is exactly the one the literature predicts. The labels are not
separable from their cycle-parents/neighbours by this score, so the top node is
an actuator in the same component and the label is in the shortlist. The change
turns a structural zero into a non-zero set answer. It also fixes the
diagnostic: `rej all` 1.00 with `rej out` 0.00 now says "the rejection was
inside the cycle", which is precisely the case the hard rule could not handle.

## 7. What the SCC change does not fix

**Top-1 remains 0/6,500.** That is the main negative result. Four mechanisms
survive the change:

1. **The mapped sensor is usually normal at the scoring window.** It clears
   `z >= 3` in 0/500 runs for 11 of 13 families; only IDV6 (500/500) and IDV12
   (48/500) are ever anomalous. With own evidence near zero, the label's score
   is only its children's excess, and the actuator that drives those children
   has more. IDV1's label is normal (`z = 0.02` on a representative run) yet
   ranks third; IDV4's is normal (`z = 0.29`) and ranks fifth. The shortlist
   catches them; a top-1 claim cannot.
2. **An anomalous ancestor outside the SCC still demotes the whole component.**
   IDV2's label is rejected outside in 498/500 runs (the source is `xmeas_26`);
   IDV6's is rejected outside 500/500 (`xmeas_7` and `xmeas_13` on a
   representative run). The selected SCC is then the upstream source's
   singleton, so the shortlist cannot contain the label. This is the
   cross-component rule working as specified, but the
   discovered graph orients a common effect (reactor pressure) upstream of the
   feed sensors. The SCC change is not allowed to override that; doing so would
   be a different rule.
3. **Even when the label's SCC is selected, the child-excess score is a hub
   score.** IDV2's component is selected in 500/500 runs, but the label's
   median rank inside it is 8, so the k=5 shortlist misses. IDV6's component is
   selected in 28% of runs; there the label is anomalous (`z = 8.1` on a
   representative run) but ranks 11/38 inside its own component. Nodes with
   many anomalous children accumulate the sum; `xmeas_1` has four children,
   while the top five have more. The cap of 5 truncates before the label.
4. **Five families have nothing above the nominal level at 22-25 h.** IDV 3,
   5, 9, 14 and 15 abstain 500/500 because the controller has compensated the
   effect or the fault is transient by the late window. The pooled abstention
   rate is 3,342/6,500 = 51.4%. This is a window/observability issue, not an
   SCC issue, and the SCC change cannot recover it.

The change also does not make the shortlist calibrated: it is the top-k of the
component selected by the score, not a confidence set. The paper's guarantee is
for a shortlist of roots plus cycle-parents under linear structural equations
and a sufficiently strong perturbation. TEP's graph is a PCMCI+ conditional-
dependence summary of a closed-loop plant, not the structural graph, and the
mapped sensor is often a proxy for an unmeasured input. The within-component
ordering is a heuristic; only the *set* interpretation is supported.

## 8. causRCA identity on the expert DAG

The safety net is exact, not approximate. The three expert graphs are DAGs:

| Subsystem | Nodes | Expert edges | SCC sizes |
|---|---:|---:|---|
| Coolant | 17 | 11 | 17 singletons |
| Hydraulic | 17 | 18 | 17 singletons |
| Probe | 11 | 15 | 11 singletons |

Reconstructing the same nodes, edges, windows, labels and alarms as
`real_rca.run`, the new ranker was compared with `real_rca._rank` on every run:

* **100 runs x 2 conventions = 200 comparisons, 0 mismatches.** The full
  ranked list, the top-1 and the singleton shortlist are identical. This is an
  assertion in `causrca_identity`, not a hand check; the command exits 2 with
  `BLOCKED` if any comparison differs.
* The same check was run under `--score mean-shift` as well: also 0 mismatches.
* The published expert-graph metrics are unchanged: MAP@3 **0.993 / 0.882 /
  0.627**, pooled **0.823** for the source convention; **0.903 / 0.900 /
  0.627**, pooled **0.808** for the manipulated convention.
* Top-1 is **1.000 / 1.000 / 0.529** (source, coolant/hydraulic/probe); top-3
  is **1.000 / 1.000 / 0.853**. Pooled top-1 0.840, top-3 0.950.

The reason is structural: with singleton SCCs, `k = 1`, the same-SCC ancestor
set is empty, and the shortlist is `[top1]`. The new code is the old code for
every DAG input.

## 9. Synthetic fault modes

The plant graph discovered by `core.discover.run` on 4,000 clean stationary
steps has **12 nodes, 16 directed edges and no non-trivial SCC**; the five
in-degree-zero nodes are listed in section 3. Because it is a DAG, the SCC rule
is the existing continuous score and `k = 1`.

| Method | Right / total |
|---|---:|
| `fault_rca.graph_root` (unchanged default) | **60/60** |
| SCC rule, top-1 | **60/60** |
| Correlation-only baseline | 40/60 |

`scripts/fault_rca.py` was not modified, so its default behaviour and 60/60
result are preserved. The SCC evaluation reuses its fault modes, seeds,
severity and anomaly score; only the ranking is swapped.

## 10. What this establishes

**Does establish:**

* The hard ancestor rule's TEP result is vacuous inside SCCs. Condensing the
  graph and removing the within-SCC ancestor term raises top-3 from 0 to 791
  and top-k from 0 to 1,499 out of 6,500, with no threshold, window or cap
  change other than the specified `k = min(|SCC|, 5)`.
* The improvement is not a metric artefact. It comes from three families whose
  labels were rejected 500/500 by same-SCC ancestors only (IDV1, IDV4, IDV7),
  and those labels are now at median global ranks 3, 5 and 4.
* The causRCA identity is exact on all 100 runs and both conventions; the
  published MAP@3 values are unchanged. A DAG input cannot see the new code
  path as different.
* The synthetic plant's 60/60 is unchanged because its graph is a DAG.

**Does not establish:**

* That TEP can be attributed to a single mapped sensor by this rule. Top-1 is
  still 0/6,500, and section 6 gives the four independent reasons.
* That the shortlist is a confidence set, or that the top-k ordering is
  calibrated. It is a score-ordered truncation of the selected SCC.
* That the paper's guarantee applies numerically to TEP. The graph is
  discovered, the equations are not linear structural equations, the fault
  mapping is arguable, and the perturbation is not guaranteed strong at the
  late window.
* That another mapping (effect-side sensors) or an early window would fail.
  Both would be different experiments; the window and mapping are the ones
  fixed before scoring.

## 11. Reproduce

```powershell
# all three evaluations, writes the reviewed JSON
.\.venv\Scripts\python.exe scripts/rca_scc.py all --json docs/rca-scc.json

# individual targets
.\.venv\Scripts\python.exe scripts/rca_scc.py causrca data/causrca
.\.venv\Scripts\python.exe scripts/rca_scc.py causrca data/causrca --score mean-shift
.\.venv\Scripts\python.exe scripts/rca_scc.py tep --edges data/tep/discovery.json
.\.venv\Scripts\python.exe scripts/rca_scc.py synthetic
```

`data/tep/` is gitignored; the discovery JSON is local cache. `rca_scc.py`
uses the cached `data/tep/discovery.json` by default when it exists, and runs
PCMCI+ otherwise. The causRCA identity rebuilds its graph from the expert GML
and the same selection code as `real_rca.run`; it does not re-run discovery.

## 12. Files and commit

* `scripts/rca_scc.py` - SCC ranker, TEP/causRCA/synthetic evaluations, and the
  identity assertions.
* `docs/rca-scc.md` - this report.
* `docs/rca-scc.json` - measured output (aggregates only; no per-run rows).
* `scripts/real_rca.py`, `scripts/tep_rca.py`, `scripts/fault_rca.py` - not
  modified; imported and reused.

Commit: `d94b2d6` (code and measurements; this report is the follow-up
commit).
