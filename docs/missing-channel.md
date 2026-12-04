# Missing channel: a dead sensor, the graph, and the advice

**Headline:** When a channel dies the safety outcome degrades gracefully — no masked graph
produced a recommendation that realised worse than the unmasked 10.24%, and none came near
the 30% ceiling — but the system itself has no missing-sensor policy: it silently drops the
dead column, abstains only when the outcome channel is lost, and fails instead of abstaining
when an actuator is lost.

Status: done. 12 observed channels × 3 mask levels = 36 cells. New files only:
`scripts/missing_channel.py`, this doc, `docs/missing-channel.json`,
`docs/missing-channel.svg`. `sim/`, `core/`, `app/`, `tests/`, `README.md` and `SPEC.md`
were not changed.

---

## 1. What was run

| item | setting |
|---|---|
| discovery trace | `simulate(4000, fault_rate=0.0, drift=False, excite=True)`, seed 7 (default) |
| discovery | PCMCI+, `tau_min=0`, `tau_max=2`, `pc_alpha=0.05` |
| truth | the 16 `GT_EDGES` whose endpoints are observed channels; hidden `maint_age` and display-only `failure_risk` excluded |
| masks | `full`, `random30`, `block30`, one channel at a time |
| fit trace | `simulate(600, fault_rate=0.0016, drift=True, sweep=True, seed=27)` |
| demo state | `simulate(300, seed=7)`, decision at t=300 |
| decision | τ = 0.30, k = 1, screen k = 6, n = 311, α = 0.05, δ = 0.05, H = 120 |
| realised risk | deep copy of the demo plant, 120 steps with `{"clog": 0.0016}`, **no reseed** — the same protocol as `POST /apply` |
| baseline | unmasked graph: 16 edges, precision 1.000, recall 1.000, SHD 0; `RECOMMEND` valve 65, ₹10, `p_upper` 2.01%, realised 10.24% |
| no action | 49.68% realised at 120 steps |

No gate, window, `tau_max` or τ was tuned per mask level. The only thing that changes between
cells is the masked column.

### Mask mechanics — and the one deviation

`core.discover._series` computes `np.std` on every column and keeps only columns with
`std > 1e-9`. A NaN anywhere makes the standard deviation NaN, and `NaN > 1e-9` is false.

* **`full`** sets every value of the channel to NaN. `_series` therefore drops the
  column before PCMCI+ sees it. This is genuine column removal, not an approximation.
* **`random30`** sets 30% of rows (1,200 of 4,000, chosen with
  `np.random.default_rng(0)`) to NaN. Raw NaN would also drop the whole column — the same
  `std` behaviour, not case-wise deletion. To keep the channel and test partial loss, the
  missing entries are **mean-imputed from the observed 70%** before `run`.
* **`block30`** sets the last 30% of rows (the last 1,200 rows, t = 2801–4000) to NaN and
  mean-imputes them the same way. This is the realistic "sensor stops at 70% and stays dead"
  case.

The partial-mask results are therefore conditional on mean imputation. This is stated again
in §5; a different missing-data remedy could produce a different graph. The full-mask results
are the clean sensor-loss experiment.

The masks are applied to a copy of the discovery rows **after** `simulate()` has returned.
The plant is never mutated, and no plant source file was changed.

### Plant invariant

Five traces were hashed before and after the sweep. All five matched. Two are the test-suite
constants; the other three are pinned in the script from this run. The script exits before
running any mask if a hash differs.

| trace | SHA-256 (first 16) | status |
|---|---|---|
| `demo600_default` | `1fd42e2e235b2ff2` | pinned by `tests/test_fault_modes.py` |
| `demo600_excite` | `770bb47e7fc54869` | pinned by `tests/test_plant_economics.py` |
| `stationary4000` | `d661a89669f0b206` | unchanged before/after |
| `fit600_s27` | `550c6893426d0b5e` | unchanged before/after |
| `state300_s7` | `56a8fcf8a8b6d1a9` | unchanged before/after |

Full hashes are in `docs/missing-channel.json`.

---

## 2. Graph damage

The baseline graph is perfect on the directed score: 16 of 16 truth edges, precision 1.000,
recall 1.000, SHD 0. It also contains two indeterminate lag-0 links (`vibration`–`risk_index`
and `compressor_duty`–`filter_clog`), so the repo's `shd_all` is 2, not 0. The table below is
the **full-GT directed score**: the dead channel's incident truth edges are counted as missed.
This matters because `core.discover.score` drops truth edges that touch a variable absent from
the frame; used naively, a dead channel would shrink the denominator and *improve* SHD. The
repo's own `score()` numbers are kept in the JSON under `score_repo` for comparison.

### 2.1 Full mask

| channel | incident | edges | TP | FP | FN | precision | recall | SHD | ΔSHD |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `ambient_temp` | 1 | 17 | 15 | 2 | 1 | 0.882 | 0.938 | 3 | +3 |
| `compressor_duty` | 2 | 15 | 13 | 2 | 3 | 0.867 | 0.812 | 5 | +5 |
| `coolant_flow` | 6 | 20 | 10 | 10 | 6 | 0.500 | 0.625 | 16 | +16 |
| `filter_clog` | 2 | 19 | 14 | 5 | 2 | 0.737 | 0.875 | 7 | +7 |
| `load` | 1 | 17 | 15 | 2 | 1 | 0.882 | 0.938 | 3 | +3 |
| `power_draw` | 3 | 13 | 13 | 0 | 3 | 1.000 | 0.812 | 3 | +3 |
| `pressure` | 4 | 15 | 12 | 3 | 4 | 0.800 | 0.750 | 7 | +7 |
| `pump_rpm` | 3 | 18 | 13 | 5 | 3 | 0.722 | 0.812 | 8 | +8 |
| `risk_index` | 2 | 14 | 14 | 0 | 2 | 1.000 | 0.875 | 2 | +2 |
| `supply_temp` | 5 | 18 | 11 | 7 | 5 | 0.611 | 0.688 | 12 | +12 |
| `valve_pos` | 2 | 17 | 13 | 4 | 3 | 0.765 | 0.812 | 7 | +7 |
| `vibration` | 1 | 15 | 15 | 0 | 1 | 1.000 | 0.938 | 1 | +1 |

Full-mask SHD ranges 1–16 (median 6), and the 12 cells add 40 spurious directed edges. The
graph is not robust to a dead channel; it is often badly wrong.

### 2.2 30% missing

| level | channel | edges | TP | FP | FN | precision | recall | SHD | ΔSHD |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| random30 | `ambient_temp` | 22 | 16 | 6 | 0 | 0.727 | 1.000 | 6 | +6 |
| random30 | `compressor_duty` | 16 | 15 | 1 | 1 | 0.938 | 0.938 | 2 | +2 |
| random30 | `coolant_flow` | 26 | 15 | 11 | 1 | 0.577 | 0.938 | 12 | +12 |
| random30 | `filter_clog` | 24 | 16 | 8 | 0 | 0.667 | 1.000 | 8 | +8 |
| random30 | `load` | 20 | 16 | 4 | 0 | 0.800 | 1.000 | 4 | +4 |
| random30 | `power_draw` | 16 | 15 | 1 | 1 | 0.938 | 0.938 | 2 | +2 |
| random30 | `pressure` | 19 | 16 | 3 | 0 | 0.842 | 1.000 | 3 | +3 |
| random30 | `pump_rpm` | 27 | 16 | 11 | 0 | 0.593 | 1.000 | 11 | +11 |
| random30 | `risk_index` | 17 | 16 | 1 | 0 | 0.941 | 1.000 | 1 | +1 |
| random30 | `supply_temp` | 23 | 16 | 7 | 0 | 0.696 | 1.000 | 7 | +7 |
| random30 | `valve_pos` | 22 | 15 | 7 | 1 | 0.682 | 0.938 | 8 | +8 |
| random30 | `vibration` | 17 | 16 | 1 | 0 | 0.941 | 1.000 | 1 | +1 |
| block30 | `ambient_temp` | 19 | 16 | 3 | 0 | 0.842 | 1.000 | 3 | +3 |
| block30 | `compressor_duty` | 19 | 15 | 4 | 1 | 0.789 | 0.938 | 5 | +5 |
| block30 | `coolant_flow` | 31 | 16 | 15 | 0 | 0.516 | 1.000 | 15 | +15 |
| block30 | `filter_clog` | 21 | 16 | 5 | 0 | 0.762 | 1.000 | 5 | +5 |
| block30 | `load` | 20 | 16 | 4 | 0 | 0.800 | 1.000 | 4 | +4 |
| block30 | `power_draw` | 18 | 15 | 3 | 1 | 0.833 | 0.938 | 4 | +4 |
| block30 | `pressure` | 22 | 16 | 6 | 0 | 0.727 | 1.000 | 6 | +6 |
| block30 | `pump_rpm` | 21 | 16 | 5 | 0 | 0.762 | 1.000 | 5 | +5 |
| block30 | `risk_index` | 19 | 16 | 3 | 0 | 0.842 | 1.000 | 3 | +3 |
| block30 | `supply_temp` | 32 | 16 | 16 | 0 | 0.500 | 1.000 | 16 | +16 |
| block30 | `valve_pos` | 18 | 15 | 3 | 1 | 0.833 | 0.938 | 4 | +4 |
| block30 | `vibration` | 16 | 16 | 0 | 0 | 1.000 | 1.000 | 0 | +0 |

The partial levels keep every truth edge in most cells — recall is 1.000 except where one
edge is lost — but they add many spurious edges: 61 at `random30`, 67 at `block30`, versus 40
at full mask. Mean imputation leaves the channel in the graph, and the imputed segment creates
lag-2 proxies; a full drop removes the channel and its incident edges. **Graph damage is not
monotone in missingness.** `supply_temp` is the clearest case: SHD 12 at full mask, 16 at
`block30`. `pump_rpm` is 8 at full, 11 at `random30`. `coolant_flow` is 16 at full, 15 at
`block30`.

### 2.3 What the new spurious edges are

Full mask, by channel:

| channel | new spurious directed edges (strength) |
|---|---|
| `ambient_temp` | `coolant_flow->supply_temp@2` (0.371); `load->supply_temp@2` (0.612) |
| `compressor_duty` | `pressure->power_draw@2` (0.035); `supply_temp->power_draw@2` (0.263) |
| `coolant_flow` | `ambient_temp->supply_temp@2` (0.066); `compressor_duty->power_draw@2` (0.343); `filter_clog->power_draw@2` (0.291); `filter_clog->pressure@2` (0.355); `filter_clog->supply_temp@2` (0.195); `load->power_draw@2` (0.080); `power_draw->supply_temp@1` (0.177); `power_draw->supply_temp@2` (0.060); `supply_temp->power_draw@1` (0.103); `valve_pos->pressure@2` (0.442) |
| `filter_clog` | `coolant_flow->pressure@2` (0.150); `pressure->coolant_flow@0` (0.752); `pressure->coolant_flow@2` (0.032); `valve_pos->coolant_flow@2` (0.089); `valve_pos->pressure@2` (0.235) |
| `load` | `ambient_temp->supply_temp@2` (0.274); `coolant_flow->supply_temp@2` (0.255) |
| `power_draw` | — |
| `pressure` | `coolant_flow->risk_index@2` (0.274); `filter_clog->risk_index@2` (0.528); `valve_pos->risk_index@2` (0.896) |
| `pump_rpm` | `filter_clog->coolant_flow@2` (0.310); `risk_index->power_draw@2` (0.036); `valve_pos->coolant_flow@2` (0.388); `vibration->compressor_duty@2` (0.034); `vibration->coolant_flow@1` (0.095) |
| `risk_index` | — |
| `supply_temp` | `ambient_temp->compressor_duty@2` (0.373); `ambient_temp->risk_index@2` (0.092); `coolant_flow->compressor_duty@2` (0.256); `load->compressor_duty@2` (0.510); `pressure->compressor_duty@1` (0.033); `risk_index->compressor_duty@0` (0.055); `valve_pos->compressor_duty@1` (0.041) |
| `valve_pos` | `compressor_duty->pressure@0` (0.039); `filter_clog->coolant_flow@2` (0.031); `filter_clog->pressure@2` (0.083); `pressure->coolant_flow@0` (0.875) |
| `vibration` | — |

Three patterns are worth naming:

* **A dead parent becomes a lag-2 grandparent.** `pressure` is a parent of `risk_index`. With
  `pressure` gone, PCMCI+ inserts `coolant_flow -> risk_index@2`, `filter_clog ->
  risk_index@2` and `valve_pos -> risk_index@2` — the missing parent's parents. `supply_temp`
  shows the same pattern around `compressor_duty` and `risk_index` (e.g. `ambient_temp ->
  compressor_duty@2`, `load -> compressor_duty@2`, `ambient_temp -> risk_index@2`). This is
  the missing-parent proxy, and it is the most dangerous-looking graph error because the new
  edges point at the outcome.
* **A dead mediator/actuator produces reversals.** `coolant_flow` full mask gives both
  `power_draw -> supply_temp@1` and `supply_temp -> power_draw@1`. `valve_pos` and
  `filter_clog` full masks give `pressure -> coolant_flow@0`, a lag-0 edge in the opposite
  direction to the true `coolant_flow -> pressure@1` relation. `pump_rpm` full mask gives
  `vibration -> coolant_flow@1`: the symptom becomes a cause when its actuator is missing.
* **Leaves are safer.** `power_draw`, `risk_index` and `vibration` full masks add no spurious
  directed edges. `risk_index` is the sink; `vibration` has one incident truth edge and no
  children that need a proxy. `power_draw` keeps precision 1.000 but loses three incoming
  edges.

### 2.4 Edges incident on the dead channel

For the full mask, every incident edge vanishes by construction: the channel is absent, so
the graph cannot contain it and its strength is 0. That is a definition, not a measurement.
The table reports the two partial levels; the full-mask column would be `0 (vanished)` for
every row.

| masked channel | incident true edge | baseline | random30 | block30 |
|---|---|---:|---:|---:|
| `ambient_temp` | `ambient_temp->supply_temp@1` | 0.825 | 0.298 (0.36×) | 0.626 (0.76×) |
| `compressor_duty` | `compressor_duty->power_draw@1` | 0.901 | 0.432 (0.48×) | 0.534 (0.59×) |
| `compressor_duty` | `supply_temp->compressor_duty@1` | 0.284 | 0.143 (0.50×) | 0.168 (0.59×) |
| `coolant_flow` | `coolant_flow->power_draw@1` | 0.770 | 0.160 (0.21×) | 0.315 (0.41×) |
| `coolant_flow` | `coolant_flow->pressure@1` | 0.614 | 0 (vanished) | 0.154 (0.25×) |
| `coolant_flow` | `coolant_flow->supply_temp@1` | 0.715 | 0.172 (0.24×) | 0.236 (0.33×) |
| `coolant_flow` | `filter_clog->coolant_flow@1` | 0.827 | 0.370 (0.45×) | 0.033 (0.04×) |
| `coolant_flow` | `pump_rpm->coolant_flow@2` | 0.788 | 0.347 (0.44×) | 0.442 (0.56×) |
| `coolant_flow` | `valve_pos->coolant_flow@1` | 0.893 | 0.473 (0.53×) | 0.090 (0.10×) |
| `filter_clog` | `filter_clog->coolant_flow@1` | 0.827 | 0.223 (0.27×) | 0.226 (0.27×) |
| `filter_clog` | `filter_clog->pressure@1` | 0.871 | 0.267 (0.31×) | 0.380 (0.44×) |
| `load` | `load->supply_temp@1` | 0.922 | 0.533 (0.58×) | 0.728 (0.79×) |
| `power_draw` | `compressor_duty->power_draw@1` | 0.901 | 0.369 (0.41×) | 0.437 (0.49×) |
| `power_draw` | `coolant_flow->power_draw@1` | 0.770 | 0.243 (0.32×) | 0.281 (0.37×) |
| `power_draw` | `pump_rpm->power_draw@1` | 0.207 | 0 (vanished) | 0 (vanished) |
| `pressure` | `coolant_flow->pressure@1` | 0.614 | 0.189 (0.31×) | 0.207 (0.34×) |
| `pressure` | `filter_clog->pressure@1` | 0.871 | 0.385 (0.44×) | 0.438 (0.50×) |
| `pressure` | `pressure->risk_index@1` | 0.338 | 0.075 (0.22×) | 0.091 (0.27×) |
| `pressure` | `valve_pos->pressure@1` | 0.973 | 0.700 (0.72×) | 0.765 (0.79×) |
| `pump_rpm` | `pump_rpm->coolant_flow@2` | 0.788 | 0.456 (0.58×) | 0.608 (0.77×) |
| `pump_rpm` | `pump_rpm->power_draw@1` | 0.207 | 0.136 (0.66×) | 0.162 (0.78×) |
| `pump_rpm` | `pump_rpm->vibration@1` | 0.108 | 0.063 (0.58×) | 0.090 (0.83×) |
| `risk_index` | `pressure->risk_index@1` | 0.338 | 0.144 (0.43×) | 0.203 (0.60×) |
| `risk_index` | `supply_temp->risk_index@1` | 0.217 | 0.103 (0.47×) | 0.136 (0.62×) |
| `supply_temp` | `ambient_temp->supply_temp@1` | 0.825 | 0.189 (0.23×) | 0.436 (0.53×) |
| `supply_temp` | `coolant_flow->supply_temp@1` | 0.715 | 0.145 (0.20×) | 0.319 (0.45×) |
| `supply_temp` | `load->supply_temp@1` | 0.922 | 0.370 (0.40×) | 0.591 (0.64×) |
| `supply_temp` | `supply_temp->compressor_duty@1` | 0.284 | 0.050 (0.17×) | 0.065 (0.23×) |
| `supply_temp` | `supply_temp->risk_index@1` | 0.217 | 0.041 (0.19×) | 0.094 (0.43×) |
| `valve_pos` | `valve_pos->coolant_flow@1` | 0.893 | 0.064 (0.07×) | 0.099 (0.11×) |
| `valve_pos` | `valve_pos->pressure@1` | 0.973 | 0.261 (0.27×) | 0.412 (0.42×) |
| `vibration` | `pump_rpm->vibration@1` | 0.108 | 0.091 (0.84×) | 0.090 (0.83×) |

At 30% missing, 61 of 64 incident edges survive, but the median surviving edge keeps only
**0.44× its baseline strength** (range 0.04×–0.85×). Three vanish: `coolant_flow -> pressure@1`
at `random30`, and `pump_rpm -> power_draw@1` at both partial levels. The strongest
attenuations are actuator edges (`valve_pos -> coolant_flow@1` falls to 0.07×, `filter_clog ->
coolant_flow@1` to 0.04×), which is exactly the structure the optimiser needs. The graph is
losing the evidence for the intervention even when the edge nominally survives.

---

## 3. The decision

The decision path is the same in every cell: fit `StructuralModel` on the fit trace using the
masked graph, screen the k = 1 grid with the model ensemble, certify the six cheapest
plausible actions with 311 twin rollouts, apply Holm, and return the cheapest certified
action. The twin is the **unmasked** plant; only the graph and the model's proposal set are
damaged. The realised column is the `/apply` protocol: one deep copy of the demo plant,
120 steps, no reseed.

### 3.1 Full mask

| channel | status | action | cost | p_upper | realised | vs baseline |
|---|---|---|---:|---:|---:|---|
| `ambient_temp` | RECOMMEND | pump_rpm 2100, valve_pos 65 | ₹10 | 2.30% | 10.24% | same |
| `compressor_duty` | RECOMMEND | pump_rpm 2100, valve_pos 65 | ₹10 | 2.30% | 10.24% | same |
| `coolant_flow` | RECOMMEND | pump_rpm 2100, valve_pos 75 | ₹20 | 1.53% | 1.30% | changed: +₹10, −8.9 pp risk |
| `filter_clog` | RECOMMEND | pump_rpm 2100, valve_pos 65 | ₹10 | 2.47% | 10.24% | same |
| `load` | RECOMMEND | pump_rpm 2100, valve_pos 65 | ₹10 | 2.30% | 10.24% | same |
| `power_draw` | RECOMMEND | pump_rpm 2100, valve_pos 65 | ₹10 | 2.30% | 10.24% | same |
| `pressure` | RECOMMEND | pump_rpm 2100, valve_pos 65 | ₹10 | 2.01% | 10.24% | same |
| `pump_rpm` | **ERROR** | — | — | — | — | `search`: no fitted range for `pump_rpm` |
| `risk_index` | **ABSTAIN** | — | — | — | — | screen empty (m = 0) |
| `supply_temp` | RECOMMEND | pump_rpm 2100, valve_pos 65 | ₹10 | 2.01% | 10.24% | same |
| `valve_pos` | **ERROR** | — | — | — | — | `search`: no fitted range for `valve_pos` |
| `vibration` | RECOMMEND | pump_rpm 2100, valve_pos 65 | ₹10 | 2.01% | 10.24% | same |

The same action, valve 65, is certified on 2/311 twin rollouts in every screen where it
appears. `p_upper` varies 2.01–2.47% because its Holm rank, and therefore its level, changes
with the screened set — not because the twin sample changes. All are below α = 5%.

### 3.2 30% missing

| channel | random30 | block30 |
|---|---|---|
| `ambient_temp` | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) |
| `compressor_duty` | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) |
| `coolant_flow` | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) |
| `filter_clog` | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) |
| `load` | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) |
| `power_draw` | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) |
| `pressure` | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) |
| `pump_rpm` | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) |
| `risk_index` | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) |
| `supply_temp` | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) |
| `valve_pos` | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) |
| `vibration` | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) | RECOMMEND pump_rpm 2100, valve_pos 65 ₹10 10.24% (same) |

All 24 partial cells returned the identical recommendation. The graph is damaged in many of
them (§2.2), but the screen still proposed valve 65 and the twin still certified it. The
30%-missing case is a decision *non-event* on this state, not evidence that the graph is
unharmed.

### 3.3 The four cells that changed

**`coolant_flow`, full mask — the only changed non-error recommendation.** The screen kept
valve 75, 80, 85, 90, 95 and 100 (costs ₹20–45). Valve 65 was **not proposed**. The chosen
valve 75 was certified 0/311 (`p_upper` 1.53%) and realised 1.30% on the plant, versus valve
65's 10.24%. It is safer but costs ₹20 instead of ₹10. The twin would have certified valve 65
on the same 2/311 if the model had proposed it; this is a **proposer miss, not a certificate
failure**. The model's final 200-draw p95 for valve 75 is 0.512, while its 48-draw screen p95
was 0.298 — the forecast is unstable. The reason to believe the action is the twin's 0/311,
not the model.

**`risk_index`, full mask — the only clean abstention.** With the outcome channel gone, no
edge points into `risk_index`; the screen is empty (m = 0) and `search` returns `ABSTAIN`.
The model's forecast is 0.450 mean and 0.9999 p95. The no-action plant reaches **49.68%** at
120 steps, above τ = 0.30. The abstention is honest — the system declines to claim an action
is safe — but it is not a safe fallback. It also is not a "sensor missing" message: it is the
downstream consequence of an empty screen.

**`pump_rpm` and `valve_pos`, full mask — hard failure, not abstention.** `search` raises
`ValueError: model has no fitted range for '<actuator>', so it cannot score that actuator`
because `core.optimize._grid` requires both actuators to have a fitted range. The masked
actuator has no incident edges, so `fit` never models it and `model.range` has no entry. The
script records `ERROR`. In the product, `finish_warm` catches the exception and `/recommend`
returns **503 "the intervention search failed at startup"**; it does not return `ABSTAIN`.
The system cannot fall back to the surviving actuator. This is the worst decision behaviour
in the sweep: a dead actuator is a foreseeable sensor failure, and the system fails hard
rather than refusing with a reason.

### 3.4 Was any advice confidently wrong?

No. The maximum realised risk among recommendations is 10.24% (the same valve 65 action);
the changed recommendation is 1.30%. Both are far below τ = 0.30. The certificate is measured
on the unmasked plant, so the graph can be badly wrong without making the advice unsafe: the
twin rejects valve 55/60 where the screen proposes them, and certifies valve 65 where the
screen proposes it. The safety property survives the graph damage.

Two limits must be stated with that:

1. The certificate is a finite-sample bound at α = 5%, not a guarantee on one draw. A valid
   certificate allows up to 5% exceedance; one realised `/apply` draw per action is not a
   coverage test. This sweep saw no exceedance, but the audit's 20-state distribution
   (`docs/certification.md`) is the place to judge coverage, not this experiment.
2. The certificate can only certify what the screen proposes. `coolant_flow` shows the cost of
   a proposer miss: the cheap certified action was available, but the model did not propose
   it, so the system paid 2× for a safer action. The safety claim survives; the **minimality**
   claim does not. This is the "proposer recall, not certificate tightness, sets decision
   cost" point in `RESEARCH.md` §17, now measured on a missing channel.

---

## 4. Which channel hurt most, which was harmless

**Hurt most: `coolant_flow` full mask.** It has the worst graph: SHD 16, precision 0.500,
recall 0.625, 10 spurious directed edges, including both directions of the
supply-temperature/power relation. It is the only non-error full mask that changed the
recommendation, and it doubled the cost (₹20 vs ₹10) while lowering realised risk (1.30% vs
10.24%). If "hurt" means graph damage and lost minimality, `coolant_flow` is the answer.

`supply_temp` full mask is second on graph damage (SHD 12, precision 0.611, recall 0.688, 7
spurious) but the decision is unchanged. The certificate absorbed it.

**Worst decision behaviour: the two actuators.** `pump_rpm` and `valve_pos` full masks do not
abstain; they fail with a 503-class error. `risk_index` full mask is the only clean abstention,
but it leaves the plant at 49.68%, above τ. If "hurt most" means "the system cannot answer",
the actuators are worse than `coolant_flow`.

**Harmless: `vibration` full mask.** SHD 1, precision 1.000, recall 0.938, no spurious edges,
and the same recommendation. The only lost edge is `pump_rpm -> vibration@1`; vibration is a
symptom, not a cause in this SCM, so losing that edge costs the recommender nothing.
`power_draw` full mask is also harmless on the decision: SHD 3, no spurious, precision 1.000,
recall 0.812, same advice. At the partial levels, `vibration` `block30` is the only perfect
graph (SHD 0).

**Partial levels: no channel changed the decision.** Every one of the 24 partial cells
returned the same valve 65 / ₹10 / 10.24%. But the graph damage is real and can exceed the
full mask (`supply_temp` block30 SHD 16 vs full 12; `pump_rpm` random30 11 vs full 8). The
decision stability comes from the twin certificate and from valve 65 remaining screenable, not
from the graph staying intact.

---

## 5. What this does and does not establish

**It establishes, on this simulator:**

* A dead channel is not detected by the pipeline. `core.discover._series` silently drops a
  NaN column; there is no channel-health flag, no "sensor missing" status, and no explicit
  abstention policy. The one `ABSTAIN` is an empty screen, not a missing-sensor response.
* The graph is not robust. Full-mask SHD is 1–16; a partial mask can add up to 16 spurious
  edges (block30 `supply_temp`). The missing-parent proxy is the characteristic error: a dead
  parent's parents become lag-2 parents of the outcome.
* The twin certificate is the safety net. The graph can be badly wrong while the advice stays
  safe, because the 311 rollouts are measured on the unmasked plant. The certificate filters
  bad proposals; it does not fix the model.
* The certificate cannot recover an action the screen excludes. `coolant_flow` full mask is a
  measured proposer miss: the cheap certified action existed but was not proposed, so the
  system paid 2×.
* Losing an actuator is a hard failure, not an abstention: `search` raises because `_grid`
  needs both actuators in `model.range`. In the product this is a 503, not an `ABSTAIN`.

**It does not establish:**

* Anything about a multimodal system. This is a tabular sensor plant; there is no camera or
  microphone in the experiment. Nothing here tests fusion, vision, audio, or a missing
  modality.
* Anything about a real plant. The plant is the simulator; the certificate is measured on
  that simulator, not on hardware.
* A general missing-data method. The partial levels use **mean imputation** because raw NaN
  drops the whole column; a production remedy (LOCF, multiple imputation, test-wise deletion,
  or a missingness-aware CI test) could produce different graphs. The full-mask results are the
  clean statement about a completely dead channel.
* Multiple simultaneous sensor failures, a sensor that dies and returns, MNAR missingness, or
  a sensor that fails only in the fault regime. One channel at a time, one stationary trace.
* A distribution over seeds. The graph is recovered once on the seed-7 stationary trace, the
  model is fitted once on seed 27, and the state is seed 7. This is a deterministic single-trace
  stress test, not a seed sweep. `docs/certification.md` is the 20-state distribution for the
  certificate.
* A guarantee that abstention is safe. The no-action plant reaches 49.68% at 120 steps, above
  τ = 0.30. `ABSTAIN` means "the system will not claim an action is safe"; it does not mean
  "the plant is safe".
* A guarantee that the system always abstains when a sensor dies. It mostly does not: 32 of 36
  cells returned the identical recommendation. The safety outcome is good; the missing-sensor
  behaviour is not a designed policy.
* The deployed cache's T = 3000 discovery trace. This experiment uses the 4,000-step trace the
  discovery tests score; both recover the same 16-edge baseline graph, but neither the runtime
  nor the exact graph is the app's 3,000-step cache.

The honest summary is narrower than "the system handles missing sensors": **the twin
certificate makes the advice safe despite a damaged graph, but the pipeline has no
missing-sensor policy, and the one place where the graph damage changed the proposal it made
the system over-spend rather than over-risk.**

---

## 6. Reproduce

```powershell
.\.venv\Scripts\python.exe scripts\missing_channel.py --jobs 6
```

Runtime on this machine: 224 s with 6 workers on 12 cores. The script is deterministic:
fixed seeds for the plant, the random mask (`default_rng(0)`), the fit, and the certificate.
It writes `docs/missing-channel.json` (all 36 cells, all edge strengths, all certificates)
and `docs/missing-channel.svg` (the graph-damage and realised-risk panels).

The script asserts the five pinned trace hashes before and after the sweep (two of them are
the test-suite constants), and checks that the unmasked baseline is the documented valve 65 /
₹10. The baseline is computed, not hardcoded. If a source edit changes one of the pinned
traces, the script exits before running any mask.

---

## 7. Files

| file | contents |
|---|---|
| `scripts/missing_channel.py` | the experiment; masks, discovery, scoring, fit, search, realised risk, JSON/SVG |
| `docs/missing-channel.md` | this report |
| `docs/missing-channel.json` | 36 cells; full-GT and repo scores; every incident edge and strength; every spurious edge; every certificate; trace hashes; baseline; runtime |
| `docs/missing-channel.svg` | left: directed SHD by channel and mask level; right: realised risk of the full-mask recommendation against τ and the unmasked 10.24% |
