"""The three fault mechanisms perturb dynamics, never the declared edge set.

The default `clog` trace is frozen by hash: the new branches must not consume an
RNG draw or change any arithmetic on the path that existed before them.
"""

import hashlib
import json

import pytest

from sim.plant import simulate

# Measured on 8b3a142 before `fault` existed, and again after the branch.
DEFAULT_600_SHA256 = "1fd42e2e235b2ff28ef3374dae44ea2668dc95819b0520b64f5d1d9734b88ad4"

PRE = slice(0, 119)      # pre-fault window, onset t=120
POST = slice(-100, None)  # the RCA scoring window


def _mean(rows, var, window):
    return sum(r[var] for r in rows[window]) / len(rows[window])


def _run(fault):
    _, rows, events = simulate(
        600, fault=fault, fault_rate=0.0016, fault_from=120,
        drift=False, excite=True, seed=7)
    return rows, events


def test_default_clog_trace_is_bit_identical():
    _, rows, _ = simulate(600)
    assert hashlib.sha256(
        json.dumps(rows, sort_keys=True).encode()).hexdigest() == DEFAULT_600_SHA256


def test_fault_kinds_are_inert_at_zero_severity():
    traces = []
    for kind in ("clog", "wear", "bias"):
        _, rows, events = simulate(300, fault=kind, fault_rate=0.0,
                                   drift=False, excite=True, seed=3)
        traces.append(json.dumps(rows, sort_keys=True))
        assert not events
    assert traces[0] == traces[1] == traces[2]


def test_each_fault_emits_its_onset_event():
    for kind, event in (("clog", "filter_changed"), ("wear", "pump_wear"),
                        ("bias", "pressure_sensor_bias")):
        _, events = _run(kind)
        assert [e for e in events if e["type"] == event][0]["t"] == 120


def test_unknown_fault_is_rejected():
    with pytest.raises(ValueError, match="unknown fault"):
        simulate(10, fault="stuck_valve")


def test_wear_raises_pump_speed_and_vibration_without_the_clog_pressure_rise():
    rows, _ = _run("wear")
    assert _mean(rows, "pump_rpm", POST) > _mean(rows, "pump_rpm", PRE) + 80
    assert _mean(rows, "coolant_flow", POST) < _mean(rows, "coolant_flow", PRE) - 0.08
    assert _mean(rows, "vibration", POST) > _mean(rows, "vibration", PRE) + 1.5
    assert _mean(rows, "power_draw", POST) > _mean(rows, "power_draw", PRE) + 2.5
    # Flow falls, so pressure falls; the clog signature raises it instead.
    assert _mean(rows, "pressure", POST) < _mean(rows, "pressure", PRE)


def test_clog_raises_filter_load_and_pressure():
    rows, _ = _run("clog")
    assert _mean(rows, "filter_clog", POST) > _mean(rows, "filter_clog", PRE) + 0.4
    assert _mean(rows, "pressure", POST) > _mean(rows, "pressure", PRE) + 0.1
    assert _mean(rows, "vibration", POST) < _mean(rows, "vibration", PRE) + 0.5


def test_bias_moves_only_the_pressure_measurement():
    rows, _ = _run("bias")
    assert _mean(rows, "pressure", POST) > _mean(rows, "pressure", PRE) + 0.8
    assert abs(_mean(rows, "coolant_flow", POST)
               - _mean(rows, "coolant_flow", PRE)) < 0.1
    assert abs(_mean(rows, "supply_temp", POST)
               - _mean(rows, "supply_temp", PRE)) < 0.5
    assert _mean(rows, "risk_index", POST) > _mean(rows, "risk_index", PRE) + 3


def test_graph_attribution_traces_effects_back_to_the_ancestor():
    from scripts.fault_rca import graph_root, top_channel
    edges = [("pump_rpm", "coolant_flow", 2), ("pump_rpm", "vibration", 1),
             ("pump_rpm", "power_draw", 1)]
    z = {"pump_rpm": 4.7, "coolant_flow": 5.5, "vibration": 14.2,
         "power_draw": 14.1}
    assert top_channel(z) == "vibration"
    assert graph_root(z, edges) == "pump_rpm"
    # Without an anomalous entry channel the graph can only name the effect.
    assert graph_root({"vibration": 14.2}, edges) == "vibration"


def test_wear_and_clog_are_separable_on_pressure_and_vibration():
    clog, _ = _run("clog")
    wear, _ = _run("wear")
    assert _mean(wear, "pressure", POST) < _mean(wear, "pressure", PRE)
    assert _mean(clog, "pressure", POST) > _mean(clog, "pressure", PRE)
    assert (_mean(wear, "vibration", POST) - _mean(wear, "vibration", PRE)
            > _mean(clog, "vibration", POST) - _mean(clog, "vibration", PRE) + 1.0)
