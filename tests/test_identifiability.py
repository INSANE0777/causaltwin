"""A ground-truth edge below the noise floor cannot be a fair test of any method.

For each declared edge among observed variables, measure the partial correlation
between the parent at its lag and the child at t, conditioning on the child's
other observed parents (lag-shifted). If that residual correlation is tiny, the
edge is invisible to a CI test no matter how good the algorithm is, and the
answer key is at fault - not the recovering method.
"""

import numpy as np

from sim.plant import GT_EDGES, HIDDEN, OBSERVED, simulate
from core.discover import TAU_MAX, TRUTH_CONFOUNDED

FLOOR = 0.10
T = 4000
# highest lag used as a condition or as an edge; keeps every series full length
LAGS = TAU_MAX


def test_tau_max_covers_every_lag():
    from core.discover import TAU_MAX
    assert max(lag for _, _, lag, _ in GT_EDGES) <= TAU_MAX


def test_truth_confounded_is_derived_from_gt():
    # The declared pair is the two observed children of the lag-0 hidden node.
    children = [
        dst if src in HIDDEN else src
        for src, dst, lag, *_ in GT_EDGES
        if lag == 0 and (src in HIDDEN or dst in HIDDEN)
    ]
    assert TRUTH_CONFOUNDED == {tuple(sorted(children))}
    assert TRUTH_CONFOUNDED == {("risk_index", "vibration")}


def _parents() -> dict[str, list[tuple[str, int]]]:
    obs = set(OBSERVED)
    out: dict[str, list[tuple[str, int]]] = {}
    for src, dst, lag, _ in GT_EDGES:
        if src in obs and dst in obs:
            out.setdefault(dst, []).append((src, lag))
    return out


def _residualise(v: np.ndarray, Z: np.ndarray) -> np.ndarray:
    A = np.column_stack([np.ones(len(v)), Z]) if Z.size else np.ones((len(v), 1))
    return v - A @ np.linalg.lstsq(A, v, rcond=None)[0]


def edge_effects(rows: list[dict[str, float]]) -> dict[tuple[str, str, int], float]:
    data = {v: np.asarray([r[v] for r in rows], dtype=float) for v in OBSERVED}
    t = np.arange(LAGS, len(rows))
    effects: dict[tuple[str, str, int], float] = {}
    for dst, parents in _parents().items():
        for src, lag in parents:
            y = data[dst][t]
            x = data[src][t - lag]
            others = [(s, l) for s, l in parents if (s, l) != (src, lag)]
            Z = (np.column_stack([data[s][t - l] for s, l in others])
                 if others else np.empty((len(t), 0)))
            r = float(np.corrcoef(_residualise(y, Z), _residualise(x, Z))[0, 1])
            effects[(src, dst, lag)] = abs(r)
    return effects


def test_no_observable_edge_is_contemporaneous():
    assert [e for e in GT_EDGES if e[2] == 0 and e[0] not in HIDDEN] == []


def test_every_true_edge_has_a_measurable_effect():
    _, rows, _ = simulate(T, fault_rate=0.0, drift=False, excite=True)
    effects = edge_effects(rows)
    assert len(effects) == 16, f"expected 16 observable edges, got {len(effects)}"

    weakest = sorted(effects.items(), key=lambda kv: kv[1])[:5]
    report = "\n".join(f"  {s}->{d}@{l}: |r|={r:.3f}" for (s, d, l), r in weakest)
    print(f"weakest 5 of {len(effects)} observable edges:\n{report}")

    weak = {e: r for e, r in effects.items() if r < FLOOR}
    assert not weak, (
        f"edges below the {FLOOR} noise floor cannot be discovered by any method; "
        f"strengthen the plant coefficient:\n"
        + "\n".join(f"  {s}->{d}@{l}: |r|={r:.3f}" for (s, d, l), r in sorted(weak.items())))
