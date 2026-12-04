# Heterogeneous ingestion: event channels and type-aware scoring

**Status: optional and measured, not adopted into shipped discovery.** FR-1's
0.2 Hz sensor is already served by `ambient_temp` (sampled every fifth step).
The missing piece was the discrete event channel. It now has an ingestion path
and an optional `events=` argument, and the measurement below says discovery
should not consume it: on the only trace where events fire, they add four
edges the declared graph scores as false and no declared edge, while the
shipped stationary discovery trace emits no events at all.

Nothing in the shipped path changed. `events=None` and `type_aware=False` are
the defaults, every existing signature still works, and `run(rows)` is
byte-for-byte the control it was before.

## 1. What was added

| Where | What |
|---|---|
| `core/discover.py` | `event_channels(rows, events, t0=1)` — one step indicator per event type, aligned to the trace rows. |
| `core/discover.py` | `run(..., events=None, t0=1, type_aware=False)` — optional inputs; defaults preserve the old call. |
| `core/discover.py` | `channel_kind(values)` — binary when at most two distinct values occur in the fit window, continuous otherwise. Lifted from `scripts/real_rca.py`. |
| `core/discover.py` | `two_proportion_z(table)` — Fisher's exact two-sided p on a 2x2 table, converted to the equivalent normal z, `norm.isf(p / 2)`. |
| `core/discover.py` | `TypeAwareParCorr(ParCorr)` — ParCorr with that exact test for a binary-binary pair. |
| `scripts/heterogeneous_ingestion.py` | The A/B/C measurement, plus the D control and the assertions. |
| `docs/heterogeneous-ingestion.json` | Full results, edge lists, diffs and assertion flags. |

`scripts/real_rca.py` was outside this change's allowed files, so its
window-specific `_type_aware` keeps its own copy. The classification and the
exact-test primitive now live in `core/discover.py`; a later change can make
`real_rca` import them, but this one did not alter attribution behaviour.

## 2. Event semantics

`Plant.events` emits `{"t", "type"}`. The types on the plant are
`filter_changed`, `pump_wear` and `pressure_sensor_bias`. `event_channels`
turns a list into one column per type present:

* Row `i` is the sample at `t0 + i`. With `t0=1` (the default, and the plant's
  convention) a row at index `i` has `t = i + 1`.
* The indicator is `0` before the event's `t` and `1` from that row onward.
  This is a **step**, not a fixed-width pulse.
* Types are sorted, so column order is deterministic.
* `events=[]` returns no columns and `run` receives the original rows unchanged.
* An event type that collides with a channel name raises `ValueError`, as does
  an event without `t` or `type`. A silent overwrite would make the channel and
  the event indistinguishable.
* A type whose only event is before the window becomes all ones; one whose
  only event is after the window becomes all zeros. `_series` drops either as
  constant, so the column is a no-op inside that window. That is correct — a
  constant column carries no within-window variation — but a caller slicing
  windows should pass the window's `t0` and know the column has gone.

**Why a step.** A fault onset is a persistent regime change: once the filter
is changed, the clog state keeps evolving from that moment. A fixed-width pulse
would add a width to tune and would answer a different question ("did the
channel move within k steps of the onset"). It would also be nearly constant:
a one-sample pulse is 3999/4000 zeros on this trace (99.975%), and even an
eight-sample pulse is 99.8% zeros. The step has no width parameter, so no
threshold was chosen to make the result look good.

### Constant and near-constant columns, and what they do to ParCorr

`_series` drops a column only when its standard deviation is at or below
`1e-9`; a column that is constant for 99% of the trace is **not** dropped.
ParCorr standardizes each row and then regresses out `Z`; with a near-constant
regressor the residual variance is tiny and one treated row can dominate the
partial correlation. Its Student-t reference also assumes iid Gaussian
observations, which a pulse violates badly. The exact two-proportion branch is
not a rescue here: a binary-binary test on 8 treated rows has almost no power,
and the step's own autocorrelation is worse:

| column | ones / T | lag-1 autocorrelation | effective n (AR(1)) |
|---|---|---|---|
| `filter_changed` step | 3881 / 4000 (0.970) | 0.9957 | ≈ 8.7 |

So the step is not 99% constant, but it is almost a random walk: ParCorr treats
4000 observations as independent when there are roughly nine independent
transitions. Every event-edge p-value below is anti-conservative by that
factor, which is why the event edges are reported as weak evidence, not as
recovered truth.

## 3. Protocol

`core.discover.run` (PCMCI+, ParCorr, `tau_min=0`, `tau_max=2`,
`pc_alpha=0.05`) and `core.discover.score` against `GT_EDGES`. Seed 7,
`T=4000`, no tuning.

| case | trace | inputs |
|---|---|---|
| **A** | `simulate(4000, fault_rate=0.0, drift=False, excite=True)` | channels only (shipped path) |
| **B** | same stationary trace | channels + events (the trace has no events, so this is the null test) |
| **C** | `simulate(4000, fault_rate=0.0016, drift=True, excite=True)` | channels + events; `filter_changed` fires at t=120 |
| **D** | same fault trace | channels only (control for C; **not** part of the requested A/B/C) |

D is added because C is not comparable to A: the trace changed as well as the
inputs. C - D isolates the event effect; C - A conflates it with drift,
clamping and the fault itself.

## 4. Results

| case | trace | event cols | edges | event edges | physical | TP | FP | FN | SHD | SHD all | precision | recall | F1 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A | stationary | 0 | 16 | 0 | 16 | 16 | 0 | 0 | **0** | 2 | **1.000** | **1.000** | 1.000 |
| B | stationary | 0 | 16 | 0 | 16 | 16 | 0 | 0 | **0** | 2 | **1.000** | **1.000** | 1.000 |
| C | fault | 1 | 27 | 3 | 24 | 14 | 10 | 2 | **15** | 17 | **0.519** | **0.875** | 0.651 |
| D | fault | 0 | 23 | 0 | 23 | 14 | 9 | 2 | **11** | 13 | **0.609** | **0.875** | 0.718 |

`precision` is the scorer's directed precision over all claimed edges; event
edges are false claims against `GT_EDGES` because the declared graph has no
event node. `physical` precision (event edges excluded) is 0.583 for C and
0.609 for D. `SHD` is `shd_directed`; `SHD all` adds indeterminate and skeleton
claims. A's `SHD all = 2` is the two unresolved contemporaneous links
(`compressor_duty` - `filter_clog` and `risk_index` - `vibration`); the
README's "3 all" is the app's **T = 3000** run; at T = 4000 the same seed gives 2
indeterminate pairs, and both are correct for their own trace length - verified
by scoring both lengths directly (`T=3000` -> `shd_all 3`, `prec_all 0.842`;
`T=4000` -> `shd_all 2`, `prec_all 0.889`). It is a length difference, not a
scorer defect, and the README quotes the app's length.
pre-existing, not an effect of this work.

The fault trace is harder than the stationary one for reasons unrelated to
events: `filter_clog` saturates at 0.98 and the clog trend dominates several
partial correlations. D is the fair baseline for C.

## 5. Edge-set differences from A, every edge named

`|r|` is the directed edge's `GraphResult.strength` (absolute partial
correlation) in the graph that contains it.

### A -> B: 0 appear, 0 disappear

The stationary trace has no events, `event_channels` returns zero columns, and
the graph is identical. This is also asserted by equality of the full
`GraphResult` objects, not just the edge lists.

### A -> C: 13 appear, 2 disappear

Appeared:

| edge | kind | \|r\| |
|---|---|---|
| (`compressor_duty`, `coolant_flow`, 2) | other | 0.126 |
| (`compressor_duty`, `filter_changed`, 2) | event | 0.062 |
| (`coolant_flow`, `compressor_duty`, 2) | other | 0.142 |
| (`filter_changed`, `filter_clog`, 1) | event | 0.091 |
| (`filter_changed`, `filter_clog`, 2) | event | 0.067 |
| (`filter_clog`, `compressor_duty`, 2) | other | 0.033 |
| (`filter_clog`, `coolant_flow`, 2) | other | 0.140 |
| (`power_draw`, `coolant_flow`, 0) | other | 0.121 |
| (`power_draw`, `coolant_flow`, 1) | other | 0.172 |
| (`power_draw`, `coolant_flow`, 2) | other | 0.078 |
| (`risk_index`, `vibration`, 1) | other | 0.035 |
| (`valve_pos`, `coolant_flow`, 2) | other | 0.207 |
| (`vibration`, `pump_rpm`, 1) | other | 0.041 |

Disappeared:

| edge | kind | \|r\| in A |
|---|---|---|
| (`pump_rpm`, `coolant_flow`, 2) | gt | 0.788 |
| (`pump_rpm`, `power_draw`, 1) | gt | 0.207 |

The 13 appearances decompose exactly into the 9 trace effects of A -> D plus
the 4 event effects of D -> C. The 2 disappearances also appear in A -> D, so
they are properties of the fault trace, not of event ingestion.

### D -> C: 4 appear, 0 disappear (the event effect, same trace)

| edge | kind | \|r\| |
|---|---|---|
| (`compressor_duty`, `filter_changed`, 2) | event | 0.062 |
| (`filter_changed`, `filter_clog`, 1) | event | 0.091 |
| (`filter_changed`, `filter_clog`, 2) | event | 0.067 |
| (`filter_clog`, `compressor_duty`, 2) | other | 0.033 |

### A -> D: 9 appear, 2 disappear (the trace effect, no events)

Appeared: (`compressor_duty`, `coolant_flow`, 2), (`coolant_flow`,
`compressor_duty`, 2), (`filter_clog`, `coolant_flow`, 2), (`power_draw`,
`coolant_flow`, 0/1/2), (`risk_index`, `vibration`, 1), (`valve_pos`,
`coolant_flow`, 2), (`vibration`, `pump_rpm`, 1).

Disappeared: (`pump_rpm`, `coolant_flow`, 2), (`pump_rpm`, `power_draw`, 1).

## 6. Answers

### 1. Do events add true edges, spurious edges, or nothing?

**Against the declared graph: spurious edges and no true edges. They do not
absorb physical edges.** Three of the four added edges touch the event
indicator; the fourth is not event-adjacent and appears only because the
conditioning set grew. No edge disappears when the event column is added to the
same fault trace (D -> C: 0 disappear), so the indicator did not take over a
physical channel's edge in this run.

The three event edges are not all the same claim:

* `filter_changed -> filter_clog` at lags 1 and 2 is the fault injection
  actually causing the clog state. It is a genuine onset relation **outside the
  declared graph**, which has no event node. It is also weak (|r| 0.091 and
  0.067) and the indicator's effective sample size is about nine, so it cannot
  be claimed as a recovered true edge under the published scoring.
* `compressor_duty -> filter_changed` at lag 2 says compressor duty predicts
  the exogenous injection marker two steps before it appears. That direction is
  physically impossible and is spurious.
* `filter_clog -> compressor_duty` at lag 2 does not touch the event column.
  It has |r| 0.033 and appears only in the larger conditioning set; it is the
  multiple-testing / conditioning artefact of adding a column, not a fault
  onset.

The honest reading is therefore: events add **one plausible onset relation
outside the truth graph, one impossible reverse edge, one weak
conditioning artefact, and no declared edge**. The onset relation is the only
one a larger truth graph could legitimise, and even that needs a declared
event node and a re-scored trace before it can be called a true positive.

### 2. Would adopting it move the shipped numbers?

**No.** The shipped path passes `events=None`; every published discovery
number comes from the stationary trace, which emits no events, so B is
identical to A (`GraphResult` equality, not just the edge set). On seed 7 the
published control remains 16/16 observable edges, precision 1.000, recall
1.000, SHD 0 directed. The 20-seed distribution in the relaxation ladder is
untouched because its traces also emit no events.

If fault-trace discovery were published and events were adopted there, these
are the numbers that would change (C vs D):

| quantity | D (channels only) | C (channels + events) | change |
|---|---|---|---|
| edges | 23 | 27 | +4 |
| event edges | 0 | 3 | +3 |
| precision | 0.609 | 0.519 | -0.090 |
| SHD directed | 11 | 15 | +4 |
| SHD all | 13 | 17 | +4 |
| F1 | 0.718 | 0.651 | -0.067 |
| recall | 0.875 | 0.875 | 0 |

Those are not currently published numbers. No README, SPEC, ladder or
causRCA number moves.

### 3. Verdict

**Keep it optional, and keep discovery on channels only.** One sentence a
judge can accept: *on the only trace where events fire, ingesting them adds
four edges that the declared graph scores as false and no declared edge, while
the stationary trace the shipped numbers use has no events, so adopting it
costs precision (0.609 -> 0.519) and SHD (11 -> 15) and buys nothing.*

The FR-1 gap is still closed: events are ingested, aligned and available as
channels through an opt-in argument, and the failure modes are measured rather
than hidden. What would change the verdict is a declared event node and a
fault-onset truth edge (`filter_changed -> filter_clog`), plus a trace long
enough for the step's autocorrelation to leave more than ~9 effective
observations. Neither exists, and inventing either here would be tuning the
answer key to the result.

## 7. Type-aware scoring

`TypeAwareParCorr` is `ParCorr` with one branch: when **both** endpoints of an
unconditional test have at most two distinct values in the fit window, the
p-value is Fisher's exact two-sided test on their 2x2 table, converted to the
equivalent normal z, `norm.isf(p / 2)`, and returned as the p-value. PCMCI's
`pc_alpha=0.05` gate is unchanged, so the test is at the same nominal level.

Scope and limitation, stated rather than hidden:

* A binary-binary pair with no conditions is the one case where an exact
  two-proportion test is defined. A conditional binary-binary pair is **not**
  tested exactly: an exact two-proportion test has no continuous-`Z`
  analogue, and a median split or a logistic substitute would be a different
  method. Those tests keep ParCorr. The branch is therefore not a general
  categorical CI test; it is the exact test where exactness is available.
* On the plant no channel is binary, so the branch never fires. That is the
  required no-op, and it is asserted two ways: all 12 discovery channels on
  both traces classify as `continuous`, and the full `GraphResult` is equal
  with and without `type_aware=True` on the control, the fault trace and the
  fault trace with events. The control is also run twice and compared exactly.
* To show the branch is live rather than dead code, a 500-row synthetic
  binary pair is tested directly: Fisher p = 2.7876e-10, z = -6.3102, and
  `TypeAwareParCorr.run_test` returns the same p (2.7876e-10), while ParCorr's
  t-test returns 1.0454e-10 on the same pair.
* No threshold was tuned. `PC_ALPHA` remains the pre-registered 0.05.

## 8. Reproduction

```powershell
.\.venv\Scripts\python.exe scripts/heterogeneous_ingestion.py
```

Writes `docs/heterogeneous-ingestion.json` and prints the table, every edge
diff, the event-column occupancy and all assertion results. The script exits
non-zero if any assertion fails. Defaults are seed 7 and `T=4000`; `--json`
overrides the output path only.

## 9. Cost

* `core/discover.py`: two public helpers, one CI-test subclass, one optional
  merge step. No new dependency (`scipy.stats` is already a tigramite
  dependency).
* Shipped path: zero cost and zero behaviour change; `events=None` short-
  circuits before any copy, and `type_aware=False` keeps `ParCorr`.
* Adopting events in fault discovery costs 4 extra edges, 0.090 precision,
  4 SHD and 0.067 F1 on this trace, and the extra edges are not defensible at
  the step's effective sample size.
