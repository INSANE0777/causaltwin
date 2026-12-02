import numpy as np
import pytest

from sim.plant import GT_EDGES, simulate
from core.discover import GraphResult, _extract, _series, run, score, windowed


@pytest.fixture(scope="module")
def stationary_rows():
    _, rows, _ = simulate(4000, fault_rate=0.0, drift=False, excite=True)
    return rows


def test_lag_convention():
    # Synthetic 2-var system where A drives B at lag 2 only (Review Focus 3).
    rng = np.random.default_rng(3)
    steps = 1200
    a = rng.normal(size=steps)
    b = np.zeros(steps)
    for t in range(2, steps):
        b[t] = 0.8 * a[t - 2] + 0.2 * rng.normal()
    rows = [{"A": a[t], "B": b[t]} for t in range(steps)]

    g = run(rows, "pcmci")
    lags = {lag for src, dst, lag in g.edges if src == "A" and dst == "B"}
    assert 2 in lags, f"A -> B at lag 2 not recovered; got {sorted(g.edges)}"
    assert 1 not in lags and 3 not in lags, f"lag shifted; got {sorted(lags)}"


def test_extract_scores_a_skeleton_mark_and_rejects_an_unknown_mark():
    names = ["a", "b"]
    graph = np.full((2, 2, 1), "", dtype="<U3")
    values = np.ones((2, 2, 1))
    graph[0, 1, 0] = "x->"

    got = _extract(graph, values, names)
    assert got.skeleton == [("a", "b", 0)]
    assert got.edges == []

    graph[0, 1, 0] = "??"
    with pytest.raises(ValueError, match="unhandled mark"):
        _extract(graph, values, names)


def test_recovers_truth(stationary_rows):  # AC-5
    r = score(run(stationary_rows, "pcmci"), GT_EDGES)
    print(
        f"\nPCMCI+: precision_directed={r.precision:.3f} "
        f"precision_including_indeterminate={r.precision_including_indeterminate:.3f} "
        f"precision_skeleton={r.precision_skeleton:.3f} "
        f"recall={r.recall:.3f} recall_directed={r.recall_directed:.3f} "
        f"f1={r.f1:.3f} shd_directed={r.shd_directed} shd_all={r.shd_all}")
    assert r.precision >= 0.80 and r.recall >= 0.80, (
        f"precision={r.precision:.3f} recall={r.recall:.3f} "
        f"shd_directed={r.shd_directed}")


def test_methods_differ_on_vibration(stationary_rows):  # AC-6
    naive = score(run(stationary_rows, "pcmci"), GT_EDGES)
    causal = score(run(stationary_rows, "lpcmci"), GT_EDGES)
    pair = ("risk_index", "vibration")
    assert pair in causal.confounded, (
        f"lpcmci did not expose the latent confounder; confounded={causal.confounded}")
    assert ("vibration", "risk_index", 0) not in causal.edges, (
        "a bidirected pair must not also be claimed as a directed edge")
    # PCMCI+ assumes causal sufficiency: it leaves the pair unresolved (x-x).
    assert ("risk_index", "vibration", 0) in naive.indeterminate, (
        f"expected the unresolved latent pair in indeterminate; got {naive.indeterminate}")

    print(
        f"\nLPCMCI confounded: tp={causal.confounded_tp} fp={causal.confounded_fp} "
        f"precision={causal.confounded_precision:.3f} "
        f"found={causal.confounded}")
    print(
        f"LPCMCI: precision_directed={causal.precision:.3f} "
        f"precision_including_indeterminate={causal.precision_including_indeterminate:.3f} "
        f"precision_skeleton={causal.precision_skeleton:.3f} "
        f"recall={causal.recall:.3f} recall_directed={causal.recall_directed:.3f} "
        f"f1={causal.f1:.3f} shd_directed={causal.shd_directed} "
        f"shd_all={causal.shd_all}")


def test_score_arithmetic_is_correct():
    found = GraphResult(edges=[("a", "b", 1)], skeleton=[("c", "d", 0)],
                        indeterminate=[("e", "f", 0)], confounded=[],
                        variables=["a", "b", "c", "d", "e", "f"])
    truth = [("a", "b", 1, 1.0), ("c", "d", 0, 1.0)]
    r = score(found, truth)
    # The skeleton claim is a correct weaker claim: it lifts skeleton-inclusive
    # recall and skeleton precision, but not directed recall.
    assert r.precision == 1.0 and r.recall_directed == 0.5
    assert r.recall == 1.0 and r.precision_skeleton == 1.0
    # Directed SHD counts the truth edge that came back only as a skeleton
    # claim; shd_all adds the indeterminate claim.
    assert r.shd_directed == 1 and r.shd_all == 2


def test_precision_skeleton_is_perfect_when_nothing_is_claimed():
    # Making no skeleton claim cannot be a wrong skeleton claim.
    found = GraphResult(edges=[("a", "b", 1)], variables=["a", "b"])
    r = score(found, [("a", "b", 1, 1.0)])
    assert r.precision_skeleton == 1.0

    wrong = GraphResult(skeleton=[("b", "a", 0)], variables=["a", "b"])
    assert score(wrong, [("a", "b", 1, 1.0)]).precision_skeleton == 0.0


def test_dropped_channel_is_not_scored():
    # `_series` drops a constant channel, so its truth edges must leave the
    # denominator instead of counting as missed recall.
    found = GraphResult(edges=[("a", "b", 1)], variables=["a", "b"])
    truth = [("a", "b", 1, 1.0), ("pump_rpm", "vibration", 1, 1.0)]
    r = score(found, truth)
    assert r.recall == 1.0 and r.shd_directed == 0


def test_series_drops_a_constant_channel():
    rows = [{"a": float(i), "b": 7.0} for i in range(5)]
    names, data = _series(rows)
    assert names == ["a"] and data.shape == (5, 1)


def test_explicit_variables_override_the_plant_strip():
    rows = [{"a": float(i), "b": float(i % 2), "maint_age": 0.1}
            for i in range(50)]
    names, data = _series(rows, ["a", "b"])
    assert names == ["a", "b"] and data.shape == (50, 2)


def test_explicit_variables_reject_a_missing_channel():
    rows = [{"a": float(i)} for i in range(10)]
    with pytest.raises(ValueError, match="missing from rows"):
        _series(rows, ["a", "not_a_channel"])


def test_score_against_a_supplied_truth_uses_its_own_strip_set():
    found = GraphResult(edges=[("x", "y", 1)],
                        variables=["x", "y", "failure_risk"])
    truth = [("x", "y", 1, 1.0), ("x", "failure_risk", 1, 1.0)]

    # The plant default hides failure_risk, so its truth edge leaves the score.
    assert score(found, truth).recall_directed == 1.0
    # An external graph can declare nothing unobservable.
    external = score(found, truth, unobservable=set(), confounded_truth=set())
    assert external.recall_directed == 0.5 and external.shd_directed == 1


def test_score_against_a_supplied_confounded_pair():
    found = GraphResult(confounded=[("a", "b")], variables=["a", "b"])
    assert score(found, [], confounded_truth={("a", "b")}).confounded_tp == 1


def test_windowed_rejects_an_oversized_window():
    with pytest.raises(ValueError, match="window size"):
        windowed([{"a": 1.0}] * 3, size=4)


def test_windowed_graph_changes():  # AC-11
    _, rows, _ = simulate(2400, fault_rate=0.0016, drift=True, excite=True)
    wins = windowed(rows, size=800, stride=800)
    assert len(wins) == 3
    edge = ("pressure", "risk_index", 1)  # declared GT edge through the outcome
    early, late = wins[0], wins[-1]
    assert edge in early.edges and edge in late.edges, (
        f"declared edge not recovered in both windows: {edge}")
    assert edge in early.strength and edge in late.strength
    change = abs(late.strength[edge] - early.strength[edge]) / early.strength[edge]
    assert change >= 0.25, (
        f"{edge} strength {early.strength[edge]:.3f} -> "
        f"{late.strength[edge]:.3f} (relative change {change:.2f})")
    print(
        f"\nAC-11 {edge}: strength {early.strength[edge]:.3f} -> "
        f"{late.strength[edge]:.3f} (relative change {change:.2f})")
