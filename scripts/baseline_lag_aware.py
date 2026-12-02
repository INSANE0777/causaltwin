r"""Does a lag-aware unrestricted VAR certify and beat the causal model?

The committed AC-8 baseline regresses ``risk_index`` on the actuators at the
same step, so the plant's lagged valve/pump effects are attenuated.  A reviewer
can call that a straw man.  This script builds the stronger baseline in the
script itself (``core/`` is not touched):

* an unrestricted VAR of the 12 observed channels: every equation regresses
  its variable on all *other* variables at lag 0 and on all variables at
  lags 1 and 2 (own lag 0 is excluded, otherwise the equation fits itself);
* the same ``do()`` semantics as the causal model: pin both actuators at the
  candidate action and roll the system forward 120 steps.  The contemporaneous
  block is solved each step, so the valve's lag-0 and lagged paths both act;
* the same 31-point search grid (``core.optimize._grid``), the same cost model,
  the same ``p95 <= tau`` acceptance rule, and the same fit seeds 1-20 and
  seed-7 demo state as ``scripts/measure_ac8.py``.

The VAR is fitted on the same 600-step fault trace as the causal model: both
fits use the identification sweep (``sweep=True``, which spans the actuator
envelope) rather than the stationary ``excite`` dither discovery uses.  Its
forecast is a genuine out-of-sample extrapolation: a level VAR on a fault ramp
is allowed to be wrong, and the realised column says how wrong.  The interval
uses point coefficients plus correlated residual innovations; coefficients are
not bootstrapped.  That makes this baseline's p95 narrower than a bootstrap
would, so its certification count is an *upper bound* for the lag-aware
baseline.  Realised risk is the seed-7 plant clone, exactly as /apply runs it,
so an abstention realises the no-action outcome (0.4968).

Run:
    .\.venv\Scripts\python.exe scripts\baseline_lag_aware.py
    .\.venv\Scripts\python.exe scripts\baseline_lag_aware.py --seeds 20 --workers 6
"""

from __future__ import annotations

import argparse
import copy
import random
import statistics
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.cost_model import cost as action_cost  # noqa: E402
from core.discover import run, score  # noqa: E402
from core.model import fit  # noqa: E402
from core.optimize import (  # noqa: E402
    ACTUATORS, ENVELOPE, HORIZON, N_ROLLOUTS, _grid, search)
from sim.plant import GT_EDGES, OBSERVED, simulate  # noqa: E402

# Matches `app/api.py::CERT_SEED`: identical draw list to the product path.
CERT_SEED = 0

TAU = 0.30
FAULT_RATE = 0.0016
DISCOVERY_STEPS = 3000
STATE_STEPS = 300
MEMBERS = 200
_SHIM = SimpleNamespace(range=ENVELOPE)


class LagAwareVar:
    """Unrestricted VAR of the observed channels, with contemporaneous terms.

    Each equation j is::

        y_j[t] = c_j + sum_{i != j} a0[j,i] y_i[t]
                 + sum_i a1[j,i] y_i[t-1] + sum_i a2[j,i] y_i[t-2] + e_j[t]

    with ``e_t`` drawn from the fitted residual covariance.  The roll-forward
    pins the actuators and solves the free block:
    ``x_F = (I - A0_FF)^-1 (c_F + A0_FP x_P + A1_F x1 + A2_F x2)``.
    """

    def __init__(self, rows: list[dict[str, float]]) -> None:
        self.names = list(OBSERVED)
        self.k = len(self.names)
        self.ai = [self.names.index(a) for a in ACTUATORS]
        self.free = [i for i in range(self.k) if i not in self.ai]
        self.ri = self.names.index("risk_index")
        y = np.asarray([[r[v] for v in self.names] for r in rows], dtype=float)
        t = np.arange(2, len(y))
        k = self.k
        self.c = np.empty(k)
        self.A0 = np.zeros((k, k))
        self.A1 = np.empty((k, k))
        self.A2 = np.empty((k, k))
        resid = np.empty((len(t), k))
        for j in range(k):
            others = [i for i in range(k) if i != j]
            design = np.column_stack(
                [np.ones(len(t)), y[t][:, others], y[t - 1], y[t - 2]])
            beta, *_ = np.linalg.lstsq(design, y[t][:, j], rcond=None)
            self.c[j] = beta[0]
            self.A0[j, others] = beta[1:1 + k - 1]
            self.A1[j] = beta[1 + k - 1:1 + k - 1 + k]
            self.A2[j] = beta[1 + k - 1 + k:]
            resid[:, j] = y[t][:, j] - design @ beta
        self.resid = resid
        # Reduced-form companion, for the record: a level VAR on a ramp can
        # have a root at or just above 1 without the 120-step forecast blowing
        # up, but the number is printed so a wild run is visible.
        lhs = np.eye(k) - self.A0
        companion = np.zeros((2 * k, 2 * k))
        companion[:k, :k] = np.linalg.solve(lhs, self.A1)
        companion[:k, k:] = np.linalg.solve(lhs, self.A2)
        companion[k:, :k] = np.eye(k)
        self.spectral = float(max(abs(np.linalg.eigvals(companion))))

    def mc(self, history: list[dict[str, float]],
           action: dict[str, float], *, steps: int = HORIZON,
           n: int = MEMBERS, seed: int = 0) -> tuple[float, float]:
        """Mean and 95th percentile of final failure_risk over `n` members."""
        k = self.k
        free, pinned = self.free, self.ai
        solve = np.linalg.inv(np.eye(len(free)) - self.A0[np.ix_(free, free)])
        cross = self.A0[np.ix_(free, pinned)]
        a1 = self.A1[free]
        a2 = self.A2[free]
        c = self.c[free]
        x1 = np.tile(np.asarray([history[0][v] for v in self.names]), (n, 1))
        x2 = np.tile(np.asarray([history[1][v] for v in self.names]), (n, 1))
        xp = np.asarray([action[a] for a in ACTUATORS], dtype=float)
        cov = np.cov(self.resid[:, free].T)
        chol = np.linalg.cholesky(cov + 1e-12 * np.eye(len(free)))
        rng = np.random.default_rng(seed)
        for _ in range(steps):
            rhs = c + cross @ xp + x1 @ a1.T + x2 @ a2.T
            noise = rng.standard_normal((n, len(free))) @ chol.T
            x = np.empty((n, k))
            x[:, pinned] = xp
            x[:, free] = rhs @ solve.T + noise
            x2, x1 = x1, x
        risk = 1.0 / (1.0 + np.exp(-np.clip(x1[:, self.ri], -50.0, 50.0)))
        return float(risk.mean()), float(np.percentile(risk, 95))

    def forecast(self, history: list[dict[str, float]],
                 action: dict[str, float], steps: int = HORIZON
                 ) -> dict[str, float]:
        """Noiseless terminal state, for diagnostics."""
        k = self.k
        free, pinned = self.free, self.ai
        solve = np.linalg.inv(np.eye(len(free)) - self.A0[np.ix_(free, free)])
        x1 = np.asarray([history[0][v] for v in self.names], dtype=float)
        x2 = np.asarray([history[1][v] for v in self.names], dtype=float)
        xp = np.asarray([action[a] for a in ACTUATORS], dtype=float)
        for _ in range(steps):
            rhs = (self.c[free] + self.A0[np.ix_(free, pinned)] @ xp
                   + self.A1[free] @ x1 + self.A2[free] @ x2)
            x = np.empty(k)
            x[pinned] = xp
            x[free] = solve @ rhs
            x2, x1 = x1, x
        return {v: float(x1[i]) for i, v in enumerate(self.names)}


def _graph() -> object:
    _, rows, _ = simulate(DISCOVERY_STEPS, fault_rate=0.0, drift=False,
                          excite=True)
    return score(run(rows, "pcmci"), GT_EDGES)


def _demo():
    plant, rows, _ = simulate(STATE_STEPS)
    return plant, rows


def _realised(plant, action: dict[str, float]) -> float:
    clone = copy.deepcopy(plant)
    rows = clone.run(HORIZON, action=action or None,
                     fault={"clog": FAULT_RATE})
    return float(rows[-1]["failure_risk"])


def _label(action: dict[str, float], base: dict[str, float]) -> str:
    moved = [f"{name}={value:.2f}" for name, value in sorted(action.items())
             if abs(value - float(base[name])) > 1e-9]
    return ", ".join(moved) if moved else "-"


def _search_lag(var: LagAwareVar, state_rows: list[dict[str, float]],
                members: int = MEMBERS) -> dict:
    last = state_rows[-1]
    history = state_rows[-2:]
    scored = []
    for cand in _grid(_SHIM, last, 1):
        mean, p95 = var.mc(history, cand, n=members)
        scored.append((cand, action_cost(cand, last), mean, p95))
    feasible = [s for s in scored if s[3] <= TAU]
    if feasible:
        cand, cst, mean, p95 = min(
            feasible, key=lambda s: (s[1], s[2], tuple(sorted(s[0].items()))))
        moved = any(cand[name] != float(last[name]) for name in ACTUATORS)
        if not moved:
            return {"status": "NO_ACTION_REQUIRED", "action": {},
                    "cost": 0.0, "mean": mean, "p95": p95,
                    "certified": True}
        return {"status": "RECOMMEND", "action": dict(cand), "cost": float(cst),
                "mean": float(mean), "p95": float(p95), "certified": True}
    _, _, mean, p95 = min(
        scored, key=lambda s: (s[3], s[2], s[1], tuple(sorted(s[0].items()))))
    return {"status": "ABSTAIN", "action": {}, "cost": 0.0,
            "mean": float(mean), "p95": float(p95), "certified": False}


def _twin_rollout(plant, n: int = N_ROLLOUTS):
    """`n` iid clones, the same draws the app's certificate uses."""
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


def _one_seed(args) -> dict:
    seed, graph, state_rows, plant = args
    _, fit_rows, _ = simulate(600, fault_rate=FAULT_RATE, drift=True,
                              sweep=True, seed=seed)
    last = state_rows[-1]

    model = fit(fit_rows, graph)
    causal = search(model, last, tau=TAU, rows=fit_rows,
                    rollout=_twin_rollout(plant))
    causal_realised = _realised(plant, causal.action)

    var = LagAwareVar(fit_rows)
    lag = _search_lag(var, state_rows)
    lag_realised = _realised(plant, lag["action"])
    return {
        "seed": seed,
        "causal_status": causal.status,
        "causal_action": _label(causal.action, last),
        "causal_cost": float(causal.cost),
        "causal_p95": float(causal.predicted_risk_p95),
        "causal_certified": bool(causal.predicted_risk_p95 <= TAU),
        "causal_realised": causal_realised,
        "lag_status": lag["status"],
        "lag_action": _label(lag["action"], last),
        "lag_cost": float(lag["cost"]),
        "lag_p95": float(lag["p95"]),
        "lag_certified": bool(lag["certified"]),
        "lag_realised": lag_realised,
        "lag_spectral": var.spectral,
    }


def _fmt(x: float) -> str:
    return f"{x:.4f}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--members", type=int, default=MEMBERS)
    args = ap.parse_args()

    graph = _graph()
    plant, state_rows = _demo()
    jobs = [(seed, graph, state_rows, plant)
            for seed in range(1, args.seeds + 1)]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(_one_seed, jobs))
    rows.sort(key=lambda r: r["seed"])

    print("| seed | causal status | causal action | causal cost | causal p95 | "
          "causal certified | causal realised | lag status | lag action | "
          "lag cost | lag p95 | lag certified | lag realised |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['seed']} | {r['causal_status']} | {r['causal_action']} | "
              f"{r['causal_cost']:.2f} | {_fmt(r['causal_p95'])} | "
              f"{'yes' if r['causal_certified'] else 'no'} | "
              f"{_fmt(r['causal_realised'])} | {r['lag_status']} | "
              f"{r['lag_action']} | {r['lag_cost']:.2f} | "
              f"{_fmt(r['lag_p95'])} | "
              f"{'yes' if r['lag_certified'] else 'no'} | "
              f"{_fmt(r['lag_realised'])} |")

    n = len(rows)
    lag_cert = [r for r in rows if r["lag_certified"]]
    causal_cert = [r for r in rows if r["causal_certified"]]
    lag_rec = [r for r in rows if r["lag_status"] == "RECOMMEND"]
    lag_costs = [r["lag_cost"] for r in rows]
    rec_costs = [r["lag_cost"] for r in lag_rec]
    lag_better = [r["seed"] for r in rows
                  if r["lag_realised"] < r["causal_realised"] - 1e-12]
    causal_better = [r["seed"] for r in rows
                     if r["causal_realised"] < r["lag_realised"] - 1e-12]
    ties = [r["seed"] for r in rows
            if abs(r["lag_realised"] - r["causal_realised"]) <= 1e-12]
    diffs = [r["lag_realised"] - r["causal_realised"] for r in rows]
    lag_bad = [r["seed"] for r in lag_cert if r["lag_realised"] > TAU]
    causal_bad = [r["seed"] for r in causal_cert if r["causal_realised"] > TAU]

    print()
    print(f"- lag-aware certified: {len(lag_cert)}/{n}  "
          f"(recommend {len(lag_rec)}/{n}, "
          f"no-action {sum(r['lag_status'] == 'NO_ACTION_REQUIRED' for r in rows)}, "
          f"abstain {sum(r['lag_status'] == 'ABSTAIN' for r in rows)})")
    print(f"- causal certified: {len(causal_cert)}/{n}")
    print(f"- lag-aware median cost (all seeds): "
          f"{statistics.median(lag_costs):.2f}")
    if rec_costs:
        print(f"- lag-aware median cost (recommendations only, n={len(rec_costs)}): "
              f"{statistics.median(rec_costs):.2f}")
    else:
        print("- lag-aware median cost: no recommendation")
    print(f"- lag-aware beats causal on realised risk: {len(lag_better)}/{n}  "
          f"seeds {lag_better}")
    print(f"- causal beats lag-aware: {len(causal_better)}/{n}  "
          f"seeds {causal_better}")
    print(f"- ties: {len(ties)}/{n}  seeds {ties}")
    print(f"- median realised difference (lag - causal): "
          f"{statistics.median(diffs):+.4f}")
    print(f"- mean realised difference (lag - causal): "
          f"{statistics.fmean(diffs):+.4f}")
    print(f"- certified but realised > tau: lag {len(lag_bad)}/{len(lag_cert)} "
          f"seeds {lag_bad}; causal {len(causal_bad)}/{len(causal_cert)} "
          f"seeds {causal_bad}")
    print(f"- lag VAR spectral radius: "
          f"{min(r['lag_spectral'] for r in rows):.5f}-"
          f"{max(r['lag_spectral'] for r in rows):.5f}")


if __name__ == "__main__":
    main()
