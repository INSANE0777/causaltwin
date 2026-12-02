"""Learned structural model fitted on the *recovered* graph.

Each equation is one of three forms, chosen per variable on a held-out tail of
the fit trace:

* ``none`` -- ``y_t = c + sum(beta * parent_{t-lag})``, the static fit;
* ``ar``   -- the same plus a lag-1 self term ``rho * y_{t-1}``;
* ``ecm``  -- an AR(1) around a local linear trend, ``y_t = rho*y_{t-1} +
  (1-rho)*(y_0 + drift*(h-1)) + drift + parents``.  The trend is estimated on
  the recent window by detrending the level, then the AR is fitted on the
  residual (a joint fit leaves trend and rho nearly collinear on a ramp).  It
  tracks a ramp instead of mean-reverting to the training mean, while its noise
  stays bounded like an AR(1) rather than accumulating like a random walk.

The AR term is kept only when it lowers the held-out one-step error by more
than 2%; on serially correlated regressors it otherwise absorbs their
explanatory power and attenuates their coefficients (Achen 2000; Keele & Kelly
2006).  The ECM is adopted only when it lowers the mean 120-step error at four
rolling origins by more than 2%, which is the horizon a decision actually
uses and which one tail cannot judge (a tail near a cap favours a flat AR).
A pure difference form was measured and rejected: it tracks the ramp but its
innovation accumulates as a random walk, which is 6x the plant's own saturated
band on a channel whose noise is a stationary AR around the ramp.

Interactions: for every equation, pairs of its parents are candidate columns
``parent_a * parent_b`` (each at its own lag), selected against the static fit
on a held-out tail.  A pair is kept only when it lowers the one-step error by
more than 10%: the true bilinear terms buy 17-97%, so a 2% bar admitted noise
columns on the linear equations.  Without them, a bilinear channel (the
valve's effect on flow depends on pump and clog) fits one average coefficient
across the whole window.  Pinning a factor in `do()` reads it at
the pinned value, so the interaction becomes a known coefficient times the
remaining free variable and the equation stays affine; `_run` evaluates the
product of known values, so no linearisation is needed.

`failure_risk` is not modelled: it is `sigmoid(risk_index)`, computed from the
predicted index. `resid` holds residual standard deviations.

`fit` bootstraps the training rows (`coef_draws`) with a moving-block resample:
blocks of ``BOOTSTRAP_BLOCK`` consecutive regression rows, drawn with circular
wrap, are concatenated back to the sample length.  A moving block preserves
the serial dependence inside a block, so the coefficient draws carry the
``(1 + 2*sum(rho_k))`` variance inflation that an iid row resample ignores.
The unit resampled is still a regression row, not a raw time row: each row
already carries its own `t-1` and parent-lag values, so the self-lag survives.
`ensemble` draws one of those coefficient vectors per member, so its interval
carries parameter uncertainty as well as the one-step residual.  A resample
whose design is collinear is skipped and counted in `dropped_draws`; more than
20% dropped is a fit failure, because the draws would no longer describe the
point estimate.

Outside the fitted range the linear coefficients are not trusted: `ensemble`
evaluates the action at the nearest fitted value and scales the per-step
residual so the horizon residual is inflated by the distance measured in
training-range widths. The point `rollout` still extrapolates linearly, so
callers that need an honest uncertainty statement must use `ensemble`.

shortcut: the ECM trend is the slope of the most recent ``_TREND_WINDOW``
rows, not of the whole trace, so it describes the regime being forecast
(0.00161 against the true 0.00166 on the deployed trace).  A regime change
older than that window is treated as current. Upgrade if the ramp slope must
be exact to 1%.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from itertools import combinations

import numpy as np

DERIVED = "failure_risk"
TARGET = "risk_index"
# A constant training channel has no width to measure distance in; treat any
# other value as maximally unknown.
_EXTRAP_CAP = 10.0
BOOTSTRAP_DRAWS = 50
BOOTSTRAP_SEED = 0
BOOTSTRAP_BLOCK = 12
_MAX_DROPPED = 0.20
# Fractional held-out improvement a term must buy before it is kept.
_AR_GAIN = 0.02
_INTERACTION_GAIN = 0.10
# Held-out horizon the trend/ECM form is judged on.
_ROLLOUT_HORIZON = 120
# The ECM trend and its AR are estimated on the recent window: a slope averaged
# over a flat pre-fault stretch under-predicts the ramp being forecast.
_TREND_WINDOW = 2 * _ROLLOUT_HORIZON
# A trend must move the 120-step forecast by this many residual sds to count.
_MIN_TREND_SHIFT = 2.0
# The tail of the fit trace used to choose forms and interactions.
_HOLDOUT = 0.20


class CollinearityError(ValueError):
    """A bootstrap resample cannot identify the fitted coefficients."""


@dataclass
class StructuralModel:
    parents: dict[str, list[tuple[str, int]]] = field(default_factory=dict)
    coef: dict[str, dict[str, float]] = field(default_factory=dict)
    resid: dict[str, float] = field(default_factory=dict)
    range: dict[str, tuple[float, float]] = field(default_factory=dict)
    ar: dict[str, float] = field(default_factory=dict)
    # "none" | "ar" | "ecm"; empty on a hand-built model means the AR fallback
    form: dict[str, str] = field(default_factory=dict)
    # ecm trend per step
    drift: dict[str, float] = field(default_factory=dict)
    # var -> [((parent_a, lag_a), (parent_b, lag_b)), ...]
    interactions: dict[str, list[tuple[tuple[str, int], tuple[str, int]]]] = \
        field(default_factory=dict)
    # var -> B coefficient vectors, each "const"/"ar"/"drift"/parent terms
    coef_draws: dict[str, list[dict[str, float]]] = field(default_factory=dict)
    dropped_draws: int = 0


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _key(parent: str, lag: int) -> str:
    return f"{parent}@{lag}"


def _pair_key(a: str, la: int, b: str, lb: int) -> str:
    return f"{_key(a, la)}*{_key(b, lb)}"


def _terms(rows: list[dict[str, float]], var: str,
           ps: list[tuple[str, int]],
           interactions: tuple[tuple[tuple[str, int], tuple[str, int]], ...] = ()
           ) -> tuple[int, np.ndarray, np.ndarray, list, list, list[str]]:
    """Shared column terms: start, times, response, lag-1 level, parents, pairs."""
    start = max([1] + [lag for _, lag in ps])   # every form may need t-1
    names = ["const"] + [_key(p, lag) for p, lag in ps]
    names += [_pair_key(a, la, b, lb) for (a, la), (b, lb) in interactions]
    # More observations than regressors (with the AR form's two extra columns
    # as the floor, as before): a saturated fit would leave residual 0 and
    # report maximum confidence from minimum data.
    need = max(len(ps) + 2, len(names) + 1)
    if len(rows) - start <= need:
        raise ValueError(
            f"{var}: need more than {need} rows after lag {start}, "
            f"got {len(rows) - start}")
    times = np.arange(start, len(rows))
    y = np.asarray([rows[t][var] for t in times], dtype=float)
    prev = np.asarray([rows[t - 1][var] for t in times], dtype=float)
    pcols = [np.asarray([rows[t - lag][p] for t in times], dtype=float)
             for p, lag in ps]
    icols = [np.asarray([rows[t - la][a] * rows[t - lb][b] for t in times],
                        dtype=float)
             for (a, la), (b, lb) in interactions]
    return start, times, y, prev, pcols, icols, names


def _design(rows: list[dict[str, float]], var: str,
            ps: list[tuple[str, int]], form: str = "ar",
            interactions: tuple[tuple[tuple[str, int], tuple[str, int]], ...] = ()
            ) -> tuple[int, np.ndarray, np.ndarray, list[str]]:
    """Response and design matrix for a static or AR equation."""
    _, times, y, prev, pcols, icols, names = _terms(
        rows, var, ps, interactions)
    columns = [np.ones(len(y))]
    if form == "ar":
        columns.append(prev)
        names = ["const", "ar"] + names[1:]
    columns += pcols + icols
    return int(times[0]), y, np.column_stack(columns), names


def _solve(var: str, y: np.ndarray, design: np.ndarray, names: list[str],
           *, form: str = "ar") -> tuple[dict[str, float], float]:
    """Least squares for a static or AR equation; full coefficient dict."""
    if np.linalg.matrix_rank(design) < design.shape[1]:
        raise CollinearityError(f"{var}: collinear parents")
    beta, *_ = np.linalg.lstsq(design, y, rcond=None)
    residual = y - design @ beta
    full = {name: float(b) for name, b in zip(names, beta)}
    if form != "ar":
        full["ar"] = 0.0
    return full, float(np.sqrt(np.mean(residual * residual)))


def _ecm_solve(var: str, times: np.ndarray, y: np.ndarray,
               prev: np.ndarray, pcols: list, icols: list, names: list[str],
               idx: np.ndarray | None = None) -> tuple[dict[str, float], float]:
    """Two-step ECM: detrend the level, then AR(1) on the residual.

    Fitted jointly, the level trend and the AR coefficient are nearly
    collinear on a ramp and the implied drift ``c_t/(1-rho)`` is unstable.
    Detrending first estimates the slope from the level alone, so a draw with
    rho near 1 does not blow the forecast up.
    """
    if idx is not None:
        times, y, prev = times[idx], y[idx], prev[idx]
        pcols = [c[idx] for c in pcols]
        icols = [c[idx] for c in icols]
    # Local trend: the most recent _TREND_WINDOW rows describe the regime the
    # rollout starts in, not the average over the whole identification trace.
    recent = times >= times.max() - _TREND_WINDOW + 1
    times, y, prev = times[recent], y[recent], prev[recent]
    pcols = [c[recent] for c in pcols]
    icols = [c[recent] for c in icols]
    tt = times.astype(float)
    trend = np.column_stack([np.ones(len(tt)), tt])
    ab, *_ = np.linalg.lstsq(trend, y, rcond=None)
    a, b = float(ab[0]), float(ab[1])
    u = y - (a + b * tt)
    u_prev = prev - (a + b * (tt - 1.0))
    design = np.column_stack([np.ones(len(u)), u_prev] + pcols + icols)
    if np.linalg.matrix_rank(design) < design.shape[1]:
        raise CollinearityError(f"{var}: collinear parents")
    beta, *_ = np.linalg.lstsq(design, u, rcond=None)
    full = {name: float(v) for name, v in zip(names, beta)}
    if full["ar"] >= 1.0:
        raise CollinearityError(f"{var}: ecm residual is explosive")
    full["drift"] = b
    residual = u - design @ beta
    return full, float(np.sqrt(np.mean(residual * residual)))


def _lagged(var: str, lag: int, cur: dict[str, float],
            hist: list[dict[str, float]]) -> float | None:
    if lag <= 0:
        return cur[var] if var in cur else hist[-1][var]
    return hist[-lag][var] if lag <= len(hist) else None


def _predict_var(var: str, t: int, rows: list[dict[str, float]],
                 full: dict[str, float], ps: list[tuple[str, int]],
                 interactions, y_prev: float) -> float:
    """One equation's level prediction at row `t` (parents read as realised)."""
    z = full["const"] + full.get("ar", 0.0) * y_prev
    for p, lag in ps:
        z += full[_key(p, lag)] * rows[t - lag][p]
    for (a, la), (b, lb) in interactions:
        z += full[_pair_key(a, la, b, lb)] * rows[t - la][a] * rows[t - lb][b]
    return z


def _one_step(rows: list[dict[str, float]], cut: int, var: str,
              ps: list[tuple[str, int]], form: str, interactions, full) -> float:
    """One-step RMSE over the held-out tail, every step predicted from truth."""
    errs = []
    for t in range(cut, len(rows)):
        if form == "ecm":
            # h=1 from an observed state: the AR deviation is zero by
            # construction, so the prediction is the observed level + drift.
            z = full["const"] + rows[t - 1][var] + full["drift"]
            for p, lag in ps:
                z += full[_key(p, lag)] * rows[t - lag][p]
            for (a, la), (b, lb) in interactions:
                z += full[_pair_key(a, la, b, lb)] * rows[t - la][a] * \
                    rows[t - lb][b]
        else:
            z = _predict_var(var, t, rows, full, ps, interactions,
                             rows[t - 1][var])
        errs.append(rows[t][var] - z)
    if not errs:
        raise ValueError(f"{var}: no held-out rows after {cut}")
    return float(np.sqrt(np.mean(np.asarray(errs) ** 2)))


def _holdout(rows: list[dict[str, float]], cut: int, var: str,
             ps: list[tuple[str, int]], form: str, interactions, full,
             horizon: int = 1) -> float:
    """RMSE of a fitted equation on the held-out tail, parents realised.

    `cut` is the first held-out row; the last training row is `cut - 1` and is
    the rollout's initial state.  For an ECM the trend is re-anchored at that
    state, exactly as `_run` does.
    """
    y0 = float(rows[cut - 1][var])
    prev = y0
    errs = []
    for h in range(1, horizon + 1):
        t = cut - 1 + h
        if t >= len(rows):
            break
        if form == "ecm":
            rho = full["ar"]
            b = full["drift"]
            # No range cap here: capping at the fit window's own maximum would
            # forbid the very ramp the backtest is meant to score.  `_run` caps
            # at the deployment fit's range; within-sample the truth exists.
            z = (full["const"] + rho * prev + (1.0 - rho) * (
                y0 + b * (h - 1)) + b)
            for p, lag in ps:
                z += full[_key(p, lag)] * rows[t - lag][p]
            for (a, la), (b2, lb) in interactions:
                z += full[_pair_key(a, la, b2, lb)] * rows[t - la][a] * \
                    rows[t - lb][b2]
        else:
            z = _predict_var(var, t, rows, full, ps, interactions, prev)
        errs.append(rows[t][var] - z)
        prev = z
    if not errs:
        raise ValueError(f"{var}: no held-out rows after {cut}")
    return float(np.sqrt(np.mean(np.asarray(errs) ** 2)))


def _check_trend(var: str, full: dict[str, float], resid: float) -> None:
    """A stationary channel fitted with a small slope would drift all horizon.

    This is a model-selection guard, not a bootstrap guard: once a channel has
    been chosen as trending, a draw with a weaker slope is honest parameter
    uncertainty and must stay in the distribution.
    """
    if abs(full.get("drift", 0.0)) * _ROLLOUT_HORIZON < (
            _MIN_TREND_SHIFT * resid):
        raise CollinearityError(f"{var}: ecm trend is not significant")


def _fit_form(rows: list[dict[str, float]], var: str,
              ps: list[tuple[str, int]], form: str, interactions) -> dict:
    if form == "ecm":
        _, times, y, prev, pcols, icols, base = _terms(
            rows, var, ps, interactions)
        names = ["const", "ar"] + base[1:]
        full, resid = _ecm_solve(var, times, y, prev, pcols, icols, names)
        _check_trend(var, full, resid)
        return full
    _, y, design, names = _design(rows, var, ps, form, interactions)
    full, _ = _solve(var, y, design, names, form=form)
    return full


def _rolling(rows: list[dict[str, float]], var: str,
             ps: list[tuple[str, int]], form: str, interactions) -> float:
    """Mean 120-step error at four rolling origins.

    One tail cannot tell a ramp-following equation from a flat one: if that
    tail happens to sit near the cap, the flat AR is closer.  Four origins put
    the comparison on the part of the trace where the trend is doing work.
    """
    errs = []
    for frac in (0.5, 0.6, 0.7, 0.8):
        cut = max(3, int(len(rows) * frac))
        if len(rows) - cut < 2:
            continue
        f = _fit_form(rows[:cut], var, ps, form, interactions)
        errs.append(_holdout(rows, cut, var, ps, form, interactions, f,
                             _ROLLOUT_HORIZON) ** 2)
    if not errs:
        raise ValueError(f"{var}: trace too short to backtest")
    return float(math.sqrt(sum(errs) / len(errs)))


def _select(rows: list[dict[str, float]], cut: int, var: str,
            ps: list[tuple[str, int]]) -> tuple[str, str, list]:
    """Choose the interaction surface, then the state form, on a holdout.

    Interactions are chosen against the static fit: they are a property of the
    parents' surface, not of the state term, and selecting them under one form
    and scoring the forms under another made the comparison apples-to-oranges.
    The same chosen columns are then used for all three forms, so the form
    comparison is like-for-like.
    """
    chosen: list = []
    pairs = list(combinations(ps, 2))
    full = _fit_form(rows[:cut], var, ps, "none", chosen)
    one = _one_step(rows, cut, var, ps, "none", chosen, full)
    while True:
        best = None
        for pair in pairs:
            if pair in chosen:
                continue
            cand = chosen + [pair]
            try:
                f = _fit_form(rows[:cut], var, ps, "none", cand)
                s = _one_step(rows, cut, var, ps, "none", cand, f)
            except (CollinearityError, ValueError):
                continue
            if s < one * (1.0 - _INTERACTION_GAIN) and (
                    best is None or s < best[0]):
                best = (s, pair)
        if best is None:
            break
        chosen.append(best[1])
        full = _fit_form(rows[:cut], var, ps, "none", chosen)
        one = best[0]

    scores: dict[str, tuple[float, float]] = {}
    for form in ("none", "ar", "ecm"):
        try:
            f = _fit_form(rows[:cut], var, ps, form, chosen)
            scores[form] = (_one_step(rows, cut, var, ps, form, chosen, f),
                            _rolling(rows, var, ps, form, chosen))
        except (CollinearityError, ValueError):
            continue

    if not scores:
        raise ValueError(f"{var}: no identifiable equation form")
    if "none" in scores:
        base = "none"
        if "ar" in scores and scores["ar"][0] < (1.0 - _AR_GAIN) * scores[
                "none"][0]:
            base = "ar"
    else:
        base = "ar" if "ar" in scores else "ecm"
    fallback = base
    if "ecm" in scores and base != "ecm" and scores["ecm"][1] < (
            1.0 - _AR_GAIN) * scores[base][1]:
        base = "ecm"
    return base, fallback, chosen


def _blocks(rng: np.random.Generator, n: int, block: int) -> np.ndarray:
    """Circular moving-block row indices, `n` of them."""
    starts = rng.integers(0, n, -(-n // block))
    return np.concatenate(
        [(s + np.arange(block)) % n for s in starts])[:n]


def fit(rows: list[dict[str, float]], graph, *,
        n_draws: int = BOOTSTRAP_DRAWS,
        seed: int = BOOTSTRAP_SEED) -> StructuralModel:
    """Regress each variable on its recovered parents and selected state term.

    The point fit is `coef`/`ar`. `n_draws` seeded moving-block resamples of
    the regression rows are refitted and stored in `coef_draws`, giving
    `ensemble` a parameter distribution. `rollout` uses only the point fit.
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

    cut = max(3, int(len(rows) * (1.0 - _HOLDOUT)))
    forms: dict[str, str] = {}
    fallbacks: dict[str, str] = {}
    interactions: dict[str, list] = {}
    for var, ps in parents.items():
        form, fallback, chosen = _select(rows, cut, var, ps)
        forms[var] = form
        fallbacks[var] = fallback
        interactions[var] = chosen

    coef: dict[str, dict[str, float]] = {}
    resid: dict[str, float] = {}
    ar: dict[str, float] = {}
    drift: dict[str, float] = {}
    designs = {}
    ecm = {}
    for var, ps in parents.items():
        form = forms[var]
        if form == "ecm":
            _, times, y, prev, pcols, icols, base = _terms(
                rows, var, ps, tuple(interactions[var]))
            names = ["const", "ar"] + base[1:]
            try:
                full, r = _ecm_solve(var, times, y, prev, pcols, icols, names)
                _check_trend(var, full, r)
                ecm[var] = (times, y, prev, pcols, icols, names)
            except CollinearityError:
                # The split passed on the fit window but not on the full trace:
                # fall back to the form the ECM had to beat.
                form = forms[var] = fallbacks[var]
        if form != "ecm":
            start, y, design, names = _design(
                rows, var, ps, form, tuple(interactions[var]))
            full, r = _solve(var, y, design, names, form=form)
            designs[var] = (start, y, design, names)
        ar[var] = full.pop("ar")
        if "drift" in full:
            drift[var] = full.pop("drift")
        coef[var], resid[var] = full, r

    rng = np.random.default_rng(seed)
    draws: dict[str, list[dict[str, float]]] = {v: [] for v in modeled}
    dropped = 0
    for _ in range(n_draws):
        draw: dict[str, dict[str, float]] = {}
        pos = _blocks(rng, len(rows), BOOTSTRAP_BLOCK)
        try:
            for var, ps in parents.items():
                # A moving block of regression rows, shared across equations so
                # one member's coefficients describe one resampled trajectory.
                if forms[var] == "ecm":
                    terms = ecm[var]
                    start = int(terms[0][0])
                    idx = pos[pos >= start] - start
                    full, _ = _ecm_solve(var, *terms, idx)
                else:
                    start, y, design, names = designs[var]
                    idx = pos[pos >= start] - start
                    full, _ = _solve(var, y[idx], design[idx], names,
                                     form=forms[var])
                draw[var] = full
        except CollinearityError:
            dropped += 1
            continue
        for var in modeled:
            draws[var].append(draw[var])
    if n_draws and dropped > _MAX_DROPPED * n_draws:
        raise ValueError(
            f"bootstrap dropped {dropped}/{n_draws} resamples to collinearity "
            f"(> {_MAX_DROPPED:.0%}); the point fit is not identifiable")

    bounds = {v: (min(r[v] for r in rows), max(r[v] for r in rows))
              for v in modeled}
    return StructuralModel(
        parents=parents, coef=coef, resid=resid, range=bounds, ar=ar,
        form=forms, drift=drift, interactions=interactions,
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
    # The ECM's trend line is anchored at the state the rollout starts from,
    # not at the fit window's time origin: a different trace has a different
    # absolute level.
    start_vals = {var: float(last[var]) for var in m.parents}
    out: list[dict[str, float]] = []
    for step in range(1, steps + 1):
        cur: dict[str, float] = {}
        for var in order:
            if var in action:
                cur[var] = float(action[var])      # do(): pinned, no equation
                continue
            c = coefs[var] if coefs is not None else m.coef[var]
            rho = c.get("ar", m.ar.get(var, 0.0))
            if m.form.get(var) == "ecm":
                b = c.get("drift", m.drift.get(var, 0.0))
                y0 = start_vals.get(var, hist[-1][var])
                # The trend stops at the edge of the observed range: a linear
                # ramp fitted below the cap would otherwise walk a clamped
                # channel past its physical limit and invert its effect.
                lo, hi = m.range.get(var, (None, None))
                if lo is not None:
                    trend_prev = min(max(y0 + b * (step - 1), lo), hi)
                    trend_now = min(max(y0 + b * step, lo), hi)
                else:
                    trend_prev, trend_now = (y0 + b * (step - 1),
                                             y0 + b * step)
                z = (c["const"] + rho * hist[-1][var]
                     + (1.0 - rho) * trend_prev + (trend_now - trend_prev))
            else:
                z = c["const"] + rho * hist[-1][var]
            for parent, lag in m.parents[var]:
                value = _lagged(parent, lag, cur, hist)
                if value is None:
                    continue    # step 1 without history: the row is unknown
                z += c[_key(parent, lag)] * value
            for (a, la), (b, lb) in m.interactions.get(var, ()):
                va = _lagged(a, la, cur, hist)
                vb = _lagged(b, lb, cur, hist)
                if va is None or vb is None:
                    continue    # same rule as an unknown parent row
                # Both factors are known here: a pinned factor is read at the
                # pin, so the term stays a known coefficient times a free
                # variable (or a constant).  It is never silently dropped.
                z += c[_pair_key(a, la, b, lb)] * va * vb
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

    An out-of-range action is evaluated at the edge of the fitted range and the
    per-step residual is multiplied by `factor`: uncertainty grows with
    distance instead of being capped at the training band.

    The per-step residual is the fitted one-step innovation, unscaled.
    `_run` accumulates it through each equation's own dynamics, so an AR(1)
    channel reaches the horizon variance ``s^2 (1 - rho^(2H)) / (1 - rho^2)``
    and a static channel carries one step's variance, not H times it.  The
    former ``factor/sqrt(steps)`` divided the horizon standard deviation by
    ``sqrt(steps)`` (about 11 at H=120), which made the noise component 7x too
    narrow and was wrong for every form.
    """
    factor, pinned = _support(m, action)
    rng = np.random.default_rng(seed)
    n_draw = min((len(v) for v in m.coef_draws.values()), default=0)
    finals = []
    for i in range(n):
        coefs = ({var: m.coef_draws[var][i % n_draw] for var in m.parents}
                 if n_draw else None)
        rows = _run(m, last, pinned, steps,
                    noise=lambda var: float(rng.normal(0.0, m.resid[var] * factor)),
                    coefs=coefs)
        finals.append(rows[-1][DERIVED])
    arr = np.asarray(finals, dtype=float)
    return float(arr.mean()), (float(np.percentile(arr, 5)),
                               float(np.percentile(arr, 95)))
