r"""Does the recovered graph localise the channel a fault entered through?

The plant has three fault mechanisms that perturb only dynamics or
observations, never the edge set:

* ``clog``  - the filter ramps shut (the original fault);
* ``wear``  - pump efficiency decays, so flow falls, vibration and pump power
  rise, and the pump is driven faster to hold flow;
* ``bias``  - the pressure transducer drifts and then sticks.

The graph is discovered once on a clean stationary trace, because the faults
do not change structure. Each fault trace then gets a per-channel anomaly
score (mean of the last 100 steps in pre-fault standard deviations). The graph
attribution picks the anomalous channel with no anomalous ancestor whose
descendants carry the anomaly. The correlation-only baseline picks the single
most anomalous channel and ignores the graph.

A negative result is a result: if two mechanisms produce the same signature,
the confusion matrix says so and nothing here tunes it away.

Run:
    .\.venv\Scripts\python.exe scripts\fault_rca.py
    .\.venv\Scripts\python.exe scripts\fault_rca.py --seeds 20 --json docs\fault-modes.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.discover import run  # noqa: E402
from sim.plant import OBSERVED, simulate  # noqa: E402

FAULTS = ("clog", "wear", "bias")
ROOT = {"clog": "filter_clog", "wear": "pump_rpm", "bias": "pressure"}
SEEDS = tuple(range(1, 21))
STEPS = 600
FAULT_FROM = 120
FAULT_RATE = 0.0016
WINDOW = 100
Z_MIN = 3.0
DISCOVERY_STEPS = 4000
SIGNATURE_CHANNELS = (
    "filter_clog", "pump_rpm", "coolant_flow", "pressure",
    "supply_temp", "vibration", "power_draw", "risk_index",
)


def anomaly_scores(rows: list[dict[str, float]]) -> dict[str, float]:
    """Last-window mean in pre-fault standard deviations, per channel."""
    pre = rows[:FAULT_FROM - 1]
    post = rows[-WINDOW:]
    scores: dict[str, float] = {}
    for v in OBSERVED:
        a = np.asarray([r[v] for r in pre], dtype=float)
        b = np.asarray([r[v] for r in post], dtype=float)
        sd = float(a.std())
        delta = abs(float(b.mean() - a.mean()))
        # A channel that never moved before the fault has no finite z. Any
        # shift is still an anomaly; no shift is not.
        scores[v] = 0.0 if delta < 1e-12 else (delta / sd if sd > 1e-12 else float("inf"))
    return scores


def _adjacency(edges) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    parents: dict[str, set[str]] = {}
    children: dict[str, set[str]] = {}
    for src, dst, _lag in edges:
        parents.setdefault(dst, set()).add(src)
        children.setdefault(src, set()).add(dst)
    return parents, children


def _reachable(start: str, nxt: dict[str, set[str]]) -> set[str]:
    seen: set[str] = set()
    stack = list(nxt.get(start, ()))
    while stack:
        v = stack.pop()
        if v in seen:
            continue
        seen.add(v)
        stack.extend(nxt.get(v, ()))
    return seen


def graph_root(scores: dict[str, float], edges,
               z_min: float = Z_MIN) -> str | None:
    """Anomalous channel with no anomalous ancestor, deepest anomaly first."""
    anomalous = {v for v, z in scores.items() if z >= z_min}
    if not anomalous:
        return None
    parents, children = _adjacency(edges)
    roots = [v for v in anomalous
             if not (_reachable(v, parents) & anomalous)]
    if not roots:
        return None
    # "whose descendants carry the anomaly": prefer a root that explains
    # downstream channels, then the strongest such root.
    supported = [v for v in roots if _reachable(v, children) & anomalous]
    pool = supported or roots
    return max(pool, key=lambda v: (
        sum(scores[d] for d in _reachable(v, children) & anomalous), scores[v]))


def top_channel(scores: dict[str, float]) -> str:
    return max(scores, key=scores.get)


def confusion(preds: dict[str, list[str | None]]) -> dict[str, dict[str, int]]:
    used = set(ROOT.values())
    for truth in FAULTS:
        used.update(p for p in preds[truth] if p)
    labels = [v for v in OBSERVED if v in used] + ["none"]
    table = {truth: {pred: 0 for pred in labels} for truth in FAULTS}
    for truth in FAULTS:
        for p in preds[truth]:
            table[truth][p or "none"] += 1
    return table


def _print_matrix(title: str, table: dict[str, dict[str, int]]) -> None:
    labels = list(next(iter(table.values())))
    print(f"  {title}")
    print("    true\\pred " + " ".join(f"{p:>9s}" for p in labels))
    for truth, row in table.items():
        print(f"    {truth:9s} " + " ".join(
            f"{row[p]:9d}" for p in labels))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, default=len(SEEDS))
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args(argv)
    seeds = SEEDS[:args.seeds]

    _, clean, _ = simulate(DISCOVERY_STEPS, fault_rate=0.0, drift=False, excite=True)
    graph = run(clean, "pcmci")
    print(f"discovery: {DISCOVERY_STEPS} clean stationary steps -> "
          f"{len(graph.edges)} directed edges")
    print(f"fault traces: {len(seeds)} seeds x {STEPS} steps, "
          f"severity {FAULT_RATE}/step, onset t={FAULT_FROM}")

    scores: dict[str, list[dict[str, float]]] = {kind: [] for kind in FAULTS}
    graph_preds: dict[str, list[str | None]] = {kind: [] for kind in FAULTS}
    corr_preds: dict[str, list[str | None]] = {kind: [] for kind in FAULTS}
    for kind in FAULTS:
        for seed in seeds:
            _, rows, _ = simulate(
                STEPS, fault=kind, fault_rate=FAULT_RATE, fault_from=FAULT_FROM,
                drift=False, excite=True, seed=seed)
            z = anomaly_scores(rows)
            scores[kind].append(z)
            graph_preds[kind].append(graph_root(z, graph.edges))
            corr_preds[kind].append(top_channel(z))

    graph_table = confusion(graph_preds)
    corr_table = confusion(corr_preds)
    result = {"discovery_edges": len(graph.edges), "seeds": len(seeds),
              "fault_rate": FAULT_RATE, "z_min": Z_MIN, "per_fault": {}}
    print("\nsignature (median z across seeds)")
    header = "  fault      " + " ".join(f"{v:>12s}" for v in SIGNATURE_CHANNELS)
    print(header)
    for kind in FAULTS:
        med = {v: float(np.median([s[v] for s in scores[kind]]))
               for v in SIGNATURE_CHANNELS}
        print(f"  {kind:9s}  " + " ".join(
            f"{med[v]:12.1f}" for v in SIGNATURE_CHANNELS))
        result["per_fault"][kind] = {
            "root": ROOT[kind],
            "signature_median_z": med,
            "graph_accuracy": sum(p == ROOT[kind] for p in graph_preds[kind]) / len(seeds),
            "correlation_accuracy": sum(p == ROOT[kind] for p in corr_preds[kind]) / len(seeds),
            "graph_confusion": graph_table[kind],
            "correlation_confusion": corr_table[kind],
        }

    overall_graph = sum(p == ROOT[k] for k in FAULTS for p in graph_preds[k])
    overall_corr = sum(p == ROOT[k] for k in FAULTS for p in corr_preds[k])
    total = len(FAULTS) * len(seeds)
    print(f"\nroot-cause accuracy: graph {overall_graph}/{total} = "
          f"{overall_graph/total:.2f}; correlation-only {overall_corr}/{total} = "
          f"{overall_corr/total:.2f}")
    for kind in FAULTS:
        g = result["per_fault"][kind]
        print(f"\n{kind} (root {ROOT[kind]})")
        print(f"  graph accuracy       {g['graph_accuracy']:.2f}")
        print(f"  correlation accuracy {g['correlation_accuracy']:.2f}")
        _print_matrix("graph confusion", {kind: g["graph_confusion"]})
        _print_matrix("correlation confusion", {kind: g["correlation_confusion"]})

    result["overall_graph_accuracy"] = overall_graph / total
    result["overall_correlation_accuracy"] = overall_corr / total
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
