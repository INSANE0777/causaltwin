"""Diagnostic: discovery quality on the v4 plant, PCMCI+ vs LPCMCI.

Stationary excited trace (fault_rate=0, drift=False), scored against the same
GT_EDGES the test suite uses. Reports which true edges are missed and which
extra edges are invented, so a failure points at the plant rather than at the
threshold.
"""

import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.discover import TAU_MAX  # noqa: E402
from sim.plant import DISPLAY_ONLY, GT_EDGES, HIDDEN, OBSERVED, simulate  # noqa: E402

TAU = TAU_MAX


def matrix(rows):
    return np.array([[r[v] for v in OBSERVED] for r in rows], dtype=float)


def truth_observed():
    obs = set(OBSERVED)
    return {(s, d, lag) for s, d, lag, _ in GT_EDGES if s in obs and d in obs}


def extract(graph, names):
    found = set()
    n, _, taumax = graph.shape
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            for tau in range(taumax):
                if graph[i, j, tau] in ("-->", "o->"):
                    found.add((names[i], names[j], tau))
    return found


def run_method(data, names, method):
    from tigramite import data_processing as pp
    from tigramite.independence_tests.parcorr import ParCorr

    df = pp.DataFrame(data)
    t0 = time.perf_counter()
    if method == "pcmci":
        from tigramite.pcmci import PCMCI
        g = PCMCI(dataframe=df, cond_ind_test=ParCorr(), verbosity=0).run_pcmciplus(
            tau_min=0, tau_max=TAU, pc_alpha=0.05)["graph"]
    else:
        from tigramite.lpcmci import LPCMCI
        g = LPCMCI(dataframe=df, cond_ind_test=ParCorr(), verbosity=0).run_lpcmci(
            tau_min=0, tau_max=TAU, pc_alpha=0.05)["graph"]
    return extract(g, names), time.perf_counter() - t0


def report(label, found, truth, secs):
    tp = len(found & truth)
    prec = tp / len(found) if found else 0.0
    rec = tp / len(truth) if truth else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    print(f"{label:22s} P={prec:.3f} R={rec:.3f} F1={f1:.3f} SHD={len(found ^ truth):3d} {secs:6.1f}s")
    missed = sorted(truth - found, key=lambda e: (e[1], e[0]))
    extra = sorted(found - truth, key=lambda e: (e[1], e[0]))
    print(f"   missed ({len(missed)}): " + ", ".join(f"{s}->{d}@{l}" for s, d, l in missed))
    print(f"   extra  ({len(extra)}): " + ", ".join(f"{s}->{d}@{l}" for s, d, l in extra))


def main():
    T = int(sys.argv[1]) if len(sys.argv) > 1 else 4000
    assert not (set(OBSERVED) & (HIDDEN | DISPLAY_ONLY))
    _, rows, _ = simulate(T, fault_rate=0.0, drift=False, excite=True)
    truth = truth_observed()
    print(f"T={T}  observed vars: {len(OBSERVED)}  true edges among observed: {len(truth)}\n")

    data = matrix(rows)
    for method in ("pcmci", "lpcmci"):
        found, secs = run_method(data, OBSERVED, method)
        report(f"{method}", found, truth, secs)


if __name__ == "__main__":
    main()
