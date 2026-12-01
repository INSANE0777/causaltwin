from sim.plant import simulate, cost, GT_EDGES, NOMINAL, OBSERVED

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

def test_actuators_move_when_excited():
    _, rows, _ = simulate(600, fault_rate=0.0, drift=False, excite=True)
    assert max(r["valve_pos"] for r in rows) - min(r["valve_pos"] for r in rows) > 5
    assert max(r["pump_rpm"] for r in rows) - min(r["pump_rpm"] for r in rows) > 50

def test_fault_reaches_failure():                # AC-2
    plant, rows, _ = simulate(600)
    assert rows[-1]["failure_risk"] >= 0.85 and plant.failure_step is not None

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
    mean = lambda xs: sum(xs) / len(xs)
    std = lambda xs: (sum((x - mean(xs)) ** 2 for x in xs) / len(xs)) ** 0.5
    assert std(load) >= 1.5
    assert std(amb) >= 0.3
