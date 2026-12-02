"""Reproduce SPEC AC-8's table: how often the causal/baseline contrast holds.

AC-8 says the fixture is seed-dependent and asks for the rate over 20 seeds
instead of one cited seed (27, which was chosen because it shows the contrast).
This script measures that rate with the public API only, in the configuration
`app/api.py` uses:

  * graph   - PCMCI+ on the stationary seed-7 trace,
              ``simulate(3000, fault_rate=0.0, drift=False, excite=True)``,
              scored once and reused for every fit seed;
  * fit     - ``simulate(600, fault_rate=0.0016, drift=True, sweep=True,
              seed=S)``: the identification trace sweeps the actuator envelope
              (``excite`` is the stationary dither discovery and the demo use);
  * state   - ``simulate(300)`` (seed 7), decision at ``rows[-1]``;
  * search  - ``search(model, last, tau=0.30, rows=fit_rows)``, H=120;
  * baseline- ``ensemble`` over the same horizon for the correlation-only
              action, because acceptance is on p95, not on the mean;
  * realised- a deep copy of the seed-7 plant run 120 steps with the same
              clog injection, exactly as ``/apply`` does.

The contrast holds when the recommendation is certified (p95 <= tau) and the
correlation-only baseline is not. An abstention realises the no-action plant
outcome, as in the AC-7 table.

``--ac5`` measures AC-5 at the app's discovery length (T=3000, not the spike
doc's 4000) for seeds 1-10.

Run:
    uv run python scripts/measure_ac8.py                # AC-8, seeds 1-20
    uv run python scripts/measure_ac8.py --ac5          # AC-5 at T=3000
    uv run python scripts/measure_ac8.py --seeds 1 --workers 1
"""

from __future__ import annotations

import argparse
import copy
import random
import statistics
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.cost_model import cost as action_cost  # noqa: E402
from core.discover import run, score  # noqa: E402
from core.model import ensemble, fit  # noqa: E402
from core.optimize import HORIZON, N_ROLLOUTS, search  # noqa: E402
from sim.plant import GT_EDGES, simulate  # noqa: E402

# Matches `app/api.py::CERT_SEED`: the same draw list certifies in a script and
# in the app, so a script's verdict is reproducible against the product.
CERT_SEED = 0

TAU = 0.30
FAULT_RATE = 0.0016
DISCOVERY_STEPS = 3000
STATE_STEPS = 300


def _graph():
    _, rows, _ = simulate(DISCOVERY_STEPS, fault_rate=0.0, drift=False,
                          excite=True)
    return score(run(rows, "pcmci"), GT_EDGES)


def _demo_state():
    plant, rows, _ = simulate(STATE_STEPS)
    return plant, rows[-1]


def _twin_rollout(plant, n: int = N_ROLLOUTS):
    """The certificate's rollout source: `n` iid clones of the demo plant.

    `search` no longer certifies from the model's own ensemble; it needs the
    twin to measure the action. Same seed list as `app/api.py` so a script and
    the app certify against the same draws.
    """
    def rollout(action: dict[str, float]) -> list[float]:
        values = []
        for i in range(n):
            clone = copy.deepcopy(plant)
            clone.rng = random.Random(CERT_SEED + i)
            rows = clone.run(HORIZON, action=action or None,
                             fault={"clog": FAULT_RATE})
            values.append(float(rows[-1]["failure_risk"]))
        return values
    return rollout


def _realised(plant, action: dict[str, float]) -> float:
    clone = copy.deepcopy(plant)
    rows = clone.run(HORIZON, action=action or None,
                     fault={"clog": FAULT_RATE})
    return float(rows[-1]["failure_risk"])


def _label(action: dict[str, float], base: dict[str, float]) -> str:
    moved = [f"{name}={value:.2f}" for name, value in sorted(action.items())
             if abs(value - float(base[name])) > 1e-9]
    return ", ".join(moved) if moved else "-"


def _one_seed(seed: int) -> dict:
    graph = _graph()
    plant, last = _demo_state()
    _, fit_rows, _ = simulate(600, fault_rate=FAULT_RATE, drift=True,
                              sweep=True, seed=seed)
    model = fit(fit_rows, graph)
    rec = search(model, last, tau=TAU, rows=fit_rows,
                 rollout=_twin_rollout(plant))

    baseline = rec.baseline["action"]
    baseline_p95 = float(ensemble(model, last, baseline, HORIZON)[1][1])
    certified = bool(rec.predicted_risk_p95 <= TAU)
    baseline_certified = bool(baseline_p95 <= TAU)
    return {
        "seed": seed,
        "status": rec.status,
        "action": _label(rec.action, last),
        "cost": float(rec.cost),
        "p95": float(rec.predicted_risk_p95),
        "certified": certified,
        "baseline_action": _label(baseline, last),
        "baseline_cost": float(rec.baseline["cost"]),
        "baseline_p95": baseline_p95,
        "baseline_certified": baseline_certified,
        "realised": _realised(plant, rec.action),
        "baseline_realised": _realised(plant, baseline),
        "contrast": certified and not baseline_certified,
    }


def _ac5(seed: int) -> dict:
    _, rows, _ = simulate(DISCOVERY_STEPS, fault_rate=0.0, drift=False,
                          excite=True, seed=seed)
    g = score(run(rows, "pcmci"), GT_EDGES)
    return {
        "seed": seed,
        "precision": g.precision,
        "precision_incl_indet": g.precision_including_indeterminate,
        "recall": g.recall,
        "recall_directed": g.recall_directed,
        "shd_directed": g.shd_directed,
        "shd_all": g.shd_all,
    }


def _fmt(x: float) -> str:
    return f"{x:.4f}"


def _print_ac8(rows: list[dict]) -> None:
    print("| seed | status | action | cost | p95 | certified | "
          "baseline action | baseline cost | baseline p95 | "
          "baseline certified | realised | baseline realised | contrast |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['seed']} | {r['status']} | {r['action']} | "
              f"{r['cost']:.2f} | {_fmt(r['p95'])} | "
              f"{'yes' if r['certified'] else 'no'} | {r['baseline_action']} | "
              f"{r['baseline_cost']:.2f} | {_fmt(r['baseline_p95'])} | "
              f"{'yes' if r['baseline_certified'] else 'no'} | "
              f"{_fmt(r['realised'])} | {_fmt(r['baseline_realised'])} | "
              f"{'yes' if r['contrast'] else 'no'} |")

    n = len(rows)
    recommended = [r for r in rows if r["status"] == "RECOMMEND"]
    contrast = [r for r in rows if r["contrast"]]
    baseline_won = [r for r in rows if r["baseline_realised"] < r["realised"]]
    ratios = [r["baseline_cost"] / r["cost"] for r in rows
              if r["cost"] > 0.0 and r["baseline_cost"] > 0.0]
    free_baseline = [r["seed"] for r in rows
                     if r["cost"] > 0.0 and r["baseline_cost"] == 0.0]
    print()
    print(f"- recommendations: {len(recommended)}/{n}")
    print(f"- contrast (certified causal, baseline uncertified): "
          f"{len(contrast)}/{n}  seeds {[r['seed'] for r in contrast]}")
    print(f"- baseline won on realised risk: {len(baseline_won)}/{n}  "
          f"seeds {[r['seed'] for r in baseline_won]}")
    if ratios:
        print(f"- cost ratio baseline/causal where both move: "
              f"n={len(ratios)}, median {statistics.median(ratios):.2f}, "
              f"range {min(ratios):.2f}-{max(ratios):.2f}")
    else:
        print("- cost ratio baseline/causal: no seed has both costs")
    if free_baseline:
        print(f"- baseline is the no-change action on seeds {free_baseline}")
    # A seed where the baseline is uncertified but the causal side also is not
    # is not a contrast; report the ones where only the baseline fails.
    neutral = [r["seed"] for r in rows
               if not r["certified"] and not r["baseline_certified"]]
    if neutral:
        print(f"- neither side certified: seeds {neutral}")


def _print_ac5(rows: list[dict]) -> None:
    print("| seed | precision (directed) | precision incl. indeterminate | "
          "recall | recall directed | SHD directed | SHD all |")
    print("|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['seed']} | {_fmt(r['precision'])} | "
              f"{_fmt(r['precision_incl_indet'])} | {_fmt(r['recall'])} | "
              f"{_fmt(r['recall_directed'])} | {r['shd_directed']} | "
              f"{r['shd_all']} |")
    prec = [r["precision"] for r in rows]
    rec = [r["recall"] for r in rows]
    print()
    print(f"- precision {min(prec):.3f}-{max(prec):.3f}, "
          f"median {statistics.median(prec):.3f}")
    print(f"- recall {min(rec):.3f}-{max(rec):.3f}, "
          f"median {statistics.median(rec):.3f}")
    fails = [r["seed"] for r in rows
             if r["precision"] < 0.80 or r["recall"] < 0.80]
    print(f"- below 0.80 on either: {len(fails)}/{len(rows)}  seeds {fails}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seeds", type=int, default=20,
                    help="number of fit seeds (1..N)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--ac5", action="store_true", help="AC-5 at T=3000 only")
    args = ap.parse_args()

    if args.ac5:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            rows = list(pool.map(_ac5, range(1, 11)))
        _print_ac5(sorted(rows, key=lambda r: r["seed"]))
        return

    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(_one_seed, range(1, args.seeds + 1)))
    _print_ac8(sorted(rows, key=lambda r: r["seed"]))


if __name__ == "__main__":
    main()
