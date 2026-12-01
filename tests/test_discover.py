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
    print(
        f"\nPCMCI+: precision_directed={r.precision:.3f} "
        f"precision_including_indeterminate={r.precision_including_indeterminate:.3f} "
        f"recall={r.recall:.3f} recall_directed={r.recall_directed:.3f} "
        f"f1={r.f1:.3f} shd={r.shd}")
    assert r.precision >= 0.80 and r.recall >= 0.80, (
        f"precision={r.precision:.3f} recall={r.recall:.3f} shd={r.shd}")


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
    # The scoring fixes must be live: o-> is skeleton-only, x-x costs precision.
    assert causal.recall_directed < causal.recall, "o-> counted as a directed true positive"
    assert naive.precision_including_indeterminate < naive.precision, (
        "indeterminate links did not cost precision")

    print(
        f"\nLPCMCI confounded: tp={causal.confounded_tp} fp={causal.confounded_fp} "
        f"precision={causal.confounded_precision:.3f} "
        f"found={causal.confounded_found}")
    print(
        f"LPCMCI: precision_directed={causal.precision:.3f} "
        f"precision_including_indeterminate={causal.precision_including_indeterminate:.3f} "
        f"recall={causal.recall:.3f} recall_directed={causal.recall_directed:.3f} "
        f"f1={causal.f1:.3f} shd={causal.shd}")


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
