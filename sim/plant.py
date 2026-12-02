"""Ground-truth plant simulator for CausalTwin.

Deliberately small, deterministic and fully specified: every edge the
discovery stage must find is declared in GT_EDGES, so any recovered graph
can be scored against the truth (SHD / precision / recall) instead of
being asserted.

System: a chilled-water cooling loop serving a compute hall.
Controllable: pump_rpm, valve_pos. Automatic: compressor_duty.
Hidden confounder: maint_age -> vibration AND risk_index. This is what
makes vibration look causal to a naive model when it is a symptom.

Intended economics (asserted by selftest):
  * opening the valve is the cheap, effective intervention
  * raising pump speed is the intuitive one, and it barely helps, because
    the extra pressure it creates eats the cooling gain
  * a plant manager who chases vibration wastes the maintenance window

v3: vibration no longer enters the risk equation (it is a pure symptom of
maint_age); the `drift` flag separates the stationary discovery trace from
the degrading demo trace; `excite` dithers both actuators so their edges are
learnable. Exogenous drivers are AR(1), not sinusoidal: a time-of-day cycle
would confound LPCMCI, which needs stationarity.

v4: every observable parent is read at t-1 or t-2. A lag-0 edge has no
direction to recover — PCMCI+ can only report it undirected — so a plant that
demands one asks for something no method can deliver. The only remaining
contemporaneous parents are the hidden `maint_age`, which must stay un-lagged
to be a genuine confounder.

`risk_index` is the linear outcome (`failure_risk = sigmoid(risk_index)`);
discovery uses the linear channel because ParCorr assumes linear-Gaussian
data, and the sigmoid stays for the UI, the countdown and the economics.
Every AR(1) driver has phi <= 0.85: at 0.98 the effective sample size is ~80
and spurious reverse edges appear. Innovation sd is rescaled to hold the
stationary variance, so the variability floors still pass.

v5: `sweep` is the identification excitation, separate from `excite`.
Discovery needs a stationary trace, so `excite` is untouched. Identification
needs range coverage, so `sweep` holds a random-dwell multi-level sequence with
each actuator drawing independently from its full grid: the fitted model then
sees the envelope the optimiser searches, instead of a +/- dither band.
"""

from __future__ import annotations

import json
import math
import random
import sys
from dataclasses import dataclass
from pathlib import Path

if __package__ in (None, ""):     # allow `python sim/plant.py --selftest`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.cost_model import (  # noqa: E402,F401  (re-exported: same names as before)
    COST_PER_PUMP_RPM, COST_PER_VALVE_UNIT, MAX_PUMP_DELTA, MAX_VALVE_DELTA,
    PUMP_MAX, PUMP_MIN, VALVE_MAX, VALVE_MIN, cost)
from sim.calibrate import CALIB_PATH, zscore  # noqa: E402

FAIL_THRESHOLD = 0.90
RISK_NOMINAL = 0.03
NOMINAL = {
    "ambient_temp": 22.0, "load": 55.0, "pump_rpm": 2100.0,
    "valve_pos": 55.0, "coolant_flow": 0.733, "supply_temp": 22.40,
    "pressure": 4.70, "vibration": 1.29, "compressor_duty": 0.55,
    "power_draw": 13.9, "filter_clog": 0.15, "failure_risk": 0.03,
    "maint_age": 0.30, "risk_index": -3.476,       # logit(RISK_NOMINAL)
}

# Risk index weights, in logit units per nominal standard deviation (per unit
# for the dimensionless maint_age). Pressure is the mechanical failure channel
# and the one the clog fault moves outside its normal band; supply temperature
# is a weaker thermal term so ordinary weather swings are not alarms.
W_SUPPLY = 0.4
W_PRESSURE = 0.5
W_MAINT = 1.5
# innovation on the linear index, in logit units. Small enough that the
# parents stay identifiable, large enough that the outcome is not deterministic.
RISK_IDX_NOISE = 0.15

# stationary AR(1) drivers: (phi, innovation sd).
# phi caps memory at ~6 steps (0.85); 0.95+ would leave an effective sample
# size too small for the CI tests. Innovation sd is rescaled by
# sqrt((1 - phi_new^2) / (1 - phi_old^2)) so the stationary variance, and with
# it the variability floors, are unchanged.
def _shorter_memory(ar: tuple[float, float], phi: float) -> tuple[float, float]:
    phi_old, sd_old = ar
    return phi, sd_old * math.sqrt((1.0 - phi * phi) / (1.0 - phi_old * phi_old))


# ambient is only sampled every 5th step, so at phi=0.85 it is the 0.2 Hz channel.
AMBIENT_AR = _shorter_memory((0.9, 0.3), 0.85)
LOAD_AR = _shorter_memory((0.9, 1.0), 0.85)
# The latent wear shock is white on purpose. Any memory in it puts a *directed*
# lagged proxy (vibration at t-1 -> risk at t) into the observed projection, and
# no latent-aware method can tell that proxy from a cause: the confounder claim
# (AC-6) would be unachievable in principle. Persistence lives in the ramp, not
# in the innovation.
MAINT_AR = _shorter_memory((0.98, 0.02), 0.0)
CLOG_AR = _shorter_memory((0.95, 0.0087), 0.85)
# Injected fault scales. `fault_rate` is the per-step severity for all three
# faults; these constants turn it into the physical effect of each mechanism.
# Wear adds rpm because a worn pump is driven faster to hold flow, which is
# what makes `pump_rpm` the observable entry channel rather than a symptom.
WEAR_FLOW_GAIN = 0.35       # fraction of flow lost at wear == 1
WEAR_RPM_GAIN = 200.0       # rpm of controller compensation at wear == 1
WEAR_VIB_GAIN = 3.0
WEAR_POWER_GAIN = 8.0
BIAS_GAIN = 2.0             # psi of sensor error per unit of bias drift
BIAS_CAP = 1.2              # the transducer drifts, then sticks here
FAULT_EVENTS = {
    "clog": "filter_changed",
    "wear": "pump_wear",
    "bias": "pressure_sensor_bias",
}
VALVE_DITHER = _shorter_memory((0.9, 1.2), 0.85)
PUMP_DITHER = _shorter_memory((0.9, 15.0), 0.85)
# excitation stays inside a band a real operator would tolerate. The bound is a
# guard, not the driver: the AR innovation sets the wander, so the fitted range
# is roughly centre +/- 3 stationary sd. The optimiser is restricted to that
# range rather than extrapolating beyond it.
VALVE_DITHER_BOUND = 20.0
PUMP_DITHER_BOUND = 200.0

# actuator travel limits live in core/cost_model.py and are re-exported above

# Identification excitation: a random-dwell multi-level sequence over the whole
# envelope. Levels are held for a block, so within-block variation cannot bias
# the regression through measurement error, and the random dwell (rather than a
# shared period) keeps the two actuators decorrelated and breaks lag
# collinearity. Valve and pump draw independently.
SWEEP_LEVELS = {
    "valve_pos": (10.0, 25.0, 40.0, 55.0, 70.0, 85.0, 100.0),
    "pump_rpm": (1800.0, 1950.0, 2100.0, 2250.0, 2400.0),
}
SWEEP_DWELL = (8, 20)
SWEEP_EVENTS = {"valve_pos": "valve_adjusted", "pump_rpm": "pump_adjusted"}


def _load_calib(allow_bootstrap: bool = False) -> dict[str, dict[str, float]]:
    try:
        return json.loads(CALIB_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if not allow_bootstrap:
            raise FileNotFoundError(
                f"calib.json not found at {CALIB_PATH}; "
                "run `python -m sim.calibrate` to create it") from None
        # Explicit opt-in (calibrate() does this before the file exists).
        return {v: {"mean": NOMINAL[v], "std": 1.0} for v in ("supply_temp", "pressure")}

# ---------------------------------------------------------------------------
# Ground truth: (src, dst, lag, nominal marginal coef).
# lag n = t-n -> t. Every edge between observable variables has lag >= 1: a
# contemporaneous link has no direction that any CI-based method can recover,
# so declaring one would make the answer key unanswerable. Coefficients are
# marginal at the nominal operating point, for documentation and sign-checking
# only; SHD scoring uses edge existence, and signs are asserted. Risk
# coefficients are index-scale marginals (weight / calibration std).
# ---------------------------------------------------------------------------
GT_EDGES: list[tuple[str, str, int, float]] = [
    # exogenous -> process
    ("ambient_temp", "supply_temp", 1, +0.25),
    ("load", "supply_temp", 1, +0.06),
    ("filter_clog", "coolant_flow", 1, -0.490),
    ("filter_clog", "pressure", 1, +1.200),
    # actuators -> process (transport lag)
    ("pump_rpm", "coolant_flow", 2, +0.354),        # per 1000 rpm
    ("valve_pos", "coolant_flow", 1, +0.0068),
    ("valve_pos", "pressure", 1, -0.030),
    ("pump_rpm", "vibration", 1, +0.0008),
    # process -> process
    ("coolant_flow", "supply_temp", 1, -6.00),
    ("coolant_flow", "pressure", 1, +1.60),
    ("coolant_flow", "power_draw", 1, +12.0),
    ("supply_temp", "compressor_duty", 1, +0.30),
    ("compressor_duty", "power_draw", 1, +3.50),
    ("pump_rpm", "power_draw", 1, +0.0006),
    # hidden confounder: drives both a symptom and the outcome, contemporaneously
    ("maint_age", "vibration", 0, +1.50),
    ("maint_age", "risk_index", 0, W_MAINT),
    # outcome (vibration is deliberately absent)
    ("supply_temp", "risk_index", 1, +1.42),
    ("pressure", "risk_index", 1, +7.82),
]

HIDDEN = {"maint_age"}
CONTROLLABLE = {"pump_rpm", "valve_pos"}
# Display-only: simulated for the UI and the failure countdown, never scored.
DISPLAY_ONLY = {"failure_risk"}
OBSERVED = [
    "ambient_temp", "load", "pump_rpm", "valve_pos", "coolant_flow",
    "supply_temp", "pressure", "vibration", "compressor_duty",
    "power_draw", "filter_clog", "risk_index",
]

# cost model lives in core/cost_model.py and is re-exported above
RISK_CEILING = 0.30


def _clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else hi if x > hi else x


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _ar_start(centre: float, ar: tuple[float, float], rng: random.Random) -> float:
    """Draw from the AR(1)'s stationary distribution so there is no warm-up."""
    phi, sd = ar
    return centre + rng.gauss(0.0, sd / math.sqrt(1.0 - phi * phi))


def _ar_step(prev: float, centre: float, ar: tuple[float, float],
             rng: random.Random) -> float:
    phi, sd = ar
    return centre + phi * (prev - centre) + rng.gauss(0.0, sd)


@dataclass
class Plant:
    seed: int = 7
    noise: float = 0.01
    drift: bool = True
    excite: bool = False
    sweep: bool = False
    allow_bootstrap: bool = False

    def __post_init__(self) -> None:
        # Raises FileNotFoundError unless bootstrap is explicitly allowed.
        self.calib = _load_calib(self.allow_bootstrap)
        # B0 places the nominal operating point at exactly RISK_NOMINAL.
        self.b0 = math.log(RISK_NOMINAL / (1.0 - RISK_NOMINAL)) - (
            W_SUPPLY * zscore(NOMINAL["supply_temp"], self.calib["supply_temp"])
            + W_PRESSURE * zscore(NOMINAL["pressure"], self.calib["pressure"])
            + W_MAINT * NOMINAL["maint_age"]
        )
        self.rng = random.Random(self.seed)
        self.t = 0
        self.failed = False
        self.failure_step: int | None = None
        self.hist: list[dict[str, float]] = []
        self.fixed: dict[str, float] = {}   # do()-style pinned actuators
        self.events: list[dict] = []
        self.sweep_left = 0                 # steps left in the current block
        self.sweep_level: dict[str, float] = {}
        # every AR driver starts in its stationary distribution: no warm-up
        self.ambient = _ar_start(NOMINAL["ambient_temp"], AMBIENT_AR, self.rng)
        self.load = _ar_start(NOMINAL["load"], LOAD_AR, self.rng)
        # degradation = monotone drift + zero-mean process noise, so drift=False
        # is stationary while drift=True still ages the plant.
        self.maint_drift = 0.0
        self.maint_noise = _ar_start(0.0, MAINT_AR, self.rng)
        self.clog_drift = 0.0
        self.clog_noise = _ar_start(0.0, CLOG_AR, self.rng)
        # fault state lives only on the injected path; both stay zero otherwise
        self.wear_drift = 0.0
        self.bias_drift = 0.0

    def _lag(self, var: str, k: int) -> float:
        idx = len(self.hist) - k
        return self.hist[idx][var] if idx >= 0 else NOMINAL[var]

    def _dither(self, prev: float, centre: float, ar: tuple[float, float],
                bound: float) -> float:
        """Bounded, mean-reverting walk: the loop returns an actuator to setpoint."""
        phi, sd = ar
        return _clamp(centre + phi * (prev - centre) + self.rng.gauss(0.0, sd),
                      centre - bound, centre + bound)

    def _sweep(self, prev: dict[str, float]) -> tuple[float, float]:
        """Hold each actuator at a grid level for a random block.

        At each boundary every actuator draws its own level, so valve and pump
        are decorrelated by construction and the dwell length is not shared.
        """
        if self.sweep_left <= 0:
            self.sweep_left = self.rng.randint(*SWEEP_DWELL)
            for name, levels in SWEEP_LEVELS.items():
                level = float(self.rng.choice(levels))
                if level != self.sweep_level.get(name, prev[name]):
                    self.events.append({"t": self.t, "type": SWEEP_EVENTS[name]})
                self.sweep_level[name] = level
        self.sweep_left -= 1
        return self.sweep_level["valve_pos"], self.sweep_level["pump_rpm"]

    def step(self, action: dict[str, float] | None = None,
             fault: dict[str, float] | None = None) -> dict[str, float]:
        action = action or {}
        fault = fault or {}
        prev = self.hist[-1] if self.hist else NOMINAL
        n = self.noise
        self.t += 1

        def jitter(scale: float = 1.0) -> float:
            return self.rng.gauss(0.0, n * scale)

        s: dict[str, float] = {}

        # exogenous: ambient is a 0.2 Hz channel, load is 1 Hz
        if (self.t - 1) % 5 == 0:
            self.ambient = _clamp(
                _ar_step(self.ambient, 22.0, AMBIENT_AR, self.rng), 10, 40)
        s["ambient_temp"] = self.ambient
        self.load = _clamp(_ar_step(self.load, 55.0, LOAD_AR, self.rng), 10, 100)
        s["load"] = self.load

        # slow degradation, plus optional injected clog fault
        self.maint_drift += 0.00004 if self.drift else 0.0
        self.maint_noise = _ar_step(self.maint_noise, 0.0, MAINT_AR, self.rng)
        s["maint_age"] = _clamp(NOMINAL["maint_age"] + self.maint_drift + self.maint_noise, 0, 1)

        self.clog_drift += (0.00006 if self.drift else 0.0) + fault.get("clog", 0.0)
        self.clog_noise = _ar_step(self.clog_noise, 0.0, CLOG_AR, self.rng)
        s["filter_clog"] = _clamp(NOMINAL["filter_clog"] + self.clog_drift + self.clog_noise, 0, 0.98)

        # fault state advances once per step, so `fault_rate` stays the severity
        # per step for every mechanism. Neither line draws from the RNG.
        prev_wear = self.wear_drift
        self.wear_drift += fault.get("wear", 0.0)
        self.bias_drift += fault.get("bias", 0.0)

        # actuators: a pinned (intervened) value beats a requested action,
        # which beats the identification sweep, which beats the excitation
        # dither, which beats holding position. The wear offset from the last
        # step is removed before the dither so the compensation does not feed
        # back into its own setpoint.
        base_pump = prev["pump_rpm"] - WEAR_RPM_GAIN * prev_wear
        if action:
            valve = _clamp(action.get("valve_pos", prev["valve_pos"]), 0, 100)
            pump = action.get("pump_rpm", base_pump)
            if "valve_pos" in action and valve != prev["valve_pos"]:
                self.events.append({"t": self.t, "type": "valve_adjusted"})
            if "pump_rpm" in action and pump != base_pump:
                self.events.append({"t": self.t, "type": "pump_adjusted"})
        elif self.sweep:
            valve, pump = self._sweep(prev)
        elif self.excite:
            valve = self._dither(prev["valve_pos"], NOMINAL["valve_pos"],
                                 VALVE_DITHER, VALVE_DITHER_BOUND)
            pump = self._dither(base_pump, NOMINAL["pump_rpm"],
                                PUMP_DITHER, PUMP_DITHER_BOUND)
        else:
            valve, pump = prev["valve_pos"], base_pump
        s["pump_rpm"] = _clamp(self.fixed.get("pump_rpm", pump), PUMP_MIN, PUMP_MAX)
        if self.wear_drift:
            s["pump_rpm"] = _clamp(
                s["pump_rpm"] + WEAR_RPM_GAIN * self.wear_drift, PUMP_MIN, PUMP_MAX)
        s["valve_pos"] = _clamp(self.fixed.get("valve_pos", valve), VALVE_MIN, VALVE_MAX)

        # process (topological order). Every observable parent is already in
        # hist at t-1 or t-2: the loops carry transport delay, so each link has
        # a direction the trace can actually show. Only the hidden maint_age
        # stays contemporaneous.
        flow = (
            0.55 * (self._lag("pump_rpm", 2) / 1000.0)
            * (1.0 - 0.60 * self._lag("filter_clog", 1))
            * (0.35 + 0.65 * (self._lag("valve_pos", 1) / 100.0))
            + jitter(0.5)
        )
        if self.wear_drift:
            flow *= max(0.0, 1.0 - WEAR_FLOW_GAIN * self.wear_drift)
        s["coolant_flow"] = flow
        s["supply_temp"] = (
            18.0 + 0.25 * self._lag("ambient_temp", 1)
            + 0.06 * self._lag("load", 1)
            - 6.0 * self._lag("coolant_flow", 1) + jitter(3)
        )
        pressure = (
            5.00 + 1.60 * self._lag("coolant_flow", 1)
            - 0.03 * self._lag("valve_pos", 1)
            + 1.20 * self._lag("filter_clog", 1) + jitter(1)
        )
        if self.bias_drift:
            pressure += min(BIAS_CAP, BIAS_GAIN * self.bias_drift)
        s["pressure"] = pressure
        vibration = (
            -0.84 + 0.80 * (self._lag("pump_rpm", 1) / 1000.0)
            + 1.50 * s["maint_age"] + jitter(2)
        )
        if self.wear_drift:
            vibration += WEAR_VIB_GAIN * self.wear_drift
        s["vibration"] = vibration
        # duty and power carry their own innovation: a channel that is an exact
        # function of another makes the two edges aliases, and no CI test can
        # tell "duty -> power" from "supply -> power at the same distance".
        s["compressor_duty"] = _clamp(
            0.55 + 0.30 * (self._lag("supply_temp", 1) - 22.40) + jitter(3), 0, 1)
        power = (
            1.80 + 3.50 * self._lag("compressor_duty", 1)
            + 0.60 * (self._lag("pump_rpm", 1) / 1000.0)
            + 12.0 * self._lag("coolant_flow", 1) + jitter(5)
        )
        if self.wear_drift:
            power += WEAR_POWER_GAIN * self.wear_drift
        s["power_draw"] = power

        idx = (
            self.b0
            + W_SUPPLY * zscore(self._lag("supply_temp", 1), self.calib["supply_temp"])
            + W_PRESSURE * zscore(self._lag("pressure", 1), self.calib["pressure"])
            + W_MAINT * s["maint_age"]
        )
        # linear index for discovery; the sigmoid is the display/countdown view
        s["risk_index"] = idx + self.rng.gauss(0.0, RISK_IDX_NOISE)
        s["failure_risk"] = _sigmoid(s["risk_index"])

        self.hist.append(s)
        if len(self.hist) > 8:
            self.hist.pop(0)

        if not self.failed and s["failure_risk"] >= FAIL_THRESHOLD:
            self.failed = True
            self.failure_step = self.t

        return s

    def run(self, steps: int, action: dict | None = None, fault: dict | None = None):
        return [self.step(action, fault) for _ in range(steps)]


# ---------------------------------------------------------------------------
def simulate(steps: int = 600, *, fault_rate: float = 0.0016, fault_from: int = 120,
             fault: str = "clog", drift: bool = True, excite: bool = False,
             sweep: bool = False, action_at: int | None = None,
             action: dict[str, float] | None = None,
             seed: int = 7) -> tuple[Plant, list[dict[str, float]], list[dict]]:
    """Run one fault scenario, optionally applying a control change mid-run.

    `fault` selects the mechanism (`clog`, `wear`, `bias`); `fault_rate` is its
    severity per step for all three. The default stays `clog`, so existing
    callers and traces are unchanged.

    drift=False and fault_rate=0.0 give a stationary trace: the degradation
    ramps are frozen and only the zero-mean process noise and the excitation
    dither drive the plant.

    `excite` is the stationary dither discovery and the demo need. `sweep` is
    the random-dwell multi-level sequence identification needs: it spans the
    actuator envelope so the fitted model's range covers the searched grid.
    They are different traces for different purposes and are never combined.

    An explicit `action` replaces the excitation for *every* actuator, so an
    actuator the action does not mention holds its last position rather than
    dithering or sweeping. /apply relies on this: it pins one actuator and
    expects the rest to freeze.
    """
    if fault not in FAULT_EVENTS:
        raise ValueError(f"unknown fault {fault!r}; use one of {sorted(FAULT_EVENTS)}")
    plant = Plant(seed=seed, drift=drift, excite=excite, sweep=sweep)
    rows: list[dict[str, float]] = []
    fault_start = max(1, fault_from)
    for t in range(1, steps + 1):
        if fault_rate > 0 and t == fault_start:
            plant.events.append({"t": t, "type": FAULT_EVENTS[fault]})
        injection = {fault: fault_rate} if (fault_rate and t >= fault_from) else None
        act = action if (action and action_at is not None and t >= action_at) else None
        rows.append(plant.step(act, injection))
    return plant, rows, plant.events


def trace(steps: int = 600) -> list[dict]:
    _, rows, _ = simulate(steps)
    return [{"t": i + 1, **{k: round(v, 4) for k, v in r.items()}} for i, r in enumerate(rows)]


# ---------------------------------------------------------------------------
def selftest() -> None:
    # 1. nominal operation is stable and well below the failure threshold
    p = Plant(seed=1)
    nominal = [s["failure_risk"] for s in p.run(150)]
    assert max(nominal) < 0.15, f"nominal risk too high: {max(nominal):.3f}"

    # 2. the clog fault drives the plant to failure inside the horizon
    plant, rows, _ = simulate(600)
    end = rows[-1]["failure_risk"]
    assert end > 0.85, f"fault scenario never degrades: {end:.3f}"
    assert plant.failure_step is not None, "fault never crossed the failure threshold"

    # 3. opening the valve is the effective intervention
    _, base_rows, _ = simulate(420, action_at=300)
    risk_before = base_rows[-1]["failure_risk"]
    _, valve_rows, _ = simulate(420, action_at=300, action={"valve_pos": 100.0})
    risk_valve = valve_rows[-1]["failure_risk"]
    assert risk_valve < risk_before - 0.30, (
        f"valve intervention too weak: {risk_before:.3f} -> {risk_valve:.3f}")

    # 4. cranking the pump barely helps: the pressure penalty eats the gain
    _, pump_rows, _ = simulate(420, action_at=300, action={"pump_rpm": 2400.0})
    risk_pump = pump_rows[-1]["failure_risk"]
    assert risk_pump > risk_valve + 0.15, (
        f"pump should be much worse than valve: valve {risk_valve:.3f} pump {risk_pump:.3f}")

    # 5. the valve route is also far cheaper
    c_valve = cost({"valve_pos": 100.0})
    c_pump = cost({"pump_rpm": 2400.0})
    assert c_valve * 5 < c_pump, f"cost model wrong: valve {c_valve} pump {c_pump}"

    # 6. the hidden confounder exists and is genuinely unobservable
    assert any(src == "maint_age" and dst == "risk_index" for src, dst, _, _ in GT_EDGES)
    assert "maint_age" not in OBSERVED

    # 7. no declared edge between two observable variables is contemporaneous
    assert not [e for e in GT_EDGES if e[2] == 0 and e[0] not in HIDDEN]
    assert "risk_index" in OBSERVED and "failure_risk" not in OBSERVED

    print("selftest OK")
    print(f"  nominal max risk   {max(nominal):.3f}")
    print(f"  clog end risk      {end:.3f}   failure at t={plant.failure_step}")
    print(f"  no action @420     {risk_before:.3f}")
    print(f"  valve ->100        {risk_valve:.3f}   cost {c_valve:.0f}")
    print(f"  pump  ->2400       {risk_pump:.3f}   cost {c_pump:.0f}")
    print(f"  true edges         {len(GT_EDGES)}   observed vars {len(OBSERVED)}")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        raise SystemExit(0)

    steps = next((int(a) for a in sys.argv[1:] if a.isdigit()), 600)
    rows = trace(steps)
    print(f"{'t':>4} {'clog':>5} {'flow':>5} {'temp':>6} {'pres':>5} {'vib':>5} {'kw':>6} {'risk':>6}")
    for r in rows[:: max(1, steps // 20)]:
        print(f"{r['t']:>4} {r['filter_clog']:>5.2f} {r['coolant_flow']:>5.2f} "
              f"{r['supply_temp']:>6.2f} {r['pressure']:>5.2f} {r['vibration']:>5.2f} "
              f"{r['power_draw']:>6.2f} {r['failure_risk']:>6.3f}")
    if "--json" in sys.argv:
        with open("trace.json", "w", encoding="utf-8") as fh:
            json.dump(rows, fh)
        print("wrote trace.json")
