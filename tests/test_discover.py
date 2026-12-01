import numpy as np
import pytest

from sim.plant import GT_EDGES, simulate
from core.discover import run, score, windowed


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


def test_recovers_truth(stationary_rows):  # AC-5
    r = score(run(stationary_rows, "pcmci"), GT_EDGES)
    assert r.precision >= 0.80 and r.recall >= 0.80, (
        f"precision={r.precision:.3f} recall={r.recall:.3f} shd={r.shd}")


def test_methods_differ_on_vibration(stationary_rows):  # AC-6
    naive = run(stationary_rows, "pcmci")
    causal = run(stationary_rows, "lpcmci")
    pair = ("risk_index", "vibration")
    assert pair in causal.confounded, (
        f"lpcmci did not expose the latent confounder; confounded={causal.confounded}")
    assert ("vibration", "risk_index", 0) not in causal.edges, (
        "a bidirected pair must not also be claimed as a directed edge")
    # PCMCI+ assumes causal sufficiency: it has no representation for a
    # confounder, and the reported table records whether it admitted the edge.
    assert not naive.confounded


def test_windowed_graph_changes():  # AC-11
    _, rows, _ = simulate(1600)
    wins = windowed(rows, size=600, stride=400)
    assert len(wins) >= 3
    assert any(set(w.edges) != set(wins[0].edges) for w in wins[1:]), (
        "edge set identical in every window")
