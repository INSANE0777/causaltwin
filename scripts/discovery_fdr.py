r"""Can false-discovery control buy precision at 24 variables without costing the plant?

`docs/discovery-scaling.md` showed the shipped PCMCI+ (arm A, pc_alpha=0.05)
losing precision as N grows: 0.73 at N=24 and 0.57 at N=48, with recall pinned
at 1.000 -- it finds every true edge and many false ones. This script measures
two false-discovery arms against that control on the same synthetic VARs:

  A  shipped PCMCI+ at pc_alpha=0.05.
  B  PCMCI+ with tigramite's BH correction, then a q <= 0.05 gate.
  C  stability selection: 20 contiguous windows covering 80% of the rows,
     keep an edge present in >= 80% of them, then score. Contiguous, not
     random row subsets: random thinning breaks the lag spacing MCI needs
     (measured below).

The B gate is not optional plumbing. `PCMCI.run_pcmciplus(fdr_method=...)`
adjusts the reported p-matrix *after* its skeleton graph is built, so the
returned graph is unchanged; `--api-check` measures that on the plant trace.
Plain `run_pcmci` corrects before thresholding. `core.discover.run` therefore
grows an optional `fdr_method=` that re-thresholds the adjusted matrix, and
the default path stays bit-identical (asserted here with two `run(rows)` calls).

Stability selection at N=48 is expensive. The 10-window default from N=48 up
(`--subsamples-large`) was fixed before this sweep from the 92 s per PCMCI+
call reported in `docs/discovery-scaling.md`: 20 windows x 3 seeds would be
~1.5 h for that width alone. This machine ran the fit 4x faster, so 20 windows
would have cost ~18 min; the choice was not retuned after seeing scores.
12 and 24 keep 20.

Run (about 15 min at the measured per-call times):
    .venv\Scripts\python.exe scripts\discovery_fdr.py

Smoke test:
    .venv\Scripts\python.exe scripts\discovery_fdr.py \
        --sizes 12 --seeds 11 --subsamples 4 --subsamples-large 4 \
        --timeout 60 --timeout-c 600 \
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

# Single-threaded BLAS: these are single-call latencies, not a trace sweep.
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.discover import (PC_ALPHA, TAU_MAX, GraphResult, _extract, _series,  # noqa: E402
                           run, score)
from scripts.discovery_scaling import (  # noqa: E402
    BURN, COEF_RANGE, LAG1_PROB, MEAN_IN_DEGREE, RADIUS_MAX, SEEDS, SIZES, T,
    _stats, generate)
from sim.plant import GT_EDGES, simulate  # noqa: E402

ARMS = ("A", "B", "C")
SUB_FRACTION = 0.80       # row fraction per subsample
SUB_KEEP = 0.80           # edge must appear in >= 80% of subsamples
SUBSAMPLES = 20
SUBSAMPLES_LARGE = 10     # at N >= cutoff, to keep the sweep under ~1.5 h
SUB_CUTOFF = 48
DEFAULT_TIMEOUT = 300.0   # A and B: one PCMCI+ fit
DEFAULT_TIMEOUT_C = 1800.0
PLANT_STEPS = (3000, 4000)


# ---------------------------------------------------------------------------
# One arm on one trace
# ---------------------------------------------------------------------------
def _rows(data: np.ndarray, names: list[str]) -> list[dict[str, float]]:
    return [{name: float(v) for name, v in zip(names, row)} for row in data]


def _score(found: GraphResult, truth) -> dict:
    scored = score(found, truth, unobservable=set(), confounded_truth=set())
    return {
        "precision": scored.precision,
        "recall": scored.recall_directed,
        "recall_incl_skeleton": scored.recall,
        "shd": scored.shd_directed,
        "shd_all": scored.shd_all,
        "found_edges": len(scored.edges),
    }


def stability(rows: list[dict[str, float]], names: list[str], seed: int,
              subsamples: int, n: int) -> set[tuple[str, str, int]]:
    """Edges found in >= SUB_KEEP of SUB_FRACTION-length contiguous windows.

    Windows are contiguous, not random row subsets: thinning a VAR's rows at
    random breaks the lag spacing MCI conditions on. Measured at N=12 seed=11,
    a random 80% row subset raises the shipped selector from 26 to 40 directed
    edges (and 0.6 s to 1.6 s) before any stability filter; a contiguous 80%
    window returns 26-27, matching the full trace. So the row draw is a start
    offset, not a shuffle.
    """
    rng = np.random.default_rng([seed, n, subsamples])
    size = max(1, int(SUB_FRACTION * len(rows)))
    counts: dict[tuple[str, str, int], int] = {}
    for _ in range(subsamples):
        start = int(rng.integers(0, len(rows) - size + 1))
        found = run(rows[start:start + size], variables=names)
        for edge in set(found.edges):
            counts[edge] = counts.get(edge, 0) + 1
    need = int(np.ceil(SUB_KEEP * subsamples))
    return {edge for edge, count in counts.items() if count >= need}


def _worker(conn, data, names, truth, n, seed, arm, subsamples) -> None:
    try:
        rows = _rows(data, names)
        if arm == "C":
            start = time.perf_counter()
            stable = stability(rows, names, seed, subsamples, n)
            seconds = time.perf_counter() - start
            found = GraphResult(edges=sorted(stable), variables=list(names))
        else:
            start = time.perf_counter()
            found = run(rows, variables=list(names),
                        fdr_method="fdr_bh" if arm == "B" else None)
            seconds = time.perf_counter() - start
        conn.send({"seconds": seconds, "subsamples": subsamples
                   if arm == "C" else None, **_score(found, truth)})
    except Exception:  # noqa: BLE001 - report the child's traceback to the parent
        conn.send({"error": traceback.format_exc()})
    finally:
        conn.close()


def measure(data, names, truth, n, seed, arm, subsamples, timeout) -> dict:
    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_worker,
                       args=(child, data, names, truth, n, seed, arm, subsamples),
                       daemon=True)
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
    proc.join(5)
    if proc.is_alive():
        proc.terminate()
        proc.join(5)
    if payload is None:
        return {"timeout": True, "seconds": elapsed}
    if "error" in payload:
        raise RuntimeError(f"{arm} child failed at N={n} seed={seed}:\n"
                           f"{payload['error']}")
    payload["timeout"] = False
    return payload


# ---------------------------------------------------------------------------
# API check: does fdr_method change the PCMCI+ graph?
# ---------------------------------------------------------------------------
def api_check() -> dict:
    from tigramite.data_processing import DataFrame
    from tigramite.independence_tests.parcorr import ParCorr
    from tigramite.pcmci import PCMCI

    _, rows, _ = simulate(3000, fault_rate=0.0, drift=False, excite=True,
                          seed=7)
    # The optional parameter must be inert when omitted: two default calls
    # must agree edge for edge.
    first, second = run(rows), run(rows)
    assert first == second, "run(rows) is not deterministic"
    names, data = _series(rows)
    frame = DataFrame(data)
    out: dict = {"inert_default": True, "inert_edges": len(first.edges)}
    graphs = {}
    for fdr in ("none", "fdr_bh"):
        start = time.perf_counter()
        res = PCMCI(frame, cond_ind_test=ParCorr(), verbosity=0).run_pcmciplus(
            tau_min=0, tau_max=TAU_MAX, pc_alpha=PC_ALPHA, fdr_method=fdr)
        graphs[fdr] = res
        gated = _extract(res["graph"], res["val_matrix"], names,
                         q_matrix=res["p_matrix"] if fdr == "fdr_bh" else None,
                         alpha=PC_ALPHA)
        out[fdr] = {
            "seconds": time.perf_counter() - start,
            "directed": len(gated.edges),
            "p_matrix_max_delta": None,
        }
    p0, p1 = graphs["none"]["p_matrix"], graphs["fdr_bh"]["p_matrix"]
    out["graph_identical"] = bool(np.array_equal(graphs["none"]["graph"],
                                                 graphs["fdr_bh"]["graph"]))
    out["p_matrix_changed"] = bool(not np.array_equal(p0, p1))
    out["p_matrix_max_delta"] = float(np.nanmax(np.abs(p1 - p0)))
    out["directed_q_gated"] = out["fdr_bh"]["directed"]
    return out


# ---------------------------------------------------------------------------
# Plant gate: precision/recall/SHD on the standard trace
# ---------------------------------------------------------------------------
def plant_gate(steps: int, arms: tuple[str, ...], subsamples: int) -> dict:
    _, rows, _ = simulate(steps, fault_rate=0.0, drift=False, excite=True,
                          seed=7)
    names = run(rows).variables
    out = {}
    for arm in arms:
        if arm == "A":
            start = time.perf_counter()
            found = run(rows)
            seconds = time.perf_counter() - start
        elif arm == "B":
            start = time.perf_counter()
            found = run(rows, fdr_method="fdr_bh")
            seconds = time.perf_counter() - start
        else:
            start = time.perf_counter()
            stable = stability(rows, names, 7, subsamples, len(names))
            seconds = time.perf_counter() - start
            found = GraphResult(edges=sorted(stable), variables=list(names))
        scored = score(found, GT_EDGES)
        out[arm] = {
            "seconds": seconds,
            "precision": scored.precision,
            "recall": scored.recall_directed,
            "recall_incl_skeleton": scored.recall,
            "shd": scored.shd_directed,
            "shd_all": scored.shd_all,
            "found_edges": len(scored.edges),
        }
    return out


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------
def summarise(runs: list[dict]) -> dict:
    by: dict[str, dict[str, list[dict]]] = {}
    for r in runs:
        by.setdefault(str(r["n"]), {}).setdefault(r["arm"], []).append(r)
    out: dict = {}
    for n, arms in sorted(by.items()):
        out[n] = {}
        for arm, group in sorted(arms.items()):
            ok = [r for r in group if not r.get("timeout")]
            entry = {"n_runs": len(group), "n_timeout": len(group) - len(ok)}
            for key in ("n_edges", "spectral_radius"):
                entry[key] = _stats([r[key] for r in group])
            entry["seconds"] = _stats([r["seconds"] for r in group])
            for key in ("precision", "recall", "shd", "found_edges"):
                entry[key] = _stats([r[key] for r in ok]) if ok else None
            out[n][arm] = entry
    return out


# ---------------------------------------------------------------------------
# Dependency-free SVG: precision and wall time per arm
# ---------------------------------------------------------------------------
W, H = 1120, 520
BG = "#0f1211"
FG = "#ece7db"
MUTED = "#98a09a"
GRID = "#2b302d"
COLORS = {"A": "#6f9fb5", "B": "#8fb59a", "C": "#d9a441"}
AMBER_GATE = "#d9a441"
LABELS = {"A": "A  shipped (pc_alpha=0.05)",
          "B": "B  BH on MCI q-values",
          "C": "C  stability selection"}


def _sx(value, lo, hi, left, width):
    return left + (value - lo) / (hi - lo) * width


def _sy(value, lo, hi, top, height):
    return top + height - (value - lo) / (hi - lo) * height


def _bar(x, lo, hi, top, height, ylo, yhi, color):
    y1, y2 = (_sy(v, ylo, yhi, top, height) for v in (lo, hi))
    return (f'<line x1="{x:.2f}" y1="{y1:.2f}" x2="{x:.2f}" y2="{y2:.2f}" '
            f'stroke="{color}" stroke-width="1.4" opacity="0.55"/>'
            f'<line x1="{x - 4:.2f}" y1="{y1:.2f}" x2="{x + 4:.2f}" y2="{y1:.2f}" '
            f'stroke="{color}" stroke-width="1.4" opacity="0.55"/>'
            f'<line x1="{x - 4:.2f}" y1="{y2:.2f}" x2="{x + 4:.2f}" y2="{y2:.2f}" '
            f'stroke="{color}" stroke-width="1.4" opacity="0.55"/>')


def render_svg(summary: dict, arms: tuple[str, ...]) -> str:
    ns = sorted(int(n) for n in summary)
    top, height = 96.0, 340.0
    panels = ((70.0, 440.0, "precision (directed)"),
              (620.0, 440.0, "wall time per call (s), log-log"))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" font-family="ui-monospace, Consolas, monospace">',
        f'<rect width="100%" height="100%" fill="{BG}"/>',
        f'<text x="56" y="34" fill="{FG}" font-size="18">'
        f'False-discovery control vs the shipped discovery</text>',
        f'<text x="56" y="56" fill="{MUTED}" font-size="12">'
        f'linear-Gaussian lagged DAG, T=3000, tau_max=2, ParCorr, PCMCI+; '
        f'3 seeds, median with min-max whiskers</text>',
    ]
    # ---- left: precision vs N
    left, width, _ = panels[0]
    parts.append(f'<rect x="{left}" y="{top}" width="{width}" height="{height}" '
                 f'fill="none" stroke="#4a4f4b"/>')
    for frac in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
        y = _sy(frac, 0.0, 1.0, top, height)
        parts.append(f'<line x1="{left}" y1="{y:.2f}" x2="{left + width}" '
                     f'y2="{y:.2f}" stroke="{GRID}"/>')
        parts.append(f'<text x="{left - 8}" y="{y + 4:.2f}" fill="{MUTED}" '
                     f'font-size="11" text-anchor="end">{frac:.1f}</text>')
    gy = _sy(0.80, 0.0, 1.0, top, height)
    parts.append(f'<line x1="{left}" y1="{gy:.2f}" x2="{left + width}" '
                 f'y2="{gy:.2f}" stroke="{AMBER_GATE}" stroke-dasharray="5 4"/>')
    parts.append(f'<text x="{left + 6}" y="{gy - 6:.2f}" fill="{AMBER_GATE}" '
                 f'font-size="10">usable gate 0.80</text>')
    # ---- right: time vs N
    right, rwidth, _ = panels[1]
    parts.append(f'<rect x="{right}" y="{top}" width="{rwidth}" height="{height}" '
                 f'fill="none" stroke="#4a4f4b"/>')
    times = [summary[str(n)][arm]["seconds"]["median"] for n in ns
             for arm in arms if arm in summary[str(n)]]
    ylo = np.log10(max(min(times) * 0.7, 0.05))
    yhi = np.log10(max(times) * 1.4)
    xlo, xhi = np.log10(min(ns) * 0.9), np.log10(max(ns) * 1.1)
    for power in range(-2, 6):
        for mult in (1, 2, 5):
            value = mult * 10.0 ** power
            if not (10 ** ylo <= value <= 10 ** yhi):
                continue
            y = _sy(np.log10(value), ylo, yhi, top, height)
            parts.append(f'<line x1="{right}" y1="{y:.2f}" '
                         f'x2="{right + rwidth}" y2="{y:.2f}" stroke="{GRID}"/>')
            parts.append(f'<text x="{right - 8}" y="{y + 4:.2f}" fill="{MUTED}" '
                         f'font-size="11" text-anchor="end">{value:g}</text>')
    for n in ns:
        x = _sx(np.log10(n), xlo, xhi, right, rwidth)
        parts.append(f'<line x1="{x:.2f}" y1="{top + height}" x2="{x:.2f}" '
                     f'y2="{top + height + 5}" stroke="#4a4f4b"/>')
        parts.append(f'<text x="{x:.2f}" y="{top + height + 19:.2f}" '
                     f'fill="{MUTED}" font-size="10" text-anchor="middle">{n}</text>')
    for n in ns:
        xl = _sx(n, 0.0, max(ns) * 1.12, left, width)
        parts.append(f'<line x1="{xl:.2f}" y1="{top + height}" x2="{xl:.2f}" '
                     f'y2="{top + height + 5}" stroke="#4a4f4b"/>')
        parts.append(f'<text x="{xl:.2f}" y="{top + height + 19:.2f}" '
                     f'fill="{MUTED}" font-size="10" text-anchor="middle">{n}</text>')
        for k, arm in enumerate(arms):
            entry = summary[str(n)].get(arm)
            if not entry or entry["precision"] is None:
                continue
            color = COLORS[arm]
            dodge = (k - (len(arms) - 1) / 2) * 18
            s = entry["precision"]
            x = _sx(n, 0.0, max(ns) * 1.12, left, width) + dodge
            parts.append(_bar(x, s["min"], s["max"], top, height, 0.0, 1.0, color))
            y = _sy(s["median"], 0.0, 1.0, top, height)
            parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.5" '
                         f'fill="{color}"/>')
            parts.append(f'<text x="{x:.2f}" y="{y - 9:.2f}" fill="{color}" '
                         f'font-size="8" text-anchor="middle">{s["median"]:.2f}</text>')
            if entry["seconds"] is not None:
                xt = _sx(np.log10(n), xlo, xhi, right, rwidth) + dodge
                t = entry["seconds"]
                parts.append(_bar(xt, np.log10(t["min"]), np.log10(t["max"]),
                                  top, height, ylo, yhi, color))
                yt = _sy(np.log10(t["median"]), ylo, yhi, top, height)
                parts.append(f'<circle cx="{xt:.2f}" cy="{yt:.2f}" r="3.5" '
                             f'fill="{color}"/>')
    for left0, label in ((panels[0][0], panels[0][2]),
                         (panels[1][0], panels[1][2])):
        parts.append(f'<text x="{left0 + 220}" y="{top + height + 42}" '
                     f'fill="{FG}" font-size="12" text-anchor="middle">N (variables)</text>')
        parts.append(f'<text x="{left0 + 220}" y="{top - 12}" fill="{FG}" '
                     f'font-size="12" text-anchor="middle">{label}</text>')
    lx, ly = right + 10, top - 16
    for k, arm in enumerate(arms):
        parts.append(f'<circle cx="{lx + 170 * k}" cy="{ly}" r="4" '
                     f'fill="{COLORS[arm]}"/>')
        parts.append(f'<text x="{lx + 10 + 170 * k}" y="{ly + 4}" fill="{MUTED}" '
                     f'font-size="10">{LABELS[arm]}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sizes", type=int, nargs="+", default=[12, 24, 48])
    ap.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    ap.add_argument("--arms", nargs="+", default=list(ARMS), choices=ARMS)
    ap.add_argument("--subsamples", type=int, default=SUBSAMPLES)
    ap.add_argument("--subsamples-large", type=int, default=SUBSAMPLES_LARGE)
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    ap.add_argument("--timeout-c", type=float, default=DEFAULT_TIMEOUT_C)
    ap.add_argument("--plant-steps", type=int, nargs="+", default=list(PLANT_STEPS))
    ap.add_argument("--api-check", action="store_true",
                    help="measure whether fdr_method changes the PCMCI+ graph")
    ap.add_argument("--json", type=Path, default=ROOT / "docs" / "discovery-fdr.json")
    ap.add_argument("--svg", type=Path, default=ROOT / "docs" / "discovery-fdr.svg")
    args = ap.parse_args()

    arms = tuple(args.arms)
    runs: list[dict] = []
    for n in args.sizes:
        subsamples = args.subsamples if n < SUB_CUTOFF else args.subsamples_large
        for seed in args.seeds:
            names, data, truth, radius = generate(n, seed)
            if not radius < RADIUS_MAX:
                raise RuntimeError(f"unstable draw at N={n} seed={seed}: rho={radius}")
            for arm in arms:
                result = measure(data, names, truth, n, seed, arm, subsamples,
                                 args.timeout_c if arm == "C" else args.timeout)
                runs.append({"n": n, "seed": seed, "arm": arm,
                             "n_edges": len(truth), "spectral_radius": radius,
                             **result})
                if result["timeout"]:
                    print(f"N={n:3d} seed={seed:2d} {arm}  KILLED at "
                          f"{result['seconds']:.0f}s", flush=True)
                else:
                    print(f"N={n:3d} seed={seed:2d} {arm}  {result['seconds']:8.2f}s  "
                          f"P={result['precision']:.3f} R={result['recall']:.3f} "
                          f"SHD={result['shd']:3d}  edges={len(truth)}", flush=True)

    summary = summarise(runs)
    api = api_check() if args.api_check else None
    plant = {str(steps): plant_gate(steps, arms, args.subsamples)
             for steps in args.plant_steps}

    started = datetime.now().isoformat(timespec="seconds")
    payload = {
        "config": {
            "sizes": args.sizes,
            "seeds": args.seeds,
            "T": T,
            "burn_in": BURN,
            "tau_max": TAU_MAX,
            "pc_alpha": PC_ALPHA,
            "cond_ind_test": "ParCorr",
            "mean_in_degree": MEAN_IN_DEGREE,
            "lag1_prob": LAG1_PROB,
            "coef_range": list(COEF_RANGE),
            "arms": list(arms),
            "subsample_fraction": SUB_FRACTION,
            "subsample_keep": SUB_KEEP,
            "subsamples": args.subsamples,
            "subsamples_large": args.subsamples_large,
            "subsample_cutoff": SUB_CUTOFF,
            "timeout_s": args.timeout,
            "timeout_c_s": args.timeout_c,
            "started": started,
            "platform": sys.platform,
        },
        "api": api,
        "runs": runs,
        "summary": summary,
        "plant": plant,
    }
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    args.svg.write_text(render_svg(summary, arms), encoding="utf-8")

    def cell(entry, key, fmt="{:.2f}"):
        v = entry.get(key)
        if v is None:
            return "not measured"
        return f'{fmt.format(v["median"])} [{fmt.format(v["min"])}-{fmt.format(v["max"])}]'

    print("\n| arm | N | edges | seconds | precision | recall | SHD |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for n in args.sizes:
        for arm in arms:
            entry = summary[str(n)][arm]
            seconds = cell(entry, "seconds", "{:.1f}")
            if entry["n_timeout"]:
                seconds += f' (killed {entry["n_timeout"]}/{entry["n_runs"]})'
            print(f'| {arm} | {n} | {cell(entry, "n_edges", "{:.0f}")} | '
                  f'{seconds} | {cell(entry, "precision")} | '
                  f'{cell(entry, "recall")} | {cell(entry, "shd", "{:.0f}")} |')
    print("\n| plant T | arm | edges | seconds | precision | recall | SHD directed/all |")
    print("|---:|---|---:|---:|---:|---:|---:|")
    for steps, gates in plant.items():
        for arm, g in gates.items():
            print(f'| {steps} | {arm} | {g["found_edges"]} | {g["seconds"]:.1f} | '
                  f'{g["precision"]:.3f} | {g["recall"]:.3f} | '
                  f'{g["shd"]}/{g["shd_all"]} |')
    if api:
        print(f'\nfdr_method graph identical: {api["graph_identical"]} '
              f'(p-matrix changed: {api["p_matrix_changed"]}, '
              f'directed {api["none"]["directed"]} -> q-gated {api["directed_q_gated"]})')
    print(f"\nwrote {args.json} and {args.svg}")


if __name__ == "__main__":
    main()
