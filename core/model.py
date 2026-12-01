"""Learned structural model fitted on the *recovered* graph.

A VAR with the discovered sparsity pattern. Each equation contains its own
lag-1 state term (`ar`) plus the parents discovery recovered (`parents`,
`coef`). The self-lag is system state, not a causal edge: `parents` still
holds only `graph.edges`, so the graph, the SHD score and the UI are unchanged.
It exists because discovery drops the autocorrelation diagonal, and without it
a channel with no recovered parents would jump straight to its training mean.

`failure_risk` is not modelled: it is `sigmoid(risk_index)`, computed from the
predicted index. `resid` holds residual standard deviations.

`fit` also bootstraps the training rows (`coef_draws`): `n_draws` seeded
resamples, each refitted with the same recovered parents. The unit resampled is
a regression row, not a raw time row: each row already carries its own `t-1`
and parent-lag values, so the self-lag term survives the resample. An iid
resample of raw time rows would pair `y_t` with a `t-1` value from an unrelated
step and refit a near-zero `ar`. `ensemble` draws one of those coefficient
vectors per member, so its interval carries parameter uncertainty as well as
the one-step residual. A resample whose design is collinear is skipped and
counted in `dropped_draws`; more than 20% dropped is a fit failure, because the
draws would no longer describe the point estimate.

Outside the fitted range the linear coefficients are not trusted: `ensemble`
evaluates the action at the nearest fitted value and scales the per-step
residual so the horizon residual is inflated by the distance measured in
training-range widths. The point `rollout` still extrapolates linearly, so
callers that need an honest uncertainty statement must use `ensemble`.

shortcut: the AR term carries state, not a trend. Fitted on the stationary
discovery trace, filter_clog decays at its true 0.85 and the demo's fault ramp
is lost; fit on a fault-carrying trace when the demo regime matters. Upgrade
if AC-7 needs the ramp itself.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

DERIVED = "failure_risk"
TARGET = "risk_index"
# A constant training channel has no width to measure distance in; treat any
# other value as maximally unknown.
_EXTRAP_CAP = 10.0
BOOTSTRAP_DRAWS = 50
BOOTSTRAP_SEED = 0
_MAX_DROPPED = 0.20


class CollinearityError(ValueError):
    """A bootstrap resample cannot identify the fitted coefficients."""


@dataclass
class StructuralModel:
    parents: dict[str, list[tuple[str, int]]] = field(default_factory=dict)
    coef: dict[str, dict[str, float]] = field(default_factory=dict)
    resid: dict[str, float] = field(default_factory=dict)
    range: dict[str, tuple[float, float]] = field(default_factory=dict)
    ar: dict[str, float] = field(default_factory=dict)
    # var -> B coefficient vectors, each "const"/"ar"/"parent@lag" like `coef`
    coef_draws: dict[str, list[dict[str, float]]] = field(default_factory=dict)
    dropped_draws: int = 0


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _design(rows: list[dict[str, float]], var: str,
            ps: list[tuple[str, int]]) -> tuple[int, np.ndarray, np.ndarray]:
    """Response and design matrix for one equation, rows aligned by time."""
    start = max([1] + [lag for _, lag in ps])   # the AR term needs t-1
    # More observations than regressors plus two: a saturated fit would leave
    # residual 0 and report maximum confidence from minimum data.
    if len(rows) - start <= len(ps) + 2:
        raise ValueError(
            f"{var}: need more than {len(ps) + 2} rows after lag {start}, "
            f"got {len(rows) - start}")
    times = np.arange(start, len(rows))
    y = np.asarray([rows[t][var] for t in times], dtype=float)
    columns = [np.ones(len(y)),
               np.asarray([rows[t - 1][var] for t in times], dtype=float)]
    columns += [
        np.asarray([rows[t - lag][p] for t in times], dtype=float)
        for p, lag in ps
    ]
    return start, y, np.column_stack(columns)


def _solve(var: str, ps: list[tuple[str, int]], y: np.ndarray,
           design: np.ndarray) -> tuple[dict[str, float], float, float]:
    if np.linalg.matrix_rank(design) < design.shape[1]:
        raise CollinearityError(f"{var}: collinear parents {ps}")
    beta, *_ = np.linalg.lstsq(design, y, rcond=None)
    residual = y - design @ beta
    c = {"const": float(beta[0])}
    c.update({f"{p}@{lag}": float(b) for (p, lag), b in zip(ps, beta[2:])})
    # self-lag state term, not a graph edge (discovery drops the diagonal)
    return c, float(beta[1]), float(np.sqrt(np.mean(residual * residual)))


def fit(rows: list[dict[str, float]], graph, *,
        n_draws: int = BOOTSTRAP_DRAWS,
        seed: int = BOOTSTRAP_SEED) -> StructuralModel:
    """Regress each variable on its own lag-1 state plus its recovered parents.

    The point fit is `coef`/`ar`. `n_draws` seeded regression-row resamples are
    refitted and stored in `coef_draws`, giving `ensemble` a parameter
    distribution. `rollout` uses only the point fit, so it is unchanged.
    """
    if len(rows) < 3:
        raise ValueError("need at least 3 rows to fit")
    vars_in_rows = set(rows[0])
    modeled = sorted(
        {src for src, _, _ in graph.edges}
        | {dst for _, dst, _ in graph.edges}
        | {TARGET}
    )
    missing = [v for v in modeled if v not in vars_in_rows]
    if missing:
        raise ValueError(f"graph references variables not in rows: {missing}")

    parents: dict[str, list[tuple[str, int]]] = {v: [] for v in modeled}
    for src, dst, lag in graph.edges:
        if src not in vars_in_rows:
            raise ValueError(f"edge references variable not in rows: {src!r}")
        if src == dst:
            continue            # the self-lag is the `ar` term, not a second regressor
        parents[dst].append((src, int(lag)))
    # Deterministic order, and one column per (parent, lag).
    for var in parents:
        parents[var] = sorted(set(parents[var]), key=lambda pl: (pl[1], pl[0]))

    coef: dict[str, dict[str, float]] = {}
    resid: dict[str, float] = {}
    ar: dict[str, float] = {}
    designs = {var: _design(rows, var, ps) for var, ps in parents.items()}
    for var, ps in parents.items():
        c, a, r = _solve(var, ps, designs[var][1], designs[var][2])
        coef[var], ar[var], resid[var] = c, a, r

    rng = np.random.default_rng(seed)
    draws: dict[str, list[dict[str, float]]] = {v: [] for v in modeled}
    dropped = 0
    for _ in range(n_draws):
        draw: dict[str, dict[str, float]] = {}
        try:
            for var, ps in parents.items():
                start, y, design = designs[var]
                # Resample regression rows, not raw time rows: each row already
                # carries its own lagged design, so the AR term survives.
                pos = rng.integers(start, len(rows), len(rows) - start) - start
                c, a, _ = _solve(var, ps, y[pos], design[pos])
                draw[var] = {**c, "ar": a}
        except CollinearityError:
            dropped += 1
            continue
        for var in modeled:
            draws[var].append(draw[var])
    if n_draws and dropped > _MAX_DROPPED * n_draws:
        raise ValueError(
            f"bootstrap dropped {dropped}/{n_draws} resamples to collinearity "
            f"(> {_MAX_DROPPED:.0%}); the point fit is not identifiable")

    bounds = {v: (min(r[v] for r in rows), max(r[v] for r in rows)) for v in modeled}
    return StructuralModel(
        parents=parents, coef=coef, resid=resid, range=bounds, ar=ar,
        coef_draws=draws, dropped_draws=dropped)


def _order(m: StructuralModel) -> list[str]:
    """Parents before children, so lag-0 edges read this step's value."""
    ordered: list[str] = []
    seen: set[str] = set()

    def visit(var: str, stack: set[str]) -> None:
        if var in seen or var in stack:      # a lag-0 cycle cannot be ordered
            return
        stack.add(var)
        for parent, lag in m.parents.get(var, []):
            if lag <= 0:
                visit(parent, stack)
        seen.add(var)
        ordered.append(var)

    for var in m.parents:
        visit(var, set())
    return ordered


def _run(m: StructuralModel, last: dict[str, float], action: dict[str, float],
         steps: int, noise, history: list[dict[str, float]] | None = None,
         coefs: dict[str, dict[str, float]] | None = None
         ) -> list[dict[str, float]]:
    # A pin on the derived column would be overwritten by `sigmoid(risk_index)`,
    # and a pin on an unmodelled column has no equation to replace: both would
    # silently return something other than the requested do().
    if DERIVED in action:
        raise ValueError(f"do() cannot target the derived column {DERIVED!r}")
    extra = [var for var in action if var not in m.parents]
    if extra:
        raise ValueError(f"do() targets variables with no equation: {extra}")
    maxlag = max((lag for ps in m.parents.values() for _, lag in ps), default=0)
    hist = [dict(r) for r in history] if history is not None else [dict(last)]
    if history is not None and len(hist) < maxlag:
        raise ValueError(f"history needs the last {maxlag} rows, got {len(hist)}")
    order = _order(m)
    out: list[dict[str, float]] = []
    for _ in range(steps):
        cur: dict[str, float] = {}
        for var in order:
            if var in action:
                cur[var] = float(action[var])      # do(): pinned, no equation
                continue
            c = coefs[var] if coefs is not None else m.coef[var]
            z = c["const"] + c.get("ar", m.ar.get(var, 0.0)) * hist[-1][var]
            for parent, lag in m.parents[var]:
                if lag <= 0:
                    value = cur[parent] if parent in cur else hist[-1][parent]
                elif lag <= len(hist):
                    value = hist[-lag][parent]
                else:
                    continue    # step 1 without history: the row is unknown
                z += c[f"{parent}@{lag}"] * value
            if noise is not None:
                z += noise(var)
            cur[var] = z
        cur[DERIVED] = _sigmoid(cur[TARGET])
        hist.append(cur)
        out.append(cur)
    return out


def rollout(m: StructuralModel, last: dict[str, float],
            action: dict[str, float], steps: int,
            history: list[dict[str, float]] | None = None
            ) -> list[dict[str, float]]:
    """Roll the fitted model forward with `action` pinned for every step.

    `history` must be the real last rows, oldest first, ending at `last`. When
    it is omitted only `last` is assumed known, so a lag > 1 term is skipped on
    step 1 instead of reading `last` at the wrong lag.
    """
    return _run(m, last, action, steps, noise=None, history=history)


def _support(m: StructuralModel, action: dict[str, float]
             ) -> tuple[float, dict[str, float]]:
    """Extrapolation factor and the action evaluated at the fitted edge.

    `factor` is 1 inside the training range and grows with the distance beyond
    it, in units of the range width. A constant training channel has no width,
    so any other value is maximally unknown.
    """
    factor = 1.0
    clipped: dict[str, float] = {}
    for var, value in action.items():
        if var not in m.range:
            raise ValueError(f"no fitted range for {var!r}; refusing to extrapolate")
        lo, hi = m.range[var]
        value = float(value)
        clipped[var] = min(max(value, lo), hi)
        width = hi - lo
        if width <= 0.0:
            if value != lo:
                factor = max(factor, _EXTRAP_CAP)
            continue
        distance = max(0.0, value - hi, lo - value)
        factor = max(factor, 1.0 + distance / width)
    return factor, clipped


def ensemble(m: StructuralModel, last: dict[str, float], action: dict[str, float],
             steps: int, n: int = 200, seed: int = 0
             ) -> tuple[float, tuple[float, float]]:
    """Mean final failure risk and its 5-95% interval over `n` members.

    Each member uses one bootstrap coefficient vector from `coef_draws`
    (cycled) plus a residual draw, so the interval covers parameter and noise
    uncertainty. A model fitted without `coef_draws` samples only the residual.

    An out-of-range action is evaluated at the edge of the fitted range. The
    per-step residual is divided by sqrt(steps), so the residual accumulated at
    the horizon is `factor` times the in-range scale: the interval grows with
    distance instead of compounding that factor at every step and saturating
    to [0, 1].
    """
    factor, pinned = _support(m, action)
    rng = np.random.default_rng(seed)
    scale = factor / math.sqrt(steps)
    n_draw = min((len(v) for v in m.coef_draws.values()), default=0)
    finals = []
    for i in range(n):
        coefs = ({var: m.coef_draws[var][i % n_draw] for var in m.parents}
                 if n_draw else None)
        rows = _run(m, last, pinned, steps,
                    noise=lambda var: float(rng.normal(0.0, m.resid[var] * scale)),
                    coefs=coefs)
        finals.append(rows[-1][DERIVED])
    arr = np.asarray(finals, dtype=float)
    return float(arr.mean()), (float(np.percentile(arr, 5)),
                               float(np.percentile(arr, 95)))
