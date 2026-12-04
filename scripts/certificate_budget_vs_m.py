r"""Price the certificate as a function of the screened family size `m`.

Pure arithmetic on the shipped design: `design_n()` from `core.optimize`, no
simulation and no new statistics.  For each `m` the family is certified at Holm
level `1 - delta/(m - rank)`, so the strictest test is rank 0 at `delta/m`; its
design is `design_n(alpha, delta/m, p_target, power)` and the family costs
`n_m * m` rollouts.

Two curves are reported because the shipped product implements neither one
exactly:

* **strict** -- re-solve `n` per `m` at the rank-0 level `delta/m`.
* **fixed n** -- keep `N_ROLLOUTS = 311` for every `m`, as `_holm` does today,
  and ask which count still clears `alpha` at rank 0.  That count falls as `m`
  grows, so the power the pre-registration quotes is not the power the decision
  gets.

The shipped `(311, 9)` is `design_n(delta=0.05)`, i.e. the level of the *last*
rank (`1 - delta/(m-(m-1))`), not the strictest one.  The script asserts the
shipped value and reports the m=6 mismatch instead of adjusting any constant.

Usage:
    .\.venv\Scripts\python.exe scripts\certificate_budget_vs_m.py
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.optimize import (                                    # noqa: E402
    ALPHA, DESIGN_CRITICAL, FWER, N_ROLLOUTS, POWER, P_TARGET,
    _binom_cdf, cp_upper, design_n)
MS = (1, 2, 4, 6, 8, 12, 16, 24, 30, 50)
# The product screens SCREEN_K = 6 of these 31 one-window candidates.
GRID_M = 31
# 19 valve levels x 13 pump levels: the k=2 grid, the next widening step.
PAIR_M = 247
# The design's own cap.  A family that cannot be designed inside it is
# reported as infeasible, never raised.
MAX_N = 2000

W, H = 1040, 680


def _design(m: int) -> dict:
    """Strictest-level design for a family of `m`, or an infeasible row."""
    level_0 = 1.0 - FWER / m
    try:
        n, c = design_n(ALPHA, FWER / m, P_TARGET, POWER, max_n=MAX_N)
    except ValueError:
        return {"m": m, "feasible": False, "rank0_level": level_0}
    return {
        "m": m,
        "feasible": True,
        "n": n,
        "c": c,
        "total": n * m,
        "power": _binom_cdf(c, n, P_TARGET),
        "size": _binom_cdf(c, n, ALPHA),
        "rank0_level": level_0,
        "rank1_level": 1.0 - FWER / (m - 1) if m > 1 else None,
        "last_level": 1.0 - FWER,
    }


def _fixed_n(m: int) -> dict:
    """What N_ROLLOUTS buys at rank 0 for a family of `m` (the shipped rule)."""
    level_0 = 1.0 - FWER / m
    c = max(k for k in range(N_ROLLOUTS + 1)
            if cp_upper(k, N_ROLLOUTS, level_0) <= ALPHA)
    return {"m": m, "n": N_ROLLOUTS, "c_rank0": c,
            "power_rank0": _binom_cdf(c, N_ROLLOUTS, P_TARGET),
            "total": N_ROLLOUTS * m}


def _row(m: int) -> dict:
    """Strict design plus what the shipped fixed n buys for the same family."""
    row = _design(m)
    if row["feasible"]:
        row.update({f"fixed_{k}": v for k, v in _fixed_n(m).items()
                    if k != "m"})
    return row


def _fit(rows: list[dict]) -> dict:
    """Least-squares exponent of total rollouts against m on log-log axes."""
    xs = [math.log(r["m"]) for r in rows]
    ys = [math.log(r["total"]) for r in rows]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    exponent = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    intercept = my - exponent * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (intercept + exponent * x)) ** 2 for x, y in zip(xs, ys))
    return {"exponent": exponent, "r2": 1.0 - ss_res / ss_tot,
            "points": len(rows), "scale": math.exp(intercept)}


def measure() -> dict:
    shipped = design_n(ALPHA, FWER, P_TARGET, POWER)
    shipped_ok = shipped == (N_ROLLOUTS, DESIGN_CRITICAL)
    if not shipped_ok:
        raise SystemExit(
            f"shipped design moved: design_n(delta={FWER}) = {shipped}, "
            f"expected ({N_ROLLOUTS}, {DESIGN_CRITICAL})")

    rows = [_row(m) for m in MS]
    grid = _row(GRID_M)

    strict = [r for r in rows if r["feasible"]]
    for r in strict:
        # The strict design must actually hold its rank-0 size and power.
        assert r["size"] <= FWER / r["m"] + 1e-12, r
        assert r["power"] >= POWER, r
    assert all(a["n"] <= b["n"] for a, b in zip(strict, strict[1:])), strict
    assert all(a["fixed_c_rank0"] >= b["fixed_c_rank0"]
               for a, b in zip(strict, strict[1:])), strict

    m6 = next(r for r in strict if r["m"] == 6)
    return {
        "alpha": ALPHA, "delta": FWER, "p_target": P_TARGET, "power": POWER,
        "shipped": {"n": N_ROLLOUTS, "c": DESIGN_CRITICAL,
                    "delta_used": FWER,
                    "strict_m6": {"n": m6["n"], "c": m6["c"]},
                    "matches_strict_m6": (m6["n"], m6["c"])
                    == (N_ROLLOUTS, DESIGN_CRITICAL)},
        "grid_m": GRID_M,
        "grid": grid,
        "pair_m": _design(PAIR_M),
        "rows": rows,
        "fit": _fit(strict),
        "fixed_fit": _fit([{"m": r["m"], "total": r["fixed_total"]}
                           for r in strict]),
    }


def render(data: dict) -> str:
    # The pair grid is 7x the one-window grid and would flatten everything
    # else; it is a footnote, not a plotted point.
    rows = [r for r in data["rows"] if r["feasible"]]
    ms = [r["m"] for r in rows]
    totals = [r["total"] for r in rows]
    fixed = [r["fixed_total"] for r in rows]
    x_lo, x_hi = 0.8, max(ms) * 1.15
    y_lo, y_hi = 200.0, max(totals + fixed) * 1.35

    left, top, width, height = 90, 110, 780, 430

    def sx(value: float) -> float:
        return left + (math.log10(value) - math.log10(x_lo)) / (
            math.log10(x_hi) - math.log10(x_lo)) * width

    def sy(value: float) -> float:
        return top + height - (math.log10(value) - math.log10(y_lo)) / (
            math.log10(y_hi) - math.log10(y_lo)) * height

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" font-family="ui-monospace, Consolas, monospace">',
        '<rect width="100%" height="100%" fill="#0f1211"/>',
        f'<text x="{left}" y="34" fill="#ece7db" font-size="17">'
        'Certificate price vs screened family size</text>',
        f'<text x="{left}" y="54" fill="#98a09a" font-size="11">'
        f'alpha {data["alpha"]} · delta {data["delta"]} · p_target '
        f'{data["p_target"]} · power {data["power"]} · '
        f'total = n_m x m rollouts · log-log</text>',
        f'<rect x="{left}" y="{top}" width="{width}" height="{height}" '
        'fill="#151918" stroke="#3a443e"/>',
    ]

    # Grid: decades on both axes.
    for value in (1, 10, 100, 1000):
        if x_lo <= value <= x_hi:
            x = sx(value)
            parts += [
                f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" '
                f'y2="{top + height}" stroke="#222a26"/>',
                f'<text x="{x:.1f}" y="{top + height + 18}" fill="#5f6963" '
                f'font-size="10" text-anchor="middle">{value}</text>',
            ]
    for value in (1000, 10000, 100000):
        if y_lo <= value <= y_hi:
            y = sy(value)
            parts += [
                f'<line x1="{left}" y1="{y:.1f}" x2="{left + width}" '
                f'y2="{y:.1f}" stroke="#222a26"/>',
                f'<text x="{left - 8}" y="{y + 3:.1f}" fill="#5f6963" '
                f'font-size="10" text-anchor="end">{value:,}</text>',
            ]

    # Fixed-n curve: N_ROLLOUTS every time; the grid point included.
    plot = sorted(rows + [data["grid"]], key=lambda r: r["m"])
    path = " ".join(f"{sx(r['m']):.1f},{sy(r['fixed_total']):.1f}"
                    for r in plot)
    parts += [
        f'<polyline points="{path}" fill="none" stroke="#6f9fb5" '
        'stroke-width="1.6" stroke-dasharray="6 4"/>',
    ]
    # Strict curve.
    path = " ".join(f"{sx(r['m']):.1f},{sy(r['total']):.1f}" for r in plot)
    parts += [
        f'<polyline points="{path}" fill="none" stroke="#d9a441" '
        'stroke-width="2"/>',
    ]
    for r in plot:
        is_product = r["m"] == 6
        parts += [
            f'<circle cx="{sx(r["m"]):.1f}" cy="{sy(r["total"]):.1f}" '
            f'r="{5.2 if is_product else 3.2}" fill="#d9a441"/>',
        ]

    # Caption the product's two prices in the empty upper-left, and the full
    # one-window grid at its point.
    m6 = next(r for r in rows if r["m"] == 6)
    m31 = data["grid"]
    parts += [
        f'<text x="{left + 14}" y="{top + 24}" fill="#6f9fb5" font-size="11">'
        f'm = 6 (product), shipped n = 311: {m6["fixed_total"]:,} '
        f'rollouts, rank-0 power {m6["fixed_power_rank0"] * 100:.1f}%</text>',
        f'<text x="{left + 14}" y="{top + 42}" fill="#d9a441" font-size="11">'
        f'm = 6, strict n = {m6["n"]}: {m6["total"]:,} rollouts, '
        f'power {m6["power"] * 100:.1f}%</text>',
        f'<text x="{sx(31) - 8:.1f}" y="{sy(m31["total"]) - 10:.1f}" '
        'fill="#d9a441" font-size="10" text-anchor="end">m = 31 (grid) '
        f'{m31["n"]} x 31 = {m31["total"]:,}</text>',
    ]

    fit = data["fit"]
    parts += [
        f'<text x="{left}" y="{top + height + 44}" fill="#98a09a" '
        'font-size="11">screened actions m (log)</text>',
        f'<text x="22" y="{top + height / 2:.1f}" fill="#98a09a" '
        f'font-size="11" transform="rotate(-90 22 {top + height / 2:.1f})" '
        'text-anchor="middle">total twin rollouts (log)</text>',
        f'<rect x="{left + width + 18}" y="{top + 8}" width="10" height="10" '
        'fill="#d9a441"/>',
        f'<text x="{left + width + 34}" y="{top + 17}" fill="#98a09a" '
        'font-size="10">strict delta/m</text>',
        f'<rect x="{left + width + 18}" y="{top + 28}" width="10" height="10" '
        'fill="#6f9fb5"/>',
        f'<text x="{left + width + 34}" y="{top + 37}" fill="#98a09a" '
        'font-size="10">fixed n = 311</text>',
        f'<text x="{left}" y="{H - 62}" fill="#ece7db" font-size="12">'
        f'fitted exponent {fit["exponent"]:.3f} (R2 {fit["r2"]:.4f}, '
        f'{fit["points"]} points): superlinear, below quadratic</text>',
        f'<text x="{left}" y="{H - 44}" fill="#98a09a" font-size="11">'
        f'shipped 311 is design_n(delta={data["shipped"]["delta_used"]}), the '
        f'last-rank level; the strict m = 6 design is '
        f'{data["shipped"]["strict_m6"]["n"]}</text>',
        f'<text x="{left}" y="{H - 26}" fill="#5f6963" font-size="10">'
        f'next widening, k=2 grid (m = {data["pair_m"]["m"]}): '
        f'{data["pair_m"]["n"]} x {data["pair_m"]["m"]} = '
        f'{data["pair_m"]["total"]:,} rollouts</text>',
    ]
    parts.append('</svg>')
    return "\n".join(parts)


def _table(data: dict) -> str:
    lines = [
        "  m      n     c   total    power     size   rank0 lvl   "
        "fixed c0  fixed power  fixed total",
        "  " + "-" * 100,
    ]
    for r in sorted(data["rows"] + [data["grid"]], key=lambda x: x["m"]):
        if r["m"] == 6:
            mark = "  <- product (m=6)"
        elif r["m"] == data["grid_m"]:
            mark = "  <- full one-window grid"
        else:
            mark = ""
        lines.append(
            f"{r['m']:3d} {r['n']:6d} {r['c']:5d} {r['total']:8d} "
            f"{r['power']:8.4f} {r['size']:8.5f} {r['rank0_level']:11.6f} "
            f"{r['fixed_c_rank0']:9d} {r['fixed_power_rank0']:12.4f} "
            f"{r['fixed_total']:12d}{mark}")
    pair = data["pair_m"]
    lines.append(
        f"{pair['m']:3d} {pair['n']:6d} {pair['c']:5d} {pair['total']:8d} "
        f"{pair['power']:8.4f} {pair['size']:8.5f} {pair['rank0_level']:11.6f}"
        "   (k=2 grid, outside the requested set)")
    fit = data["fit"]
    lines += [
        "",
        f"  fitted exponent on total rollouts: {fit['exponent']:.4f} "
        f"(R2 {fit['r2']:.4f}, {fit['points']} points)",
        f"  fitted exponent with fixed n = 311: "
        f"{data['fixed_fit']['exponent']:.4f} "
        f"(R2 {data['fixed_fit']['r2']:.4f})",
        f"  shipped check: design_n(delta={FWER}) = "
        f"({data['shipped']['n']}, {data['shipped']['c']}) -> ok; "
        f"design_n(delta={FWER}/6) = "
        f"({data['shipped']['strict_m6']['n']}, "
        f"{data['shipped']['strict_m6']['c']})",
    ]
    return "\n".join(lines)


def main() -> None:
    data = measure()
    json_path = ROOT / "docs" / "certificate-budget-vs-m.json"
    svg_path = ROOT / "docs" / "certificate-budget-vs-m.svg"
    json_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    svg_path.write_text(render(data), encoding="utf-8")
    print(_table(data))
    print(f"\nwrote {json_path.name} ({json_path.stat().st_size} bytes) and "
          f"{svg_path.name} ({svg_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
