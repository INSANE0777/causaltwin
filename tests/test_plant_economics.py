import hashlib
import json
from pathlib import Path

import pytest

from sim.plant import simulate, cost, GT_EDGES, NOMINAL


def test_vibration_is_not_a_cause():             # AC-6 precondition
    assert not any(s == "vibration" and d == "failure_risk" for s, d, _, _ in GT_EDGES)

def test_nominal_is_safe():                      # AC-1
    _, rows, _ = simulate(150, seed=1, fault_rate=0.0)
    assert max(r["failure_risk"] for r in rows) < 0.15

def test_discovery_trace_is_stationary():
    _, rows, _ = simulate(1200, fault_rate=0.0, drift=False, excite=True)
    first = [r["failure_risk"] for r in rows[:400]]
    last  = [r["failure_risk"] for r in rows[-400:]]
    assert abs(sum(first)/len(first) - sum(last)/len(last)) < 0.05

def test_drift_flag_controls_the_ramps():
    """The stationarity test measures risk, where the sigmoid compresses drift.
    This one measures the mechanism: the degrading state itself.
    """
    _, still, _ = simulate(2000, fault_rate=0.0, drift=False, excite=True)
    _, moving, _ = simulate(2000, fault_rate=0.0, drift=True, excite=True)

    def ramp(rows):
        clog = [r["filter_clog"] for r in rows]
        return sum(clog[-400:]) / 400 - sum(clog[:400]) / 400

    assert abs(ramp(still)) < 0.03
    assert ramp(moving) > 0.08

def test_sweep_covers_the_actuator_envelope():
    _, rows, _ = simulate(600, fault_rate=0.0016, drift=True, sweep=True)
    valve = [r["valve_pos"] for r in rows]
    pump = [r["pump_rpm"] for r in rows]

    assert abs(min(valve) - 10.0) <= 5.0
    assert abs(max(valve) - 100.0) <= 5.0
    assert abs(min(pump) - 1800.0) <= 100.0
    assert abs(max(pump) - 2400.0) <= 100.0


def test_sweep_levels_are_decorrelated():
    _, rows, _ = simulate(600, fault_rate=0.0016, drift=True, sweep=True)
    valve = [r["valve_pos"] for r in rows]
    pump = [r["pump_rpm"] for r in rows]

    mean_v = sum(valve) / len(valve)
    mean_p = sum(pump) / len(pump)
    num = sum((v - mean_v) * (p - mean_p) for v, p in zip(valve, pump))
    den = ((sum((v - mean_v) ** 2 for v in valve) ** 0.5)
           * (sum((p - mean_p) ** 2 for p in pump) ** 0.5))
    assert abs(num / den) < 0.4


def test_sweep_does_not_change_the_demo_trace():
    # Hash measured on HEAD before `sweep` existed: the flag must not perturb
    # the RNG stream of the stationary excite trace discovery and the demo use.
    _, rows, _ = simulate(600, seed=7, excite=True)
    assert hashlib.sha256(
        json.dumps(rows, sort_keys=True).encode()).hexdigest() == (
        "770bb47e7fc54869f3d9e7aded3e95e6248b2708b0899f3d6fb3baf05315d75a")


def test_actuators_move_when_excited():
    _, rows, _ = simulate(600, fault_rate=0.0, drift=False, excite=True)
    assert max(r["valve_pos"] for r in rows) - min(r["valve_pos"] for r in rows) > 5
    assert max(r["pump_rpm"] for r in rows) - min(r["pump_rpm"] for r in rows) > 50

def test_fault_reaches_failure():                # AC-2
    plant, rows, _ = simulate(600)
    assert rows[-1]["failure_risk"] >= 0.85 and plant.failure_step is not None

def test_trace_is_reproducible():                # AC-12
    _, a, _ = simulate(200, seed=5)
    _, b, _ = simulate(200, seed=5)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)

def test_valve_is_effective():                   # AC-3
    _, a, _ = simulate(420, action_at=300)
    _, b, _ = simulate(420, action_at=300, action={"valve_pos": 100.0})
    assert a[-1]["failure_risk"] - b[-1]["failure_risk"] >= 0.30

def test_pump_is_dominated():                    # AC-4, AC-10
    _, v, _ = simulate(420, action_at=300, action={"valve_pos": 100.0})
    _, p, _ = simulate(420, action_at=300, action={"pump_rpm": 2400.0})
    assert p[-1]["failure_risk"] - v[-1]["failure_risk"] >= 0.15
    assert cost({"pump_rpm": 2400.0}) >= 5 * cost({"valve_pos": 100.0})
    assert cost({"valve_pos": NOMINAL["valve_pos"], "pump_rpm": NOMINAL["pump_rpm"]}) == 0.0

def test_constant_channel_does_not_poison_zscore():   # Review Focus 4
    from sim.calibrate import zscore
    assert zscore(22.0, {"mean": 22.0, "std": 0.0}) == 0.0

def test_event_channel_is_alive():
    _, _, events = simulate(600)
    assert any(e["type"] == "filter_changed" for e in events)
    _, _, quiet = simulate(300, fault_rate=0.0)
    assert not any(e["type"] == "filter_changed" for e in quiet)

def test_setpoint_change_emits_event():
    _, _, events = simulate(420, action_at=300, action={"valve_pos": 100.0})
    assert any(e["type"] == "valve_adjusted" and e["t"] >= 300 for e in events)
    _, _, pump_events = simulate(420, action_at=300, action={"pump_rpm": 2400.0})
    assert any(e["type"] == "pump_adjusted" for e in pump_events)

def test_gt_signs_match_physics():
    sign = {(s, d): c for s, d, _, c in GT_EDGES}
    assert sign[("filter_clog", "coolant_flow")] < 0      # clog chokes flow
    assert sign[("valve_pos", "pressure")] < 0            # opening the valve drops pressure
    assert sign[("pump_rpm", "vibration")] > 0            # faster pump, more vibration
    assert sign[("coolant_flow", "supply_temp")] < 0      # more flow, colder supply

def test_exogenous_variability_is_not_degenerate():
    _, rows, _ = simulate(600, fault_rate=0.0, drift=False, excite=True)
    load = [r["load"] for r in rows]
    amb = [r["ambient_temp"] for r in rows]

    def mean(xs):
        return sum(xs) / len(xs)

    def std(xs):
        m = mean(xs)
        return (sum((x - m) ** 2 for x in xs) / len(xs)) ** 0.5

    assert std(load) >= 1.5
    assert std(amb) >= 0.3


# --- calibration contract -------------------------------------------------

def test_calibration_is_reproducible_and_matches_committed(tmp_path, monkeypatch):
    """Regenerating from scratch must reproduce the committed artefact exactly.

    A silent mismatch would re-scale every z-score, and with it the risk of
    every run, without any test noticing.
    """
    import sim.calibrate as cal
    import sim.plant as pl

    committed = json.loads(
        (Path(cal.__file__).resolve().parents[1] / "calib.json").read_text(encoding="utf-8"))
    target = tmp_path / "calib.json"
    monkeypatch.setattr(cal, "CALIB_PATH", target)
    monkeypatch.setattr(pl, "CALIB_PATH", target)

    cal.calibrate()
    assert json.loads(target.read_text(encoding="utf-8")) == committed


def test_missing_calib_fails_loudly(tmp_path, monkeypatch):
    import sim.plant as pl

    monkeypatch.setattr(pl, "CALIB_PATH", tmp_path / "absent.json")
    with pytest.raises(FileNotFoundError, match="sim.calibrate"):
        pl.Plant()


def test_bootstrap_permits_start(tmp_path, monkeypatch):
    import sim.plant as pl

    monkeypatch.setattr(pl, "CALIB_PATH", tmp_path / "absent.json")
    plant = pl.Plant(allow_bootstrap=True)
    assert 0.0 <= plant.step()["failure_risk"] <= 1.0
