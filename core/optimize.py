"""Cost-aware minimal-intervention search on the learned structural model.

The optimiser sees only a fitted `StructuralModel` and the last observed row.
It never imports the simulator: every number below is the learned model's, so a
recommendation can be falsified by the oracle instead of read from it.

Search space: 19 valve levels x 13 pump levels, clipped to `model.range` -- the
span the model was actually fitted on. With `k=1` at most one actuator may
leave its current setting, so the admissible set is one axis at a time. The
returned action pins both actuators (the moved one at its grid value, the other
at its observed setting) so that a `do()` on the model and `/apply` on the
plant describe the same intervention.

Acceptance is robust: an action is feasible when the **95th percentile** of its
predicted horizon risk clears `tau`, not the mean. `predicted_risk` (the mean)
is still reported for comparison, and `confidence` is unchanged.

`NO_ACTION_REQUIRED` means the pinned current setpoint already clears `tau` at
that confidence. `ABSTAIN` means nothing on the grid does; `action` is empty
and `predicted_risk` is the best achievable, not the least-bad recommendation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import combinations, product

from core.cost_model import cost
from core.model import ensemble

ACTUATORS = ("valve_pos", "pump_rpm")
GRID = {"valve_pos": 19, "pump_rpm": 13}
# Evaluation horizon. 60 was measured and rejected: AC-7 misses 0.25 on 2 of 5
# held-out seeds there, so it is not adopted (docs/spike-lpcmci.md).
HORIZON = 120
# `risk_index` and `failure_risk` are the outcome; `maint_age` is hidden.
_SKIP = {"risk_index", "failure_risk", "maint_age"}


@dataclass
class Recommendation:
    status: str                 # "RECOMMEND" | "ABSTAIN" | "NO_ACTION_REQUIRED"
    action: dict[str, float]
    predicted_risk: float       # ensemble mean
    predicted_risk_p95: float   # ensemble 95th percentile: the acceptance stat
    confidence: float           # from the ensemble interval width
    cost: float
    baseline: dict              # {"action", "predicted_risk", "cost"}
    frontier: list[tuple[float, float]]   # (cost, predicted_risk), Pareto


def _levels(lo: float, hi: float, n: int) -> list[float]:
    if hi <= lo:
        return [float(lo)]
    return [float(lo + (hi - lo) * i / (n - 1)) for i in range(n)]


def _grid(model, last: dict[str, float], k: int) -> list[dict[str, float]]:
    """Every action within the fitted range that moves at most `k` actuators."""
    base: dict[str, float] = {}
    for name in ACTUATORS:
        if name not in last:
            raise ValueError(f"last row has no {name!r}")
        if name not in model.range:
            raise ValueError(
                f"search space is empty: no fitted range for {name!r} "
                f"(range = {model.range})")
        base[name] = float(last[name])

    axes = {name: _levels(*model.range[name], GRID[name]) for name in ACTUATORS}
    out = [dict(base)]
    seen = {tuple(sorted(base.items()))}
    for size in range(1, k + 1):
        for combo in combinations(ACTUATORS, size):
            for values in product(*(axes[name] for name in combo)):
                cand = dict(base)
                for name, value in zip(combo, values):
                    cand[name] = value
                if all(cand[name] == base[name] for name in ACTUATORS):
                    continue                      # the no-change point
                key = tuple(sorted(cand.items()))
                if key not in seen:
                    seen.add(key)
                    out.append(cand)
    return out


def _evaluate(model, last: dict[str, float],
              action: dict[str, float]) -> tuple[float, tuple[float, float]]:
    return ensemble(model, last, action, HORIZON)


def _confidence(tau: float, mean: float,
                interval: tuple[float, float]) -> float:
    """How likely the ensemble says this action clears `tau`.

    `ensemble` returns a 5-95% interval, so its width estimates the residual
    scale: sd = (hi - lo) / (2 * 1.6449). Treating the ensemble as normal
    around `mean`, the confidence is P(risk <= tau) = Phi((tau - mean) / sd).
    A narrow interval below tau scores near 1; a point estimate at tau scores
    0.5; an interval so wide that it straddles tau scores low.
    """
    if tau <= 0.0:
        return 0.0
    lo, hi = interval
    sd = (hi - lo) / (2.0 * 1.6448536269514722)
    if sd <= 0.0:
        return 1.0 if mean <= tau else 0.0
    z = (tau - mean) / sd
    return min(max(0.5 * (1.0 + math.erf(z / math.sqrt(2.0))), 0.0), 1.0)


def _frontier(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Pareto set of (cost, risk): cheapest first, risk strictly falling."""
    best = math.inf
    out: list[tuple[float, float]] = []
    for c, r in sorted(set(points)):
        if r < best:
            best = r
            out.append((c, r))
    return out


def _correlation_action(rows, grid: list[dict[str, float]],
                        base: dict[str, float]) -> dict[str, float]:
    """Argmin of the correlation-only linear model over the same grid.

    The naive analyst regresses `risk_index` on every observed variable with no
    graph restriction. Only the actuators can move over the grid, so the other
    variables are constant at `last` and drop out. Because a correlation has no
    `do()`, the counterfactual it supports is the marginal E[risk | actuator];
    conditioning on the mediators (pressure, supply_temp) would already be a
    partial causal adjustment.
    """
    if not rows or len(rows) < 3 or "risk_index" not in rows[0]:
        return dict(base)

    y = [float(r["risk_index"]) for r in rows]
    mean_y = sum(y) / len(y)
    slopes: dict[str, tuple[float, float]] = {}
    for name in rows[0]:
        if name in _SKIP:
            continue
        xs = [float(r[name]) for r in rows]
        mean_x = sum(xs) / len(xs)
        sxx = sum((x - mean_x) ** 2 for x in xs)
        sxy = sum((x - mean_x) * (yy - mean_y) for x, yy in zip(xs, y))
        slopes[name] = (sxy / sxx if sxx > 0.0 else 0.0, mean_x)

    def predicted(action: dict[str, float]) -> float:
        return mean_y + sum(
            slopes[name][0] * (action[name] - slopes[name][1])
            for name in ACTUATORS if name in slopes)

    return min(grid, key=lambda a: (predicted(a), tuple(sorted(a.items()))))


def _baseline(rows,
              scored: list[tuple[dict[str, float], float, float,
                                tuple[float, float]]]) -> dict:
    action = _correlation_action(rows, [s[0] for s in scored],
                                 dict(scored[0][0]))
    by_key = {tuple(sorted(cand.items())): (cst, mean)
              for cand, cst, mean, _ in scored}
    cst, mean = by_key[tuple(sorted(action.items()))]
    return {"action": dict(action), "predicted_risk": mean, "cost": cst}


def search(model, last: dict[str, float], tau: float = 0.30, k: int = 1,
           rows=None) -> Recommendation:
    """Smallest intervention on the learned model whose p95 risk clears `tau`.

    `rows` is the observational sample the model was fitted on. It is optional
    because `StructuralModel` does not carry it (and must not be changed to):
    without it the correlation-only baseline degenerates to no action. Pass the
    fit rows to get the AC-8 comparison.

    Deterministic: `ensemble` uses a fixed seed and ties break on the action.
    """
    grid = _grid(model, last, k)
    scored = []
    for cand in grid:
        mean, interval = _evaluate(model, last, cand)
        scored.append((cand, cost(cand, last), mean, interval))

    frontier = _frontier([(cst, mean) for _, cst, mean, _ in scored])
    baseline = _baseline(rows, scored)
    feasible = [s for s in scored if s[3][1] <= tau]

    if feasible:
        cand, cst, mean, interval = min(
            feasible, key=lambda s: (s[1], s[2], tuple(sorted(s[0].items()))))
        if cst == 0.0:
            return Recommendation("NO_ACTION_REQUIRED", {}, mean, interval[1],
                                  _confidence(tau, mean, interval), 0.0,
                                  baseline, frontier)
        return Recommendation("RECOMMEND", dict(cand), mean, interval[1],
                              _confidence(tau, mean, interval), cst,
                              baseline, frontier)

    # Nothing clears tau at 95% confidence. Report the best achievable level.
    _, _, best, interval = min(
        scored, key=lambda s: (s[3][1], s[2], s[1], tuple(sorted(s[0].items()))))
    return Recommendation("ABSTAIN", {}, best, interval[1], 0.0, 0.0,
                          baseline, frontier)
