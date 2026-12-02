import copy
import random
from pathlib import Path

import pytest

from core.cost_model import (
    MAX_PUMP_DELTA, MAX_VALVE_DELTA, PUMP_MAX, PUMP_MIN, VALVE_MAX, VALVE_MIN,
    cost)
from core.discover import run
from core.model import StructuralModel, _support, ensemble, fit, rollout
from core.optimize import (
    ACTUATORS, ALPHA, DELTA, ENVELOPE, FWER, HORIZON, N_ROLLOUTS, Certificate,
    GridScore, _grid, _holm, certify, cp_upper, design_n, screen, search,
    score_grid)
from sim.plant import NOMINAL, simulate

ROOT = Path(__file__).resolve().parents[1]
TAU = 0.30
FAULT_RATE = 0.0016


@pytest.fixture(scope="module")
def recovered():
    _, rows, _ = simulate(3000, fault_rate=0.0, drift=False, excite=True)
    return run(rows, "pcmci")


@pytest.fixture(scope="module")
def fit_rows():
    # The deployed fit trace: the identification sweep spans the actuator
    # envelope, so the grid is scored on support rather than clipped to a
    # dither band. Seed 27 is the app's FIT_SEED.
    _, rows, _ = simulate(600, fault_rate=FAULT_RATE, drift=True, sweep=True,
                          seed=27)
    return rows


@pytest.fixture(scope="module")
def model(recovered, fit_rows):
    return fit(fit_rows, recovered)


@pytest.fixture(scope="module")
def demo_plant():
    plant, rows, _ = simulate(300)
    return plant, rows[-1]


def _plant_twin(plant, seed=0, n=N_ROLLOUTS):
    """A real twin: deep-copy the state and reseed each rollout."""
    cache = {}

    def twin(action):
        key = tuple(sorted(action.items()))
        if key not in cache:
            values = []
            for i in range(n):
                clone = copy.deepcopy(plant)
                clone.rng = random.Random(seed + i)
                rows = clone.run(HORIZON, action=action,
                                 fault={"clog": FAULT_RATE})
                values.append(float(rows[-1]["failure_risk"]))
            cache[key] = values
        return cache[key]

    return twin


@pytest.fixture(scope="module")
def last(demo_plant):
    return demo_plant[1]


@pytest.fixture(scope="module")
def real_twin(demo_plant):
    return _plant_twin(demo_plant[0])


@pytest.fixture(scope="module")
def rec(model, last, fit_rows, real_twin):
    return search(model, last, tau=TAU, rows=fit_rows, rollout=real_twin)


def test_optimiser_never_imports_the_oracle():
    src = (ROOT / "core" / "optimize.py").read_text(encoding="utf-8")
    assert "sim.plant" not in src and "import sim" not in src


def test_cost_model_stays_out_of_the_oracle():
    src = (ROOT / "core" / "cost_model.py").read_text(encoding="utf-8")
    assert "sim.plant" not in src and "import sim" not in src


def test_design_n_matches_the_pre_registration():
    """n is fixed before the audit, not chosen after looking at it."""
    n, c = design_n()
    assert (n, c) == (311, 9)
    assert N_ROLLOUTS == n
    # The exact size and power of the design, not a normal approximation.
    assert cp_upper(c, n, 1.0 - FWER) <= ALPHA
    # n-1 cannot meet the power target with any critical value.
    assert design_n(max_n=n) == (n, c)


def test_clopper_pearson_known_values():
    # scipy.stats.beta.ppf(level, k + 1, n - k) for the same cells.
    assert cp_upper(0, 59, 0.95) == pytest.approx(0.049508, abs=1e-6)
    assert cp_upper(1, 59, 0.95) == pytest.approx(0.077898, abs=1e-6)
    assert cp_upper(2, 59, 0.95) == pytest.approx(0.102889, abs=1e-6)
    assert cp_upper(7, 311, 0.95) == pytest.approx(0.041860, abs=1e-5)
    assert cp_upper(9, 311, 0.95) == pytest.approx(0.049955, abs=1e-5)


def test_screen_is_the_cheapest_within_the_margin():
    scored = GridScore(
        scored=[
            ({"valve_pos": 60.0}, 5.0, 0.40, (0.1, 0.36)),   # outside .35
            ({"valve_pos": 65.0}, 10.0, 0.10, (0.0, 0.16)),
            ({"valve_pos": 70.0}, 15.0, 0.03, (0.0, 0.06)),
            ({"valve_pos": 75.0}, 20.0, 0.01, (0.0, 0.02)),
        ],
        frontier=[], baseline={})
    short = screen(scored, TAU, k_screen=2, margin=0.05)
    assert [s[1] for s in short] == [10.0, 15.0]
    # A wider margin admits the cheaper, worse-forecast action first.
    wider = screen(scored, TAU, k_screen=2, margin=0.10)
    assert [s[1] for s in wider] == [5.0, 10.0]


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


def _model_twin(m, last, n=N_ROLLOUTS):
    """A deterministic stand-in for a plant roll on hand-built models."""
    def twin(action):
        risk = float(rollout(m, last, action, HORIZON)[-1]["failure_risk"])
        return [risk] * n

    return twin


def test_cost_model_changes_the_recommendation(monkeypatch):
    """FR-7's "minimum cost": two feasible routes with crossing prices. Free
    valve -> deep valve, dear valve -> the cheap pump. On the plant fixture the
    pump cannot certify at any level, so the price ordering itself is pinned
    here; the one-feasible-action defect is guarded by the feasible-set test.
    """
    m = _two_route()
    last = {"valve_pos": 55.0, "pump_rpm": 2100.0, "risk_index": 0.0}
    twin = _model_twin(m, last)

    monkeypatch.setattr("core.cost_model.COST_PER_VALVE_UNIT", 0.0)
    free = search(m, last, tau=TAU, rollout=twin)

    monkeypatch.setattr("core.cost_model.COST_PER_VALVE_UNIT", 1000.0)
    dear = search(m, last, tau=TAU, rollout=twin)

    # Free actuation takes the deepest feasible opening; a dear valve moves the
    # answer to the other actuator instead of paying for it.
    assert free.status == "RECOMMEND" and dear.status == "RECOMMEND"
    assert free.certified and dear.certified
    assert free.p_upper <= ALPHA and dear.p_upper <= ALPHA
    assert free.action["valve_pos"] > dear.action["valve_pos"]
    assert free.action["pump_rpm"] == last["pump_rpm"]
    assert dear.action["pump_rpm"] > last["pump_rpm"]
    assert free.action != dear.action
    assert free.cost == 0.0 < dear.cost


def test_feasible_set_has_more_than_one_member(rec, last):
    """One feasible action out of the whole grid means `min(feasible)` is the
    grid edge and no cost function can change the answer (the original bug).
    The certified set, not the model's p95 set, is the feasible set now.
    """
    accepted = [c for c in rec.certificates if c.certified]
    assert len(accepted) > 1, accepted
    assert rec.status == "RECOMMEND"
    assert rec.cost == min(c.cost for c in accepted)   # cheapest, not safest
    assert all(c.p_upper <= ALPHA for c in accepted)

    # k=1 holds, and the action is inside the envelope and this window's travel.
    for name, value in rec.action.items():
        lo, hi = ENVELOPE[name]
        assert lo <= value <= hi, f"{name}={value} outside the envelope"
        assert abs(value - last[name]) <= DELTA[name] + 1e-9
    moved = [n for n in ACTUATORS if rec.action[n] != last[n]]
    assert len(moved) == 1, f"k=1 violated: {rec.action}"

    # ... and the choice is interior: the grid's edge is not the optimum.
    assert rec.action["valve_pos"] < max(c.action["valve_pos"] for c in accepted)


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
    """The frontier is still the model's (cost, p95) Pareto set: a (cost, mean)
    curve would advertise points the forecast rule could never accept. The
    certificate does not use the frontier; it is a diagnostic.
    """
    pts = sorted(rec.frontier)
    assert pts and pts[0][0] == 0.0
    risks = [risk for _, risk in pts]
    assert all(b < a for a, b in zip(risks, risks[1:])), pts


def test_late_fault_state_is_saved_by_the_valve(model, fit_rows):
    # Re-measured after the model fixes: this state used to abstain, but the
    # plant itself clears tau at valve 85 (200-seed p95 0.041) while valve 55
    # is 0.97 (p95 0.972). The certificate measures that, not the forecast.
    plant, rows, _ = simulate(600)
    twin = _plant_twin(plant)
    r = search(model, rows[-1], tau=0.05, rows=fit_rows, rollout=twin)
    assert r.status == "RECOMMEND"
    assert r.certified and r.p_upper <= ALPHA
    assert r.action["valve_pos"] >= 82.0
    assert r.action["pump_rpm"] == pytest.approx(rows[-1]["pump_rpm"])


def test_abstains_when_nothing_clears_tau(model, fit_rows):
    # At tau=0.001 even valve 100 is unsafe for the plant (200-seed p95
    # 0.0016), so the twin must refuse rather than trust the forecast.
    plant, rows, _ = simulate(600)
    twin = _plant_twin(plant)
    r = search(model, rows[-1], tau=0.001, rows=fit_rows, rollout=twin)
    assert r.status == "ABSTAIN" and r.action == {}
    assert r.p_upper is not None and r.p_upper > ALPHA
    assert r.certificates and not any(c.certified for c in r.certificates)
    assert r.predicted_risk_p95 > 0.001     # the forecast is still unsafe too
    assert r.cost == 0.0


def test_no_action_required_when_already_safe(model, last, fit_rows, real_twin):
    r = search(model, last, tau=0.99, rows=fit_rows, rollout=real_twin)
    assert r.status == "NO_ACTION_REQUIRED"
    assert r.action == {} and r.cost == 0.0
    assert r.certified and r.p_upper <= ALPHA


def test_zero_cost_when_unchanged():
    assert cost({"valve_pos": NOMINAL["valve_pos"],
                 "pump_rpm": NOMINAL["pump_rpm"]}) == 0.0
    assert cost({}) == 0.0
    # sim.plant still re-exports the shared cost model, so old callers work.
    from sim.plant import cost as plant_cost
    assert plant_cost is cost


def test_correlation_baseline_forecast_is_not_a_certificate(rec):
    # AC-8 no longer holds: with the sweep fit, valve 100 is scored at its real
    # setting instead of being clipped to the old dither edge (64.75), so the
    # correlation-only baseline forecasts ~0 risk and its p95 clears tau. That
    # is a forecast; the twin did not certify the baseline action.
    assert rec.status == "RECOMMEND"
    assert rec.action != rec.baseline["action"]
    assert rec.baseline["cost"] == pytest.approx(4.5 * rec.cost)
    assert rec.predicted_risk_p95 <= TAU
    assert rec.baseline["predicted_risk_p95"] <= TAU
    assert rec.baseline["predicted_risk"] < rec.predicted_risk
    assert not any(c.certified and c.action == rec.baseline["action"]
                   for c in rec.certificates)


def test_search_is_deterministic(model, last, fit_rows, real_twin):
    a = search(model, last, tau=TAU, rows=fit_rows, rollout=real_twin)
    b = search(model, last, tau=TAU, rows=fit_rows, rollout=real_twin)
    assert a == b


def test_recommendation_is_certified_by_the_twin(rec):
    assert rec.status == "RECOMMEND"
    assert rec.certified
    assert rec.p_upper is not None and rec.p_upper <= ALPHA
    assert rec.n == N_ROLLOUTS
    assert rec.delta == FWER and rec.alpha == ALPHA
    assert rec.m == len(rec.certificates)
    assert 0 <= rec.k_a <= rec.n
    assert rec.predicted_risk < rec.predicted_risk_p95


def test_twin_can_accept_an_action_the_forecast_p95_rejects():
    # The model says p95 0.336 > tau at valve 60; the twin measures 0/311
    # exceedances. The model is a proposer, not a certifier.
    m = _synthetic([-0.178, -0.190] * 25)
    last = _synthetic_last()
    rec = search(m, last, tau=TAU,
                 rollout=lambda action: [0.10] * N_ROLLOUTS)
    assert rec.status == "RECOMMEND"
    assert rec.certified
    assert rec.predicted_risk_p95 > TAU      # the forecast would have rejected
    assert rec.p_upper <= ALPHA
    assert rec.action["valve_pos"] == pytest.approx(60.0)


def test_twin_abstains_even_when_the_forecast_says_safe():
    # Every screened action is measured at 20/311 exceedances, so the CP upper
    # bound is above alpha even though the model forecast is below tau.
    m = _synthetic([-0.23] * 50)
    last = _synthetic_last()

    def twin(action):
        return [TAU + 0.01] * 20 + [TAU - 0.01] * (N_ROLLOUTS - 20)

    rec = search(m, last, tau=TAU, rollout=twin)
    assert rec.status == "ABSTAIN" and rec.action == {}
    assert rec.p_upper is not None and rec.p_upper > ALPHA
    assert rec.predicted_risk < TAU          # the forecast alone would have acted


def test_holm_stops_after_the_first_failure():
    # Counts 0, 1, 20: the first two clear their step-down levels, the third
    # does not, and Holm stops. p_upper is reported for every tested action.
    certs = [
        Certificate({"valve_pos": 65.0}, 10.0, 0.1, 0.16, 0, N_ROLLOUTS),
        Certificate({"valve_pos": 70.0}, 15.0, 0.03, 0.06, 1, N_ROLLOUTS),
        Certificate({"valve_pos": 75.0}, 20.0, 0.01, 0.02, 20, N_ROLLOUTS),
    ]
    _holm(certs, ALPHA, FWER)
    assert [c.certified for c in certs] == [True, True, False]
    assert [c.rank for c in certs] == [0, 1, 2]
    assert all(c.p_upper is not None for c in certs)
    assert certs[2].p_upper > ALPHA


def test_tie_break_is_cost_then_p95_not_mean():
    a_low = {"valve_pos": 60.0, "pump_rpm": 2100.0}
    a_tight = {"valve_pos": 65.0, "pump_rpm": 2100.0}
    scored = GridScore(
        scored=[
            (a_low, 10.0, 0.20, (0.05, 0.30)),
            (a_tight, 10.0, 0.25, (0.05, 0.20)),
        ],
        frontier=[], baseline={})
    last = {"valve_pos": 55.0, "pump_rpm": 2100.0}
    rec = certify(scored.scored, scored, last, TAU,
                  lambda action: [0.10] * N_ROLLOUTS)
    assert rec.status == "RECOMMEND"
    # Same cost: the lower forecast p95 wins although its mean is higher.
    assert rec.action == a_tight
    assert rec.predicted_risk == pytest.approx(0.25)
    assert rec.predicted_risk_p95 == pytest.approx(0.20)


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
