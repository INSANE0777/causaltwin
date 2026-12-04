# Root-cause attribution in cyclic graphs - SCC condensation and shortlists

**Status:** complete (second pass), 5 Dec 2026. The first pass scored 22-25 h
after onset, when the mapped sensor is usually back to normal. That was a
protocol defect. With the pre-registered onset window (section 4), TEP top-1
is **88/6,500 (1.35%)**, top-3 **1,606/6,500**, top-k **1,801/6,500**; the late
window gives 0/791/1,499. causRCA is reproduced exactly (0 mismatches, MAP@3
0.823), and the synthetic plant stays at 60/60.
**Script:** `scripts/rca_scc.py`. **Measurements:** `docs/rca-scc.json`.
**Data:** TEP from Rieth et al. (2017), `data/tep/` (gitignored); causRCA clone
in `data/causrca/`; synthetic plant from `sim/plant.py`.

**Headline.** The hard rule rejects any channel with an anomalous ancestor. In
a cyclic graph every member of a cycle is its own ancestor through the cycle,
so the test rejects the true label by construction. The TEP discovery graph has
a 38-node strongly connected component (SCC) holding eight of the nine labelled
sensors. Condensing the graph and applying the ancestor test only *across* SCCs
removes the vacuous rejection. The honest answer inside a cycle is a shortlist,
not one node: Schkoda and Janzing (arXiv:2510.06995, 2025) show that the
identifiable set is the true roots together with their parents lying on a
cycle.

The onset-aligned window changes the empirical answer. Top-1 becomes non-zero
(88/6,500), but nine families still return no top-1 hit. The remaining failures
are cross-component ancestors (IDV1, IDV7), a normal mapped sensor with an
actuator hub on top (IDV4, IDV11), and no channel above the gate at onset
(IDV3, IDV9, IDV10, IDV14, IDV15). The shortlist remains the right shape for
those.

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

That is the TEP failure at the late window: 0/6,500 top-1 and 0/6,500 top-3
under the hard rule, with five fault families abstaining 500/500 at 22-25 h.
The failure is structural, not a threshold that can be tuned: the test is
vacuous inside the component.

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

* for each of the 500 runs, IDV1's block was compared with each of the other
  12 included fault families, over all 52 channels;
* the first 20 samples (`sample` 1..20) are **exactly equal** in all
  6,000 comparisons (12 pairs x 500 runs); the first 0-based index where any
  channel differs by more than `1e-12` is **20** in all 6,000 comparisons;
* the injection is therefore uniform across all included faults and runs. No
  per-run onset is needed.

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

Pre-registration commit: `c665a72` (the protocol above was committed before
these numbers were computed). Counts are out of 6,500 runs. "Top-k" is the
selected SCC's shortlist; the hard and continuous rows return one node, so their
top-k equals their top-1.

| Protocol | Method | Top-1 | Top-3 | Top-k | MAP@3 | Abstain |
|---|---|---:|---:|---:|---:|---:|
| late | hard ancestor rule | 0 | 0 | 0 | 0.000 | 3,342 |
| late | continuous, all ancestors | 0 | 501 | 0 | 0.026 | 3,342 |
| late | **SCC source** | **0** | **791** | **1,499** | **0.044** | 3,342 |
| onset | hard ancestor rule | 0 | 0 | 0 | 0.000 | 3,423 |
| onset | continuous, all ancestors | 71 | 1,001 | 71 | 0.070 | 3,423 |
| onset | **SCC source** | **88** | **1,606** | **1,801** | **0.113** | 3,423 |
| onset | **SCC manipulated** | **88** | **1,606** | **1,804** | **0.113** | 3,423 |

Late -> onset, SCC source: top-1 **0 -> 88**, top-3 **791 -> 1,606**, top-k
**1,499 -> 1,801**, MAP@3 **0.044 -> 0.113**. The onset hard rule is still
0/0 with 3,423 abstentions: the vacuous rejection is not a window artefact.

Families (SCC source, top-1/top-3/top-k counts):

| Family | Runs | Late | Onset |
|---|---:|---:|---:|
| Step (IDV 1-7) | 3,500 | 0/780/1,345 | **87/1,508/1,563** |
| Random (IDV 9-12) | 2,000 | 0/11/154 | **1/98/237** |
| Sticking (IDV 14-15) | 1,000 | 0/0/0 | 0/0/1 |

Per fault (counts out of 500; `z` is the fraction of runs where the mapped
sensor clears `z >= 3`; rank and SCC rank are 1-based medians):

| IDV | Sensor | SCC | onset z | onset rank | onset SCC rank | onset t1/t3/tk | late z | late t1/t3/tk |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | `xmeas_23` | 38 | **1.00** | 8 | 6 | 0/0/0 | 0.00 | 0/500/500 |
| 2 | `xmeas_24` | 38 | 0.03 | 5 | 4 | **11/39/77** | 0.00 | 0/0/0 |
| 3 | `xmeas_2` | 2 | 0.00 | - | - | 0/0/0 | 0.00 | 0/0/0 |
| 4 | `xmeas_21` | 38 | 0.00 | 5 | 4 | 0/50/495 | 0.00 | 0/80/500 |
| 5 | `xmeas_22` | 38 | **0.62** | 2 | 2 | **9/419/491** | 0.00 | 0/0/0 |
| 6 | `xmeas_1` | 38 | **1.00** | 2 | 2 | **67/500/500** | 1.00 | 0/0/0 |
| 7 | `xmeas_4` | 38 | **1.00** | 3 | 2 | 0/500/0 | 0.00 | 0/200/345 |
| 9 | `xmeas_2` | 2 | 0.00 | - | - | 0/0/0 | 0.00 | 0/0/0 |
| 10 | `xmeas_4` | 38 | 0.00 | 29 | 19 | 0/0/0 | 0.00 | 0/0/1 |
| 11 | `xmeas_21` | 38 | 0.00 | 7 | 5 | 0/4/118 | 0.00 | 0/6/65 |
| 12 | `xmeas_22` | 38 | 0.05 | 3 | 3 | **1/94/119** | 0.10 | 0/5/88 |
| 14 | `xmv_10` | 38 | 0.00 | 34 | 24 | 0/0/1 | 0.00 | 0/0/0 |
| 15 | `xmv_11` | 38 | 0.00 | 40 | 29 | 0/0/0 | 0.00 | 0/0/0 |

**Answer: yes.** Onset-aligned top-1 is **88/6,500 (1.35%)**, all of it from
IDV6 (67), IDV2 (11), IDV5 (9) and IDV12 (1). The other nine families still
return no top-1 hit.

**Which families still fail, and why.**

* **IDV1 (`xmeas_23`) and IDV7 (`xmeas_4`): cross-component ancestor.** Both
  labels are anomalous in 500/500 onset runs (`z` 1.00), but both are rejected
  outside their SCC in 500/500. The top-1 is `xmeas_7` (498/500 for IDV1,
  500/500 for IDV7), whose singleton component is selected. IDV1's label is at
  median global rank 8, so no top-3 either. IDV7's label is at global rank 3,
  so top-3 is 500/500, but the selected component is `xmeas_7`'s singleton and
  the shortlist is size 1, so top-k is 0. That is the clearest top-3/top-k gap:
  the global list contains the label, the selected SCC does not.
* **IDV4 (`xmeas_21`) and IDV11 (`xmeas_21`): normal label, actuator on top.**
  The mapped sensor never clears `z >= 3` at onset (0/500). IDV4's top-1 is the
  valve command `xmv_10` in 493/500 runs; the label is median SCC rank 4 and
  enters the top-k in 495/500, but not top-1. IDV11 abstains in 310/500 and
  returns `xmv_10` in 171/500; top-k is 118/500, top-1 0.
* **IDV3 (`xmeas_2`), IDV9 (`xmeas_2`), IDV10 (`xmeas_4`), IDV14 (`xmv_10`)
  and IDV15 (`xmv_11`): no channel above the fixed gate at onset.** They
  abstain 490/500 (473/500 for IDV10), with label `z` 0.00. This is not the SCC
  rule; the score has nothing above `Z_MIN = 3.0` to rank.
* **IDV12 (`xmeas_22`): marginal.** The label clears `z >= 3` in 24/500 runs
  (5%); the rule abstains 316/500 and returns the label top-1 once, top-3 94
  and top-k 119. It is a hit, not a family success.

The onset protocol therefore fixes the *observability* half of the late-window
failure (11 of 13 families had a normal label at 22-25 h; at onset only 5
families have no channel above the gate), but it does not fix the
cross-component orientation or the hub scoring. The paper's shortlist position
is the right answer for the remaining families where the label is anomalous but
an outside source is selected, and for those where an actuator carries the
anomaly instead of the mapped input.

## 5. Late-window protocol (previous)

The late protocol is unchanged from the first pass: last 60 samples (sample
441-500), reference the 3000-sample fault-free mean/sd, same graph and rule. Its
pooled rows are the "late" rows in section 4: hard 0/0, continuous 0/501, SCC
source 0/791/1,499, MAP@3 0.044, abstain 3,342. The per-fault late columns are
in the section 4 table.

The late-window top-1 is 0 because the mapped sensor has usually returned to
normal by 22-25 h: it clears `z >= 3` in 0/500 runs for 11 of 13 families; only
IDV6 (500/500) and IDV12 (48/500) are anomalous. With no own evidence, the
label's score is only child excess, so the actuator that drives those children
ranks above it. The late top-3 hits on IDV1 (500) and IDV7 (200) are exactly
that: the mapped sensor is normal, but its children are anomalous. They are a
right answer for the wrong reason. The onset protocol in section 4 removes that
confound by scoring while the sensor is still affected.

At onset, the manipulated convention differs from the source convention only in
the shortlist tail: 1,801 vs 1,804 top-k, with identical top-1 and top-3. The
hook fires rarely because the top channel is usually inside the 38-node SCC (so
it has parents) or a source with many anomalous descendants.

## 6. What the SCC change fixes

**At onset, the SCC rule is what turns the score into top-1 hits.** The hard
ancestor rule is 0/6,500 even at onset (3,423 abstentions); the continuous
all-ancestor score is 71/1,001 (top-1/top-3); the SCC rule is 88/1,606, with
1,801 top-k. Relative to the continuous score, the SCC change adds 17 top-1
hits and 605 top-3 hits: IDV2 0 -> 11, IDV5 0 -> 9, IDV12 0 -> 1, while IDV6
drops 71 -> 67 (net +17). The shortlist also catches labels that are not top-1
but are cycle-neighbours of the selected actuator: IDV4 top-k 495/500, IDV5
491/500, IDV6 500/500, IDV11 118/500, IDV12 119/500.

The late-window comparison shows the same structural fix at a window where the
label is usually normal: top-3 0 -> 791 and top-k 0 -> 1,499. The onset
protocol shows what the structural fix is worth once the label is observable:
88 top-1 and 1,606 top-3.

The diagnostics make the mechanism explicit. A label that is anomalous at
onset is often rejected by an **outside** ancestor, not by its own cycle
(IDV1/IDV7), and a label that is normal still reaches the shortlist through
its anomalous children (IDV4, and IDV12 in most runs). IDV5 is the mixed case:
its label is anomalous in 62% of runs, ranks median 2 inside the 38-node SCC,
and reaches top-3 419/500 and top-k 491/500. The SCC rule is doing what it was
designed to do: remove the vacuous within-cycle rejection and return the
cycle's best set. It does not make the cycle's top node the mapped sensor.

## 7. What the SCC change does not fix

**Onset top-1 is 88/6,500, not 6,500: nine families return no top-1 hit.**
Three mechanisms, all visible in the section 4 table:

1. **Cross-component ancestor (IDV1, IDV7).** Both labels are anomalous in
   500/500 onset runs, but `rej out` is 500/500. The top-1 is `xmeas_7`
   (498/500 for IDV1, 500/500 for IDV7), whose singleton component is selected.
   IDV1's label is at median global rank 8, so no top-3. IDV7's label is at
   rank 3, so top-3 is 500/500, but the selected component is `xmeas_7`'s
   singleton and the shortlist is size 1, so top-k is 0. This is the
   cross-component rule working as specified; the discovered graph orients
   reactor pressure upstream of the feed sensors, so the common effect wins.
2. **Normal label, actuator hub (IDV4, IDV11).** The mapped sensor never clears
   the gate (0/500). IDV4's top-1 is `xmv_10` in 493/500 runs; the label is
   median SCC rank 4, so top-k is 495/500 but top-1 is 0. IDV11 abstains in
   310/500 and returns `xmv_10` in 171/500; top-k is 118/500, top-1 0. The
   child-excess sum is a hub score, and the valve command is the hub.
3. **Nothing above the gate (IDV3, IDV9, IDV10, IDV14, IDV15).** They abstain
   490/500 (473/500 for IDV10), with label `z` 0.00. The fixed `Z_MIN = 3.0`
   has nothing to rank. This is observability, not the SCC rule.
4. **IDV12 is marginal.** The label clears `z >= 3` in 24/500 runs (5%), the
   rule abstains 316/500, and returns the label top-1 once, top-3 94 and top-k
   119. It is a hit, not a family success.

The top-3/top-k gap for IDV7 is the shortlist rule's known boundary: top-3 is
the global ranked list, while top-k is the selected SCC's top-k. When a
singleton source is first, the shortlist is size 1 even if the label is third
globally. A union over all anomalous components would change that, but it is a
different rule and was not evaluated here.

The change also does not make the shortlist calibrated: it is the top-k of the
component selected by the score, not a confidence set. The paper's guarantee is
for a shortlist of roots plus cycle-parents under linear structural equations
and a sufficiently strong perturbation. TEP's graph is a PCMCI+ conditional-
dependence summary of a closed-loop plant, not the structural graph, and the
mapped sensor is often a proxy for an unmeasured input. The within-component
ordering is a heuristic; only the *set* interpretation is supported.

**Is the shortlist the final word for this dataset?** For the five families
with nothing above the gate and the two with a normal label under an actuator
hub, yes: the data support a set, not a point. For IDV1/IDV7 the shortlist is
also the honest answer, but the selected component is the wrong one because the
discovered graph orients a common effect upstream; that is a graph problem, not
a shortlist problem. For IDV2, IDV5, IDV6 and IDV12 the point is identifiable
often enough to report top-1 (11, 9, 67 and 1 hits). So the shortlist is the
final word for the failures, not for the whole dataset.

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

* The hard ancestor rule's TEP result is vacuous inside SCCs. At the late
  window, condensing the graph and removing the within-SCC ancestor term raises
  top-3 from 0 to 791 and top-k from 0 to 1,499 out of 6,500; at the
  pre-registered onset window it raises top-1 from 0 to 88, top-3 from 791 to
  1,606 and top-k from 1,499 to 1,801, with MAP@3 0.044 -> 0.113.
* The onset window, not the SCC rule alone, is what makes the label observable:
  the hard rule is still 0/6,500 at onset, while the continuous score is 71/6,500
  and the SCC score is 88/6,500. The late-window top-1 failure was therefore
  partly a protocol defect: at 22-25 h the mapped sensor is normal in 11 of 13
  families; at onset only five families have nothing above the fixed gate.
* The remaining nine top-1 failures have identifiable causes: cross-component
  ancestors (IDV1, IDV7), a normal label under an actuator hub (IDV4, IDV11),
  and no channel above the gate at onset (IDV3, IDV9, IDV10, IDV14, IDV15).
  IDV12 is a marginal one-hit family.
* The causRCA identity is exact on all 100 runs and both conventions; the
  published MAP@3 values are unchanged. A DAG input cannot see the new code
  path as different.
* The synthetic plant's 60/60 is unchanged because its graph is a DAG.

**Does not establish:**

* That TEP can be attributed to a single mapped sensor for every family by
  this rule. Onset top-1 is 88/6,500, not 6,500; nine families return zero.
  Section 7 gives the three mechanisms.
* That the onset window is optimal, or that another width would not score
  better. W = 20 was fixed from the sampling rate before scoring; no width
  sweep was run.
* That the shortlist is a confidence set, or that the top-k ordering is
  calibrated. It is a score-ordered truncation of the selected SCC.
* That the paper's guarantee applies numerically to TEP. The graph is
  discovered, the equations are not linear structural equations, the fault
  mapping is arguable, and the perturbation is not guaranteed strong even at
  onset.
* That another mapping (effect-side sensors) or a different window would fail.
  Both would be different experiments; the mapping is unchanged and the window
  is the pre-registered one.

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
PCMCI+ otherwise. The TEP command reports the late and onset protocols side by
side; the onset offset and width are fixed in the script as `ONSET_INDEX = 20`
(0-based) and `ONSET_WINDOW = 20`. The causRCA identity rebuilds its graph from
the expert GML and the same selection code as `real_rca.run`; it does not
re-run discovery.

## 12. Files and commit

* `scripts/rca_scc.py` - SCC ranker, TEP/causRCA/synthetic evaluations, and the
  identity assertions.
* `docs/rca-scc.md` - this report.
* `docs/rca-scc.json` - measured output (aggregates only; no per-run rows).
* `scripts/real_rca.py`, `scripts/tep_rca.py`, `scripts/fault_rca.py` - not
  modified; imported and reused.

Commits: `d94b2d6` (SCC rule and late measurements), `c665a72` (onset
pre-registration; the protocol was committed before the onset numbers), and the
results commit that contains this report and the regenerated JSON.
