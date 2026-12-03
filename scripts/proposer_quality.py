r"""Does proposer quality, not certificate tightness, set decision cost?

One certificate, one twin, one demo state. Only the graph handed to
``core.model.fit`` changes, so every difference in the chosen action is a
difference in what the proposer could generate, not in what the certificate
could prove.

Variants, all fitted with the same estimator on the same seed's sweep trace:

* ``full``          -- the recovered PCMCI+ graph (the deployed proposer);
* ``edge-drop r``   -- remove ``r`` percent of the recovered directed edges at
  random, five draws per ``r`` in 10..80;
* ``shuffled-lag``  -- keep every edge, redraw its lag uniformly from {1, 2},
  five draws;
* ``no-graph``      -- regress every observed variable on every other at lags
  1 and 2 (264 edges), the unrestricted case.

For each point (variant x fit seed) we run the product's screen and certify
path exactly: ``core.optimize.search`` with ``n = 311``, ``CERT_SEED = 0``,
``tau = 0.30``, and a rollout built like
``app/precompute.py::twin_rollouts`` (the callable
``app/api.py::_search_recommendation`` passes to ``search``).  The twin draw
list for an action is identical across points because it depends only on the
cached seed-7 plant and the action; the table is built once.  The same is true
of the 2,000-rollout validation block, which uses seeds
10,000,000..10,001,999 for every action and is disjoint from the certificate's
seeds 0..310.  Sharing the block across points makes the comparison paired
rather than adding validation noise; it does not reduce the 2,000 draws behind
any one point.

Metrics per point:

* ``delta_true``  -- mean final risk at valve 65 minus mean final risk at hold,
  on the 2,000-rollout validation block;
* ``delta_pred``  -- the fitted model's ensemble mean at valve 65 minus its
  ensemble mean at hold (``REPORT_DRAWS = 200``, seed 0);
* ``delta_error`` -- ``abs(delta_pred - delta_true)``; the proposer-quality
  axis;
* chosen action, cost, ``status``, ``certified``, ``p_upper``, and the
  validation ``p_a`` of the chosen action.  A certificate is **false** when
  ``certified`` and ``p_a > alpha``.

A point with ``status == "ABSTAIN"`` has cost ``None`` in the JSON (``inf`` on
the cost curve); the abstention-rate curve reports it separately.  A fit or
search failure is recorded as ``ERROR`` and never silently dropped.  A
non-finite ensemble forecast is recorded as an ``ABSTAIN`` with
``nonfinite = true``; it is counted as an abstention and excluded from the
error axis.

One bookkeeping addition: if edge loss removes an actuator from the fitted
variable set, a self-loop ``(actuator, actuator, 1)`` is added before ``fit``.
``fit`` ignores self-loops in the equations; the loop only keeps the lever in
``model.range`` so the optimiser can search it.  Without it ``_grid`` raises
instead of abstaining, which would measure an API guard, not the proposer.

Run:
    .\.venv\Scripts\python.exe scripts\proposer_quality.py --workers 8
    .\.venv\Scripts\python.exe scripts\proposer_quality.py --seeds 21-30 --validation 2000
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import random
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.discover import GraphResult, run, score                  # noqa: E402
from core.model import ensemble, fit                               # noqa: E402
from core.optimize import (                                        # noqa: E402
    ACTUATORS, ALPHA, FWER, HORIZON, N_ROLLOUTS, REPORT_DRAWS,
    _axis, search)
from sim.plant import (                                            # noqa: E402
    DISPLAY_ONLY, HIDDEN, OBSERVED, GT_EDGES, simulate)

TAU = 0.30
FAULT_RATE = 0.0016

STATE_SEED = 7
STATE_STEPS = 300
FIT_STEPS = 600
DISCOVERY_STEPS = 3000
CERT_SEED = 0
VALID_BASE = 10_000_000
VALID_N = 2000
EDGE_R = (10, 20, 30, 40, 50, 60, 70, 80)
EDGE_DRAWS = 5
SHUFFLE_DRAWS = 5
GRAPH_SEED = 0
# Error bins for the curve tables: 0.05 wide, last bin open-ended.
BIN_EDGES = tuple(i * 0.05 for i in range(0, 10))   # 0.00 .. 0.45

FAMILY_COLOR = {
    "full": "#d9a441",
    "edge-drop": "#6f9fb5",
    "shuffled-lag": "#c9875f",
    "no-graph": "#8fb59a",
}
FAMILY_LABEL = {
    "full": "full recovered graph",
    "edge-drop": "edge-drop",
    "shuffled-lag": "shuffled-lag",
    "no-graph": "no graph",
}


def _key(action: dict[str, float]) -> tuple:
    return tuple(sorted((str(k), float(v)) for k, v in action.items()))


def _last(row: dict[str, float]) -> dict[str, float]:
    """Observed channels only, the same invariant as ``app.api._build``."""
    return {name: float(row[name]) for name in OBSERVED
            if name not in HIDDEN and name not in DISPLAY_ONLY}


def _rollouts(plant, action: dict[str, float], n: int,
              base: int) -> list[float]:
    """`n` iid clones, the exact structure of `app/api.py::_twin_rollouts`."""
    values: list[float] = []
    for i in range(n):
        clone = copy.deepcopy(plant)
        clone.rng = random.Random(base + i)
        rows = clone.run(HORIZON, action=action, fault={"clog": FAULT_RATE})
        values.append(float(rows[-1]["failure_risk"]))
    return values


def _grid_actions(last: dict[str, float]) -> list[dict[str, float]]:
    """Every k=1 action on the optimiser's grid, including the hold point."""
    base = {name: float(last[name]) for name in ACTUATORS}
    out = [dict(base)]
    for name in ACTUATORS:
        for value in _axis(name, base[name]):
            if value == base[name]:
                continue
            action = dict(base)
            action[name] = float(value)
            out.append(action)
    return out


def _recovered() -> GraphResult:
    _, rows, _ = simulate(DISCOVERY_STEPS, fault_rate=0.0, drift=False,
                          excite=True)
    return score(run(rows, "pcmci"), GT_EDGES)


def _keep_alive(edges: list[tuple[str, str, int]]) -> list[tuple[str, str, int]]:
    """Add a self-loop only for an actuator no remaining edge mentions."""
    present = {name for src, dst, _ in edges for name in (src, dst)}
    return list(edges) + [(name, name, 1) for name in ACTUATORS
                          if name not in present]


def _variant(vid: str, family: str, edges: list[tuple[str, str, int]],
             *, r: int | None = None, draw: int = 0,
             variables: list[str]) -> dict:
    scored = score(GraphResult(edges=list(edges), variables=variables),
                   GT_EDGES)
    return {
        "id": vid,
        "family": family,
        "r": r,
        "draw": draw,
        "edges": [tuple(edge) for edge in edges],
        "fit_edges": _keep_alive(edges),
        "n_edges": len(edges),
        "edge_recall": float(scored.recall),
        "edge_precision": float(scored.precision),
        "edge_f1": float(scored.f1),
    }


def _variants(base: GraphResult) -> list[dict]:
    """The full graph, the degradation ladder, and the unrestricted case."""
    variables = list(base.variables)
    edges = list(base.edges)
    out = [_variant("full", "full", edges, variables=variables)]
    for r in EDGE_R:
        keep = len(edges) - int(round(len(edges) * r / 100.0))
        for draw in range(EDGE_DRAWS):
            rng = random.Random(GRAPH_SEED + 1000 * r + draw)
            kept = sorted(rng.sample(range(len(edges)), keep))
            dropped = [edges[i] for i in kept]
            out.append(_variant(f"drop{r}-d{draw}", "edge-drop", dropped,
                                r=r, draw=draw, variables=variables))
    for draw in range(SHUFFLE_DRAWS):
        rng = random.Random(GRAPH_SEED + 500_000 + draw)
        shuffled = [(src, dst, rng.choice((1, 2)))
                    for src, dst, _ in edges]
        out.append(_variant(f"shuffle-d{draw}", "shuffled-lag", shuffled,
                            draw=draw, variables=variables))
    full = [(src, dst, lag) for src in variables for dst in variables
            if src != dst for lag in (1, 2)]
    out.append(_variant("nograph", "no-graph", full,
                        variables=variables))
    return out


# Worker state: the twin and validation draw lists are identical for every
# point, so they are built once and copied to each process.
_TWIN: dict[tuple, list[float]] = {}
_VALID: dict[tuple, list[float]] = {}
_LAST: dict[str, float] = {}
_A65: dict[str, float] = {}
_HOLD: dict[str, float] = {}
_VARIANTS: list[dict] = []
_DELTA_TRUE = 0.0


def _init(twin, valid, last, a65, hold, variants, delta_true) -> None:
    global _TWIN, _VALID, _LAST, _A65, _HOLD, _VARIANTS, _DELTA_TRUE
    _TWIN, _VALID, _LAST, _A65, _HOLD, _VARIANTS = (
        twin, valid, last, a65, hold, variants)
    _DELTA_TRUE = float(delta_true)


def _point(job: tuple[int, int]) -> dict:
    """One variant fitted on one trace, then the product's search."""
    index, seed = job
    variant = _VARIANTS[index]
    started = time.perf_counter()
    try:
        _, fit_rows, _ = simulate(FIT_STEPS, fault_rate=FAULT_RATE,
                                  drift=True, sweep=True, seed=seed)
        t_fit = time.perf_counter()
        model = fit(fit_rows, GraphResult(edges=variant["fit_edges"]))
        fit_s = time.perf_counter() - t_fit

        t_search = time.perf_counter()
        rec = search(model, _LAST, tau=TAU, rows=fit_rows,
                     rollout=lambda action: _TWIN[_key(action)])
        search_s = time.perf_counter() - t_search

        mean65, ci65 = ensemble(model, _LAST, _A65, HORIZON,
                                n=REPORT_DRAWS, seed=0)
        mean_hold, ci_hold = ensemble(model, _LAST, _HOLD, HORIZON,
                                      n=REPORT_DRAWS, seed=0)
        finite = all(math.isfinite(float(value))
                     for value in (mean65, mean_hold, ci65[1], ci_hold[1]))
        if finite:
            delta_pred = float(mean65) - float(mean_hold)
            delta_error = abs(delta_pred - _DELTA_TRUE)
            p95_65 = float(ci65[1])
            p95_hold = float(ci_hold[1])
        else:
            # An unrestricted model can draw a near-collinear bootstrap vector
            # that overflows the 120-step rollout.  The product then screens
            # nothing and abstains; record that as a non-finite proposal, not
            # as a quality measurement on the error axis.
            delta_pred = None
            delta_error = None
            p95_65 = None
            p95_hold = None

        if rec.status == "RECOMMEND":
            chosen = dict(rec.action)
            cost = float(rec.cost)
        elif rec.status == "NO_ACTION_REQUIRED":
            chosen = dict(_HOLD)
            cost = 0.0
        else:
            chosen = None
            cost = None

        validation_pa = None
        validation_mean = None
        false_certificate = False
        if chosen is not None:
            values = _VALID[_key(chosen)]
            validation_pa = sum(1 for value in values
                                if float(value) > TAU) / len(values)
            validation_mean = statistics.fmean(values)
            false_certificate = bool(rec.certified
                                     and validation_pa > ALPHA)

        return {
            "variant": variant["id"],
            "family": variant["family"],
            "r": variant["r"],
            "draw": variant["draw"],
            "seed": seed,
            "n_edges": variant["n_edges"],
            "edge_recall": variant["edge_recall"],
            "edge_precision": variant["edge_precision"],
            "edge_f1": variant["edge_f1"],
            "delta_true": _DELTA_TRUE,
            "delta_pred": delta_pred,
            "delta_error": delta_error,
            "delta_signed": (None if delta_pred is None
                             else delta_pred - _DELTA_TRUE),
            "p95_65": p95_65,
            "p95_hold": p95_hold,
            "nonfinite": not finite,
            "status": rec.status,
            "action": None if chosen is None else {
                name: float(value) for name, value in chosen.items()},
            "cost": cost,
            "certified": bool(rec.certified),
            "p_upper": None if rec.p_upper is None else float(rec.p_upper),
            "m": int(rec.m),
            "k_a": None if rec.k_a is None else int(rec.k_a),
            "validation_pa": validation_pa,
            "validation_mean": validation_mean,
            "false_certificate": false_certificate,
            "fit_seconds": float(fit_s),
            "search_seconds": float(search_s),
            "total_seconds": float(time.perf_counter() - started),
        }
    except Exception as exc:                        # noqa: BLE001 - report it
        return {
            "variant": variant["id"],
            "family": variant["family"],
            "r": variant["r"],
            "draw": variant["draw"],
            "seed": seed,
            "n_edges": variant["n_edges"],
            "edge_recall": variant["edge_recall"],
            "edge_precision": variant["edge_precision"],
            "edge_f1": variant["edge_f1"],
            "status": "ERROR",
            "error": f"{type(exc).__name__}: {exc}",
            "total_seconds": float(time.perf_counter() - started),
        }


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _fmt(value: float | None, digits: int = 3) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def _fmt_cost(value: float | None) -> str:
    if value is None:
        return "—"
    if abs(value - round(value)) > 1e-9:
        return f"{value:.1f}"
    return f"{value:.0f}"


def _groups(rows: list[dict]) -> list[tuple[str, list[dict]]]:
    """The rows grouped in the order a reader wants the ladder."""
    out: list[tuple[str, list[dict]]] = []
    out.append(("full", [r for r in rows if r["family"] == "full"]))
    for r in EDGE_R:
        out.append((f"edge-drop {r}%",
                    [row for row in rows
                     if row["family"] == "edge-drop" and row["r"] == r]))
    out.append(("shuffled-lag",
                [row for row in rows if row["family"] == "shuffled-lag"]))
    out.append(("no-graph", [row for row in rows if row["family"] == "no-graph"]))
    return out


def _group_stats(rows: list[dict]) -> dict:
    ok = [r for r in rows if r["status"] != "ERROR"]
    certified = [r for r in ok if r["certified"]]
    costs = [float(r["cost"]) for r in certified if r["cost"] is not None]
    errors = [float(r["delta_error"]) for r in ok
              if r.get("delta_error") is not None]
    p95s = [float(r["p95_65"]) for r in ok if r.get("p95_65") is not None]
    pa = [float(r["validation_pa"]) for r in certified
          if r.get("validation_pa") is not None]
    return {
        "points": len(rows),
        "ok": len(ok),
        "errors": len(rows) - len(ok),
        "graphs": len({r["variant"] for r in rows}),
        "median_error": _median(errors),
        "q1_error": _percentile(errors, 0.25),
        "q3_error": _percentile(errors, 0.75),
        "median_recall": _median([float(r["edge_recall"]) for r in rows]),
        "median_p95": _median(p95s),
        "certified": len(certified),
        "abstain": sum(1 for r in ok if r["status"] == "ABSTAIN"),
        "false": sum(1 for r in certified if r["false_certificate"]),
        "nonfinite": sum(1 for r in ok if r.get("nonfinite")),
        "median_cost": _median(costs),
        "q1_cost": _percentile(costs, 0.25),
        "q3_cost": _percentile(costs, 0.75),
        "median_pa": _median(pa),
        "median_p_upper": _median(
            [float(r["p_upper"]) for r in certified
             if r.get("p_upper") is not None]),
    }


def _print_summary(rows: list[dict], validation_n: int) -> None:
    print("\n## Summary by proposer\n")
    print("| proposer | graphs | points | median Δrisk error | IQR | median edge "
          "recall | median p95@65 | median cost | certified | abstain | false | "
          "non-finite |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for label, group in _groups(rows):
        s = _group_stats(group)
        print(f"| {label} | {s['graphs']} | {s['points']} | "
              f"{_fmt(s['median_error'])} | "
              f"{_fmt(s['q1_error'])}–{_fmt(s['q3_error'])} | "
              f"{_fmt(s['median_recall'])} | {_fmt(s['median_p95'])} | "
              f"{_fmt_cost(s['median_cost'])} | {s['certified']}/{s['ok']} | "
              f"{s['abstain']}/{s['ok']} | {s['false']} | {s['nonfinite']} |")
    print("\nCost is the median over certified points; abstentions are excluded "
          "from that median and counted in their own column.  `false` is a "
          f"certified action whose {validation_n:,}-draw validation "
          "`p_a > alpha`.  `non-finite` is a point whose ensemble forecast was "
          "not finite; the product abstained and the point is excluded from the "
          "error axis.\n")


def _bin_of(error: float) -> int:
    for i in range(len(BIN_EDGES) - 1):
        if BIN_EDGES[i] <= error < BIN_EDGES[i + 1]:
            return i
    return len(BIN_EDGES) - 1


def _bin_label(i: int) -> str:
    if i == len(BIN_EDGES) - 1:
        return f"≥ {BIN_EDGES[-1]:.2f}"
    return f"{BIN_EDGES[i]:.2f}–{BIN_EDGES[i + 1]:.2f}"


def _bins(rows: list[dict]) -> list[dict]:
    out = []
    for i in range(len(BIN_EDGES)):
        group = [r for r in rows
                 if r["status"] != "ERROR"
                 and r.get("delta_error") is not None
                 and _bin_of(float(r["delta_error"])) == i]
        if not group:
            continue
        certified = [r for r in group if r["certified"]]
        costs = [float(r["cost"]) for r in certified
                 if r["cost"] is not None]
        # Top-code abstention above the most expensive grid action (valve 100,
        # Rs 45): the curve's right end is "no decision", not a missing value.
        censored = [float(r["cost"]) if r["status"] != "ABSTAIN" else 50.0
                    for r in group if r["cost"] is not None
                    or r["status"] == "ABSTAIN"]
        out.append({
            "bin": i,
            "label": _bin_label(i),
            "n": len(group),
            "median_cost": _median(costs),
            "median_censored": _median(censored),
            "q1_cost": _percentile(costs, 0.25),
            "q3_cost": _percentile(costs, 0.75),
            "cost10": sum(1 for r in certified if r["cost"] == 10.0),
            "certified": len(certified),
            "abstain": sum(1 for r in group if r["status"] == "ABSTAIN"),
            "false": sum(1 for r in certified if r["false_certificate"]),
            "median_p95": _median(
                [float(r["p95_65"]) for r in group
                 if r.get("p95_65") is not None]),
        })
    return out


def _fmt_censored(value: float | None) -> str:
    if value is None:
        return "—"
    return "∞" if value >= 50.0 else _fmt_cost(value)


def _print_bins(rows: list[dict]) -> None:
    print("## The three curves, binned by proposer quality\n")
    print("`median cost` is over certified points; `median cost (∞)` treats an "
          "abstention as more expensive than valve 100 (Rs 45) and is the "
          "cost-curve statistic.  `cost=10` is the number of points that "
          "landed the cheapest certified action, valve 65.\n")
    print("| Δrisk error at valve 65 | n | median cost | median cost (∞) | "
          "cost IQR | cost=10 | certified | abstain | false cert | "
          "median p95@65 |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for b in _bins(rows):
        print(f"| {b['label']} | {b['n']} | {_fmt_cost(b['median_cost'])} | "
              f"{_fmt_censored(b['median_censored'])} | "
              f"{_fmt_cost(b['q1_cost'])}–{_fmt_cost(b['q3_cost'])} | "
              f"{b['cost10']}/{b['n']} | {b['certified']}/{b['n']} | "
              f"{b['abstain']}/{b['n']} | {b['false']} | "
              f"{_fmt(b['median_p95'])} |")
    print()


def _print_matrix(rows: list[dict], variants: list[dict]) -> None:
    seeds = sorted({r["seed"] for r in rows})
    index = {(r["variant"], r["seed"]): r for r in rows}
    print("## Every point, every seed\n")
    print("Cells are the chosen action's cost in rupees; `A` is abstention, "
          "`x` is a fit/search error.  Rows are graph draws, columns fit "
          "seeds.\n")
    for family, title in (("full", "Full recovered graph"),
                          ("no-graph", "No graph")):
        print(f"### {title}\n")
        print("| graph | " + " | ".join(str(s) for s in seeds) + " |")
        print("|---" * (len(seeds) + 1) + "|")
        for v in [v for v in variants if v["family"] == family]:
            cells = []
            for seed in seeds:
                r = index.get((v["id"], seed))
                if r is None or r["status"] == "ERROR":
                    cells.append("x")
                elif r["status"] == "ABSTAIN":
                    cells.append("A")
                else:
                    cells.append(_fmt_cost(r["cost"]))
            print(f"| {v['id']} | " + " | ".join(cells) + " |")
        print()
    for family, title in (("edge-drop", "Edge-drop"),
                          ("shuffled-lag", "Shuffled-lag")):
        print(f"### {title}\n")
        print("| graph | " + " | ".join(str(s) for s in seeds) + " |")
        print("|---" * (len(seeds) + 1) + "|")
        for v in [v for v in variants if v["family"] == family]:
            cells = []
            for seed in seeds:
                r = index.get((v["id"], seed))
                if r is None or r["status"] == "ERROR":
                    cells.append("x")
                elif r["status"] == "ABSTAIN":
                    cells.append("A")
                else:
                    cells.append(_fmt_cost(r["cost"]))
            print(f"| {v['id']} | " + " | ".join(cells) + " |")
        print()


def _print_false(rows: list[dict], validation_n: int) -> None:
    false = [r for r in rows if r.get("false_certificate")]
    certified = [r for r in rows if r["certified"]]
    print("## False certificates\n")
    if not false:
        print(f"None.  {len(certified)} certified actions were checked against "
              f"a fresh {validation_n:,}-draw validation block; every "
              f"validation exceedance is at or below alpha = {ALPHA:.2f}.\n")
        return
    print(f"{len(false)} of {len(certified)} certified actions have a "
          f"validation exceedance above alpha = {ALPHA:.2f}:\n")
    print("| variant | seed | action | cost | p_upper | validation p_a |")
    print("|---|---|---|---|---|---|")
    for r in false:
        action = ", ".join(f"{k}={v:.0f}" for k, v in sorted(r["action"].items()))
        print(f"| {r['variant']} | {r['seed']} | {action} | "
              f"{_fmt_cost(r['cost'])} | {_fmt(r['p_upper'])} | "
              f"{_fmt(r['validation_pa'])} |")
    print()


# ---------------------------------------------------------------------------
# SVG: three panels, dependency-free.


def _sx(value: float, lo: float, hi: float, left: float, width: float) -> float:
    return left + (value - lo) / (hi - lo) * width


def _sy(value: float, lo: float, hi: float, top: float, height: float) -> float:
    return top + height - (value - lo) / (hi - lo) * height


def _panel(svg: list[str], *, left: float, top: float, width: float,
           height: float, x0: float, x1: float, y0: float, y1: float,
           xlabel: str, ylabel: str, yticks: list[tuple[float, str]]) -> None:
    svg.append(f'<rect x="{left}" y="{top}" width="{width}" height="{height}" '
               'fill="none" stroke="#4a4f4b"/>')
    for value, label in yticks:
        y = _sy(value, y0, y1, top, height)
        svg.append(f'<line x1="{left}" y1="{y:.2f}" x2="{left + width}" '
                   f'y2="{y:.2f}" stroke="#2b302d"/>')
        svg.append(f'<text x="{left - 8}" y="{y + 4:.2f}" fill="#98a09a" '
                   f'font-size="11" text-anchor="end">{escape(label)}</text>')
    for i in range(6):
        value = x0 + (x1 - x0) * i / 5.0
        x = _sx(value, x0, x1, left, width)
        svg.append(f'<line x1="{x:.2f}" y1="{top + height}" x2="{x:.2f}" '
                   f'y2="{top + height + 5}" stroke="#4a4f4b"/>')
        svg.append(f'<text x="{x:.2f}" y="{top + height + 17:.2f}" '
                   f'fill="#98a09a" font-size="10" text-anchor="middle">'
                   f'{value:.2f}</text>')
    svg.append(f'<text x="{left + width / 2}" y="{top + height + 42}" '
               f'fill="#ece7db" font-size="12" text-anchor="middle">'
               f'{escape(xlabel)}</text>')
    svg.append(f'<text x="{left - 52}" y="{top + height / 2}" '
               f'fill="#ece7db" font-size="12" text-anchor="middle" '
               f'transform="rotate(-90 {left - 52} {top + height / 2})">'
               f'{escape(ylabel)}</text>')


def _render_svg(rows: list[dict], path: Path) -> None:
    ok = [r for r in rows if r["status"] != "ERROR"
          and r.get("delta_error") is not None]
    max_error = max([float(r["delta_error"]) for r in ok] + [0.45])
    x1 = max(0.5, max_error * 1.06)
    width, height = 1120, 1080
    svg: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
        f'height="{height}" viewBox="0 0 {width} {height}" '
        'font-family="ui-monospace, Consolas, monospace">',
        '<rect width="100%" height="100%" fill="#0f1211"/>',
        '<text x="56" y="34" fill="#ece7db" font-size="18">'
        'Proposer quality and the price of a certificate</text>',
        '<text x="56" y="56" fill="#98a09a" font-size="12">'
        'fixed twin, fixed certificate, fixed demo state; only the graph '
        'changes</text>',
    ]
    left, top, plot_w, plot_h = 90, 86, width - 140, 390
    yticks = [(0, "0"), (10, "10"), (20, "20"), (30, "30"), (40, "40"),
              (50, "∞")]
    _panel(svg, left=left, top=top, width=plot_w, height=plot_h, x0=0.0,
           x1=x1, y0=0.0, y1=50.0,
           xlabel="proposer Δrisk error at valve 65  "
                  "(|predicted − plant|)",
           ylabel="cost of certified action (₹)",
           yticks=yticks)

    # Family points.
    for r in ok:
        x = _sx(float(r["delta_error"]), 0.0, x1, left, plot_w)
        if r["status"] == "ABSTAIN":
            y = _sy(50.0, 0.0, 50.0, top, plot_h)
            svg.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" '
                       f'fill="none" stroke="{FAMILY_COLOR[r["family"]]}" '
                       'stroke-width="1.3" opacity="0.85"/>')
        else:
            y = _sy(float(r["cost"]), 0.0, 50.0, top, plot_h)
            svg.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" '
                       f'fill="{FAMILY_COLOR[r["family"]]}" '
                       'opacity="0.72"/>')

    # Binned median, abstain counted at the top of the scale.
    line = []
    for b in _bins(rows):
        group = [r for r in ok if _bin_of(float(r["delta_error"])) == b["bin"]]
        if len(group) < 3:
            continue
        values = [float(r["cost"]) if r["status"] != "ABSTAIN" else 50.0
                  for r in group]
        x = _sx((BIN_EDGES[b["bin"]] + min(BIN_EDGES[b["bin"] + 1]
                                           if b["bin"] + 1 < len(BIN_EDGES)
                                           else x1, x1)) / 2.0,
                0.0, x1, left, plot_w)
        y = _sy(float(statistics.median(values)), 0.0, 50.0, top, plot_h)
        line.append((x, y))
    if len(line) > 1:
        points = " ".join(f"{x:.2f},{y:.2f}" for x, y in line)
        svg.append(f'<polyline points="{points}" fill="none" '
                   'stroke="#ece7db" stroke-width="2" opacity="0.9"/>')

    # Legend.
    lx = left + plot_w - 190
    for i, family in enumerate(("full", "edge-drop", "shuffled-lag",
                                "no-graph")):
        y = top + 18 + i * 17
        svg.append(f'<rect x="{lx}" y="{y - 9}" width="10" height="10" '
                   f'fill="{FAMILY_COLOR[family]}"/>')
        svg.append(f'<text x="{lx + 16}" y="{y}" fill="#ece7db" '
                   f'font-size="11">{escape(FAMILY_LABEL[family])}</text>')
    svg.append(f'<text x="{lx + 16}" y="{top + 18 + 4 * 17}" fill="#98a09a" '
               f'font-size="11">open = abstain (∞)</text>')

    # Lower panels: certification and abstention rates over the same bins.
    bins = _bins(rows)
    lower_top, lower_h = 580, 330
    panel_w = (plot_w - 50) / 2
    for panel, (metric, label) in enumerate((
            ("certified", "certification rate"),
            ("abstain", "abstention rate"))):
        px = left + panel * (panel_w + 50)
        _panel(svg, left=px, top=lower_top, width=panel_w, height=lower_h,
               x0=0.0, x1=x1, y0=0.0, y1=1.0,
               xlabel="proposer Δrisk error at valve 65",
               ylabel=label,
               yticks=[(0.0, "0"), (0.5, "0.5"), (1.0, "1")])
        bar_w = max(6.0, panel_w / max(1, len(BIN_EDGES)) * 0.55)
        for b in bins:
            x = _sx((BIN_EDGES[b["bin"]] + min(
                BIN_EDGES[b["bin"] + 1] if b["bin"] + 1 < len(BIN_EDGES)
                else x1, x1)) / 2.0, 0.0, x1, px, panel_w)
            value = b[metric] / b["n"] if b["n"] else 0.0
            y = _sy(value, 0.0, 1.0, lower_top, lower_h)
            svg.append(f'<rect x="{x - bar_w / 2:.2f}" y="{y:.2f}" '
                       f'width="{bar_w:.2f}" '
                       f'height="{lower_top + lower_h - y:.2f}" '
                       f'fill="{FAMILY_COLOR["edge-drop"]}" opacity="0.65"/>')
            if b["false"]:
                fy = _sy(b["false"] / b["n"], 0.0, 1.0, lower_top, lower_h)
                svg.append(f'<circle cx="{x:.2f}" cy="{fy:.2f}" r="4" '
                           'fill="#d96b5f"/>')
        if metric == "certified":
            svg.append(f'<text x="{px + panel_w - 4}" y="{lower_top + 18}" '
                       f'fill="#d96b5f" font-size="11" text-anchor="end">'
                       f'red = false certificate (p_a &gt; α)</text>')
    svg.append('</svg>')
    path.write_text("\n".join(svg), encoding="utf-8")


# ---------------------------------------------------------------------------


def _parse_seeds(text: str) -> list[int]:
    if "-" in text:
        lo, hi = text.split("-", 1)
        return list(range(int(lo), int(hi) + 1))
    return [int(part) for part in text.split(",") if part.strip()]


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", default="21-30",
                        help="fit seeds (default 21-30)")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--validation", type=int, default=VALID_N,
                        help="fresh validation rollouts per action")
    parser.add_argument("--json", type=Path,
                        default=ROOT / "docs" / "proposer-quality.json")
    parser.add_argument("--svg", type=Path,
                        default=ROOT / "docs" / "proposer-quality.svg")
    args = parser.parse_args()

    global _DELTA_TRUE
    started = time.perf_counter()
    base = _recovered()
    print(f"recovered graph: {len(base.edges)} directed edges, "
          f"precision {base.precision:.3f}, recall {base.recall:.3f} "
          f"({time.perf_counter() - started:.1f} s)")

    plant, state_rows, _ = simulate(STATE_STEPS, seed=STATE_SEED)
    last = _last(state_rows[-1])
    hold = {name: float(last[name]) for name in ACTUATORS}
    a65 = {"valve_pos": 65.0, "pump_rpm": float(last["pump_rpm"])}
    actions = _grid_actions(last)
    print(f"demo state: valve {last['valve_pos']:.0f}, pump "
          f"{last['pump_rpm']:.0f}, risk {state_rows[-1]['failure_risk']:.4f}; "
          f"{len(actions)} grid actions")

    t = time.perf_counter()
    twin = {_key(action): _rollouts(plant, action, N_ROLLOUTS, CERT_SEED)
            for action in actions}
    print(f"certificate table: {len(actions)} actions x {N_ROLLOUTS} rollouts "
          f"({time.perf_counter() - t:.1f} s)")

    t = time.perf_counter()
    valid = {_key(action): _rollouts(plant, action, args.validation, VALID_BASE)
             for action in actions}
    print(f"validation table: {len(actions)} actions x {args.validation} "
          f"rollouts ({time.perf_counter() - t:.1f} s)")

    _DELTA_TRUE = (statistics.fmean(valid[_key(a65)])
                   - statistics.fmean(valid[_key(hold)]))
    p65 = sum(1 for value in valid[_key(a65)] if value > TAU) / args.validation
    phold = sum(1 for value in valid[_key(hold)] if value > TAU) / args.validation
    print(f"plant: mean risk at valve 65 = "
          f"{statistics.fmean(valid[_key(a65)]):.4f} (p_a {p65:.4f}), "
          f"hold = {statistics.fmean(valid[_key(hold)]):.4f} "
          f"(p_a {phold:.4f}), true Δrisk = {_DELTA_TRUE:.4f}")

    variants = _variants(base)
    seeds = _parse_seeds(args.seeds)
    jobs = [(index, seed) for seed in seeds
            for index in range(len(variants))]
    print(f"running {len(jobs)} points ({len(variants)} graphs x "
          f"{len(seeds)} fit seeds) on {args.workers} workers")

    t = time.perf_counter()
    with ProcessPoolExecutor(
            max_workers=args.workers,
            initializer=_init,
            initargs=(twin, valid, last, a65, hold, variants, _DELTA_TRUE)) as pool:
        rows = list(pool.map(_point, jobs, chunksize=1))
    rows.sort(key=lambda r: (r["family"], r["r"] or 0, r["draw"], r["seed"]))
    print(f"points done in {time.perf_counter() - t:.1f} s")

    _print_summary(rows, args.validation)
    _print_bins(rows)
    _print_matrix(rows, variants)
    _print_false(rows, args.validation)

    payload = {
        "meta": {
            "state_seed": STATE_SEED,
            "state_steps": STATE_STEPS,
            "fit_seeds": seeds,
            "fit_steps": FIT_STEPS,
            "discovery_steps": DISCOVERY_STEPS,
            "tau": TAU,
            "alpha": ALPHA,
            "delta": FWER,
            "horizon": HORIZON,
            "n_rollouts": N_ROLLOUTS,
            "cert_seed": CERT_SEED,
            "validation_n": args.validation,
            "validation_base": VALID_BASE,
            "fault_rate": FAULT_RATE,
            "report_draws": REPORT_DRAWS,
            "graph_seed": GRAPH_SEED,
            "edge_r": list(EDGE_R),
            "edge_draws": EDGE_DRAWS,
            "shuffle_draws": SHUFFLE_DRAWS,
            "delta_true": _DELTA_TRUE,
            "risk_65_mean": statistics.fmean(valid[_key(a65)]),
            "risk_hold_mean": statistics.fmean(valid[_key(hold)]),
            "p_a_65": p65,
            "p_a_hold": phold,
            "base_edges": len(base.edges),
            "base_precision": base.precision,
            "base_recall": base.recall,
        },
        "variants": [
            {k: v for k, v in variant.items()} for variant in variants
        ],
        "rows": rows,
    }
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"wrote {args.json}")
    _render_svg(rows, args.svg)
    print(f"wrote {args.svg}")
    print(f"total wall-clock: {time.perf_counter() - started:.1f} s")


if __name__ == "__main__":
    main()
