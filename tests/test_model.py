from pathlib import Path

import pytest

from sim.plant import simulate
from core.discover import GraphResult, run
from core.model import ensemble, fit, rollout


@pytest.fixture(scope="module")
def stationary_rows():
    _, rows, _ = simulate(3000, fault_rate=0.0, drift=False, excite=True)
    return rows


@pytest.fixture(scope="module")
def recovered(stationary_rows):
    return run(stationary_rows, "pcmci")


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


def test_rollout_pins_the_actuator(stationary_rows, recovered):
    # Give the valve an equation it would otherwise follow, so this proves
    # do() overrides the structural equation rather than merely adding a pin.
    g = GraphResult(edges=list(recovered.edges) + [("pump_rpm", "valve_pos", 1)])
    m = fit(stationary_rows, g)
    assert m.parents["valve_pos"] == [("pump_rpm", 1)]
    last = stationary_rows[-1]

    high = rollout(m, last, {"valve_pos": 100.0}, 60)
    low = rollout(m, last, {"valve_pos": 60.0}, 60)
    assert all(r["valve_pos"] == 100.0 for r in high)
    assert all(r["valve_pos"] == 60.0 for r in low)
    assert high[-1]["valve_pos"] == 100.0 and low[-1]["valve_pos"] == 60.0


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

    _, (in_lo, in_hi) = ensemble(m, last, {"valve_pos": inside}, 60, seed=0)
    _, (far_lo, far_hi) = ensemble(m, last, {"valve_pos": far}, 60, seed=0)
    assert (far_hi - far_lo) > (in_hi - in_lo), (
        f"interval did not widen: in [{in_lo:.4f}, {in_hi:.4f}] "
        f"far [{far_lo:.4f}, {far_hi:.4f}]")


def test_model_keeps_state_during_rollout(recovered):
    # A fault trace is used because that is the regime the demo runs in; the
    # self-lag is what keeps filter_clog at its observed level instead of
    # snapping back to the training mean on step one.
    _, rows, _ = simulate(600, fault_rate=0.0016, drift=True, excite=True)
    m = fit(rows, recovered)
    mean = sum(r["filter_clog"] for r in rows) / len(rows)
    start = rows[399]                      # mid-fault, filter_clog ~0.60
    after = rollout(m, start, {}, 60)[-1]["filter_clog"]

    assert m.ar["filter_clog"] > 0.9, f"self-lag not fitted: {m.ar['filter_clog']}"
    assert after > mean + 0.10, (
        f"rollout lost the state: {start['filter_clog']:.3f} -> {after:.3f}, "
        f"training mean {mean:.3f}")


def test_model_generalises_to_a_held_out_fault_trajectory(recovered):
    # Fit the parameters on seed 21, then evaluate on seed 7: the graph is
    # recovered, the fault ramp and the noise are not shared.
    _, fit_rows, _ = simulate(600, fault_rate=0.0016, drift=True, excite=True,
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
