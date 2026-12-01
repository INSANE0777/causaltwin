r"""Is the 120-step ensemble interval calibrated against the plant?

`core/model.py::ensemble` scales the per-step residual by ``factor/sqrt(steps)``.
That is the right horizon scaling for a random walk, but the plant's forecast
error saturates: the equations are stable AR(1)s, so the interval may be
under-dispersed and mostly parameter uncertainty.

This script measures that on the deployed fixture:

* graph  - PCMCI+ on ``simulate(3000, fault_rate=0.0, drift=False,
           excite=True)`` (the app's discovery trace);
* model  - ``fit`` on ``simulate(600, fault_rate=0.0016, drift=True,
           sweep=True, seed=27)``: the identification trace sweeps the
           actuator envelope rather than dithering around the setpoint;
* state  - ``simulate(300)`` (seed 7), decision at ``rows[-1]``;
* actions- ``do(valve=65)`` (the demo move) and ``do(valve=100)`` (the
           extrapolated region), pump pinned at its observed setting.

Measurement 1 replicates `ensemble`'s exact draws (the replication is checked
against the public function) to report the sd and the 5-95 width, and runs the
plant 200 times from the same state with different future noise seeds.  The
ratio is the calibration diagnostic: 1 means the interval matches the plant.

Measurement 2 uses the first 100 oracle seeds at valve 65 (and the same seeds
for no-action) to separate model bias from noise: mean and sd of the realised
risk, the predicted mean, the absolute/relative bias, and the fraction of runs
that exceed tau.  It also reports the paired drop (no-action minus valve) and
the single seed-7 clone (the 0.1024 path AC-7 uses) so the two can be compared.

The residual-only and coefficient-only spreads are printed to show how much of
the interval is parameter uncertainty.  Nothing is tuned; the numbers are
reported as measured.

Run:
    .\.venv\Scripts\python.exe scripts\check_calibration.py
    .\.venv\Scripts\python.exe scripts\check_calibration.py --oracle 100
"""

from __future__ import annotations

import argparse
import copy
import math
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.discover import run, score  # noqa: E402
from core.model import DERIVED, _run, _support, ensemble, fit  # noqa: E402
from core.optimize import HORIZON  # noqa: E402
from sim.plant import GT_EDGES, simulate  # noqa: E402

TAU = 0.30
FAULT_RATE = 0.0016
FIT_SEED = 27
STATE_STEPS = 300
DISCOVERY_STEPS = 3000
ORACLE_SEED0 = 1000


def _setup():
    _, discovery, _ = simulate(DISCOVERY_STEPS, fault_rate=0.0, drift=False,
                               excite=True)
    graph = score(run(discovery, "pcmci"), GT_EDGES)
    plant, state_rows, _ = simulate(STATE_STEPS)
    _, fit_rows, _ = simulate(600, fault_rate=FAULT_RATE, drift=True,
                              sweep=True, seed=FIT_SEED)
    return fit(fit_rows, graph), plant, state_rows


def _action(last: dict[str, float], valve: float) -> dict[str, float]:
    """do(valve), with the pump held at its observed setting (as /apply does)."""
    return {"valve_pos": float(valve), "pump_rpm": float(last["pump_rpm"])}


def _ensemble_finals(m, last, action, n, *, use_draws=True, use_noise=True,
                     seed=0) -> np.ndarray:
    """Reproduce `ensemble`'s member draws, keeping the finals.

    The RNG consumption is the same as `ensemble`: one normal draw per
    un-pinned variable per step, in the model's equation order, and one
    bootstrap coefficient vector per member.
    """
    factor, pinned = _support(m, action)
    rng = np.random.default_rng(seed)
    scale = factor / math.sqrt(HORIZON)
    n_draw = min((len(v) for v in m.coef_draws.values()), default=0)
    finals = []
    for i in range(n):
        coefs = ({var: m.coef_draws[var][i % n_draw] for var in m.parents}
                 if use_draws and n_draw else None)
        rows = _run(
            m, last, pinned, HORIZON,
            noise=((lambda var: float(rng.normal(0.0, m.resid[var] * scale)))
                   if use_noise else None),
            coefs=coefs)
        finals.append(rows[-1][DERIVED])
    return np.asarray(finals, dtype=float)


def _oracle_finals(plant, action, n: int, *, seed0: int = ORACLE_SEED0,
                   reseed: bool = True) -> np.ndarray:
    """Run the plant from the same state with `n` different future noise paths.

    Deep-copying the plant keeps the t=300 state identical; replacing only its
    RNG gives each run independent future innovations.  `reseed=False` keeps
    the seed-7 clone, which is the single path AC-7 compares against.
    """
    out = []
    for i in range(n):
        clone = copy.deepcopy(plant)
        if reseed:
            clone.rng = random.Random(seed0 + i)
        rows = clone.run(HORIZON, action=action or None,
                         fault={"clog": FAULT_RATE})
        out.append(float(rows[-1]["failure_risk"]))
    return np.asarray(out, dtype=float)


def _stats(a: np.ndarray) -> dict[str, float]:
    lo, hi = np.percentile(a, [5, 95])
    return {"mean": float(a.mean()), "sd": float(a.std(ddof=0)),
            "p05": float(lo), "p95": float(hi),
            "width": float(hi - lo)}


def _line(label: str, s: dict[str, float]) -> str:
    return (f"{label:10s} mean {s['mean']:.4f}  sd {s['sd']:.4f}  "
            f"5-95 [{s['p05']:.4f}, {s['p95']:.4f}]  width {s['width']:.4f}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--members", type=int, default=200,
                    help="ensemble members (default 200)")
    ap.add_argument("--oracle", type=int, default=200,
                    help="oracle noise seeds for measurement 1 (default 200)")
    args = ap.parse_args()

    model, plant, state_rows = _setup()
    last = state_rows[-1]
    print("| measurement 1: ensemble vs oracle |")
    print("|---|---|---|")
    spreads: dict[float, dict[str, dict[str, float]]] = {}
    for valve in (65.0, 100.0):
        action = _action(last, valve)
        finals = _ensemble_finals(model, last, action, args.members)
        mean, (p05, p95) = ensemble(model, last, action, HORIZON)
        # The replication above is only used to get the sd; prove it is the
        # same distribution the public function reports.
        np.testing.assert_allclose(
            [finals.mean(), *np.percentile(finals, [5, 95])],
            [mean, p05, p95], rtol=0.0, atol=1e-12)
        oracle = _oracle_finals(plant, action, args.oracle)
        ens = _stats(finals)
        org = _stats(oracle)
        factor, clipped = _support(model, action)
        residual_only = _stats(_ensemble_finals(
            model, last, action, args.members, use_draws=False))
        coef_only = _stats(_ensemble_finals(
            model, last, action, args.members, use_noise=False))
        spreads[valve] = {"ensemble": ens, "oracle": org}
        print(f"\nvalve {valve:.0f}  (fitted range {model.range['valve_pos']}, "
              f"scored at {clipped['valve_pos']:.2f}, factor {factor:.3f})")
        print("  " + _line("ensemble", ens))
        print("  " + _line("oracle", org))
        print(f"  ratio sd {ens['sd'] / org['sd']:.3f}   "
              f"ratio width {ens['width'] / org['width']:.3f}")
        print(f"  ensemble components: residual-only sd {residual_only['sd']:.5f}"
              f"   coefficient-only sd {coef_only['sd']:.5f}"
              f"   parameter share "
              f"{coef_only['sd'] ** 2 / (coef_only['sd'] ** 2 + residual_only['sd'] ** 2):.3f}")

    # ------------------------------------------------------------------
    # Measurement 2: valve 65 over the first 100 oracle seeds, with the
    # no-action runs paired on the same seeds.
    # ------------------------------------------------------------------
    n2 = min(100, args.oracle)
    a65 = _action(last, 65.0)
    no_action = _action(last, float(last["valve_pos"]))
    ov = _oracle_finals(plant, a65, n2)
    oh = _oracle_finals(plant, None, n2)
    pred65 = ensemble(model, last, a65, HORIZON)[0]
    predh = ensemble(model, last, no_action, HORIZON)[0]
    single_v = _oracle_finals(plant, a65, 1, reseed=False)[0]
    single_h = _oracle_finals(plant, None, 1, reseed=False)[0]

    print("\n| measurement 2: 100 oracle noise seeds, valve 65 |")
    print("|---|---|")
    for label, a, pred, single in (
            ("valve 65", ov, pred65, single_v),
            ("no action", oh, predh, single_h)):
        s = _stats(a)
        bias = pred - s["mean"]
        print(f"{label:10s} mean {s['mean']:.4f}  sd {s['sd']:.4f}  "
              f"5-95 [{s['p05']:.4f}, {s['p95']:.4f}]  "
              f">tau {int((a > TAU).sum())}/{len(a)}  "
              f"pred {pred:.4f}  bias {bias:+.4f} ({bias / s['mean']:+.1%})  "
              f"single {single:.4f}")

    drop = oh - ov
    pred_drop = predh - pred65
    sdrop = _stats(drop)
    print(f"drop       mean {sdrop['mean']:.4f}  sd {sdrop['sd']:.4f}  "
          f"pred {pred_drop:.4f}  "
          f"bias {pred_drop - sdrop['mean']:+.4f} "
          f"({(pred_drop - sdrop['mean']) / sdrop['mean']:+.1%})  "
          f"single {single_h - single_v:.4f}  "
          f"rel error on single {abs(pred_drop - (single_h - single_v)) / (single_h - single_v):.1%}")
    print(f"model bias / oracle sd: "
          f"{(pred65 - ov.mean()) / ov.std(ddof=0):+.2f}")
    print(f"single 0.1024 z-score vs 100 seeds: "
          f"{(single_v - ov.mean()) / ov.std(ddof=0):+.2f}")
    print(f"standard error of the mean: "
          f"{ov.std(ddof=0) / math.sqrt(len(ov)):.4f}")

    print("\nSummary")
    print(f"- valve 65: ensemble sd / oracle sd = "
          f"{spreads[65.0]['ensemble']['sd'] / spreads[65.0]['oracle']['sd']:.3f}"
          f" (width ratio "
          f"{spreads[65.0]['ensemble']['width'] / spreads[65.0]['oracle']['width']:.3f})")
    print(f"- valve 100: ensemble sd / oracle sd = "
          f"{spreads[100.0]['ensemble']['sd'] / spreads[100.0]['oracle']['sd']:.1f}"
          f" (means {spreads[100.0]['ensemble']['mean']:.4f} vs "
          f"{spreads[100.0]['oracle']['mean']:.6f})")


if __name__ == "__main__":
    main()
