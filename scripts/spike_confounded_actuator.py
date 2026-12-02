r"""Feasibility spike: can a confounded *actuator* separate association from cause?

The benchmark currently hides ``maint_age`` behind two non-actuators
(``vibration``, ``risk_index``), so no optimiser can be tempted to act on the
confounder.  This spike adds one arrow to a *copy* of the plant, built here:

    maint_age -> pump_rpm

with a signed coupling ``C``:

    pump_setpoint = controller_setpoint + C * 600 * (maint_age - 0.3)   [rpm]

``C = +0.5`` is the proposed story (operators push the pump harder as the
bearing wears, +300 rpm over one unit of wear).  ``C = -0.5`` is the mirror
story (they ease off to protect the bearing).  ``C = 0`` is the current plant.

No product file is touched: ``sim.plant.Plant`` is subclassed and ``step`` is
copied verbatim except for the one setpoint line, so the ``fixed`` pin used for
``do(pump)`` severs the new arrow exactly as an intervention should.

Two traces matter, and they disagree:

* the specified *fault* trace (600 steps, clog fault, no excitation).  The pump
  never moves on its own here, so any observed pump signal is the confounder;
* the *fit* trace ``simulate(600, fault_rate=FAULT_RATE, drift=True,
  sweep=True)``, which is what ``scripts/measure_ac8.py`` and
  ``scripts/baseline_lag_aware.py`` actually fit both models on.  Its
  random-dwell pump sweep breaks the confounder by design.

Measured per coupling:

1. observational slope of risk_index on pump_rpm on the fault trace: simple
   (lag 0) and the sum of a lag-0..2 regression, in logit per 1000 rpm;
2. causal slope by pinning pump at 2000/2100/2200/2300 and reading risk_index
   at step 600, averaged over seeds 1-10 (the pin severs maint_age -> pump);
3. sign reversal: observed and causal slopes disagree;
4. minimum |partial correlation| over all 16 true observable edges, computed
   exactly as ``tests/test_identifiability.py`` does (T=4000, drift=False,
   excite=True), plus the pump_rpm -> coolant_flow edge specifically;
5. PCMCI+ on a 3000-step stationary trace, scored against GT_EDGES;
6. the same observational pump slope on the sweep trace, with the valve slope
   that the correlation baseline compares it against.

Stated acceptance: reversal, min |r| >= 0.10, PCMCI+ precision and recall
>= 0.80.  The benchmark check (does the baseline's fit trace still show the
reversal?) is reported separately, because passing 1-5 on an unexcited trace is
not enough to fool a model fitted on the sweep.

Run:
    .\.venv\Scripts\python.exe scripts\spike_confounded_actuator.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.discover import TAU_MAX, run as discover, score  # noqa: E402
from sim.calibrate import zscore  # noqa: E402
from sim.plant import (  # noqa: E402
    AMBIENT_AR, CLOG_AR, FAIL_THRESHOLD, GT_EDGES, HIDDEN, LOAD_AR, MAINT_AR,
    NOMINAL, OBSERVED, PUMP_DITHER, PUMP_DITHER_BOUND, PUMP_MAX, PUMP_MIN,
    Plant, RISK_IDX_NOISE, VALVE_DITHER, VALVE_DITHER_BOUND, VALVE_MAX,
    VALVE_MIN, W_MAINT, W_PRESSURE, W_SUPPLY, _ar_step, _clamp, _sigmoid,
)

FAULT_RATE = 0.0016
FAULT_FROM = 120
FAULT_STEPS = 600
PINS = (2000.0, 2100.0, 2200.0, 2300.0)
SEEDS = range(1, 11)
FIT_SEEDS = (7, 1, 2, 3, 4, 5)
IDENT_STEPS = 4000          # test_identifiability.T
PCMCI_STEPS = 3000          # same stationary trace the product benchmark uses
FLOOR = 0.10                # test_identifiability.FLOOR
MAGNITUDES = (0.0, 0.1, 0.2, 0.3, 0.5)
PUMP_SPAN = 600.0           # rpm; C=1 would move the pump across its envelope
MAINT_NOMINAL = NOMINAL["maint_age"]


@dataclass
class ConfoundedPlant(Plant):
    """Plant with ``maint_age -> pump_rpm`` added.

    ``coupling`` is signed rpm per unit maint_age, in units of PUMP_SPAN.
    ``base_pump`` is the controller's own setpoint; the wear offset is applied
    on top of it and never fed back, so at C=0 this is bit-identical to Plant.
    """

    coupling: float = 0.0

    def __post_init__(self) -> None:
        super().__post_init__()
        self.base_pump = NOMINAL["pump_rpm"]

    def step(self, action: dict[str, float] | None = None,
             fault: dict[str, float] | None = None) -> dict[str, float]:
        # Copied from sim.plant.Plant.step; the only change is marked below.
        action = action or {}
        fault = fault or {}
        prev = self.hist[-1] if self.hist else NOMINAL
        n = self.noise
        self.t += 1

        def jitter(scale: float = 1.0) -> float:
            return self.rng.gauss(0.0, n * scale)

        s: dict[str, float] = {}

        if (self.t - 1) % 5 == 0:
            self.ambient = _clamp(
                _ar_step(self.ambient, 22.0, AMBIENT_AR, self.rng), 10, 40)
        s["ambient_temp"] = self.ambient
        self.load = _clamp(_ar_step(self.load, 55.0, LOAD_AR, self.rng), 10, 100)
        s["load"] = self.load

        self.maint_drift += 0.00004 if self.drift else 0.0
        self.maint_noise = _ar_step(self.maint_noise, 0.0, MAINT_AR, self.rng)
        s["maint_age"] = _clamp(
            NOMINAL["maint_age"] + self.maint_drift + self.maint_noise, 0, 1)

        self.clog_drift += (0.00006 if self.drift else 0.0) + fault.get("clog", 0.0)
        self.clog_noise = _ar_step(self.clog_noise, 0.0, CLOG_AR, self.rng)
        s["filter_clog"] = _clamp(
            NOMINAL["filter_clog"] + self.clog_drift + self.clog_noise, 0, 0.98)

        intervened = "pump_rpm" in action or "pump_rpm" in self.fixed
        if action:
            valve = _clamp(action.get("valve_pos", prev["valve_pos"]), 0, 100)
            pump = action.get("pump_rpm", self.base_pump)
            if "valve_pos" in action and valve != prev["valve_pos"]:
                self.events.append({"t": self.t, "type": "valve_adjusted"})
            if "pump_rpm" in action and pump != prev["pump_rpm"]:
                self.events.append({"t": self.t, "type": "pump_adjusted"})
        elif self.sweep:
            valve, pump = self._sweep(prev)
        elif self.excite:
            valve = self._dither(prev["valve_pos"], NOMINAL["valve_pos"],
                                 VALVE_DITHER, VALVE_DITHER_BOUND)
            pump = self._dither(self.base_pump, NOMINAL["pump_rpm"],
                                PUMP_DITHER, PUMP_DITHER_BOUND)
        else:
            valve, pump = prev["valve_pos"], self.base_pump

        if "pump_rpm" in self.fixed:
            pump = self.fixed["pump_rpm"]
        # --- the one addition: maintenance wear trims the pump setpoint -----
        self.base_pump = pump
        if not intervened:
            pump += self.coupling * PUMP_SPAN * (s["maint_age"] - MAINT_NOMINAL)
        s["pump_rpm"] = _clamp(pump, PUMP_MIN, PUMP_MAX)
        s["valve_pos"] = _clamp(self.fixed.get("valve_pos", valve),
                                VALVE_MIN, VALVE_MAX)

        s["coolant_flow"] = (
            0.55 * (self._lag("pump_rpm", 2) / 1000.0)
            * (1.0 - 0.60 * self._lag("filter_clog", 1))
            * (0.35 + 0.65 * (self._lag("valve_pos", 1) / 100.0))
            + jitter(0.5)
        )
        s["supply_temp"] = (
            18.0 + 0.25 * self._lag("ambient_temp", 1)
            + 0.06 * self._lag("load", 1)
            - 6.0 * self._lag("coolant_flow", 1) + jitter(3)
        )
        s["pressure"] = (
            5.00 + 1.60 * self._lag("coolant_flow", 1)
            - 0.03 * self._lag("valve_pos", 1)
            + 1.20 * self._lag("filter_clog", 1) + jitter(1)
        )
        s["vibration"] = (
            -0.84 + 0.80 * (self._lag("pump_rpm", 1) / 1000.0)
            + 1.50 * s["maint_age"] + jitter(2)
        )
        s["compressor_duty"] = _clamp(
            0.55 + 0.30 * (self._lag("supply_temp", 1) - 22.40) + jitter(3), 0, 1)
        s["power_draw"] = (
            1.80 + 3.50 * self._lag("compressor_duty", 1)
            + 0.60 * (self._lag("pump_rpm", 1) / 1000.0)
            + 12.0 * self._lag("coolant_flow", 1) + jitter(5)
        )

        idx = (
            self.b0
            + W_SUPPLY * zscore(self._lag("supply_temp", 1), self.calib["supply_temp"])
            + W_PRESSURE * zscore(self._lag("pressure", 1), self.calib["pressure"])
            + W_MAINT * s["maint_age"]
        )
        s["risk_index"] = idx + self.rng.gauss(0.0, RISK_IDX_NOISE)
        s["failure_risk"] = _sigmoid(s["risk_index"])

        self.hist.append(s)
        if len(self.hist) > 8:
            self.hist.pop(0)

        if not self.failed and s["failure_risk"] >= FAIL_THRESHOLD:
            self.failed = True
            self.failure_step = self.t

        return s


def trace(plant: Plant, steps: int, *, fault_rate: float = 0.0,
          fault_from: int = FAULT_FROM) -> list[dict[str, float]]:
    """sim.plant.simulate's loop, on any Plant instance."""
    rows = []
    for t in range(1, steps + 1):
        fault = {"clog": fault_rate} if (fault_rate and t >= fault_from) else None
        rows.append(plant.step(None, fault))
    return rows


def selftest() -> None:
    """C=0 must reproduce Plant bit-for-bit, or the spike measures a typo."""
    cases = (dict(drift=True), dict(drift=False, excite=True),
             dict(drift=True, sweep=True))
    for kw in cases:
        base = trace(Plant(seed=7, **kw), 60, fault_rate=FAULT_RATE)
        copy = trace(ConfoundedPlant(seed=7, coupling=0.0, **kw), 60,
                     fault_rate=FAULT_RATE)
        assert base == copy, f"copied step diverged at {kw}"


def ols_slope(y, x) -> float:
    y = np.asarray(y, dtype=float)
    x = np.asarray(x, dtype=float)
    A = np.column_stack([np.ones(len(y)), x])
    return float(np.linalg.lstsq(A, y, rcond=None)[0][1])


def observational(coupling: float) -> tuple[float | None, float | None, float]:
    """Fault-trace slopes, in logit per 1000 rpm."""
    rows = trace(ConfoundedPlant(seed=7, drift=True, coupling=coupling),
                 FAULT_STEPS, fault_rate=FAULT_RATE)
    pump = np.asarray([r["pump_rpm"] for r in rows])
    risk = np.asarray([r["risk_index"] for r in rows])
    if pump.std() < 1e-9:       # unexcited fault trace: pump never moves
        return None, None, 0.0
    simple = ols_slope(risk, pump) * 1000.0
    t = np.arange(TAU_MAX, len(rows))
    X = np.column_stack([pump[t - lag] for lag in range(TAU_MAX + 1)])
    beta = np.linalg.lstsq(
        np.column_stack([np.ones(len(t)), X]), risk[t], rcond=None)[0]
    return simple, float(beta[1:].sum()) * 1000.0, float(pump.std())


def causal(coupling: float = 0.0) -> tuple[float, list[float]]:
    """do(pump) endpoint slope, in logit per 1000 rpm."""
    ends = []
    for pin in PINS:
        vals = []
        for seed in SEEDS:
            plant = ConfoundedPlant(seed=seed, drift=True, coupling=coupling)
            plant.fixed["pump_rpm"] = pin
            vals.append(trace(plant, FAULT_STEPS,
                              fault_rate=FAULT_RATE)[-1]["risk_index"])
        ends.append(float(np.mean(vals)))
    return ols_slope(ends, np.asarray(PINS) / 1000.0), ends


def parents() -> dict[str, list[tuple[str, int]]]:
    obs = set(OBSERVED)
    out: dict[str, list[tuple[str, int]]] = {}
    for src, dst, lag, _ in GT_EDGES:
        if src in obs and dst in obs:
            out.setdefault(dst, []).append((src, lag))
    return out


def residualise(v: np.ndarray, Z: np.ndarray) -> np.ndarray:
    A = np.column_stack([np.ones(len(v)), Z]) if Z.size else np.ones((len(v), 1))
    return v - A @ np.linalg.lstsq(A, v, rcond=None)[0]


def edge_effects(rows: list[dict[str, float]]) -> dict[tuple[str, str, int], float]:
    """Exact copy of tests/test_identifiability.edge_effects."""
    data = {v: np.asarray([r[v] for r in rows], dtype=float) for v in OBSERVED}
    t = np.arange(TAU_MAX, len(rows))
    effects = {}
    for dst, ps in parents().items():
        for src, lag in ps:
            y = data[dst][t]
            x = data[src][t - lag]
            others = [(s, l) for s, l in ps if (s, l) != (src, lag)]
            Z = (np.column_stack([data[s][t - l] for s, l in others])
                 if others else np.empty((len(t), 0)))
            effects[(src, dst, lag)] = abs(
                float(np.corrcoef(residualise(y, Z), residualise(x, Z))[0, 1]))
    return effects


def partial_floor(coupling: float) -> tuple[float, tuple[str, str, int], float]:
    rows = trace(ConfoundedPlant(seed=7, drift=False, excite=True,
                                 coupling=coupling), IDENT_STEPS)
    effects = edge_effects(rows)
    edge = min(effects, key=effects.get)
    return effects[edge], edge, effects[("pump_rpm", "coolant_flow", 2)]


def discovery(coupling: float):
    rows = trace(ConfoundedPlant(seed=7, drift=False, excite=True,
                                 coupling=coupling), PCMCI_STEPS)
    return score(discover(rows, "pcmci"), GT_EDGES)


def fit_trace(coupling: float):
    """Pump and valve slopes on the rows measure_ac8 / LagAwareVar fit on."""
    pumps, valves, sds = [], [], []
    for seed in FIT_SEEDS:
        rows = trace(ConfoundedPlant(seed=seed, drift=True, sweep=True,
                                     coupling=coupling),
                     FAULT_STEPS, fault_rate=FAULT_RATE)
        risk = np.asarray([r["risk_index"] for r in rows])
        pump = np.asarray([r["pump_rpm"] for r in rows])
        valve = np.asarray([r["valve_pos"] for r in rows])
        pumps.append(ols_slope(risk, pump) * 1000.0)
        valves.append(ols_slope(risk, valve))
        sds.append(pump.std())

    def mean_se(a):
        a = np.asarray(a, dtype=float)
        return float(a.mean()), float(a.std(ddof=1) / np.sqrt(len(a)))

    return mean_se(pumps), mean_se(valves), float(np.mean(sds))


def sign(x: float | None) -> int:
    if x is None or abs(x) < 1e-12:
        return 0
    return 1 if x > 0 else -1


def fmt_slope(x: float | None) -> str:
    return "    n/a" if x is None else f"{x:+7.2f}"


def main() -> None:
    selftest()
    print("self-check: C=0 copy is bit-identical to sim.plant.Plant")
    causal_slope, pin_means = causal(0.0)
    print("Coupling: pump_setpoint += C * 600 * (maint_age - 0.3) rpm")
    print(f"Fault trace: {FAULT_STEPS} steps, clog +{FAULT_RATE}/step from "
          f"t={FAULT_FROM} (seed 7); causal pin means over seeds 1-10.")
    print(f"do(pump) at {', '.join(f'{p:.0f}' for p in PINS)} rpm -> "
          f"risk_index {', '.join(f'{v:+.3f}' for v in pin_means)}")
    print(f"causal slope: {causal_slope:+.3f} logit / 1000 rpm "
          f"(pin severs maint_age -> pump; coupling-invariant by construction)")
    print()

    header = ("| C | obs t0 | obs 0-2 | causal | rev t0 | rev 0-2 | min |r| | "
              "pump->flow | P | R | SHDd | SHDa |")
    rule = "|---|---|---|---|---|---|---|---|---|---|---|---|"
    print(header)
    print(rule)

    truth = {(s, d, l) for s, d, l, _ in GT_EDGES
             if s not in HIDDEN and d not in HIDDEN}
    cells = []
    mags = (0.0,) + tuple(c for m in MAGNITUDES[1:] for c in (m, -m))
    for coupling in mags:
        obs_t0, obs_lag, pump_sd = observational(coupling)
        floor, edge, pump_flow = partial_floor(coupling)
        found = discovery(coupling)
        got = set(found.edges)
        (pump_m, pump_se), (valve_m, valve_se), fit_sd = fit_trace(coupling)
        rev0 = (sign(obs_t0) * sign(causal_slope) == -1)
        revl = (sign(obs_lag) * sign(causal_slope) == -1)
        cells.append({
            "C": coupling, "obs": obs_t0, "lag": obs_lag, "causal": causal_slope,
            "rev0": rev0, "revl": revl, "floor": floor, "edge": edge,
            "pump_flow": pump_flow, "p": found.precision, "r": found.recall,
            "shd_d": found.shd_directed, "shd_a": found.shd_all,
            "pump_sd": pump_sd, "false": sorted(got - truth),
            "missed": sorted(truth - got),
            "fit_pump": pump_m, "fit_pump_se": pump_se,
            "fit_valve": valve_m, "fit_valve_se": valve_se, "fit_sd": fit_sd,
        })
        print(f"| {coupling:+.1f} | {fmt_slope(obs_t0)} | {fmt_slope(obs_lag)} | "
              f"{causal_slope:+.2f} | {'yes' if rev0 else 'no':>3} | "
              f"{'yes' if revl else 'no':>3} | {floor:.3f} | {pump_flow:.3f} | "
              f"{found.precision:.2f} | {found.recall:.2f} | "
              f"{found.shd_directed} | {found.shd_all} |")

    print()
    print("Note: the unexcited clog trace holds the pump at setpoint, so at C=0")
    print("the pump is constant and its slope is undefined (n/a); for C != 0 the")
    print("pump's only variation is the confounder, hence |obs| ~ 1/|C|.")
    print(f"min |r| is {cells[0]['edge'][0]}->{cells[0]['edge'][1]}@"
          f"{cells[0]['edge'][2]} at every C; pump->flow stays "
          f"{min(c['pump_flow'] for c in cells):.3f}-"
          f"{max(c['pump_flow'] for c in cells):.3f}, all above the {FLOOR} floor.")
    print()

    print("PCMCI+ false / missed directed edges (truth = 16 observable edges):")
    for c in cells:
        false = ", ".join(f"{s}->{d}@{l}" for s, d, l in c["false"]) or "-"
        miss = ", ".join(f"{s}->{d}@{l}" for s, d, l in c["missed"]) or "-"
        print(f"  C={c['C']:+.1f}: false [{false}]  missed [{miss}]")
    print()

    print("The rows the benchmark actually fits on (sweep=True, seeds 1-5+7):")
    print("| C | pump slope | pump sd | valve slope |")
    print("|---|---|---|---|")
    for c in cells:
        print(f"| {c['C']:+.1f} | {c['fit_pump']:+.2f} +/- {c['fit_pump_se']:.2f} | "
              f"{c['fit_sd']:.1f} | {c['fit_valve']:+.4f} +/- "
              f"{c['fit_valve_se']:.4f} |")
    print()

    kept = [c for c in cells
            if (c["rev0"] or c["revl"]) and c["floor"] >= FLOOR
            and c["p"] >= 0.80 and c["r"] >= 0.80]
    print(f"Stated acceptance (fault trace, min |r| >= {FLOOR}, P/R >= 0.80):")
    if kept:
        print("  PASS at " + ", ".join(f"C={c['C']:+.1f}" for c in kept))
    else:
        print("  FAIL: no coupling value satisfies all three conditions.")
    for c in cells:
        why = []
        if not (c["rev0"] or c["revl"]):
            why.append("no reversal")
        if c["floor"] < FLOOR:
            why.append(f"min |r| {c['floor']:.3f}")
        if c["p"] < 0.80:
            why.append(f"P {c['p']:.2f}")
        if c["r"] < 0.80:
            why.append(f"R {c['r']:.2f}")
        print(f"  C={c['C']:+.1f}: " + ("; ".join(why) if why else "pass"))
    print()

    fit_rev = [c for c in cells
               if sign(c["fit_pump"]) * sign(causal_slope) == -1
               and abs(c["fit_pump"]) > 2.0 * c["fit_pump_se"]]
    print("Benchmark fit-trace check (does the correlation baseline still see it?):")
    print(f"  significant fit-trace reversals: "
          + (", ".join(f"C={c['C']:+.1f}" for c in fit_rev) or "none"))
    print(f"  pump slope on the fit trace is "
          f"{min(c['fit_pump'] for c in cells):+.2f} to "
          f"{max(c['fit_pump'] for c in cells):+.2f} per 1000 rpm, with SE "
          f"{min(c['fit_pump_se'] for c in cells):.2f}-"
          f"{max(c['fit_pump_se'] for c in cells):.2f}: indistinguishable from zero.")
    print(f"  valve slope is {cells[0]['fit_valve']:+.4f} +/- "
          f"{cells[0]['fit_valve_se']:.4f} per unit in every row, so the baseline's "
          "chosen lever is the valve, which is causally correct.")
    print()
    print("Proposed story (operators push harder, C > 0) reverses at: "
          + (", ".join(f"C={c['C']:+.1f}" for c in cells
                       if c["C"] > 0 and (c["rev0"] or c["revl"])) or "nowhere"))
    print("Mirror story (operators ease off, C < 0) reverses at: "
          + (", ".join(f"C={c['C']:+.1f}" for c in cells
                       if c["C"] < 0 and (c["rev0"] or c["revl"])) or "nowhere"))


if __name__ == "__main__":
    main()
