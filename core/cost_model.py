"""Operator cost model shared by the simulator and the optimiser.

`core` must never import `sim`, so the economics the two layers agree on live
here. `sim/plant.py` imports and re-exports every name below, so existing
callers keep working.

`BASE_ACTION` repeats the nominal actuator positions from the plant's `NOMINAL`
because the core layer cannot import it. It is the reference point the
one-argument `cost(action)` is measured from.
"""

from __future__ import annotations

COST_PER_VALVE_UNIT = 1.0
COST_PER_PUMP_RPM = 6.0
# admissible movement per maintenance window (not enforced by the optimiser:
# the fitted range is the binding restriction, and it is narrower here)
MAX_VALVE_DELTA = 45.0
MAX_PUMP_DELTA = 300.0

BASE_ACTION = {"pump_rpm": 2100.0, "valve_pos": 55.0}


def cost(action: dict[str, float], base: dict[str, float] | None = None) -> float:
    """Rupees to move `action` away from `base` (default: nominal setpoints)."""
    base = base or BASE_ACTION
    return (
        abs(action.get("valve_pos", base["valve_pos"]) - base["valve_pos"]) * COST_PER_VALVE_UNIT
        + abs(action.get("pump_rpm", base["pump_rpm"]) - base["pump_rpm"]) * COST_PER_PUMP_RPM
    )
