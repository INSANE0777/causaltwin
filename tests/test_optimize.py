from pathlib import Path

import pytest

from core.cost_model import (
    MAX_PUMP_DELTA, MAX_VALVE_DELTA, PUMP_MAX, PUMP_MIN, VALVE_MAX, VALVE_MIN,
    cost)
from core.discover import run
from core.model import StructuralModel, _support, ensemble, fit
from core.optimize import ACTUATORS, DELTA, ENVELOPE, HORIZON, _grid, search
from sim.plant import NOMINAL, simulate

ROOT = Path(__file__).resolve().parents[1]
TAU = 0.30


@pytest.fixture(scope="module")
def recovered():
    _, rows, _ = simulate(3000, fault_rate=0.0, drift=False, excite=True)
    return run(rows, "pcmci")


@pytest.fixture(scope="module")
def fit_rows():
    # The deployed fit trace: the identification sweep spans the actuator
    # envelope, so the grid is scored on support rather than clipped to a
    # dither band. Seed 27 is the app's FIT_SEED.
    _, rows, _ = simulate(600, fault_rate=0.0016, drift=True, sweep=True, seed=27)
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
    return search(model, last, tau=TAU, rows=fit_rows)


@pytest.fixture(scope="module")
def scored(model, last):
    """The whole k=1 grid with (cost, mean, (lo, p95)): the evidence the tests
    below read, scored once instead of once per test."""
    return [(cand, cost(cand, last), *ensemble(model, last, cand, HORIZON))
            for cand in _grid(model, last, 1)]


def test_optimiser_never_imports_the_oracle():
    src = (ROOT / "core" / "optimize.py").read_text(encoding="utf-8")
    assert "sim.plant" not in src and "import sim" not in src


def test_cost_model_stays_out_of_the_oracle():
    src = (ROOT / "core" / "cost_model.py").read_text(encoding="utf-8")
    assert "sim.plant" not in src and "import sim" not in src


def test_grid_covers_the_plant_envelope(model, last):
    """100 is reachable from 55. The old grid stopped at the fit edge, 64.75:
    the excitation dither band, not the plant. The search must not be a
    property of the experiment that produced the fit rows.
    """
    import sim.plant as plant

    assert (VALVE_MIN, VALVE_MAX) == (0.0, 100.0)
    assert (PUMP_MIN, PUMP_MAX) == (800.0, 3600.0)
    # sim.plant re-exports the shared envelope; the two layers cannot drift.
    assert (plant.VALVE_MIN, plant.VALVE_MAX) == (VALVE_MIN, VALVE_MAX)
    assert (plant.PUMP_MIN, plant.PUMP_MAX) == (PUMP_MIN, PUMP_MAX)

    grid = _grid(model, last, 1)
    valves = sorted(a["valve_pos"] for a in grid
                    if a["pump_rpm"] == last["pump_rpm"])
    pumps = sorted(a["pump_rpm"] for a in grid
                   if a["valve_pos"] == last["valve_pos"])
    assert valves[0] == 10.0 and valves[-1] == 100.0   # 55 +/- MAX_VALVE_DELTA
    assert pumps[0] == 1800.0 and pumps[-1] == 2400.0  # 2100 +/- MAX_PUMP_DELTA
    assert len(valves) == 19 and len(pumps) == 13

    for name, values in (("valve_pos", valves), ("pump_rpm", pumps)):
        lo, hi = ENVELOPE[name]
        assert all(lo <= v <= hi for v in values), f"{name} outside the envelope"
        assert all(abs(v - last[name]) <= DELTA[name] + 1e-9 for v in values)
    # The sweep fit reaches the envelope edge; the old dither band stopped
    # at 64.75, which is what hid the valve's upper travel.
    assert model.range["valve_pos"][1] == VALVE_MAX


def test_cost_model_changes_the_recommendation(monkeypatch):
    """FR-7's "minimum cost": two feasible routes with crossing prices. Free
    valve -> deep valve, dear valve -> the cheap pump. On the plant fixture the
    pump cannot certify at any level, so the price ordering itself is pinned
    here; the one-feasible-action defect is guarded by the feasible-set test.
    """
    m = _two_route()
    last = {"valve_pos": 55.0, "pump_rpm": 2100.0, "risk_index": 0.0}

    monkeypatch.setattr("core.cost_model.COST_PER_VALVE_UNIT", 0.0)
    free = search(m, last, tau=TAU)

    monkeypatch.setattr("core.cost_model.COST_PER_VALVE_UNIT", 1000.0)
    dear = search(m, last, tau=TAU)

    # Free actuation takes the deepest feasible opening; a dear valve moves the
    # answer to the other actuator instead of paying for it.
    assert free.action["valve_pos"] > dear.action["valve_pos"]
    assert free.action["pump_rpm"] == last["pump_rpm"]
    assert dear.action["pump_rpm"] > last["pump_rpm"]
    assert free.action != dear.action
    assert free.cost == 0.0 < dear.cost
    assert free.predicted_risk_p95 <= TAU and dear.predicted_risk_p95 <= TAU


def test_feasible_set_has_more_than_one_member(scored, rec, last):
    """One feasible action out of the whole grid means `min(feasible)` is the
    grid edge and no cost function can change the answer (the original bug).
    """
    feasible = [s for s in scored if s[3][1] <= TAU]
    assert len(feasible) > 1, feasible
    assert rec.cost == min(s[1] for s in feasible)   # cheapest, not safest

    # k=1 holds, and the action is inside the envelope and this window's travel.
    for name, value in rec.action.items():
        lo, hi = ENVELOPE[name]
        assert lo <= value <= hi, f"{name}={value} outside the envelope"
        assert abs(value - last[name]) <= DELTA[name] + 1e-9
    moved = [n for n in ACTUATORS if rec.action[n] != last[n]]
    assert len(moved) == 1, f"k=1 violated: {rec.action}"

    # ... and the choice is interior: the grid's edge is not the optimum.
    assert rec.action["valve_pos"] < max(s[0]["valve_pos"] for s in scored)


def test_out_of_range_action_widens_p95(model, last):
    """Outside the fit range the mean is clipped at the fitted edge but the
    residual is inflated, so p95 must widen. A p95 pinned to the mean would
    make extrapolation look free.
    """
    lo, edge = model.range["valve_pos"]
    inside = {"valve_pos": edge, "pump_rpm": last["pump_rpm"]}
    outside = {"valve_pos": edge + (edge - lo),
               "pump_rpm": last["pump_rpm"]}

    factor_in, pinned_in = _support(model, inside)
    factor_out, pinned_out = _support(model, outside)
    assert factor_in == 1.0
    assert factor_out > 1.0
    assert pinned_out["valve_pos"] == edge == pinned_in["valve_pos"]

    mean_in, (lo_in, hi_in) = ensemble(model, last, inside, HORIZON)
    mean_out, (lo_out, hi_out) = ensemble(model, last, outside, HORIZON)
    assert hi_out > hi_in                       # p95 strictly widens
    assert (hi_out - lo_out) > (hi_in - lo_in)  # and so does the whole interval
    assert abs(mean_out - mean_in) < 0.02       # the mean is clipped, not moved


def test_frontier_is_pareto_on_p95(rec):
    """Acceptance is on p95, so the frontier must be too: a (cost, mean) curve
    would advertise points the rule can never accept."""
    pts = sorted(rec.frontier)
    assert pts and pts[0][0] == 0.0
    risks = [risk for _, risk in pts]
    assert all(b < a for a, b in zip(risks, risks[1:])), pts
    assert any(abs(c - rec.cost) < 1e-12 and abs(r - rec.predicted_risk_p95) < 1e-12
               for c, r in pts), "the recommendation is not on its own frontier"
    assert not [p for p in pts
                if abs(p[0] - rec.cost) < 1e-12
                and abs(p[1] - rec.predicted_risk) < 1e-12], (
        "the frontier carries the mean at the recommendation's cost, not p95")


def test_late_fault_state_is_saved_by_the_valve(model, fit_rows):
    # Re-measured after the model fixes: this state used to abstain, but the
    # plant itself clears tau at valve 85 (200-seed p95 0.041) while valve 55
    # is 0.97 (p95 0.972). The old "nothing clears" premise was an artefact of
    # the flat self-lag forecast, not a property of the plant.
    _, rows, _ = simulate(600)
    r = search(model, rows[-1], tau=0.05, rows=fit_rows)
    assert r.status == "RECOMMEND"
    assert r.predicted_risk_p95 <= 0.05
    assert r.action["valve_pos"] >= 82.0
    assert r.action["pump_rpm"] == pytest.approx(rows[-1]["pump_rpm"])


def test_abstains_when_nothing_clears_tau(model, fit_rows):
    # Re-measured after the fixes: at tau=0.05 valve 85 clears (the plant's
    # 200-seed p95 there is 0.041), so the old premise is now a save. The
    # abstain path still fires on the same severe state at tau=0.001, where
    # even valve 100 is unsafe for the plant too (200-seed p95 0.0016).
    _, rows, _ = simulate(600)
    r = search(model, rows[-1], tau=0.001, rows=fit_rows)
    assert r.status == "ABSTAIN" and r.action == {}
    assert r.predicted_risk_p95 > 0.001     # the best achievable is still unsafe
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


def test_correlation_baseline_now_certifies_at_full_support(rec, model, last):
    # AC-8 no longer holds: with the sweep fit, valve 100 is scored at its real
    # setting instead of being clipped to the old dither edge (64.75), so the
    # correlation-only baseline predicts ~0 risk and certifies. The causal
    # action is still the cheapest certified one, at 4.5x less cost.
    assert rec.status == "RECOMMEND"
    assert rec.action != rec.baseline["action"]
    assert rec.baseline["cost"] == pytest.approx(4.5 * rec.cost)
    assert rec.predicted_risk_p95 <= TAU
    _, (_, baseline_p95) = ensemble(model, last, rec.baseline["action"], HORIZON)
    assert baseline_p95 <= TAU
    assert rec.baseline["predicted_risk"] < rec.predicted_risk


def test_search_is_deterministic(model, last, fit_rows):
    a = search(model, last, tau=TAU, rows=fit_rows)
    b = search(model, last, tau=TAU, rows=fit_rows)
    assert a == b


def test_recommendation_is_accepted_on_p95(rec):
    assert rec.status == "RECOMMEND"
    assert rec.predicted_risk_p95 <= TAU
    assert rec.predicted_risk < rec.predicted_risk_p95


def _synthetic(slopes):
    """A one-parent model whose parameter draws are set by hand."""
    keys = ("valve_pos", "pump_rpm", "risk_index")
    zero = {"const": 0.0, "ar": 0.0}
    return StructuralModel(
        parents={"valve_pos": [], "pump_rpm": [],
                 "risk_index": [("valve_pos", 1)]},
        coef={"valve_pos": dict(zero), "pump_rpm": dict(zero),
              "risk_index": {"const": 10.0, "valve_pos@1": -0.20}},
        resid={v: 0.0 for v in keys},
        range={"valve_pos": (30.0, 90.0), "pump_rpm": (2000.0, 2200.0),
               "risk_index": (-30.0, 30.0)},
        ar={v: 0.0 for v in keys},
        coef_draws={
            "valve_pos": [dict(zero) for _ in slopes],
            "pump_rpm": [dict(zero) for _ in slopes],
            "risk_index": [{"const": 10.0, "valve_pos@1": k, "ar": 0.0}
                           for k in slopes],
        })


def _two_route():
    """Actuators hold their last value; risk falls with either, and the valve
    route needs a big move while the pump route needs a small one.

    Routes: valve 95..100 (dv 40-45) or pump 2150 (dp 50). At 0 per valve unit
    the valve is free; at 1000 per unit it costs 40000 against the pump's 300.
    The setpoint sits at risk 0.8, so neither route is optional.
    """
    keys = ("valve_pos", "pump_rpm", "risk_index")
    hold = {"const": 0.0, "ar": 1.0}
    coef = {
        "valve_pos": dict(hold),
        "pump_rpm": dict(hold),
        # logit(0.8) + 0.06*55 + 0.046*2100: the setpoint is logit(0.8).
        "risk_index": {"const": 101.2862943611199, "ar": 0.0,
                       "valve_pos@1": -0.060, "pump_rpm@1": -0.046},
    }
    return StructuralModel(
        parents={"valve_pos": [], "pump_rpm": [],
                 "risk_index": [("pump_rpm", 1), ("valve_pos", 1)]},
        coef=coef,
        resid={v: 0.0 for v in keys},
        range={"valve_pos": (30.0, 100.0), "pump_rpm": (1800.0, 2400.0),
               "risk_index": (-30.0, 30.0)},
        ar={"valve_pos": 1.0, "pump_rpm": 1.0, "risk_index": 0.0},
        coef_draws={v: [dict(coef[v])] for v in keys})


def _synthetic_last():
    return {"valve_pos": 55.0, "pump_rpm": 2100.0, "risk_index": 0.0}


def test_robust_action_is_never_weaker_than_the_mean_action():
    # The draw spread straddles tau at valve 60 (mean 0.267, p95 0.336), so the
    # mean rule stops one grid level before the p95 rule does.
    m = _synthetic([-0.178, -0.190] * 25)
    last = _synthetic_last()
    rec = search(m, last, tau=TAU)
    assert rec.status == "RECOMMEND"
    assert rec.predicted_risk_p95 <= TAU

    scored = [(c, cost(c, last), *ensemble(m, last, c, HORIZON))
              for c in _grid(m, last, 1)]
    mean_pick = min((s for s in scored if s[2] <= TAU),
                    key=lambda s: (s[1], s[2]))
    assert mean_pick[2] <= TAU < mean_pick[3][1]   # mean accepts, p95 rejects
    assert rec.cost >= mean_pick[1]
    assert rec.predicted_risk <= mean_pick[2]
    assert rec.cost > mean_pick[1]                  # strictly stronger here


def test_abstains_when_only_the_mean_clears_tau():
    # 6% of draws are much flatter, so the 95th percentile stays above tau
    # while the mean falls well below it: the mean rule would have acted.
    m = _synthetic([-0.23] * 47 + [-0.05] * 3)
    rec = search(m, _synthetic_last(), tau=TAU)
    assert rec.status == "ABSTAIN" and rec.action == {}
    assert rec.predicted_risk <= TAU
    assert rec.predicted_risk_p95 > TAU
