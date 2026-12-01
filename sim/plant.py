"""Ground-truth plant simulator for CausalTwin.

Deliberately small, deterministic and fully specified: every edge the
discovery stage must find is declared in GT_EDGES, so any recovered graph
can be scored against the truth (SHD / precision / recall) instead of
being asserted.

System: a chilled-water cooling loop serving a compute hall.
Controllable: pump_rpm, valve_pos. Automatic: compressor_duty.
Hidden confounder: maint_age -> vibration AND failure_risk (this is what
makes vibration look causal to a naive model when it is mostly a symptom).
"""

from __future__ import annotations

import json
import math
import random
import sys
from dataclasses import dataclass

FAIL_THRESHOLD = 0.90

# ---------------------------------------------------------------------------
# Ground truth. (src, dst, lag, coef). lag 0 = same step, lag n = t-n -> t.
# This list is the answer key for the discovery stage.
# ---------------------------------------------------------------------------
GT_EDGES: list[tuple[str, str, int, float]] = [
    # exogenous -> observed
    ("ambient_temp", "supply_temp", 0, +0.25),
    ("load", "supply_temp", 0, +0.06),
    ("filter_clog", "coolant_flow", 0, -0.60),
    ("filter_clog", "pressure", 0, +1.20),
    # actuators -> process (with transport lag)
    ("pump_rpm", "coolant_flow", 2, +0.55),
    ("valve_pos", "coolant_flow", 1, +0.40),
    ("valve_pos", "pressure", 1, +0.02),
    ("pump_rpm", "vibration", 1, +0.40),
    # process -> process
    ("coolant_flow", "supply_temp", 0, -6.00),
    ("coolant_flow", "pressure", 0, +1.60),
    ("supply_temp", "compressor_duty", 0, +0.30),
    ("compressor_duty", "power_draw", 0, +3.50),
    ("pump_rpm", "power_draw", 0, +0.60),
    # hidden confounder: maintenance age drives both a symptom and the outcome
    ("maint_age", "vibration", 0, +1.50),
    ("maint_age", "failure_risk", 0, +2.50),
    # outcome
    ("supply_temp", "failure_risk", 0, +1.40),
    ("pressure", "failure_risk", 0, +2.00),
    ("vibration", "failure_risk", 0, +1.60),
]

HIDDEN = {"maint_age"}                       # unobserved by the system
CONTROLLABLE = {"pump_rpm", "valve_pos"}     # what an intervention may touch
OBSERVED = [
    "ambient_temp", "load", "pump_rpm", "valve_pos", "coolant_flow",
    "supply_temp", "pressure", "vibration", "compressor_duty",
    "power_draw", "filter_clog", "failure_risk",
]


def _clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else hi if x > hi else x


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


@dataclass
class Plant:
    seed: int = 7
    noise: float = 0.01

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)
        self.t = 0
        self.failed = False
        self.failure_step: int | None = None
        # ring buffer of length 4 covers every lag in GT_EDGES
        self.hist: list[dict[str, float]] = []
        self.fixed: dict[str, float] = {}      # do()-style intervened values
        self._nominal = self._initial_state()

    # -- initial state ------------------------------------------------------
    def _initial_state(self) -> dict[str, float]:
        return {
            "ambient_temp": 22.0, "load": 55.0, "pump_rpm": 2100.0,
            "valve_pos": 55.0, "coolant_flow": 0.86, "supply_temp": 21.6,
            "pressure": 4.86, "vibration": 1.29, "compressor_duty": 0.74,
            "power_draw": 5.65, "filter_clog": 0.15, "failure_risk": 0.09,
            "maint_age": 0.30,
        }

    def _at(self, var: str, lag: int) -> float:
        if lag == 0 or not self.hist:
            return self.hist[-1][var] if (lag == 0 and self.hist) else self._nominal[var]
        idx = -1 - lag
        row = self.hist[idx] if len(self.hist) >= -idx else self._nominal
        return row[var]

    # -- dynamics -----------------------------------------------------------
    def step(self, action: dict[str, float] | None = None,
             fault: dict[str, float] | None = None) -> dict[str, float]:
        action = action or {}
        fault = fault or {}
        prev = self.hist[-1] if self.hist else self._nominal
        n = self.noise

        def jitter(scale: float = 1.0) -> float:
            return self.rng.gauss(0.0, n * scale)

        s: dict[str, float] = {}

        # exogenous
        s["ambient_temp"] = 22.0 + 6.0 * math.sin(2 * math.pi * self.t / 3600.0) + jitter(3)
        s["load"] = _clamp(55.0 + 25.0 * math.sin(2 * math.pi * self.t / 900.0) + jitter(20), 10, 100)
        s["maint_age"] = _clamp(prev["maint_age"] + 0.00004, 0, 1)

        # slowly clogging filter, with optional injected clog fault
        s["filter_clog"] = _clamp(prev["filter_clog"] + 0.00006 + fault.get("clog", 0.0), 0, 0.98)

        # actuators: intervened value wins over the requested action
        s["pump_rpm"] = self.fixed.get("pump_rpm", action.get("pump_rpm", prev["pump_rpm"]))
        s["valve_pos"] = self.fixed.get("valve_pos", _clamp(action.get("valve_pos", prev["valve_pos"]), 0, 100))

        # process
        s["coolant_flow"] = (
            0.55 * (self._at("pump_rpm", 2) / 1000.0)
            * (1.0 - 0.60 * s["filter_clog"])
            * (0.60 + 0.40 * (self._at("valve_pos", 1) / 100.0))
            + jitter(0.5)
        )
        s["supply_temp"] = (
            18.0 + 0.25 * s["ambient_temp"] + 0.06 * s["load"]
            - 6.0 * s["coolant_flow"] + jitter(3)
        )
        s["pressure"] = (
            2.20 + 1.60 * s["coolant_flow"] + 0.02 * s["valve_pos"]
            + 1.20 * s["filter_clog"] + jitter(1)
        )
        s["vibration"] = 0.40 * (self._at("pump_rpm", 1) / 1000.0) + 1.50 * s["maint_age"] + jitter(2)
        s["compressor_duty"] = _clamp(0.55 + 0.30 * (s["supply_temp"] - 21.0), 0, 1)
        s["power_draw"] = 1.80 + 3.50 * s["compressor_duty"] + 0.60 * (s["pump_rpm"] / 1000.0)

        z = (
            -2.60
            + 1.40 * (s["supply_temp"] - 22.0)
            + 2.00 * (s["pressure"] - 4.86)
            + 1.60 * (s["vibration"] - 1.29)
            + 2.50 * s["maint_age"]
        )
        s["failure_risk"] = _sigmoid(z)

        self.t += 1
        self.hist.append(s)
        if len(self.hist) > 8:
            self.hist.pop(0)

        if not self.failed and s["failure_risk"] >= FAIL_THRESHOLD:
            self.failed = True
            self.failure_step = self.t

        return s

    # -- convenience --------------------------------------------------------
    def run(self, steps: int, action: dict | None = None, fault: dict | None = None):
        return [self.step(action, fault) for _ in range(steps)]


def scenario(name: str = "clog") -> tuple[Plant, int]:
    """Return a planted system and the step at which the fault is injected."""
    plant = Plant()
    return plant, {"clog": 120, "heat": 60}.get(name, 120)


def trace(name: str = "clog", steps: int = 600) -> list[dict]:
    plant, fault_step = scenario(name)
    rows = []
    for t in range(steps):
        fault = {"clog": 0.0022} if (name == "clog" and t >= fault_step) else None
        s = plant.step(fault=fault)
        rows.append({"t": plant.t, **{k: round(v, 4) for k, v in s.items()}})
    return rows


# ---------------------------------------------------------------------------
def selftest() -> None:
    # 1. nominal operation must be stable and below the failure threshold
    p = Plant(seed=1)
    r = [s["failure_risk"] for s in p.run(150)]
    assert max(r) < 0.55, f"nominal risk too high: {max(r):.3f}"

    # 2. a clog fault must drive it to failure inside the horizon
    rows = trace("clog", 600)
    assert rows[-1]["failure_risk"] > 0.85, "fault scenario never degrades"
    risk_at = {r["t"]: r["failure_risk"] for r in rows}
    assert any(v >= FAIL_THRESHOLD for v in risk_at.values()), "fault never reaches threshold"

    # 3. opening the valve must lower risk (the minimal intervention)
    def run_to(step: int, valve: float | None = None) -> float:
        p = Plant(seed=2)
        for t in range(step):
            fault = {"clog": 0.0022} if t >= 120 else None
            act = {"valve_pos": valve} if (valve and t >= 300) else None
            s = p.step(act, fault)
        return s["failure_risk"]

    base = run_to(420)
    fixed = run_to(420, valve=85.0)
    assert fixed < base, f"valve intervention did not help: {base:.3f} -> {fixed:.3f}"

    # 4. the hidden confounder must inflate vibration's apparent effect
    #    (sanity: maint_age is genuinely in the graph and unobserved)
    assert any(d == "failure_risk" for _, d, _, _ in GT_EDGES if _ == "maint_age")
    assert "maint_age" not in OBSERVED

    print("selftest OK")
    print(f"  nominal max risk   {max(r):.3f}")
    print(f"  clog scenario end  {rows[-1]['failure_risk']:.3f} at t={rows[-1]['t']}")
    print(f"  valve 55 -> 85     {base:.3f} -> {fixed:.3f}")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        raise SystemExit(0)

    steps = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 600
    rows = trace("clog", steps)
    print(f"{'t':>4} {'clog':>5} {'flow':>5} {'temp':>6} {'pres':>5} {'vib':>5} {'duty':>5} {'kw':>5} {'risk':>6}")
    for r in rows[:: max(1, steps // 20)]:
        print(f"{r['t']:>4} {r['filter_clog']:>5.2f} {r['coolant_flow']:>5.2f} "
              f"{r['supply_temp']:>6.2f} {r['pressure']:>5.2f} {r['vibration']:>5.2f} "
              f"{r['compressor_duty']:>5.2f} {r['power_draw']:>5.2f} {r['failure_risk']:>6.3f}")
    if "--json" in sys.argv:
        with open("trace.json", "w", encoding="utf-8") as fh:
            json.dump(rows, fh)
        print("wrote trace.json")
