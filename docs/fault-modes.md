# Fault modes and graph-backed RCA

**Date:** 3 Dec 2026
**Script:** `scripts/fault_rca.py` -> `docs/fault-modes.json`
**Question:** with one fault the plant cannot discriminate a root cause. Do three
faults with different entry channels stay separable, and does the recovered
graph localise them better than picking the most anomalous channel?

## The three injections

All three perturb dynamics or observations only. `GT_EDGES`, the discovery gate,
`core/` and `app/` are unchanged, so the graph is shared across faults.

| fault | mechanism | signature | root channel |
|---|---|---|---|
| `clog` | `filter_clog` ramps shut | flow down, pressure up, supply temp up, vibration flat | `filter_clog` |
| `wear` | pump efficiency decays; the pump is driven faster to hold flow | flow down, **pressure down**, vibration up, pump power up | `pump_rpm` |
| `bias` | pressure transducer drifts, then sticks at 1.2 psi | only measured pressure moves; flow and supply temp nominal | `pressure` |

`fault_rate` keeps its meaning: severity per step. The new state variables
(`wear_drift`, `bias_drift`) advance by `fault.get(kind, 0.0)` each step, so a
run at severity 0.0016 behaves like the existing clog ramp. Onset is emitted on
the existing event channel as `pump_wear` / `pressure_sensor_bias`; clog keeps
`filter_changed`.

### Default path is bit-identical

Hashes are SHA-256 of `json.dumps(rows, sort_keys=True)`, measured before the
edit and again after it:

| call | before | after |
|---|---|---|
| `simulate(600)` | `1fd42e2e…d9734b88ad4` | `1fd42e2e…d9734b88ad4` |
| `simulate(600, seed=7, excite=True)` | `770bb47e…3baf05315d75a` | `770bb47e…3baf05315d75a` |
| `simulate(2000, fault_rate=0, drift=False, excite=True)` | `d88dc8d5…0ec6e157d98e` | `d88dc8d5…0ec6e157d98e` |
| `simulate(600, seed=7, sweep=True)` | `107497c5…75d433a66af40` | `107497c5…75d433a66af40` |
| `simulate(420, action_at=300, action={"valve_pos": 100})` | `7949a9d4…c18f846c4a2f38aeb` | `7949a9d4…c18f846c4a2f38aeb` |

`tests/test_fault_modes.py::test_default_clog_trace_is_bit_identical` pins the
first hash. The new branches are skipped entirely when their state is zero.

## Experiment

* Discovery: one clean stationary trace, `simulate(4000, fault_rate=0,
  drift=False, excite=True)`, PCMCI+ with the committed settings. It recovers
  **16 directed edges, exactly the 16 observable `GT_EDGES`**, plus two
  indeterminate pairs (the known `vibration`/`risk_index` confounder pair and a
  `compressor_duty`/`filter_clog` pair). Only directed edges feed attribution.
* Fault traces: 20 seeds × 600 steps, onset t=120, severity 0.0016/step,
  `drift=False, excite=True`. `drift=False` keeps the natural maintenance ramp
  out of the experiment, so the injected fault is the only degradation.
* Anomaly score: per channel, the mean of the last 100 steps measured against
  the pre-fault window in pre-fault standard deviations. A channel is anomalous
  at |z| ≥ 3.
* Graph attribution: among anomalous channels, reject any with an anomalous
  ancestor (transitive, directed edges only). The root is the surviving channel
  whose descendants carry anomaly mass; ties break on that mass, then on its own
  |z|.
* Baseline: the single most anomalous channel, with no graph.

## Results

Root-cause accuracy over 20 seeds per fault:

| fault | graph | correlation-only |
|---|---:|---:|
| `clog` | 20/20 | 20/20 |
| `wear` | 20/20 | **0/20** |
| `bias` | 20/20 | 20/20 |
| **overall** | **60/60 (1.00)** | **40/60 (0.67)** |

Confusion, graph (rows true, columns predicted):

| true \ pred | `pump_rpm` | `pressure` | `filter_clog` | none |
|---|---:|---:|---:|---:|
| `clog` | 0 | 0 | 20 | 0 |
| `wear` | 20 | 0 | 0 | 0 |
| `bias` | 0 | 20 | 0 | 0 |

Confusion, correlation-only:

| true \ pred | `vibration` | `power_draw` | `filter_clog` | `pressure` | none |
|---|---:|---:|---:|---:|---:|
| `clog` | 0 | 0 | 20 | 0 | 0 |
| `wear` | 12 | 8 | 0 | 0 | 0 |
| `bias` | 0 | 0 | 0 | 20 | 0 |

The baseline is not weak in general: it localises the two faults that move
their entry channel hardest. It fails only on wear, because the largest effects
are downstream (`vibration` 14.2σ, `power_draw` 14.1σ) while the entry channel
is smaller (`pump_rpm` 4.7σ). The graph rejects both downstream channels —
`pump_rpm` is their anomalous ancestor — and returns the pump.

## Are the three separable?

Yes, and the discriminating channels are different:

| fault | `filter_clog` | `pump_rpm` | `coolant_flow` | `pressure` | `vibration` | `power_draw` |
|---|---:|---:|---:|---:|---:|---:|
| `clog` | 25.6 | 0.3 | 13.2 | 4.6 (+, rises) | 0.1 | 6.9 (falls) |
| `wear` | 0.2 | 4.7 | 5.5 | 4.0 (−, falls) | 14.2 | 14.1 (rises) |
| `bias` | 0.2 | 0.3 | 0.2 | 19.9 (+, rises) | 0.1 | 0.4 |

Median |z| across seeds; the sign on pressure is the median signed shift.

* **Clog vs wear.** Pressure is the trap: both move it by about 4σ, but in
  opposite directions (clog +0.29 psi, wear −0.23 psi), and only clog moves
  `filter_clog` (25.6σ vs 0.2σ). Wear raises vibration and power; clog lowers
  power because the flow it loses dominates the pump term.
* **Clog/wear vs bias.** Bias leaves flow, supply temperature, vibration and
  power at pre-fault levels (< 1.2σ) and moves only pressure and its downstream
  `risk_index`.
* **Wear vs bias.** Both raise `risk_index`, but bias does it through pressure
  alone; wear does it through flow, vibration and power. Pressure is 19.9σ under
  bias and 4.0σ under wear.

## Limits

* **Wear's entry channel is observed by design.** A worn pump at fixed speed
  would show up only in its effects; the mechanism includes the controller
  compensation that raises `pump_rpm`, which is what the RCA can localise. The
  claim is about a fault that enters through an observed actuator, not about
  inferring an unobserved efficiency state.
* **One severity and one horizon.** At 0.0016/step over 480 fault steps,
  `pump_rpm` clears the 3σ gate in every seed (median 4.7σ). A weaker wear fault
  would eventually fall below it and the graph would be forced to name a
  downstream channel. No severity sweep is claimed.
* **The graph is assumed fixed.** Discovery runs on clean data only. A fault
  that changed the edge set would invalidate the shared-graph premise; these
  three do not.
* **Directed edges only.** PCMCI+ leaves `vibration`/`risk_index`
  indeterminate because of the hidden `maint_age`; the attribution ignores that
  pair rather than orienting it. LPCMCI would expose the confounding but adds no
  direction to use.
* **The baseline is the specified one.** "Most anomalous channel" is a
  correlation-only attributor, not the lag-aware VAR baseline used for the
  action comparison; those are different questions.

## Reproduction

```
.\.venv\Scripts\python.exe scripts\fault_rca.py --json docs\fault-modes.json
.\.venv\Scripts\python.exe -m pytest tests\test_fault_modes.py -q
```

## Suggested README / SPEC sentences

README, beside the ground-truth claim:

> **Fault localisation is tested on three mechanisms, not one.** With the same
> recovered 16-edge graph, anomaly attribution names the entry channel 60/60
> (20 seeds × clog, wear and bias), while picking the most anomalous channel
> without the graph names it 40/60. The graph earns its keep on pump wear: the
> largest effects are vibration (12/20 seeds) or power (8/20), and only the
> graph traces them back to `pump_rpm`. The three signatures are separable —
> clog is the only one that raises `filter_clog` and pressure, wear is the only
> one that lowers pressure while raising vibration and power, and bias moves
> pressure while flow and supply temperature stay nominal. Confusion matrices:
> `docs/fault-modes.md`.

README, in "What this does not do":

> **The wear fault enters through an observed actuator.** The mechanism includes
> the pump-speed compensation a worn pump would need to hold flow, so `pump_rpm`
> is visible; the experiment does not claim to recover an unobserved efficiency
> state. At one severity and one horizon the entry channel clears the 3σ gate in
> all 20 seeds; a weaker wear fault would fall back to a downstream channel.

SPEC, interface 4.1 (replace the `simulate` signature):

```python
simulate(steps=600, *, fault_rate=0.0016, fault_from=120, fault="clog",
         drift=True, excite=False, sweep=False, action_at=None, action=None, seed=7)
    # fault = "clog" | "wear" | "bias"; fault_rate is severity per step for all
    # three; onset event is filter_changed / pump_wear / pressure_sensor_bias
```

SPEC, as a new acceptance criterion after AC-13:

> | AC-14 | Fault RCA localises the entry channel | 20 seeds × 3 mechanisms at 0.0016/step: graph attribution 60/60, correlation-only 40/60; wear is the discriminating case (0/20 baseline). `scripts/fault_rca.py`, `docs/fault-modes.md` |
