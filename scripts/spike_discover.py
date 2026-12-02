"""Throwaway: how slow is LPCMCI on our variable count?

Run: .venv\\Scripts\\python.exe scripts\\spike_discover.py [T] [tau_max]
Answers one question only: does discovery fit inside the 6-day / 30 s budget?
"""

import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sim.plant import OBSERVED, simulate  # noqa: E402

# Parsed inside main(): reading argv at import time breaks any tool that only
# wants to inspect the module, and it already broke the evidence-import test.
T = 600
TAU = 3


def frame(rows):
    return np.array([[r[v] for v in OBSERVED] for r in rows], dtype=float)


def main() -> None:
    global T, TAU
    T = int(sys.argv[1]) if len(sys.argv) > 1 else 600
    TAU = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    _, rows, _ = simulate(T, fault_rate=0.0, drift=False, excite=True)
    data = frame(rows)
    print(f"T={T} vars={data.shape[1]} tau_max={TAU}")

    from tigramite import data_processing as pp
    from tigramite.independence_tests.parcorr import ParCorr
    from tigramite.pcmci import PCMCI

    df = pp.DataFrame(data)

    t0 = time.perf_counter()
    pcmci = PCMCI(dataframe=df, cond_ind_test=ParCorr(), verbosity=0)
    res = pcmci.run_pcmciplus(tau_min=0, tau_max=TAU, pc_alpha=0.05)
    t1 = time.perf_counter()
    print(f"PCMCI+   {t1 - t0:7.1f}s  graph shape {res['graph'].shape}")

    t0 = time.perf_counter()
    from tigramite.lpcmci import LPCMCI

    lp = LPCMCI(dataframe=df, cond_ind_test=ParCorr(), verbosity=0)
    res2 = lp.run_lpcmci(tau_min=0, tau_max=TAU, pc_alpha=0.05)
    t1 = time.perf_counter()
    print(f"LPCMCI   {t1 - t0:7.1f}s  graph shape {res2['graph'].shape}")
    print("verdict:", "GO" if t1 - t0 < 120 else "GO-SLOW (cache the graph)")


if __name__ == "__main__":
    main()
