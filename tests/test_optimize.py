from pathlib import Path

import pytest

from core.cost_model import cost
from core.discover import run
from core.model import fit
from core.optimize import ACTUATORS, search
from sim.plant import NOMINAL, simulate

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def recovered():
    _, rows, _ = simulate(3000, fault_rate=0.0, drift=False, excite=True)
    return run(rows, "pcmci")


@pytest.fixture(scope="module")
def fit_rows():
    _, rows, _ = simulate(600, fault_rate=0.0016, drift=True, excite=True, seed=21)
    return rows


@pytest.fixture(scope="module")
def model(recovered, fit_rows):
    return fit(fit_rows, recovered)


@pytest.fixture(scope="module")
def last():
    _, rows, _ = simulate(300)
    return rows[-1]


@pytest.fixture(scope="module")
def rec(model, last, fit_rows):
    return search(model, last, tau=0.30, rows=fit_rows)


def test_optimiser_never_imports_the_oracle():
    src = (ROOT / "core" / "optimize.py").read_text(encoding="utf-8")
    assert "sim.plant" not in src and "import sim" not in src


def test_cost_model_stays_out_of_the_oracle():
    src = (ROOT / "core" / "cost_model.py").read_text(encoding="utf-8")
    assert "sim.plant" not in src and "import sim" not in src


def test_actions_stay_inside_the_fitted_range(rec, model, last):
    assert rec.status == "RECOMMEND"
    for name, value in rec.action.items():
        lo, hi = model.range[name]
        assert lo <= value <= hi, f"{name}={value} outside fitted range ({lo}, {hi})"
    moved = [n for n in ACTUATORS if rec.action[n] != last[n]]
    assert len(moved) == 1, f"k=1 violated: {rec.action}"


def test_abstains_when_nothing_clears_tau(model, last, fit_rows):
    r = search(model, last, tau=0.05, rows=fit_rows)
    assert r.status == "ABSTAIN" and r.action == {}
    assert r.predicted_risk >= 0.05          # the best achievable is still unsafe
    assert r.cost == 0.0


def test_no_action_required_when_already_safe(model, last, fit_rows):
    r = search(model, last, tau=0.99, rows=fit_rows)
    assert r.status == "NO_ACTION_REQUIRED"
    assert r.action == {} and r.cost == 0.0


def test_zero_cost_when_unchanged():
    assert cost({"valve_pos": NOMINAL["valve_pos"],
                 "pump_rpm": NOMINAL["pump_rpm"]}) == 0.0
    assert cost({}) == 0.0
    # sim.plant still re-exports the shared cost model, so old callers work.
    from sim.plant import cost as plant_cost
    assert plant_cost is cost


def test_causal_beats_correlational_baseline(rec, last):
    # AC-8 shape: the causal action clears tau; the correlation-only model
    # chases the pump's marginal association with risk and stays unsafe.
    assert rec.status == "RECOMMEND"
    assert rec.predicted_risk <= rec.baseline["predicted_risk"]
    assert rec.action != rec.baseline["action"]
    assert rec.baseline["action"]["pump_rpm"] != last["pump_rpm"]
    assert rec.baseline["action"]["valve_pos"] == last["valve_pos"]
    assert rec.baseline["cost"] > rec.cost


def test_frontier_is_monotone(rec):
    pts = sorted(rec.frontier)
    assert pts and pts[0][0] == 0.0
    risks = [risk for _, risk in pts]
    assert all(b <= a for a, b in zip(risks, risks[1:])), pts
    assert any(abs(c - rec.cost) < 1e-12 and abs(r - rec.predicted_risk) < 1e-12
               for c, r in pts), "the recommendation is not on its own frontier"


def test_search_is_deterministic(model, last, fit_rows):
    a = search(model, last, tau=0.30, rows=fit_rows)
    b = search(model, last, tau=0.30, rows=fit_rows)
    assert a == b
