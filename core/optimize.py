"""Cost-aware minimal-intervention search: the model proposes, the twin certifies.

The optimiser sees only a fitted `StructuralModel` and the last observed row.
It never imports the simulator.  Screening is a pure model statement; the
guarantee comes from a caller-supplied `rollout` that measures the plant.  The
model can therefore never invalidate the certificate: it only decides which
few actions are worth measuring.

Search space: the plant envelope (`VALVE_MIN..VALVE_MAX`, `PUMP_MIN..PUMP_MAX`)
intersected with one maintenance window's admissible travel
(`MAX_VALVE_DELTA`, `MAX_PUMP_DELTA`), sampled at 19 valve levels x 13 pump
levels.  It is deliberately **not** `model.range`: the fit trace is generated
with excitation on, so its range is only the dither band (+/- 9.6 valve units),
and searching it hid 35 of the valve's 45 admissible units behind an artefact of
the experiment.  Out-of-range actions are scored through `model.ensemble`, which
evaluates them at the fitted edge and widens the residual by the distance in
range widths, so the forecast is honest about its own extrapolation.

With `k=1` at most one actuator may leave its current setting, so the admissible
set is one axis at a time.  The returned action pins both actuators (the moved
one at its grid value, the other at its observed setting) so that a `do()` on the
model and `/apply` on the plant describe the same intervention.

## The two stages

1. **Screen.**  `score_grid` scores every candidate with the model ensemble.
   `screen` keeps the `k_screen` cheapest candidates whose model p95 is within
   `SCREEN_MARGIN` of `tau`.  This is a proposal, not a certificate: it never
   looks at a plant outcome, so a bad screen can only lose power, never
   invalidate the guarantee.
2. **Certify.**  `certify` runs `n` iid twin rollouts of each screened action and
   counts `k_a = #{L > tau}` at the decision horizon.  The Clopper-Pearson upper
   bound at level `1 - delta/(m - rank)` is
   `BetaInv(1 - delta/(m - rank), k_a + 1, n - k_a)`; `_holm` applies that
   step-down across the `m` screened actions.  An action is accepted iff
   `p_upper <= alpha`, and the cheapest accepted action is returned.  Holm
   controls `P(exists certified a : p_a > alpha) <= delta` without assuming the
   actions are independent.

## Pre-registered sample size

The sample size is fixed before any audit result is seen.  The requirement is:
certify an action whose true exceedance is 2% at 95% confidence with ~90%
power.  With `alpha=0.05`, `delta=0.05`, `p_target=0.02` and `power=0.90`, the
exact binomial design is the smallest `n` whose critical value `c` satisfies

    P(Bin(n, 0.05) <= c) <= 0.05      (size)
    P(Bin(n, 0.02) <= c) >= 0.90      (power)

Solved by `design_n()`: `n = 311`, `c = 9`,
`P(Bin(311, .05) <= 9) = 0.0497`, `P(Bin(311, .02) <= 9) = 0.9022`.
`tests/test_certification.py` re-solves it.  The deploy uses `N_ROLLOUTS = 311`;
the audit does not choose `n` after looking at a result.

`predicted_risk` and `predicted_risk_p95` are model forecasts, reported as
diagnostics.  They are not certificates; the only certificate is `p_upper`.

With `k=1` the returned action pins both actuators.  `NO_ACTION_REQUIRED` means
the pinned current setpoint was itself certified by the twin; it is decided by
the certificate, not its price.  `ABSTAIN` means no screened action certified;
`action` is empty and `predicted_risk` is the best model forecast, not a
least-bad recommendation.  The frontier is the Pareto set of `(cost, p95)` --
the model diagnostic acceptance used to use -- and the tie-break among
certified actions is `(cost, p95, action)`, never the mean.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from itertools import combinations, product
from typing import Callable, Sequence

from core.cost_model import (
    MAX_PUMP_DELTA, MAX_VALVE_DELTA, PUMP_MAX, PUMP_MIN, VALVE_MAX, VALVE_MIN,
    cost)
from core.model import ensemble

ACTUATORS = ("valve_pos", "pump_rpm")
GRID = {"valve_pos": 19, "pump_rpm": 13}
ENVELOPE = {"valve_pos": (VALVE_MIN, VALVE_MAX),
            "pump_rpm": (PUMP_MIN, PUMP_MAX)}
DELTA = {"valve_pos": MAX_VALVE_DELTA, "pump_rpm": MAX_PUMP_DELTA}
# Evaluation horizon. 60 was measured and rejected: AC-7 misses 0.25 on 2 of 5
# held-out seeds there, so it is not adopted (docs/spike-lpcmci.md).
HORIZON = 120
# `risk_index` and `failure_risk` are the outcome; `maint_age` is hidden.
_SKIP = {"risk_index", "failure_risk", "maint_age"}

# --- pre-registered certificate design --------------------------------------
# alpha is the largest tolerable P(L > tau); delta is the family-wise error of
# Holm; p_target/power are the design alternative and target power.  The values
# are fixed before the audit (docs/certification.md).
ALPHA = 0.05
FWER = 0.05
P_TARGET = 0.02
POWER = 0.90
# The exact design solved by design_n(): n=311, c=9.
N_ROLLOUTS = 311
DESIGN_CRITICAL = 9
# Model screen: only the k cheapest forecast-plausible actions are measured.
SCREEN_K = 6
SCREEN_MARGIN = 0.05
# Draws used to *rank* the grid. The screen is a proposal set, never the
# certificate, so a noisier p95 here can only lose power — it cannot make a
# false certificate. This is the difference between a 150 s and a 40 s
# decision; `ensemble(..., n=REPORT_DRAWS)` re-scores the chosen action at the
# number the UI reports.
SCREEN_DRAWS = 48
REPORT_DRAWS = 200

Rollout = Callable[[dict[str, float]], Sequence[float]]


def _binom_cdf(k: int, n: int, p: float) -> float:
    """P(Bin(n, p) <= k), stable in the tails."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 0.0
    if p > 0.5:
        return 1.0 - _binom_cdf(n - k - 1, n, 1.0 - p)
    term = math.exp(n * math.log1p(-p))          # (1-p)^n
    total = term
    ratio = p / (1.0 - p)
    for i in range(1, k + 1):
        term *= (n - i + 1) / i * ratio
        total += term
    return min(1.0, total)


def _critical(n: int, alpha: float, delta: float) -> int:
    """Largest c with P(Bin(n, alpha) <= c) <= delta, or -1 if none."""
    if n <= 0:
        return -1
    term = math.exp(n * math.log1p(-alpha))
    total = term
    if total > delta:
        return -1
    for k in range(0, n):
        term *= (n - k) / (k + 1) * alpha / (1.0 - alpha)
        total += term
        if total > delta:
            return k
    return n


def design_n(alpha: float = ALPHA, delta: float = FWER,
             p_target: float = P_TARGET, power: float = POWER,
             max_n: int = 2000) -> tuple[int, int]:
    """Smallest (n, c) certifying a true p_target at 1-delta with `power`.

    The test rejects H0: p >= alpha when the count is <= c, where c is the
    largest value with size <= delta; power is evaluated at p_target.  This is
    the exact one-sided binomial design, solved by search rather than a normal
    approximation.
    """
    for n in range(1, max_n + 1):
        c = _critical(n, alpha, delta)
        if c >= 0 and _binom_cdf(c, n, p_target) >= power:
            return n, c
    raise ValueError(f"no design within {max_n} rollouts")


def cp_upper(k: int, n: int, level: float) -> float:
    """Clopper-Pearson upper bound: BetaInv(level, k+1, n-k)."""
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0.0 < level < 1.0:
        raise ValueError("level must be in (0, 1)")
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    if k == 0:
        return 1.0 - (1.0 - level) ** (1.0 / n)
    lo, hi = 0.0, 1.0
    target = 1.0 - level
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        # The binomial CDF is decreasing in p; the CP upper bound is the p
        # where the lower tail P(Bin(n, p) <= k) equals 1 - level.
        if _binom_cdf(k, n, mid) > target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _action_key(action: dict[str, float]) -> tuple:
    return tuple(sorted((str(k), float(v)) for k, v in action.items()))


@dataclass
class Certificate:
    action: dict[str, float]
    cost: float
    predicted_risk: float          # model forecast mean, diagnostic
    predicted_risk_p95: float      # model forecast p95, diagnostic
    k_a: int                       # #{twin rollouts with L > tau}
    n: int
    p_upper: float | None = None   # CP upper bound at this Holm level
    level: float | None = None     # 1 - delta/(m - rank)
    certified: bool = False
    rank: int | None = None        # 0 is the most promising (smallest k_a)


@dataclass
class GridScore:
    scored: list[tuple[dict[str, float], float, float, tuple[float, float]]]
    frontier: list[tuple[float, float]]
    baseline: dict


@dataclass
class Recommendation:
    status: str                 # "RECOMMEND" | "ABSTAIN" | "NO_ACTION_REQUIRED"
    action: dict[str, float]
    predicted_risk: float       # ensemble mean, forecast only
    predicted_risk_p95: float   # ensemble 95th percentile, forecast only
    p_upper: float | None       # the certificate (None when nothing screened)
    n: int
    delta: float
    alpha: float
    m: int                      # screened actions tested by Holm
    k_a: int | None
    cost: float
    baseline: dict              # {"action", "predicted_risk", "predicted_risk_p95", "cost"}
    frontier: list[tuple[float, float]]   # (cost, forecast p95), Pareto
    certificates: list[Certificate] = field(default_factory=list)

    @property
    def certified(self) -> bool:
        return (self.status != "ABSTAIN" and self.p_upper is not None
                and self.p_upper <= self.alpha)


def _levels(lo: float, hi: float, n: int) -> list[float]:
    if hi <= lo:
        return [float(lo)]
    return [float(lo + (hi - lo) * i / (n - 1)) for i in range(n)]


def _axis(name: str, base: float) -> list[float]:
    """Envelope intersected with one maintenance window of admissible travel."""
    lo, hi = ENVELOPE[name]
    return _levels(max(lo, base - DELTA[name]), min(hi, base + DELTA[name]),
                   GRID[name])


def _grid(model, last: dict[str, float], k: int) -> list[dict[str, float]]:
    """Every in-envelope action that moves at most `k` actuators.

    `model` is consulted only for the guard: `ensemble` refuses to score an
    actuator with no fitted range, so a model that cannot see the lever cannot
    search for it either.
    """
    base: dict[str, float] = {}
    for name in ACTUATORS:
        if name not in last:
            raise ValueError(f"last row has no {name!r}")
        if name not in model.range:
            raise ValueError(
                f"model has no fitted range for {name!r}, so it cannot score "
                f"that actuator (range = {model.range})")
        base[name] = float(last[name])

    axes = {name: _axis(name, base[name]) for name in ACTUATORS}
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
    return ensemble(model, last, action, HORIZON, n=SCREEN_DRAWS)


def _frontier(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Pareto set of (cost, p95): cheapest first, p95 strictly falling."""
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

    return min(grid, key=lambda a: (predicted(a), _action_key(a)))


def _baseline(rows,
              scored: list[tuple[dict[str, float], float, float,
                                tuple[float, float]]]) -> dict:
    action = _correlation_action(rows, [s[0] for s in scored],
                                 dict(scored[0][0]))
    by_key = {_action_key(cand): (cst, mean, interval[1])
              for cand, cst, mean, interval in scored}
    cst, mean, p95 = by_key[_action_key(action)]
    return {"action": dict(action), "predicted_risk": mean,
            "predicted_risk_p95": p95, "cost": cst}


def score_grid(model, last: dict[str, float],
               rows=None) -> GridScore:
    """Score the whole k=1 grid once; screening is a filter over this."""
    grid = _grid(model, last, 1)
    scored = []
    for cand in grid:
        mean, interval = _evaluate(model, last, cand)
        scored.append((cand, cost(cand, last), mean, interval))
    # The frontier is on p95, the model's acceptance diagnostic. A (cost, mean)
    # curve would advertise points the old rule could never accept.
    frontier = _frontier([(cst, interval[1]) for _, cst, _, interval in scored])
    return GridScore(scored=scored, frontier=frontier,
                     baseline=_baseline(rows, scored))


def screen(scored: GridScore, tau: float, *,
           k_screen: int = SCREEN_K,
           margin: float = SCREEN_MARGIN
           ) -> list[tuple[dict[str, float], float, float, tuple[float, float]]]:
    """The k cheapest candidates whose forecast p95 is within `margin` of tau.

    This is the model's proposal set. It is never the certificate: the twin
    measures every action kept here. A screen that drops a safe action loses
    power; it cannot make a false certificate.
    """
    if k_screen < 1:
        raise ValueError("k_screen must be at least 1")
    if margin < 0.0:
        raise ValueError("margin must be non-negative")
    keep = [s for s in scored.scored if s[3][1] <= tau + margin]
    return sorted(keep, key=lambda s: (s[1], s[3][1], _action_key(s[0])))[
        :k_screen]


def _holm(certificates: list[Certificate], alpha: float, delta: float) -> None:
    """Step-down Holm across the screened set, in place.

    Ordering by `k_a` is ordering by the one-sided p-value: for fixed n the CP
    upper bound is monotone in the count. At rank i (0-based) the level is
    `1 - delta/(m - i)`; the first failure stops the sequence, so the family-
    wise error is at most delta without an independence assumption.
    """
    m = len(certificates)
    order = sorted(
        range(m),
        key=lambda i: (certificates[i].k_a, certificates[i].cost,
                       certificates[i].predicted_risk_p95,
                       _action_key(certificates[i].action)))
    stopped = False
    for rank, i in enumerate(order):
        cert = certificates[i]
        cert.rank = rank
        cert.level = 1.0 - delta / (m - rank)
        cert.p_upper = cp_upper(cert.k_a, cert.n, cert.level)
        if not stopped and cert.p_upper <= alpha:
            cert.certified = True
        else:
            stopped = True


def _abstain(scored: GridScore, certificates: list[Certificate], *,
             n: int, delta: float, alpha: float, m: int) -> Recommendation:
    best = min(scored.scored,
               key=lambda s: (s[3][1], s[2], s[1], _action_key(s[0])))
    finite = [c.p_upper for c in certificates if c.p_upper is not None]
    p_upper = min(finite) if finite else None
    k_a = min((c.k_a for c in certificates), default=None)
    return Recommendation("ABSTAIN", {}, best[2], best[3][1], p_upper, n,
                          delta, alpha, m, k_a, 0.0, scored.baseline,
                          scored.frontier, certificates)


def certify(shortlist: list[tuple[dict[str, float], float, float,
                                  tuple[float, float]]],
            scored: GridScore, last: dict[str, float], tau: float,
            rollout: Rollout, *, n: int = N_ROLLOUTS, alpha: float = ALPHA,
            delta: float = FWER) -> Recommendation:
    """Measure every screened action with the twin and apply Holm.

    `rollout(action)` must return `n` iid final risks `L` from the same state.
    The caller owns the reseeding; `k_a` is the count above `tau`. The cheapest
    certified action wins, tie-broken by the forecast p95 and then the action.
    """
    if rollout is None:
        raise ValueError("certification requires a twin rollout callable")
    if n < 1:
        raise ValueError("n must be positive")
    certificates: list[Certificate] = []
    for cand, cst, mean, interval in shortlist:
        values = list(rollout(dict(cand)))
        if len(values) != n:
            raise ValueError(
                f"twin returned {len(values)} rollouts for {cand}; expected {n}")
        k_a = sum(1 for value in values if float(value) > tau)
        certificates.append(Certificate(
            action=dict(cand), cost=cst, predicted_risk=mean,
            predicted_risk_p95=interval[1], k_a=k_a, n=n))
    _holm(certificates, alpha, delta)

    accepted = [c for c in certificates if c.certified]
    if not accepted:
        return _abstain(scored, certificates, n=n, delta=delta, alpha=alpha,
                        m=len(certificates))

    chosen = min(accepted, key=lambda c: (c.cost, c.predicted_risk_p95,
                                          _action_key(c.action)))
    moved = any(chosen.action[name] != float(last[name]) for name in ACTUATORS)
    status = "RECOMMEND" if moved else "NO_ACTION_REQUIRED"
    action = dict(chosen.action) if moved else {}
    return Recommendation(status, action, chosen.predicted_risk,
                          chosen.predicted_risk_p95, chosen.p_upper, n, delta,
                          alpha, len(certificates), chosen.k_a,
                          0.0 if not moved else chosen.cost, scored.baseline,
                          scored.frontier, certificates)


def search(model, last: dict[str, float], tau: float = 0.30, k: int = 1,
           rows=None, *, rollout: Rollout | None = None,
           n: int = N_ROLLOUTS, alpha: float = ALPHA, delta: float = FWER,
           k_screen: int = SCREEN_K, margin: float = SCREEN_MARGIN
           ) -> Recommendation:
    """Screen on the model, certify on the twin, return the cheapest accepted.

    `rows` is the observational sample the model was fitted on. It is optional
    because `StructuralModel` does not carry it (and must not be changed to):
    without it the correlation-only baseline degenerates to no action. Pass the
    fit rows to get the AC-8 comparison.

    Deterministic when `rollout` is deterministic: the ensemble uses a fixed
    seed and all ties break on the action. The model never sees a plant outcome.
    """
    if rollout is None:
        raise ValueError(
            "search now requires a twin rollout: the model proposes, it cannot "
            "certify itself; see scripts/audit_certificate.py")
    scored = score_grid(model, last, rows)
    shortlist = screen(scored, tau, k_screen=k_screen, margin=margin)
    rec = certify(shortlist, scored, last, tau, rollout, n=n, alpha=alpha,
                  delta=delta)
    # The grid ranked on SCREEN_DRAWS. Report the chosen action at the draw
    # count the UI and docs quote, so `predicted_risk_p95` is comparable with
    # the published numbers. The certificate does not depend on this.
    action = rec.action or (shortlist[0][0] if shortlist else None)
    if action:
        mean, interval = ensemble(model, last, action, HORIZON,
                                  n=REPORT_DRAWS)
        rec = replace(rec, predicted_risk=float(mean),
                      predicted_risk_p95=float(interval[1]))
    return rec
