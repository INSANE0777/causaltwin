"""Learned structural model fitted on the *recovered* graph.

A VAR with the discovered sparsity pattern. Each equation contains its own
lag-1 state term (`ar`) plus the parents discovery recovered (`parents`,
`coef`). The self-lag is system state, not a causal edge: `parents` still
holds only `graph.edges`, so the graph, the SHD score and the UI are unchanged.
It exists because discovery drops the autocorrelation diagonal, and without it
a channel with no recovered parents would jump straight to its training mean.

`failure_risk` is not modelled: it is `sigmoid(risk_index)`, computed from the
predicted index. `resid` holds residual standard deviations; `fitted` keeps the
training residual variances they came from.

Outside the fitted range the linear coefficients are not trusted: `ensemble`
evaluates the action at the nearest fitted value and inflates every sampled
residual by the distance measured in training-range widths. The point
`rollout` still extrapolates linearly, so callers that need an honest
uncertainty statement must use `ensemble`.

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


@dataclass
class StructuralModel:
    parents: dict[str, list[tuple[str, int]]] = field(default_factory=dict)
    coef: dict[str, dict[str, float]] = field(default_factory=dict)
    resid: dict[str, float] = field(default_factory=dict)
    fitted: dict[str, float] = field(default_factory=dict)
    range: dict[str, tuple[float, float]] = field(default_factory=dict)
    ar: dict[str, float] = field(default_factory=dict)


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def fit(rows: list[dict[str, float]], graph) -> StructuralModel:
    """Regress each variable on its own lag-1 state plus its recovered parents."""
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
        parents[dst].append((src, int(lag)))
    # Deterministic order, and one column per (parent, lag).
    for var in parents:
        parents[var] = sorted(set(parents[var]), key=lambda pl: (pl[1], pl[0]))

    coef: dict[str, dict[str, float]] = {}
    resid: dict[str, float] = {}
    fitted: dict[str, float] = {}
    ar: dict[str, float] = {}
    for var, ps in parents.items():
        start = max([1] + [lag for _, lag in ps])   # the AR term needs t-1
        if start >= len(rows):
            raise ValueError(f"not enough rows to fit {var!r} at lag {start}")
        y = np.asarray([rows[t][var] for t in range(start, len(rows))], dtype=float)
        columns = [[rows[t - 1][var] for t in range(start, len(rows))]]
        columns += [
            [rows[t - lag][p] for t in range(start, len(rows))]
            for p, lag in ps
        ]
        design = np.column_stack([np.ones(len(y))] + columns)
        beta, *_ = np.linalg.lstsq(design, y, rcond=None)
        residual = y - design @ beta
        ar[var] = float(beta[1])
        c = {"const": float(beta[0])}
        c.update({f"{p}@{lag}": float(b) for (p, lag), b in zip(ps, beta[2:])})
        variance = float(np.mean(residual * residual))
        coef[var] = c
        fitted[var] = variance
        resid[var] = math.sqrt(variance)

    bounds = {v: (min(r[v] for r in rows), max(r[v] for r in rows)) for v in modeled}
    return StructuralModel(
        parents=parents, coef=coef, resid=resid, fitted=fitted, range=bounds,
        ar=ar)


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
         steps: int, noise) -> list[dict[str, float]]:
    maxlag = max((lag for ps in m.parents.values() for _, lag in ps), default=0)
    history = [dict(last) for _ in range(max(1, maxlag))]
    order = _order(m)
    out: list[dict[str, float]] = []
    for _ in range(steps):
        cur: dict[str, float] = {}
        for var in order:
            if var in action:
                cur[var] = float(action[var])      # do(): pinned, no equation
                continue
            c = m.coef[var]
            z = c["const"] + m.ar.get(var, 0.0) * history[-1][var]
            for parent, lag in m.parents[var]:
                if lag <= 0:
                    value = cur[parent] if parent in cur else history[-1][parent]
                else:
                    value = history[-lag][parent]
                z += c[f"{parent}@{lag}"] * value
            if noise is not None:
                z += noise(var)
            cur[var] = z
        for var, value in action.items():
            cur.setdefault(var, float(value))
        cur[DERIVED] = _sigmoid(cur[TARGET])
        history.append(cur)
        out.append(cur)
    return out


def rollout(m: StructuralModel, last: dict[str, float],
            action: dict[str, float], steps: int) -> list[dict[str, float]]:
    """Roll the fitted model forward with `action` pinned for every step."""
    return _run(m, last, action, steps, noise=None)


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
             steps: int, n: int = 25, seed: int = 0) -> tuple[float, tuple[float, float]]:
    """Mean final failure risk and its 5-95% interval over `n` residual draws.

    An out-of-range action is evaluated at the edge of the fitted range, with
    all residuals scaled by the extrapolation distance, so the interval grows
    instead of the model predicting confidently outside its data.
    """
    factor, pinned = _support(m, action)
    rng = np.random.default_rng(seed)
    finals = []
    for _ in range(n):
        rows = _run(m, last, pinned, steps,
                    noise=lambda var: float(rng.normal(0.0, m.resid[var] * factor)))
        finals.append(rows[-1][DERIVED])
    arr = np.asarray(finals, dtype=float)
    return float(arr.mean()), (float(np.percentile(arr, 5)),
                               float(np.percentile(arr, 95)))
