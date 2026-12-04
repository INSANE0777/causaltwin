r"""How does the shipped discovery step scale with the number of variables?

`sim/plant.py` is the answer key for the published numbers, so widening the
real plant would invalidate them. This script instead generates a linear-
Gaussian VAR with a known DAG -- the same estimator family the plant belongs
to -- at N in {12, 24, 48, 96}, and calls the *shipped* `core.discover.run`
unchanged. Each edge is lagged >= 1, as in the plant, so direction is
identifiable; expected in-degree is 1.5 so the edge count grows with N.

The generated graph is a DAG in the variable order and every edge is lagged,
so the space-time graph is acyclic: the companion matrix is nilpotent and the
spectral radius is 0. It is still computed and asserted below 0.9 per run.
There are no AR self-loops: autocorrelation is not a ground-truth edge in
`core.discover`'s scorer either, and adding it would make this a different
experiment. That omission is stated in `docs/discovery-scaling.md`.

Only `core.discover.run` is timed. Generation and row building happen before
the timer; scoring happens after it. Each discovery runs in a spawned child so
a slow width can be killed at `--timeout` and reported as censored instead of
hanging the sweep. A killed row's wall time includes process startup.

Run (full sweep, at most ~20 min if every N=96 call hits the 300 s cap):
    .venv\Scripts\python.exe scripts\discovery_scaling.py

Smoke test:
    .venv\Scripts\python.exe scripts\discovery_scaling.py \
        --sizes 12 24 --seeds 11 --timeout 60 \
        --json <temp>\smoke.json --svg <temp>\smoke.svg
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

# Single-threaded BLAS: one discovery call, not a trace sweep.
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.discover import TAU_MAX, run, score  # noqa: E402

SIZES = (12, 24, 48, 96)
SEEDS = (11, 22, 33)
T = 3000
BURN = 500
MEAN_IN_DEGREE = 1.5
LAG1_PROB = 0.75          # rest are lag 2, matching TAU_MAX
COEF_RANGE = (0.4, 0.8)
RADIUS_MAX = 0.9
DEFAULT_TIMEOUT = 300.0   # seconds per discovery call
USABLE = 0.80             # same gate the relaxation ladder uses


# ---------------------------------------------------------------------------
# Synthetic lagged DAG
# ---------------------------------------------------------------------------
def generate(n: int, seed: int) -> tuple[list[str], np.ndarray, list[tuple], float]:
    """One stable lagged DAG and its T x n trace (unit-variance innovations)."""
    rng = np.random.default_rng(seed)
    order = rng.permutation(n)
    names = [f"x{i:02d}" for i in range(n)]
    # N(N-1)/2 ordered pairs respect the topological order; this p gives
    # E[edges] = 1.5 N.
    p = min(1.0, 3.0 / (n - 1))
    a1 = np.zeros((n, n))
    a2 = np.zeros((n, n))
    truth: list[tuple] = []
    for k in range(1, n):
        child = int(order[k])
        for kk in range(k):
            parent = int(order[kk])
            if rng.random() >= p:
                continue
            lag = 1 if rng.random() < LAG1_PROB else 2
            weight = rng.uniform(*COEF_RANGE) * (1.0 if rng.random() < 0.5 else -1.0)
            (a1 if lag == 1 else a2)[parent, child] = weight
            truth.append((names[parent], names[child], lag))

    x = np.zeros((BURN + T, n))
    eps = rng.standard_normal((BURN + T, n))
    for t in range(2, BURN + T):
        x[t] = x[t - 1] @ a1 + x[t - 2] @ a2 + eps[t]
    return names, x[BURN:], truth, spectral_radius(a1, a2)


def spectral_radius(a1: np.ndarray, a2: np.ndarray) -> float:
    """Spectral radius of the VAR(2) companion, row-vector state convention."""
    n = a1.shape[0]
    companion = np.zeros((2 * n, 2 * n))
    companion[:n, :n] = a1
    companion[:n, n:] = a2
    companion[n:, :n] = np.eye(n)
    return float(np.max(np.abs(np.linalg.eigvals(companion))))


# ---------------------------------------------------------------------------
# One timed discovery, in a killable child
# ---------------------------------------------------------------------------
def _worker(conn, data, names, truth) -> None:
    try:
        rows = [{name: float(v) for name, v in zip(names, row)} for row in data]
        start = time.perf_counter()
        found = run(rows, variables=list(names))
        seconds = time.perf_counter() - start
        scored = score(found, truth, unobservable=set(), confounded_truth=set())
        conn.send({
            "seconds": seconds,
            "precision": scored.precision,
            "recall": scored.recall_directed,
            "recall_incl_skeleton": scored.recall,
            "shd": scored.shd_directed,
            "shd_all": scored.shd_all,
            "found_edges": len(scored.edges),
            "n_truth": len(truth),
        })
    except Exception:  # noqa: BLE001 - report the child's traceback to the parent
        conn.send({"error": traceback.format_exc()})
    finally:
        conn.close()


def measure(data, names, truth, timeout: float) -> dict:
    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_worker, args=(child, data, names, truth), daemon=True)
    start = time.monotonic()
    proc.start()
    child.close()
    payload = None
    if parent.poll(timeout):
        try:
            payload = parent.recv()
        except EOFError:
            payload = None
    elapsed = time.monotonic() - start
    if proc.is_alive():
        proc.terminate()
        proc.join(5)
    else:
        proc.join(5)
    if payload is None:
        return {"timeout": True, "seconds": elapsed}
    if "error" in payload:
        raise RuntimeError(f"discovery child failed:\n{payload['error']}")
    payload["timeout"] = False
    return payload


# ---------------------------------------------------------------------------
# Aggregation and the power-law fit
# ---------------------------------------------------------------------------
def _stats(values: list[float]) -> dict:
    arr = np.asarray(values, dtype=float)
    return {
        "median": float(np.median(arr)),
        "min": float(arr.min()),
        "max": float(arr.max()),
        "mean": float(arr.mean()),
    }


def summarise(runs: list[dict]) -> dict:
    by_n: dict[int, list[dict]] = {}
    for r in runs:
        by_n.setdefault(r["n"], []).append(r)
    out = {}
    for n, group in sorted(by_n.items()):
        ok = [r for r in group if not r.get("timeout")]
        entry = {"n_runs": len(group), "n_timeout": len(group) - len(ok)}
        # Edge count and spectral radius are properties of the generated graph,
        # so they survive a killed discovery call.
        for key in ("n_edges", "spectral_radius"):
            entry[key] = _stats([r[key] for r in group])
        # The kill time is still a wall-time measurement, so the time column
        # keeps censored rows; the score columns cannot.
        entry["seconds"] = _stats([r["seconds"] for r in group])
        entry["seconds_completed"] = (
            _stats([r["seconds"] for r in ok]) if ok else None)
        for key in ("precision", "recall", "shd", "found_edges"):
            entry[key] = _stats([r[key] for r in ok]) if ok else None
        out[str(n)] = entry
    return out


def fit_exponent(summary: dict) -> dict | None:
    points = [(int(n), s["seconds_completed"]["median"])
              for n, s in summary.items()
              if s["seconds_completed"] is not None]
    if len(points) < 2:
        return None
    ns = np.log(np.asarray([p[0] for p in points], dtype=float))
    ts = np.log(np.asarray([p[1] for p in points], dtype=float))
    exponent, intercept = np.polyfit(ns, ts, 1)
    predicted = exponent * ns + intercept
    ss_res = float(np.sum((ts - predicted) ** 2))
    ss_tot = float(np.sum((ts - ts.mean()) ** 2))
    return {
        "exponent": float(exponent),
        "intercept": float(intercept),
        "r2": 1.0 - ss_res / ss_tot if ss_tot else 1.0,
        "points": [{"n": p[0], "seconds": p[1]} for p in points],
        "censored": [int(n) for n, s in summary.items()
                     if s["seconds_completed"] is None],
    }


# ---------------------------------------------------------------------------
# Dependency-free SVG
# ---------------------------------------------------------------------------
W, H = 1120, 520
BG = "#0f1211"
FG = "#ece7db"
MUTED = "#98a09a"
GRID = "#2b302d"
BLUE = "#6f9fb5"
GREEN = "#8fb59a"
AMBER = "#d9a441"


def _sx(value: float, lo: float, hi: float, left: float, width: float) -> float:
    return left + (value - lo) / (hi - lo) * width


def _sy(value: float, lo: float, hi: float, top: float, height: float) -> float:
    return top + height - (value - lo) / (hi - lo) * height


def _range_bar(x: float, lo: float, hi: float, top: float, height: float,
               ylo: float, yhi: float, color: str) -> str:
    y1 = _sy(lo, ylo, yhi, top, height)
    y2 = _sy(hi, ylo, yhi, top, height)
    return (f'<line x1="{x:.2f}" y1="{y1:.2f}" x2="{x:.2f}" y2="{y2:.2f}" '
            f'stroke="{color}" stroke-width="1.4" opacity="0.55"/>'
            f'<line x1="{x - 4:.2f}" y1="{y1:.2f}" x2="{x + 4:.2f}" y2="{y1:.2f}" '
            f'stroke="{color}" stroke-width="1.4" opacity="0.55"/>'
            f'<line x1="{x - 4:.2f}" y1="{y2:.2f}" x2="{x + 4:.2f}" y2="{y2:.2f}" '
            f'stroke="{color}" stroke-width="1.4" opacity="0.55"/>')


def render_svg(summary: dict, fit: dict | None) -> str:
    left, width = 90.0, 440.0
    top, height = 96.0, 340.0
    right_left = 620.0
    ns = sorted(int(n) for n in summary)
    med = {n: summary[str(n)]["seconds"]["median"] for n in ns
           if summary[str(n)]["seconds"] is not None}
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" font-family="ui-monospace, Consolas, monospace">',
        f'<rect width="100%" height="100%" fill="{BG}"/>',
        f'<text x="56" y="34" fill="{FG}" font-size="18">'
        f'Discovery cost and accuracy vs number of variables</text>',
        f'<text x="56" y="56" fill="{MUTED}" font-size="12">'
        f'linear-Gaussian lagged DAG, T=3000, tau_max=2, ParCorr, PCMCI+; '
        f'3 seeds, median with min-max whiskers</text>',
        f'<rect x="{left}" y="{top}" width="{width}" height="{height}" '
        f'fill="none" stroke="#4a4f4b"/>',
    ]

    # ---- left panel: log-log time vs N --------------------------------
    part = parts.append
    all_secs = [summary[str(n)]["seconds"] for n in ns]
    ys = [s["median"] for s in all_secs] + [s["min"] for s in all_secs]
    ylo = np.log10(max(min(ys) * 0.7, 0.05))
    yhi = np.log10(max(ys) * 1.4)
    xlo = np.log10(min(ns) * 0.9)
    xhi = np.log10(max(ns) * 1.1)
    for power in range(-2, 5):
        for mult, label in ((1, "1"), (2, "2"), (5, "5")):
            value = mult * 10.0 ** power
            if not (10 ** ylo <= value <= 10 ** yhi):
                continue
            y = _sy(np.log10(value), ylo, yhi, top, height)
            part(f'<line x1="{left}" y1="{y:.2f}" x2="{left + width}" y2="{y:.2f}" '
                 f'stroke="{GRID}"/>')
            part(f'<text x="{left - 8}" y="{y + 4:.2f}" fill="{MUTED}" font-size="11" '
                 f'text-anchor="end">{label if power == 0 else f"{value:g}"}</text>')
    for n in ns:
        x = _sx(np.log10(n), xlo, xhi, left, width)
        part(f'<line x1="{x:.2f}" y1="{top + height}" x2="{x:.2f}" '
             f'y2="{top + height + 5}" stroke="#4a4f4b"/>')
        part(f'<text x="{x:.2f}" y="{top + height + 19:.2f}" fill="{MUTED}" '
             f'font-size="10" text-anchor="middle">{n}</text>')
    if fit:
        # fit is ln(t) = a + b ln(N); convert to the log10 axes
        x1 = _sx(np.log10(min(p["n"] for p in fit["points"])), xlo, xhi, left, width)
        x2 = _sx(np.log10(max(p["n"] for p in fit["points"])), xlo, xhi, left, width)
        y1 = _sy((fit["intercept"] + fit["exponent"] * np.log(min(p["n"] for p in fit["points"]))) / np.log(10),
                 ylo, yhi, top, height)
        y2 = _sy((fit["intercept"] + fit["exponent"] * np.log(max(p["n"] for p in fit["points"]))) / np.log(10),
                 ylo, yhi, top, height)
        part(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
             f'stroke="{AMBER}" stroke-width="1.6" stroke-dasharray="6 4" opacity="0.9"/>')
    for n in ns:
        s = summary[str(n)]["seconds"]
        censored = summary[str(n)]["n_timeout"] > 0
        x = _sx(np.log10(n), xlo, xhi, left, width)
        color = AMBER if censored else BLUE
        part(_range_bar(x, np.log10(s["min"]), np.log10(s["max"]), top, height,
                        ylo, yhi, color))
        y = _sy(np.log10(s["median"]), ylo, yhi, top, height)
        if censored:
            part(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" fill="{BG}" '
                 f'stroke="{AMBER}" stroke-width="1.6"/>')
            part(f'<text x="{x:.2f}" y="{y - 10:.2f}" fill="{AMBER}" font-size="10" '
                 f'text-anchor="middle">&gt;{s["min"]:.0f}s killed</text>')
        else:
            part(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" fill="{BLUE}"/>')
            part(f'<text x="{x:.2f}" y="{y - 10:.2f}" fill="{FG}" font-size="10" '
                 f'text-anchor="middle">{s["median"]:.1f}s</text>')
    part(f'<text x="{left + width / 2}" y="{top + height + 42}" fill="{FG}" '
         f'font-size="12" text-anchor="middle">N (variables)</text>')
    part(f'<text x="38" y="{top + height / 2}" fill="{FG}" font-size="12" '
         f'text-anchor="middle" transform="rotate(-90 38 {top + height / 2})">'
         f'discovery wall time (s)</text>')
    part(f'<text x="{left}" y="{top - 12}" fill="{FG}" font-size="12">'
         f'wall time, log-log</text>')
    if fit:
        part(f'<text x="{left + width}" y="{top - 12}" fill="{AMBER}" font-size="11" '
             f'text-anchor="end">fit (completed): t = c * N^{fit["exponent"]:.2f} '
             f'(R2={fit["r2"]:.3f})</text>')

    # ---- right panel: precision and recall vs N ------------------------
    part(f'<rect x="{right_left}" y="{top}" width="{width}" height="{height}" '
         f'fill="none" stroke="#4a4f4b"/>')
    x_lo, x_hi = 0.0, max(ns) * 1.12
    for frac in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
        y = _sy(frac, 0.0, 1.0, top, height)
        part(f'<line x1="{right_left}" y1="{y:.2f}" '
             f'x2="{right_left + width}" y2="{y:.2f}" stroke="{GRID}"/>')
        part(f'<text x="{right_left - 8}" y="{y + 4:.2f}" fill="{MUTED}" '
             f'font-size="11" text-anchor="end">{frac:.1f}</text>')
    gy = _sy(USABLE, 0.0, 1.0, top, height)
    part(f'<line x1="{right_left}" y1="{gy:.2f}" '
         f'x2="{right_left + width}" y2="{gy:.2f}" stroke="{AMBER}" '
         f'stroke-dasharray="5 4" opacity="0.8"/>')
    part(f'<text x="{right_left + 6}" y="{gy - 6:.2f}" fill="{AMBER}" '
         f'font-size="10">usable gate 0.80</text>')
    for n in ns:
        x = _sx(n, x_lo, x_hi, right_left, width)
        part(f'<line x1="{x:.2f}" y1="{top + height}" x2="{x:.2f}" '
             f'y2="{top + height + 5}" stroke="#4a4f4b"/>')
        part(f'<text x="{x:.2f}" y="{top + height + 19:.2f}" fill="{MUTED}" '
             f'font-size="10" text-anchor="middle">{n}</text>')
    for key, color, shape in (
            ("precision", BLUE, "filled"),
            ("recall", GREEN, "open")):
        for n in ns:
            s = summary[str(n)].get(key)
            if s is None:
                continue
            x = _sx(n, x_lo, x_hi, right_left, width)
            part(_range_bar(x, s["min"], s["max"], top, height, 0.0, 1.0, color))
            y = _sy(s["median"], 0.0, 1.0, top, height)
            if shape == "filled":
                part(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" fill="{color}"/>')
            else:
                part(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" fill="{BG}" '
                     f'stroke="{color}" stroke-width="1.6"/>')
            part(f'<text x="{x:.2f}" y="{y - 10:.2f}" fill="{color}" '
                 f'font-size="9" text-anchor="middle">{s["median"]:.2f}</text>')
    for n in ns:
        if summary[str(n)].get("precision") is None:
            x = _sx(n, x_lo, x_hi, right_left, width)
            part(f'<text x="{x:.2f}" y="{top + height / 2:.2f}" fill="{AMBER}" '
                 f'font-size="9" text-anchor="middle">not scored</text>')
            part(f'<text x="{x:.2f}" y="{top + height / 2 + 12:.2f}" fill="{AMBER}" '
                 f'font-size="9" text-anchor="middle">(killed)</text>')
    part(f'<text x="{right_left + width / 2}" y="{top + height + 42}" '
         f'fill="{FG}" font-size="12" text-anchor="middle">N (variables)</text>')
    part(f'<text x="{right_left - 66}" y="{top + height / 2}" fill="{FG}" '
         f'font-size="12" text-anchor="middle" '
         f'transform="rotate(-90 {right_left - 66} {top + height / 2})">'
         f'score</text>')
    part(f'<text x="{right_left}" y="{top - 12}" fill="{FG}" font-size="12">'
         f'precision / recall, linear</text>')
    lx = right_left + width - 210
    part(f'<circle cx="{lx}" cy="{top - 16}" r="4" fill="{BLUE}"/>')
    part(f'<text x="{lx + 10}" y="{top - 12}" fill="{MUTED}" font-size="10">'
         f'precision</text>')
    part(f'<circle cx="{lx + 100}" cy="{top - 16}" r="4" fill="{BG}" '
         f'stroke="{GREEN}" stroke-width="1.6"/>')
    part(f'<text x="{lx + 110}" y="{top - 12}" fill="{MUTED}" font-size="10">'
         f'recall</text>')

    parts.append("</svg>")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sizes", type=int, nargs="+", default=list(SIZES))
    ap.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    ap.add_argument("--json", type=Path, default=ROOT / "docs" / "discovery-scaling.json")
    ap.add_argument("--svg", type=Path, default=ROOT / "docs" / "discovery-scaling.svg")
    args = ap.parse_args()

    runs: list[dict] = []
    for n in args.sizes:
        for seed in args.seeds:
            names, data, truth, radius = generate(n, seed)
            if not radius < RADIUS_MAX:
                raise RuntimeError(f"unstable draw at N={n} seed={seed}: rho={radius}")
            result = measure(data, names, truth, args.timeout)
            row = {"n": n, "seed": seed, "n_edges": len(truth),
                   "spectral_radius": radius, **result}
            runs.append(row)
            if result["timeout"]:
                print(f"N={n:3d} seed={seed}  KILLED at {result['seconds']:.1f}s "
                      f"(edges={len(truth)})", flush=True)
            else:
                print(f"N={n:3d} seed={seed}  {result['seconds']:7.2f}s  "
                      f"P={result['precision']:.3f} R={result['recall']:.3f} "
                      f"SHD={result['shd']:3d}  edges={len(truth)}  "
                      f"rho={radius:.3f}", flush=True)

    summary = summarise(runs)
    fit = fit_exponent(summary)
    payload = {
        "config": {
            "sizes": args.sizes,
            "seeds": args.seeds,
            "T": T,
            "burn_in": BURN,
            "tau_max": TAU_MAX,
            "method": "PCMCI+ via core.discover.run (pc_alpha=0.05)",
            "cond_ind_test": "ParCorr",
            "mean_in_degree": MEAN_IN_DEGREE,
            "lag1_prob": LAG1_PROB,
            "coef_range": list(COEF_RANGE),
            "usable_gate": USABLE,
            "timeout_s": args.timeout,
            "started": datetime.now().isoformat(timespec="seconds"),
            "platform": sys.platform,
        },
        "runs": runs,
        "summary": summary,
        "fit": fit,
    }
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    args.svg.write_text(render_svg(summary, fit), encoding="utf-8")

    print("\n| N | edges | seconds | precision | recall | SHD |")
    print("|---:|---:|---:|---:|---:|---:|")
    for n in args.sizes:
        s = summary[str(n)]

        def cell(key, fmt="{:.2f}"):
            v = s.get(key)
            if v is None:
                return "not measured"
            return (f'{fmt.format(v["median"])} '
                    f'[{fmt.format(v["min"])}-{fmt.format(v["max"])}]')

        seconds = cell("seconds", "{:.1f}")
        if s["n_timeout"]:
            seconds += f' (killed {s["n_timeout"]}/{s["n_runs"]})'
        print(f'| {n} | {cell("n_edges", "{:.0f}")} | {seconds} | '
              f'{cell("precision")} | {cell("recall")} | {cell("shd", "{:.0f}")} |')
    if fit:
        print(f'\nfit: t = c * N^{fit["exponent"]:.3f}  (R2={fit["r2"]:.3f}, '
              f'{len(fit["points"])} point(s), censored={fit["censored"]})')
    print(f"\nwrote {args.json} and {args.svg}")


if __name__ == "__main__":
    main()
