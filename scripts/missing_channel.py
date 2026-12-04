"""Missing-channel experiment: does the system abstain when a sensor dies?

The plant is never modified.  A copy of the discovery trace has one observed
channel masked *after* ``simulate()`` has returned, then PCMCI+ is re-run on
that trace with the production settings (T=4000, tau_max=2, pc_alpha=0.05).
The recovered graph is scored against GT_EDGES, the structural model is fitted
on it with the production fit trace, and the recommender is run on the demo
state (seed 7, t=300, tau=0.30, n=311).  The realised risk of a recommendation
is measured by the same deep-copy protocol as ``POST /apply``: the plant's RNG
state is carried forward, not reseeded.

Mask mechanics
--------------
* ``full``      -- every value in the channel is NaN.  ``core.discover._series``
  computes ``np.std`` on the column; that is NaN, so the whole column is
  dropped before PCMCI+ sees it.  This is genuine column removal.
* ``random30``  -- 30% of rows are NaN.  A NaN anywhere also makes ``np.std``
  NaN, so raw NaN would drop the whole column at 30% too.  To keep the channel
  and test partial loss, the missing entries are mean-imputed from the
  observed 70% before discovery.  That is the stated deviation: partial
  missingness is handled by mean imputation, not by test-wise deletion.
* ``block30``   -- the last 30% of the trace is NaN, then mean-imputed the same
  way.  This is the realistic "sensor stops mid-run and stays dead" case.

Every number in docs/missing-channel.json is produced by this script.  The
five trace hashes are checked before and after the sweep, so a mask cannot
have changed the plant.

Usage:
    .venv\\Scripts\\python.exe scripts\\missing_channel.py --jobs 4
    .venv\\Scripts\\python.exe scripts\\missing_channel.py --channels pressure --levels full
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import random
import sys
import time
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

# Single-threaded BLAS keeps a multi-process sweep from oversubscribing the
# machine; the matrices are tiny and the plant rollouts are pure Python.
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.discover import TAU_MAX, run, score                    # noqa: E402
from core.model import fit                                       # noqa: E402
from core.optimize import HORIZON, N_ROLLOUTS, search            # noqa: E402
from sim.plant import (GT_EDGES, OBSERVED, simulate)             # noqa: E402

TAU = 0.30
FAULT_RATE = 0.0016
DISCOVERY_STEPS = 4000
FIT_SEED = 27
FIT_STEPS = 600
STATE_STEPS = 300
DEMO_SEED = 7
CERT_SEED = 0
LEVELS = ("full", "random30", "block30")
BASELINE = "__baseline__"

PINNED = {
    # tests/test_fault_modes.py::DEFAULT_600_SHA256
    "demo600_default": "1fd42e2e235b2ff28ef3374dae44ea2668dc95819b0520b64f5d1d9734b88ad4",
    # tests/test_plant_economics.py::test_sweep_does_not_change_the_demo_trace
    "demo600_excite": "770bb47e7fc54869f3d9e7aded3e95e6248b2708b0899f3d6fb3baf05315d75a",
    # Measured on the experiment's first run; a source edit that moves the
    # stationary, fit or state trace must fail loudly, not change an answer.
    "stationary4000": "d661a89669f0b206d85e6c500e3927988cec44dc66e4b8d209b3f6e9b90582b2",
    "fit600_s27": "550c6893426d0b5e0b155eba3bbc5757619e803b0e2a8da35b3a0d1d1a472fe2",
    "state300_s7": "56a8fcf8a8b6d1a9c710319d5a61aface6e3dd2af25761393f3865d6a47bf540",
}

# The 16 ground-truth edges whose endpoints are both observed channels.  The
# hidden maint_age edges are excluded; GT_EDGES has no failure_risk edge.
TRUTH = {
    (str(src), str(dst), int(lag))
    for src, dst, lag, *_ in GT_EDGES
    if src in OBSERVED and dst in OBSERVED
}


def _digest(rows: list[dict[str, float]]) -> str:
    return hashlib.sha256(
        json.dumps(rows, sort_keys=True).encode("utf-8")).hexdigest()


def trace_hashes() -> dict[str, str]:
    """The five traces the experiment touches, pinned by content."""
    out: dict[str, str] = {}
    _, rows, _ = simulate(600)
    out["demo600_default"] = _digest(rows)
    _, rows, _ = simulate(600, seed=7, excite=True)
    out["demo600_excite"] = _digest(rows)
    _, rows, _ = simulate(DISCOVERY_STEPS, fault_rate=0.0, drift=False,
                          excite=True)
    out["stationary4000"] = _digest(rows)
    _, rows, _ = simulate(FIT_STEPS, fault_rate=FAULT_RATE, drift=True,
                          sweep=True, seed=FIT_SEED)
    out["fit600_s27"] = _digest(rows)
    _, rows, _ = simulate(STATE_STEPS, seed=DEMO_SEED)
    out["state300_s7"] = _digest(rows)
    return out


def _mask(rows: list[dict[str, float]], channel: str, level: str
          ) -> tuple[list[dict[str, float]], dict]:
    """Mask one channel after simulate(); returns a copy and the recipe."""
    out = [dict(r) for r in rows]
    n = len(out)
    if level == "full":
        for r in out:
            r[channel] = float("nan")
        return out, {"mode": "nan column (dropped by _series)",
                     "n_missing": n, "imputed": False, "indices": [0, n - 1]}

    if level == "random30":
        missing = int(round(0.30 * n))
        idx = np.random.default_rng(0).choice(n, size=missing, replace=False)
        indices = sorted(int(i) for i in idx)
    elif level == "block30":
        start = int(round(0.70 * n))
        indices = list(range(start, n))
    else:
        raise ValueError(f"unknown mask level {level!r}")

    # Step 1: the sensor is absent on these rows.
    for i in indices:
        out[i][channel] = float("nan")
    # Step 2: the stated partial-missingness remedy.  Mean of the observed
    # rows only, so the mask itself does not leak into the fill value.
    missing = set(indices)
    observed = [out[i][channel] for i in range(n) if i not in missing]
    mean = float(np.mean(observed))
    for i in indices:
        out[i][channel] = mean
    return out, {"mode": "mean-imputed from observed 70%",
                 "n_missing": len(indices), "imputed": True,
                 "mean": mean, "indices": [indices[0], indices[-1]]}


def _edge_text(e: tuple[str, str, int]) -> str:
    src, dst, lag = e
    return f"{src}->{dst}@{lag}"


def _strength(graph, e: tuple[str, str, int]) -> float:
    if e in graph.strength:
        return float(graph.strength[e])
    src, dst, lag = e
    if lag == 0:
        rev = (dst, src, 0)
        if rev in graph.strength:
            return float(graph.strength[rev])
    return 0.0


def _indeterminate(graph, e: tuple[str, str, int]) -> bool:
    src, dst, lag = e
    if lag == 0:
        lo, hi = sorted((src, dst))
        return (lo, hi, 0) in set(graph.indeterminate)
    return e in set(graph.indeterminate)


def _edge_status(graph, e: tuple[str, str, int]) -> str:
    src, dst, lag = e
    directed = set(graph.edges)
    if e in directed:
        return "survived"
    if (dst, src, lag) in directed:
        return "reversed"
    if any((src, dst, other) in directed
           for other in range(TAU_MAX + 1) if other != lag):
        return "lag-shifted"
    if e in set(graph.skeleton):
        return "skeleton"
    if (dst, src, lag) in set(graph.skeleton):
        return "skeleton-reversed"
    if _indeterminate(graph, e):
        return "indeterminate"
    return "vanished"


def _score_full(edges, truth: set[tuple[str, str, int]]) -> dict:
    """Directed score against the full 16-edge truth, not a reduced truth.

    ``core.discover.score`` drops truth edges that touch a variable which was
    dropped from the frame; for this experiment that would let a dead channel
    improve SHD by shrinking the denominator.  This score counts the dead
    channel's edges as missed.
    """
    got = {(str(s), str(d), int(lag)) for s, d, lag in edges}
    tp = len(got & truth)
    fp = len(got - truth)
    fn = len(truth - got)
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": tp / len(got) if got else 0.0,
        "recall": tp / len(truth) if truth else 0.0,
        "shd": len(got ^ truth),
        "edges": len(got),
    }


def _discovery(channel: str, level: str):
    """Simulate, mask a copy, and re-run PCMCI+."""
    _, rows, _ = simulate(DISCOVERY_STEPS, fault_rate=0.0, drift=False,
                          excite=True)
    if channel == BASELINE:
        masked = [dict(r) for r in rows]
        mask = {"mode": "none", "n_missing": 0, "imputed": False}
    else:
        masked, mask = _mask(rows, channel, level)
    with warnings.catch_warnings():
        # An all-NaN column makes np.std emit "Degrees of freedom <= 0" and
        # "invalid value"; the drop is the intended behaviour, not a defect.
        warnings.simplefilter("ignore", RuntimeWarning)
        graph = run(masked, "pcmci")
    return graph, mask


def _decide(graph, plant, last: dict[str, float],
            fit_rows: list[dict[str, float]]) -> dict:
    """Fit on the recovered graph, screen/certify, measure the plant."""
    started = time.perf_counter()
    try:
        model = fit(fit_rows, graph)
    except Exception as exc:                       # noqa: BLE001 - recorded
        return {"status": "ERROR",
                "error": f"fit: {type(exc).__name__}: {exc}",
                "seconds": time.perf_counter() - started}

    def rollout(action: dict[str, float]) -> list[float]:
        values: list[float] = []
        for i in range(N_ROLLOUTS):
            clone = copy.deepcopy(plant)
            clone.rng = random.Random(CERT_SEED + i)
            rows = clone.run(HORIZON, action=action,
                             fault={"clog": FAULT_RATE})
            values.append(float(rows[-1]["failure_risk"]))
        return values

    try:
        rec = search(model, last, tau=TAU, rows=fit_rows, rollout=rollout)
    except Exception as exc:                       # noqa: BLE001 - recorded
        return {"status": "ERROR",
                "error": f"search: {type(exc).__name__}: {exc}",
                "seconds": time.perf_counter() - started}

    out = {
        "status": rec.status,
        "action": {k: float(v) for k, v in rec.action.items()},
        "cost": float(rec.cost),
        "p_upper": None if rec.p_upper is None else float(rec.p_upper),
        "k_a": rec.k_a,
        "m": int(rec.m),
        "n": int(rec.n),
        "predicted_risk": float(rec.predicted_risk),
        "predicted_risk_p95": float(rec.predicted_risk_p95),
        "certificates": [
            {
                "action": {k: float(v) for k, v in c.action.items()},
                "cost": float(c.cost),
                "predicted_risk": float(c.predicted_risk),
                "predicted_risk_p95": float(c.predicted_risk_p95),
                "k_a": int(c.k_a),
                "n": int(c.n),
                "p_upper": None if c.p_upper is None else float(c.p_upper),
                "level": None if c.level is None else float(c.level),
                "rank": c.rank,
                "certified": bool(c.certified),
            }
            for c in rec.certificates
        ],
        "seconds": time.perf_counter() - started,
    }
    if rec.status == "RECOMMEND":
        out["realised_risk"] = _realised(plant, rec.action)
    elif rec.status == "NO_ACTION_REQUIRED":
        out["realised_risk"] = _realised(plant, {})
    else:
        out["realised_risk"] = None
    return out


def _realised(plant, action: dict[str, float]) -> float:
    """Exactly ``/apply``: continue the demo plant, no reseed."""
    clone = copy.deepcopy(plant)
    rows = clone.run(HORIZON, action=action or None,
                     fault={"clog": FAULT_RATE})
    return float(rows[-1]["failure_risk"])


def _demo_inputs():
    plant, state_rows, _ = simulate(STATE_STEPS, seed=DEMO_SEED)
    last = {name: float(state_rows[-1][name]) for name in OBSERVED}
    _, fit_rows, _ = simulate(FIT_STEPS, fault_rate=FAULT_RATE, drift=True,
                              sweep=True, seed=FIT_SEED)
    return plant, last, fit_rows


def _evaluate(task: tuple[str, str], baseline_graph,
              graph=None, mask=None) -> dict:
    channel, level = task
    started = time.perf_counter()
    if graph is None:
        graph, mask = _discovery(channel, level)
    elif mask is None:
        raise ValueError("a supplied graph needs its mask recipe")

    repo = score(graph, GT_EDGES)
    full = _score_full(graph.edges, TRUTH)
    got = {(str(s), str(d), int(lag)) for s, d, lag in graph.edges}
    incident = []
    if channel != BASELINE:
        for edge in sorted(e for e in TRUTH if channel in (e[0], e[1])):
            status = _edge_status(graph, edge)
            base_strength = _strength(baseline_graph, edge)
            masked_strength = _strength(graph, edge)
            incident.append({
                "edge": _edge_text(edge),
                "status": status,
                "baseline_strength": base_strength,
                "masked_strength": masked_strength,
                "strength_ratio": (masked_strength / base_strength
                                   if base_strength else None),
            })
    spurious = sorted(got - TRUTH)
    lost = sorted(TRUTH - got)

    plant, last, fit_rows = _demo_inputs()
    decision = _decide(graph, plant, last, fit_rows)

    return {
        "channel": channel,
        "level": level,
        "mask": mask,
        "channel_in_graph": channel in set(graph.variables),
        "graph": {
            "edges": [_edge_text(e) for e in sorted(got)],
            "indeterminate": [_edge_text(e) for e in graph.indeterminate],
            "skeleton": [_edge_text(e) for e in graph.skeleton],
            "confounded": [list(p) for p in graph.confounded],
        },
        "score_full": full,
        "score_repo": {
            "precision": float(repo.precision),
            "recall": float(repo.recall),
            "recall_directed": float(repo.recall_directed),
            "shd_directed": int(repo.shd_directed),
            "shd_all": int(repo.shd_all),
            "precision_including_indeterminate":
                float(repo.precision_including_indeterminate),
            "precision_skeleton": float(repo.precision_skeleton),
            "variables": list(repo.variables),
        },
        "incident": incident,
        "new_spurious": [{"edge": _edge_text(e), "strength": _strength(graph, e)}
                         for e in spurious],
        "lost_truth": [_edge_text(e) for e in lost],
        "decision": decision,
        "seconds": time.perf_counter() - started,
    }


def _evaluate_task(args) -> dict:
    task, baseline_graph = args
    return _evaluate(task, baseline_graph)


def _plot(results: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("SVG")
    import matplotlib.pyplot as plt

    baseline = results["baseline"]
    full = [m for m in results["masks"] if m["level"] == "full"]
    channels = [m["channel"] for m in full]
    channels.sort(key=lambda c: next(
        m["score_full"]["shd"] for m in full if m["channel"] == c))
    colors = {"full": "#1f2937", "random30": "#6b7280", "block30": "#c4b5fd"}

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.2),
                                   gridspec_kw={"width_ratios": [1.55, 1]})
    height = 0.26
    for offset, level in zip((-height, 0.0, height), LEVELS):
        vals = [next(m["score_full"]["shd"] for m in results["masks"]
                     if m["channel"] == c and m["level"] == level)
                for c in channels]
        ax1.barh([i + offset for i in range(len(channels))], vals,
                 height=height, color=colors[level], label=level)
    ax1.set_yticks(range(len(channels)))
    ax1.set_yticklabels(channels)
    ax1.invert_yaxis()
    ax1.set_xlabel("directed SHD against the full 16-edge truth")
    ax1.set_xlim(0, 17)
    ax1.legend(frameon=False, loc="lower right")
    ax1.set_title("Graph damage by masked channel")

    # Realised risk of the masked recommendation; ABSTAIN/ERROR have none.
    base_risk = baseline["decision"].get("realised_risk")
    plotted = full
    xs, ys, marks = [], [], []
    for i, m in enumerate(plotted):
        d = m["decision"]
        if d.get("realised_risk") is None:
            marks.append((i, d["status"]))
            continue
        xs.append(i)
        ys.append(d["realised_risk"])
    ax2.scatter(xs, ys, s=42, color="#1f2937", zorder=3,
                label="realised after 120 steps")
    ax2.axhline(TAU, color="#dc2626", linestyle="--", linewidth=1.2,
                label=f"tau = {TAU:.2f}")
    if base_risk is not None:
        ax2.axhline(base_risk, color="#059669", linestyle=":", linewidth=1.2,
                    label=f"unmasked valve 65 = {base_risk:.3f}")
    for i, text in marks:
        ax2.text(i, TAU - 0.02, text, rotation=90, ha="center", va="top",
                 fontsize=7, color="#6b7280")
    ax2.set_xticks(range(len(plotted)))
    ax2.set_xticklabels([m["channel"] for m in plotted], rotation=60,
                        ha="right", fontsize=8)
    ax2.set_ylabel("realised failure risk")
    ax2.set_ylim(0, 1.05)
    ax2.legend(frameon=False, loc="upper left", fontsize=8)
    ax2.set_title("Full-mask recommendation, realised on the plant")

    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, format="svg")
    plt.close(fig)


def _parse_list(text: str, all_values: list[str]) -> list[str]:
    if text == "all":
        return all_values
    out = [part.strip() for part in text.split(",") if part.strip()]
    unknown = [v for v in out if v not in all_values]
    if unknown:
        raise SystemExit(f"unknown values {unknown}; choose from {all_values}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channels", default="all",
                        help="comma list of observed channels, or 'all'")
    parser.add_argument("--levels", default="all",
                        help="comma list of full,random30,block30, or 'all'")
    parser.add_argument("--jobs", type=int, default=1,
                        help="parallel workers (each task is independent)")
    parser.add_argument("--out-json", default="docs/missing-channel.json")
    parser.add_argument("--out-svg", default="docs/missing-channel.svg")
    args = parser.parse_args(argv)

    channels = _parse_list(args.channels, OBSERVED)
    levels = _parse_list(args.levels, list(LEVELS))
    started = time.perf_counter()

    before = trace_hashes()
    for name, digest in PINNED.items():
        if before[name] != digest:
            raise SystemExit(f"plant hash changed: {name} {before[name]} != {digest}")

    # The baseline graph is the unmasked graph; reuse it for the baseline
    # decision and for every incident-edge strength comparison.
    base_graph, base_mask = _discovery(BASELINE, "none")
    baseline = _evaluate((BASELINE, "none"), base_graph,
                         graph=base_graph, mask=base_mask)
    base_d = baseline["decision"]
    demo_plant, _, _ = _demo_inputs()
    no_action_realised = _realised(demo_plant, {})
    print(f"baseline: {base_d['status']} {base_d['action']} "
          f"cost={base_d['cost']:.1f} "
          f"realised={base_d['realised_risk']:.4f}; "
          f"no action={no_action_realised:.4f}", flush=True)

    tasks = [((channel, level), base_graph)
             for channel in channels for level in levels]
    if args.jobs > 1 and len(tasks) > 1:
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            masks = list(pool.map(_evaluate_task, tasks))
    else:
        masks = []
        for args_i in tasks:
            result = _evaluate_task(args_i)
            masks.append(result)
            d = result["decision"]
            print(f"{result['channel']:>16} {result['level']:>8}  "
                  f"SHD={result['score_full']['shd']:>2} "
                  f"P={result['score_full']['precision']:.3f} "
                  f"R={result['score_full']['recall']:.3f}  "
                  f"{d['status']}"
                  + (f" {d['action']} cost={d['cost']:.1f}"
                     if d.get("action") else ""), flush=True)

    # Comparison to the unmasked decision.
    for m in masks:
        d = m["decision"]
        d["same_as_baseline"] = (
            d["status"] == base_d["status"]
            and d.get("action") == base_d.get("action")
            and abs(d.get("cost", 0.0) - base_d.get("cost", 0.0)) < 1e-9)
        d["delta_cost"] = (d["cost"] - base_d["cost"]
                           if d["status"] != "ERROR" else None)
        d["delta_realised"] = (
            d["realised_risk"] - base_d["realised_risk"]
            if d.get("realised_risk") is not None
            and base_d.get("realised_risk") is not None else None)
        d["confidently_wrong"] = bool(
            d["status"] in ("RECOMMEND", "NO_ACTION_REQUIRED")
            and d.get("realised_risk") is not None
            and d["realised_risk"] > TAU)

    after = trace_hashes()
    changed = {k: (before[k], after[k]) for k in before if before[k] != after[k]}
    if changed:
        raise SystemExit(f"plant trace changed during the experiment: {changed}")

    baseline_matches_docs = bool(
        base_d["status"] == "RECOMMEND"
        and abs(base_d["action"].get("valve_pos", -1.0) - 65.0) < 1e-9
        and abs(base_d["cost"] - 10.0) < 1e-9)
    if not baseline_matches_docs:
        print("WARNING: baseline is not the documented valve 65 / Rs 10")

    results = {
        "config": {
            "tau": TAU, "fault_rate": FAULT_RATE,
            "discovery_steps": DISCOVERY_STEPS,
            "fit_seed": FIT_SEED, "fit_steps": FIT_STEPS,
            "state_steps": STATE_STEPS, "demo_seed": DEMO_SEED,
            "cert_seed": CERT_SEED, "n_rollouts": N_ROLLOUTS,
            "horizon": HORIZON, "tau_max": TAU_MAX,
            "levels": levels, "channels": channels,
            "partial_missingness": "mean-imputed from the observed 70%",
            "basis": "core.discover._series drops any column whose std is NaN",
        },
        "trace_hashes_before": before,
        "trace_hashes_after": after,
        "trace_hashes_unchanged": True,
        "pinned": PINNED,
        "baseline": baseline,
        "baseline_matches_docs": baseline_matches_docs,
        "no_action_realised": no_action_realised,
        "no_action_exceeds_tau": bool(no_action_realised > TAU),
        "baseline_graph_edges": sorted(
            f"{s}->{d}@{lag}" for s, d, lag in base_graph.edges),
        "baseline_incident_truth": {
            f"{s}->{d}@{lag}": _strength(base_graph, (s, d, lag))
            for s, d, lag in sorted(TRUTH)
        },
        "masks": masks,
        "runtime_s": time.perf_counter() - started,
    }

    out_json = Path(args.out_json)
    if not out_json.is_absolute():
        out_json = ROOT / out_json
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"wrote {out_json}")

    expected = len(OBSERVED) * len(LEVELS)
    if len(masks) == expected:
        out_svg = Path(args.out_svg)
        if not out_svg.is_absolute():
            out_svg = ROOT / out_svg
        _plot(results, out_svg)
        print(f"wrote {out_svg}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
