import copy
import math
import random
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from sim.plant import simulate
from core.discover import GraphResult, run
from core.model import StructuralModel, ensemble, fit, rollout


@pytest.fixture(scope="module")
def stationary_rows():
    _, rows, _ = simulate(3000, fault_rate=0.0, drift=False, excite=True)
    return rows


@pytest.fixture(scope="module")
def recovered(stationary_rows):
    return run(stationary_rows, "pcmci")


@pytest.fixture(scope="module")
def sweep_model(recovered):
    # The identification trace: random-dwell levels across the actuator
    # envelope, fitted on the same recovered graph discovery serves.
    _, rows, _ = simulate(600, fault_rate=0.0016, drift=True, sweep=True,
                          seed=27)
    return fit(rows, recovered)


def test_fit_range_covers_the_search_grid(sweep_model):
    lo, hi = sweep_model.range["valve_pos"]
    assert lo <= 15.0 and hi >= 95.0, (lo, hi)


def test_prediction_at_envelope_edge_matches_the_plant(sweep_model):
    plant, state, _ = simulate(300)
    last = state[-1]
    action = {"valve_pos": 100.0, "pump_rpm": float(last["pump_rpm"])}
    predicted = ensemble(sweep_model, last, action, 120)[0]

    realised = []
    for i in range(40):
        clone = copy.deepcopy(plant)
        clone.rng = random.Random(1000 + i)
        rows = clone.run(120, action=action,
                         fault={"clog": 0.0016})
        realised.append(float(rows[-1]["failure_risk"]))
    mean = sum(realised) / len(realised)

    assert abs(predicted - mean) < 0.05, (
        f"model {predicted:.4f} vs plant {mean:.6f}")


def test_fit_uses_only_recovered_parents(stationary_rows):
    g = GraphResult(edges=[("coolant_flow", "supply_temp", 1)])
    m = fit(stationary_rows, g)
    assert m.parents["supply_temp"] == [("coolant_flow", 1)]
    # The true plant has ambient_temp and load as parents; the recovered graph
    # does not, so the model must not invent them.
    assert "ambient_temp" not in m.parents and "load" not in m.parents


def test_fit_records_the_training_range(stationary_rows, recovered):
    m = fit(stationary_rows, recovered)
    assert m.range["valve_pos"] == (
        min(r["valve_pos"] for r in stationary_rows),
        max(r["valve_pos"] for r in stationary_rows),
    )


def test_rollout_pins_the_actuator(stationary_rows):
    # Give the valve an equation it would otherwise follow, so this proves
    # do() overrides the structural equation rather than merely adding a pin.
    g = GraphResult(edges=[("pump_rpm", "valve_pos", 1),
                           ("valve_pos", "pressure", 1),
                           ("pressure", "risk_index", 1)])
    m = fit(stationary_rows, g)
    assert m.parents["valve_pos"] == [("pump_rpm", 1)]
    last = stationary_rows[-1]

    high = rollout(m, last, {"valve_pos": 100.0}, 60)
    low = rollout(m, last, {"valve_pos": 60.0}, 60)
    assert all(r["valve_pos"] == 100.0 for r in high)
    assert all(r["valve_pos"] == 60.0 for r in low)
    assert high[-1]["valve_pos"] == 100.0 and low[-1]["valve_pos"] == 60.0


def test_rollout_reads_lag_two_from_history():
    m = StructuralModel(
        parents={"P": [], "risk_index": [("P", 2)]},
        coef={"P": {"const": 0.0},
              "risk_index": {"const": 0.0, "P@2": 1.0}},
        resid={"P": 0.0, "risk_index": 0.0},
        range={"P": (0.0, 100.0), "risk_index": (-10.0, 10.0)},
        ar={"P": 0.0, "risk_index": 0.0})
    last = {"P": 19.0, "risk_index": 0.0}
    history = [{"P": 18.0, "risk_index": 0.0}, last]

    out = rollout(m, last, {}, 1, history=history)
    assert out[0]["risk_index"] == 18.0

    # Without history the lag-2 row for step 1 is unknown, so the term is
    # skipped; step 2 has the real row and reads it.
    out = rollout(m, last, {}, 2)
    assert out[0]["risk_index"] == 0.0
    assert out[1]["risk_index"] == 19.0


def test_do_rejects_derived_and_unmodelled_targets(stationary_rows, recovered):
    m = fit(stationary_rows, recovered)
    last = stationary_rows[-1]
    with pytest.raises(ValueError, match="derived"):
        rollout(m, last, {"failure_risk": 0.99}, 2)
    with pytest.raises(ValueError, match="no equation"):
        rollout(m, last, {"maint_age": 0.5}, 2)


def test_collinear_parents_are_rejected():
    rng = np.random.default_rng(1)
    rows = [{"a": float(x), "b": float(x), "risk_index": float(y)}
            for x, y in zip(rng.normal(size=20), rng.normal(size=20))]
    g = GraphResult(edges=[("a", "risk_index", 1), ("b", "risk_index", 1)])
    with pytest.raises(ValueError, match="collinear parents"):
        fit(rows, g)


def test_fit_rejects_a_three_row_design():
    rows = [{"a": float(i), "risk_index": float(i)} for i in range(3)]
    g = GraphResult(edges=[("a", "risk_index", 1)])
    with pytest.raises(ValueError, match="need more than"):
        fit(rows, g)


def test_fit_ignores_a_self_edge():
    rng = np.random.default_rng(2)
    rows = [{"a": float(x), "risk_index": float(y)}
            for x, y in zip(rng.normal(size=20), rng.normal(size=20))]
    g = GraphResult(edges=[("a", "a", 1), ("a", "risk_index", 1)])
    m = fit(rows, g)
    assert m.parents["a"] == []
    assert "a@1" not in m.coef["a"]


def test_rollout_reproduces_the_oracle_roughly(stationary_rows, recovered):  # AC-7 shape
    m = fit(stationary_rows, recovered)
    last = stationary_rows[-1]
    predicted = rollout(m, last, {}, 120)[-1]["risk_index"]

    # Same seed and parameters: the first 3000 rows are identical, so these are
    # the 120 oracle steps that follow `last`.
    _, continued, _ = simulate(3120, fault_rate=0.0, drift=False, excite=True)
    realised = continued[-1]["risk_index"]

    error = abs(predicted - realised) / abs(realised)
    assert error < 0.35, (
        f"relative error {error:.3f}: predicted {predicted:.3f}, "
        f"realised {realised:.3f}")


def test_ensemble_widens_outside_fitted_range(stationary_rows, recovered):
    m = fit(stationary_rows, recovered)
    last = stationary_rows[-1]
    lo, hi = m.range["valve_pos"]
    inside = (lo + hi) / 2.0
    far = hi + 5.0 * (hi - lo)

    in_interval = ensemble(m, last, {"valve_pos": inside}, 60, seed=0)[1]
    far_interval = ensemble(m, last, {"valve_pos": far}, 60, seed=0)[1]
    # The residual scale is the logit width: `failure_risk` is a sigmoid, so a
    # probability interval compresses near 0 even while the model's uncertainty
    # has grown. Logit is the scale `factor` multiplies.
    in_width = _logit_width(in_interval)
    far_width = _logit_width(far_interval)
    assert far_width > in_width, (
        f"interval did not widen: in {in_interval} (logit width {in_width:.4f}) "
        f"far {far_interval} (logit width {far_width:.4f})")


def _logit_width(interval: tuple[float, float]) -> float:
    lo, hi = interval
    return math.log(hi / (1.0 - hi)) - math.log(lo / (1.0 - lo))


def test_extrapolation_interval_is_informative_and_monotone(stationary_rows, recovered):
    m = fit(stationary_rows, recovered)
    last = stationary_rows[-1]
    lo, hi = m.range["valve_pos"]
    width = hi - lo

    near = ensemble(m, last, {"valve_pos": hi + 2.0 * width}, 60, seed=0)[1]
    far = ensemble(m, last, {"valve_pos": hi + 3.0 * width}, 60, seed=0)[1]
    near_width = near[1] - near[0]
    far_width = far[1] - far[0]
    assert near_width < 0.9, f"saturated interval at +2 widths: {near_width:.3f}"
    assert far_width > near_width, (
        f"interval did not keep growing: +2 width {near_width:.3f}, "
        f"+3 width {far_width:.3f}")


def test_ensemble_interval_is_stable_at_the_default_n(stationary_rows, recovered):
    m = fit(stationary_rows, recovered)
    last = stationary_rows[-1]
    lo, hi = m.range["valve_pos"]
    action = {"valve_pos": (lo + hi) / 2.0}

    _, small = ensemble(m, last, action, 60, n=25, seed=0)
    _, big = ensemble(m, last, action, 60, n=200, seed=0)
    small_width = small[1] - small[0]
    big_width = big[1] - big[0]
    assert abs(small_width - big_width) / big_width < 0.10, (
        f"n=25 width {small_width:.4f} vs n=200 width {big_width:.4f}")


def test_model_keeps_state_during_rollout(recovered):
    # The deployed fault trace is used: the sweep spans the actuators while the
    # fault keeps the clog ramp. The self-lag is what keeps filter_clog at its
    # observed level instead of snapping back to the training mean on step one.
    _, rows, _ = simulate(600, fault_rate=0.0016, drift=True, sweep=True)
    m = fit(rows, recovered)
    mean = sum(r["filter_clog"] for r in rows) / len(rows)
    start = rows[399]                      # mid-fault, filter_clog ~0.60
    after = rollout(m, start, {}, 60)[-1]["filter_clog"]

    assert m.ar["filter_clog"] > 0.9, f"self-lag not fitted: {m.ar['filter_clog']}"
    assert after > mean + 0.10, (
        f"rollout lost the state: {start['filter_clog']:.3f} -> {after:.3f}, "
        f"training mean {mean:.3f}")


def test_model_generalises_to_a_held_out_fault_trajectory(recovered):
    # Fit the parameters on seed 21's identification sweep, then evaluate on
    # seed 7: the graph is recovered, the fault ramp and the noise are not
    # shared.
    _, fit_rows, _ = simulate(600, fault_rate=0.0016, drift=True, sweep=True,
                              seed=21)
    m = fit(fit_rows, recovered)
    _, state, _ = simulate(300)                 # seed 7, held out
    last = state[-1]
    predicted = rollout(m, last, {}, 120)[-1]["failure_risk"]
    realised = simulate(420)[1][-1]["failure_risk"]

    error = abs(predicted - realised) / realised
    assert error < 0.25, (
        f"held-out no-action level off by {error:.3f}: "
        f"predicted {predicted:.4f}, realised {realised:.4f}")


def test_model_never_imports_the_oracle():
    src = (Path(__file__).resolve().parents[1] / "core" / "model.py").read_text(
        encoding="utf-8")
    assert "sim.plant" not in src and "import sim" not in src
    assert "GT_EDGES" not in src


def test_bootstrap_is_deterministic(stationary_rows, recovered):
    a = fit(stationary_rows, recovered, n_draws=5, seed=3)
    b = fit(stationary_rows, recovered, n_draws=5, seed=3)
    c = fit(stationary_rows, recovered, n_draws=5, seed=4)

    assert a.coef_draws == b.coef_draws
    assert a.dropped_draws == b.dropped_draws
    assert a.coef_draws != c.coef_draws
    assert len(a.coef_draws["risk_index"]) == 5


def test_ensemble_widens_with_parameter_draws(stationary_rows, recovered):
    m = fit(stationary_rows, recovered, n_draws=10, seed=0)
    point_only = replace(m, coef_draws={}, dropped_draws=0)
    last = stationary_rows[-1]
    lo, hi = m.range["valve_pos"]
    action = {"valve_pos": (lo + hi) / 2.0}

    _, with_draws = ensemble(m, last, action, 60, n=300, seed=0)
    _, without = ensemble(point_only, last, action, 60, n=300, seed=0)
    assert with_draws[1] - with_draws[0] > without[1] - without[0], (
        f"parameter draws did not widen the interval: "
        f"{with_draws} vs {without}")


def _collinear_rows(n=40, break_at=(10, 30)):
    """`b` aliases `a` except on a few rows, so a resample can lose rank."""
    rng = np.random.default_rng(0)
    rows = []
    for i in range(n):
        a = i / 10.0
        b = a + (1.0 if i in break_at else 0.0)
        y = 0.3 * a - 0.2 * b + float(rng.normal(0.0, 0.01))
        rows.append({"a": a, "b": b, "risk_index": y})
    return rows


def _collinear_graph():
    return GraphResult(edges=[("a", "risk_index", 1), ("b", "risk_index", 1)])


def test_collinear_resamples_are_skipped_and_counted():
    rows = _collinear_rows()
    g = _collinear_graph()
    m = fit(rows, g, n_draws=200, seed=0)

    assert 0 < m.dropped_draws < 40, m.dropped_draws   # skipped, under 20%
    for var, draws in m.coef_draws.items():
        assert len(draws) == 200 - m.dropped_draws, var


def test_too_many_collinear_resamples_raise():
    rows = _collinear_rows(break_at=(10,))            # one break row: ~37% drop
    with pytest.raises(ValueError, match="bootstrap dropped"):
        fit(rows, _collinear_graph(), n_draws=50, seed=0)
