"""Attribution on causRCA fault runs, against the labelled caused variable.

The discovery transfer test (``tier2_causrca.py``) shows what our PCMCI+ recovers
from causRCA data. This script scores the other half of the pipeline: given a
fault run and a graph, does ``fault_rca.graph_root`` return the variable causRCA
labels as the cause?

Protocol
--------
For every ``exp_*/run_*`` under the subsystem's ``exp_*`` directory (all 100
runs, not only the discovery selection):

* labels are causRCA's ``manipulatedVars`` from ``exp_*_description.json``.
  These are the variables their own RCA evaluation scores
  (``eval/rca/rca_eval.py``: ``ground_truth_vars = true_data["manipulatedVars"]``).
  A run may label two or three variables; top-k counts a hit if any of them is
  in the top k, and MAP@k follows their ``calculate_apk`` (each true variable
  found adds precision@rank, divided by ``min(len(true), k)``). A strict
  "all labels in top-3" column is reported as well.
* ``cause_start_at`` and ``diagnosis_at`` come from ``causes.json``. The pre
  window is 60 s immediately before onset; the post window is at most 60 s
  ending at diagnosis and never starts before onset. A 500 ms zero-order-hold
  grid is built with ``tier2_causrca._resample``.
* two anomaly scores share one protocol and one gate, selected by ``--score``:
  ``mean-shift`` (the default, ``fault_rca``'s) is each channel's mean shift in
  pre-fault standard deviations; ``type-aware`` classifies each channel by its
  own pre-fault values. More than two distinct values is continuous and keeps
  the mean-shift z. At most two is a flag: the occupancy rate of the non-normal
  level is compared between the two windows by Fisher's exact two-proportion
  test, and its two-sided p is converted to the equivalent normal z,
  ``norm.isf(p / 2)``. A gate on that z is a gate on p, so a flag with a large
  occupancy change can clear the same bar as an analog mean shift.
* the gate is ``Z_MIN = 3.0`` from ``fault_rca``; it is not tuned here. In
  ``type-aware`` mode it is stated once as the two-sided nominal level
  ``ALPHA = 2 * norm.sf(3.0) = 0.0027`` and applied to all three subsystems.
  The p-to-z conversion is exact (the p-value is Fisher's), not a normal
  approximation of the two-proportion test.
* ``graph_root`` is ``fault_rca``'s rule: keep the gated channels, reject any
  with an anomalous ancestor, and among the remaining roots take the one whose
  descendants carry the most anomaly, then its own |z|. In mean-shift mode many
  binary channels have zero pre-fault variance, so a flip gives z = inf and
  mass = inf; the type-aware mode replaces those ties with finite exact
  evidence. Residual ties are broken by the number of anomalous descendants,
  then the earlier first change, then the channel name. This only resolves
  exact ties; it is not a re-ranking. First change for a flag is the first
  sample at or after onset that leaves the pre-fault mode; for a continuous
  channel it is the first sample beyond 3 pre-fault SDs.
* top-3 is the same ordering truncated to three: gated roots first (by mass,
  descendants, |z|, onset), then the remaining gated channels, then the
  sub-gate channels by |z|. Top-1 is the rule's root, or nothing when the rule
  has no root. The tail lets top-3 use all three slots, as causRCA's metric does.

Graphs
------
* ``expert`` - ``data/expert_graph/expert_graph.gml`` restricted to the
  17/17/11 scorable variables. This is the attribution upper bound.
* ``discovered-normal`` - PCMCI+ on the ten normal-operation (``real_op``)
  windows only, majority-voted exactly as in ``tier2_causrca``. This is the
  literal "normal-operation data" graph; on coolant and hydraulic almost every
  channel is constant, so it has no edges.
* ``discovered-all`` - PCMCI+ on the same datasets ``tier2_causrca`` uses for
  its discovery row (digital-twin fault runs + normal-operation windows),
  majority-voted at causRCA's 0.6 threshold. This is the graph the transfer
  test actually scored.
* ``baseline`` - rank by the anomaly score alone, no graph. Ties are broken by
  the earlier first change rather than by name; name order would make the
  baseline pick whichever saturated alarm sorts first (see the report).

A separate sensitivity check (always computed) uses a normal-approximation
two-proportion z for flags over the whole episode (onset to diagnosis) and the
same mean shift for continuous channels. It predates the specified type-aware
mode and is kept only as a historical comparison; it is not the protocol.

``type-aware`` is the protocol the type classification exists for. Its
classification is per channel per run, from the pre-fault window only, and the
per-subsystem counts are reported so the split is auditable.

Usage
-----
    .\\.venv\\Scripts\\python.exe scripts/real_rca.py data/causrca
    .\\.venv\\Scripts\\python.exe scripts/real_rca.py data/causrca --score type-aware
    .\\.venv\\Scripts\\python.exe scripts/real_rca.py data/causrca [--json out.json]
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
import warnings
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
from scipy.stats import ConstantInputWarning, fisher_exact, norm

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import tier2_causrca as transfer  # noqa: E402

WINDOW_S = 60.0
Z_MIN = 3.0
ALPHA = float(2 * norm.sf(Z_MIN))  # two-sided nominal level behind the z gate
SCORES = ("mean-shift", "type-aware")
SUBSYSTEMS = (
    ("coolant", "exp_coolant", "coolant"),
    ("hydraulic", "exp_hydraulics", "hydraulics"),
    ("probe", "exp_probe", "probe"),
)


def _select(selector, config: dict, include_dig: bool, include_real: bool):
    logging.disable(logging.CRITICAL)
    try:
        return selector.select_datasets(
            include_dig_twin=include_dig, include_real_op=include_real,
            dig_twin_subdirs=config["dig_twin_subdirs"],
            node_filter=config["selected_nodes"],
            real_op_top_n=config["real_op_top_n"],
            prune_dig_twin_by_nodes=config["prune_dig_twin_by_nodes"],
            prune_real_op_by_nodes=config["prune_real_op_by_nodes"])
    finally:
        logging.disable(logging.NOTSET)


def _frames(datasets) -> list[pd.DataFrame]:
    out = []
    for raw in datasets:
        frame = transfer._resample(raw)
        if len(frame) and frame.shape[1] >= 2:
            out.append(frame)
    return out


def _discover(frames, nodes, threshold: float):
    """Majority-voted directed PCMCI+ edges restricted to scorable nodes."""
    graphs = []
    for frame in frames:
        names, skeleton, directed = transfer._our_graph(frame)
        graphs.append((names, skeleton, directed))
    _, directed = transfer._majority(graphs, threshold)
    return {(src, dst) for src, dst in directed
            if src in nodes and dst in nodes}


def _adjacency(edges):
    parents: dict[str, set[str]] = {}
    children: dict[str, set[str]] = {}
    for src, dst in edges:
        parents.setdefault(dst, set()).add(src)
        children.setdefault(src, set()).add(dst)
    return parents, children


def _reachable(start: str, nxt: dict[str, set[str]]) -> set[str]:
    seen: set[str] = set()
    stack = list(nxt.get(start, ()))
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        stack.extend(nxt.get(node, ()))
    return seen


def _anomaly(frame: pd.DataFrame, start: float, diag: float,
             window: float = WINDOW_S) -> tuple[dict[str, float], dict[str, float]]:
    """Mean-shift z and first-change time, both from the pre-fault window."""
    index = frame.index.to_numpy()
    pre = frame.loc[(index >= start - window) & (index < start)]
    post = frame.loc[(index >= max(start, diag - window)) & (index <= diag)]
    segment = frame.loc[(index >= start) & (index <= diag)]
    offset = int(np.argmax(index >= start))

    scores: dict[str, float] = {}
    onset: dict[str, float] = {}
    for name in frame.columns:
        before = pre[name].to_numpy(float)
        after = post[name].to_numpy(float)
        if len(before) < 2 or len(after) < 2:
            scores[name] = 0.0
            onset[name] = float("inf")
            continue
        sd = float(before.std())
        delta = abs(float(after.mean() - before.mean()))
        scores[name] = (0.0 if delta < 1e-12
                        else (delta / sd if sd > 1e-12 else float("inf")))
        values = segment[name].to_numpy(float)
        threshold = 3 * sd if sd > 1e-12 else 1e-12
        changed = np.abs(values - before.mean()) > threshold
        onset[name] = (float(index[offset + np.where(changed)[0][0]])
                       if changed.any() else float("inf"))
    return scores, onset


def _type_aware(frame: pd.DataFrame, start: float, diag: float,
                window: float = WINDOW_S
                ) -> tuple[dict[str, float], dict[str, float], dict[str, str]]:
    """Mean-shift z for continuous channels, exact occupancy z for flags.

    A channel with more than two distinct pre-fault values is continuous and
    keeps ``_anomaly``'s statistic. A channel with at most two is a flag; the
    occupancy of its non-normal level (the pre-fault mode) is compared between
    the windows with Fisher's exact test, and the two-sided p becomes the
    equivalent normal z. Both are then "how many sigmas would a normal test
    need for this p", so ``Z_MIN`` gates them on one probability scale.
    """
    index = frame.index.to_numpy()
    pre = frame.loc[(index >= start - window) & (index < start)]
    post = frame.loc[(index >= max(start, diag - window)) & (index <= diag)]
    segment = frame.loc[(index >= start) & (index <= diag)]
    offset = int(np.argmax(index >= start))

    scores: dict[str, float] = {}
    onset: dict[str, float] = {}
    kinds: dict[str, str] = {}
    for name in frame.columns:
        before = pre[name].to_numpy(float)
        after = post[name].to_numpy(float)
        if len(before) < 2 or len(after) < 2:
            scores[name] = 0.0
            onset[name] = float("inf")
            kinds[name] = "sparse"
            continue
        values = segment[name].to_numpy(float)
        levels, counts = np.unique(before, return_counts=True)
        if len(levels) > 2:
            kinds[name] = "continuous"
            sd = float(before.std())
            delta = abs(float(after.mean() - before.mean()))
            scores[name] = (0.0 if delta < 1e-12
                            else (delta / sd if sd > 1e-12 else float("inf")))
            threshold = 3 * sd if sd > 1e-12 else 1e-12
            changed = np.abs(values - before.mean()) > threshold
        else:
            kinds[name] = "binary"
            ref = float(levels[int(np.argmax(counts))])
            pre_off = int(np.count_nonzero(before != ref))
            post_off = int(np.count_nonzero(after != ref))
            table = [[len(before) - pre_off, pre_off],
                     [len(after) - post_off, post_off]]
            p = float(fisher_exact(table).pvalue)
            scores[name] = float(norm.isf(p / 2))
            changed = values != ref
        onset[name] = (float(index[offset + np.where(changed)[0][0]])
                       if changed.any() else float("inf"))
    return scores, onset, kinds


def _score(frame: pd.DataFrame, start: float, diag: float, mode: str
           ) -> tuple[dict[str, float], dict[str, float], dict[str, str]]:
    """Dispatch the configured anomaly score; kinds are reported for audit."""
    if mode == "type-aware":
        return _type_aware(frame, start, diag)
    scores, onset = _anomaly(frame, start, diag)
    return scores, onset, {}


def _occupancy(frame: pd.DataFrame, start: float, diag: float,
               window: float = WINDOW_S) -> tuple[dict[str, float], dict[str, float]]:
    """Post-hoc mixed score: proportion shift for binary, mean shift otherwise."""
    index = frame.index.to_numpy()
    pre = frame.loc[(index >= start - window) & (index < start)]
    post = frame.loc[(index >= start) & (index <= diag)]
    _, onset = _anomaly(frame, start, diag, window)
    scores: dict[str, float] = {}
    for name in frame.columns:
        before = pre[name].to_numpy(float)
        after = post[name].to_numpy(float)
        if len(before) < 2 or len(after) < 2:
            scores[name] = 0.0
            continue
        values = np.unique(np.concatenate([before, after]))
        if len(values) <= 2:
            pooled = (before.sum() + after.sum()) / (len(before) + len(after))
            se = np.sqrt(pooled * (1 - pooled)
                         * (1 / len(before) + 1 / len(after)))
            delta = abs(after.mean() - before.mean())
            scores[name] = (0.0 if delta < 1e-12
                            else (delta / se if se > 1e-12 else float("inf")))
        else:
            sd = float(before.std())
            delta = abs(float(after.mean() - before.mean()))
            scores[name] = (0.0 if delta < 1e-12
                            else (delta / sd if sd > 1e-12 else float("inf")))
    return scores, onset


def _rank(scores: dict[str, float], onset: dict[str, float], edges,
          z_min: float = Z_MIN) -> tuple[list[str], str | None]:
    """The fault_rca rule, extended to a top-3 list. Returns (list, top-1)."""
    anomalous = sorted(name for name, z in scores.items() if z >= z_min)
    if not anomalous:
        return [], None
    parents, children = _adjacency(edges)
    active = set(anomalous)
    roots = [name for name in anomalous
             if not (_reachable(name, parents) & active)]
    mass = {name: sum(min(scores[d], 1e6)
                      for d in _reachable(name, children) & active)
            for name in anomalous}
    count = {name: len(_reachable(name, children) & active)
             for name in anomalous}
    key = lambda name: (name in roots, mass[name], count[name],
                        scores[name], -onset[name])
    primary = sorted(anomalous, key=key, reverse=True)
    tail = sorted((name for name in scores if name not in active),
                  key=lambda name: (-scores[name], onset[name]))
    if not roots:
        return [], None
    return primary + tail, max(roots, key=key)


def _baseline(scores: dict[str, float], onset: dict[str, float]) -> list[str]:
    return sorted(scores, key=lambda name: (-scores[name], onset[name]))


def _apk(true: set[str], pred: list[str], k: int) -> float:
    """causRCA's calculate_apk: AP over the first k predictions."""
    if not true:
        return 0.0
    score = 0.0
    correct = 0
    used: set[str] = set()
    for rank, name in enumerate(pred[:k], start=1):
        if name in true and name not in used:
            correct += 1
            score += correct / rank
            used.add(name)
    return score / min(len(true), k)


def _metric(rows: list[dict]) -> dict:
    n = len(rows)

    def rate(predicate) -> float:
        return sum(predicate(row) for row in rows) / n if n else 0.0

    return {
        "n": n,
        "top1": rate(lambda r: bool(r["pred"]) and r["pred"][0] in r["true"]),
        "top3": rate(lambda r: any(p in r["true"] for p in r["pred"][:3])),
        "strict3": rate(lambda r: r["true"] <= set(r["pred"][:3])),
        "ap1": rate(lambda r: _apk(r["true"], r["pred"], 1)),
        "ap3": rate(lambda r: _apk(r["true"], r["pred"], 3)),
    }


def _preonset_frames(clone: Path, group: str, nodes: set[str]) -> list[pd.DataFrame]:
    """Normal-operation slices before each fault injection."""
    frames = []
    for exp in sorted((clone / "data/dig_twin" / group).glob("exp_*")):
        if not exp.is_dir():
            continue
        for run_dir in sorted(exp.glob("run_*")):
            causes = json.loads(
                (run_dir / "causes.json").read_text(encoding="utf-8"))
            frame = transfer._resample(pd.read_csv(next(run_dir.glob("*.csv"))))
            frame = frame.loc[frame.index < causes["cause_start_at"]]
            frame = frame[[name for name in frame.columns if name in nodes]]
            if len(frame) >= 30 and frame.shape[1] >= 2:
                frames.append(frame)
    return frames


def preonset_check(clone: Path, configs: dict, expert, selector,
                   threshold: float) -> dict:
    """Edge counts for a graph learned on pre-injection normal operation."""
    counts = {}
    for key, group, _ in SUBSYSTEMS:
        dig, real = _select(selector, configs[key], True, True)
        union = {name for raw in dig + real for name in raw["node"].unique()}
        nodes = {name for name in union if name in expert}
        frames = _preonset_frames(clone, group, nodes)
        edges = _discover(frames, nodes, threshold)
        counts[key] = {"frames": len(frames), "edges": len(edges),
                       "edge_list": sorted(edges)}
        print(f"  pre-onset {key:9s} {len(frames):3d} frames, "
              f"{len(edges):2d} edges: {sorted(edges)}")
    return counts


def _pick_worst(subsystems: dict) -> str:
    return min(subsystems,
               key=lambda key: (subsystems[key]["metrics"]["expert"]["top1"],
                                subsystems[key]["metrics"]["baseline"]["top1"]))


def _print_confusion(rows: list[dict], title: str) -> None:
    groups: dict[tuple[str, ...], dict[str, int]] = {}
    for row in rows:
        key = tuple(sorted(row["true"]))
        groups.setdefault(key, {})
        pred = row["pred"][0] if row["pred"] else "(none)"
        groups[key][pred] = groups[key].get(pred, 0) + 1
    columns = sorted({pred for counts in groups.values() for pred in counts})
    width = max(len(" -> ".join(key)) for key in groups) if groups else 8
    print(f"\n{title}")
    print(" " * (width + 2) + " ".join(f"{c:>18s}" for c in columns))
    for key, counts in sorted(groups.items()):
        label = " -> ".join(key)
        print(f"{label:<{width}s}  " + " ".join(
            f"{counts.get(c, 0):18d}" for c in columns))


def _published(clone: Path) -> dict:
    path = clone / "eval/rca/results/cd_based_unsupervised_rca_eval_results.csv"
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        rows = {row["RCA_method_with_base_model"]: row
                for row in csv.DictReader(handle)}
    keys = {"coolant": "Coolant_MAP@3", "hydraulic": "Hydraulics_MAP@3",
            "probe": "Probe_MAP@3"}
    return {method: {key: float(row[column]) for key, column in keys.items()}
            for method, row in rows.items()}


def _self_check() -> None:
    """Small invariants for the ranking, causRCA's AP, and the score types."""
    scores = {"a": 5.0, "b": 4.0, "c": 6.0}
    onset = {name: 0.0 for name in scores}
    edges = {("a", "b"), ("b", "c")}
    ranked, top = _rank(scores, onset, edges)
    assert top == "a" and ranked[0] == "a"
    only = {"a": 0.0, "b": 0.0, "c": 6.0}
    ranked, top = _rank(only, onset, edges)
    assert top == "c" and ranked[0] == "c"
    assert abs(_apk({"a", "b"}, ["a", "x", "b"], 3) - (1 + 2 / 3) / 2) < 1e-12

    # Type classification and the shared gate, on a 120 s synthetic episode.
    index = np.arange(0.0, 120.0, 0.5)
    base = np.tile([0.0, 0.1, 0.2, 0.3], 60)  # 4 distinct: continuous
    frame = pd.DataFrame({
        "flag_step": (index >= 60).astype(float),
        "flag_flat": np.zeros(len(index)),
        "flag_small": ((index >= 60) & (index < 62.5)).astype(float),
        "ramp_small": base + 0.05 * (index >= 60),
        "ramp_big": base + 1.0 * (index >= 60),
    }, index=index)
    z, _, kinds = _type_aware(frame, 60.0, 90.0)
    assert kinds["flag_step"] == kinds["flag_flat"] == "binary"
    assert kinds["ramp_small"] == kinds["ramp_big"] == "continuous"
    assert z["flag_step"] >= Z_MIN > z["flag_small"]
    assert z["flag_flat"] == 0.0
    assert z["ramp_big"] >= Z_MIN > z["ramp_small"]
    assert ALPHA == float(2 * norm.sf(Z_MIN))


def run(clone: Path, with_sensitivity: bool = True,
        score: str = "mean-shift") -> dict:
    _self_check()
    if score not in SCORES:
        raise ValueError(f"unknown score {score!r}; choose from {SCORES}")
    configs, pcmci = transfer._configs(clone)
    expert = nx.read_gml(clone / "data/expert_graph/expert_graph.gml")
    selector = transfer._selector(clone)
    result: dict = {"score": score, "subsystems": {},
                    "published": _published(clone)}

    for key, group, _ in SUBSYSTEMS:
        config = configs[key]
        dig, real = _select(selector, config, True, True)
        every = _frames(dig + real)
        normal = _frames(real)
        union = {name for frame in every for name in frame.columns}
        nodes = sorted(name for name in union if name in expert)
        expert_edges = {(str(src), str(dst))
                        for src, dst in expert.subgraph(nodes).edges()}
        normal_graph = _discover(normal, set(nodes), pcmci["threshold"])
        all_graph = _discover(every, set(nodes), pcmci["threshold"])
        graphs = {"expert": expert_edges, "normal": normal_graph,
                  "all": all_graph}

        rows: dict[str, list[dict]] = {method: []
                                       for method in ("expert", "normal",
                                                      "all", "baseline")}
        sensitivity: dict[str, list[dict]] = {method: []
                                              for method in rows}
        name_rows: list[dict] = []
        label_sizes: dict[int, int] = {}
        label_low = label_absent = label_total = 0
        inf_cells = 0
        kind_counts: dict[str, int] = {}
        for exp in sorted((clone / "data/dig_twin" / group).glob("exp_*")):
            if not exp.is_dir():
                continue
            description = json.loads(
                (exp / f"{exp.name}_description.json").read_text(encoding="utf-8"))
            labels = tuple(description["manipulatedVars"])
            for run_dir in sorted(exp.glob("run_*")):
                label_sizes[len(labels)] = label_sizes.get(len(labels), 0) + 1
                causes = json.loads(
                    (run_dir / "causes.json").read_text(encoding="utf-8"))
                raw = pd.read_csv(next(run_dir.glob("*.csv")))
                frame = transfer._resample(raw)
                frame = frame[[name for name in frame.columns if name in nodes]]
                scores, onset, kinds = _score(
                    frame, causes["cause_start_at"], causes["diagnosis_at"],
                    score)
                for kind in kinds.values():
                    kind_counts[kind] = kind_counts.get(kind, 0) + 1
                inf_cells += int(sum(np.isinf(value) for value in scores.values()))
                for name in labels:
                    label_total += 1
                    if name not in scores:
                        label_absent += 1
                    elif scores[name] < Z_MIN:
                        label_low += 1
                for method in rows:
                    edges = graphs.get(method, set())
                    if method == "baseline":
                        prediction = _baseline(scores, onset)
                    else:
                        prediction, _ = _rank(scores, onset, edges)
                    rows[method].append(
                        {"run": f"{exp.name}/{run_dir.name}",
                         "true": set(labels), "pred": prediction})
                name_rows.append(
                    {"run": f"{exp.name}/{run_dir.name}", "true": set(labels),
                     "pred": sorted(scores, key=lambda name: -scores[name])})

                if with_sensitivity:
                    occ, occ_onset = _occupancy(
                        frame, causes["cause_start_at"],
                        causes["diagnosis_at"])
                    for method in sensitivity:
                        edges = graphs.get(method, set())
                        if method == "baseline":
                            prediction = _baseline(occ, occ_onset)
                        else:
                            prediction, _ = _rank(occ, occ_onset, edges)
                        sensitivity[method].append(
                            {"run": f"{exp.name}/{run_dir.name}",
                             "true": set(labels), "pred": prediction})

        entry = {
            "nodes": len(nodes),
            "expert_edges": len(expert_edges),
            "normal_edges": len(normal_graph),
            "all_edges": len(all_graph),
            "graphs": {name: sorted(edges) for name, edges in graphs.items()},
            "label_sizes": label_sizes,
            "label_coverage": {
                "instances": label_total,
                "absent_from_scorable": label_absent,
                "below_gate": label_low,
            },
            "inf_cells": inf_cells,
            "channel_types": kind_counts,
            "cells": sum(len(run["pred"]) for run in rows["baseline"]),
            "metrics": {method: _metric(run_rows)
                        for method, run_rows in rows.items()},
            "metrics_single": {
                method: _metric([r for r in run_rows if len(r["true"]) == 1])
                for method, run_rows in rows.items()},
            "baseline_name": _metric(name_rows),
            "sensitivity": {method: _metric(run_rows)
                            for method, run_rows in sensitivity.items()},
            "sensitivity_runs": sensitivity,
            "runs": rows,
        }
        result["subsystems"][key] = entry

    pooled: dict[str, dict] = {}
    for method in ("expert", "normal", "all", "baseline"):
        all_rows = [row for key, _, _ in SUBSYSTEMS
                    for row in result["subsystems"][key]["runs"][method]]
        pooled[method] = _metric(all_rows)
    result["pooled"] = pooled
    result["pooled_single"] = {
        method: _metric([row for key, _, _ in SUBSYSTEMS
                         for row in result["subsystems"][key]["runs"][method]
                         if len(row["true"]) == 1])
        for method in pooled}
    result["pooled_sensitivity"] = {
        method: _metric([row for key, _, _ in SUBSYSTEMS
                         for row in result["subsystems"][key]["sensitivity_runs"][method]])
        for method in pooled}
    result["baseline_name"] = {
        key: result["subsystems"][key]["baseline_name"] for key, _, _ in SUBSYSTEMS}
    worst = _pick_worst(result["subsystems"])
    result["worst"] = worst
    result["worst_confusion"] = result["subsystems"][worst]["runs"]["expert"]
    return result


def _row(label: str, metric: dict) -> str:
    return (f"{label:22s} {metric['n']:3d} {metric['top1']:6.3f} "
            f"{metric['top3']:6.3f} {metric['ap1']:6.3f} {metric['ap3']:6.3f} "
            f"{metric['strict3']:7.3f}")


def print_result(result: dict) -> None:
    gate = "z >= 3.0"
    if result["score"] == "type-aware":
        gate = f"z >= 3.0 (exact p <= {ALPHA:.4f}, two-sided)"
    print(f"causRCA attribution | labels = manipulatedVars | "
          f"score {result['score']} | gate {gate} | window {WINDOW_S:.0f} s")
    print("\nsubsystem  method                   n   top1   top3  MAP@1  MAP@3  strict@3")
    print("-" * 78)
    for key, _, _ in SUBSYSTEMS:
        entry = result["subsystems"][key]
        print(f"{key:9s}  nodes {entry['nodes']:2d}, edges expert "
              f"{entry['expert_edges']:2d} / normal {entry['normal_edges']:2d} "
              f"/ all {entry['all_edges']:2d}; labels "
              f"{entry['label_sizes']}")
        for method in ("expert", "normal", "all", "baseline"):
            print(_row("  " + method, entry["metrics"][method]))
    print("-" * 78)
    for method in ("expert", "normal", "all", "baseline"):
        print(_row("pooled " + method, result["pooled"][method]))

    print("\nsingle-label subset (one manipulated variable)")
    for method in ("expert", "normal", "all", "baseline"):
        print(_row("  " + method, result["pooled_single"][method]))

    print("\nbaseline with name/column-order ties (no onset tie-break)")
    print("  " + "  ".join(
        f"{key} {result['baseline_name'][key]['top1']:.3f}"
        for key, _, _ in SUBSYSTEMS))

    print("\nlabel coverage and score saturation")
    for key, _, _ in SUBSYSTEMS:
        entry = result["subsystems"][key]
        coverage = entry["label_coverage"]
        print(f"  {key:9s} labels {coverage['instances']:3d}, absent "
              f"{coverage['absent_from_scorable']:2d}, below gate "
              f"{coverage['below_gate']:3d}; inf scores "
              f"{entry['inf_cells']:3d}/{entry['cells']:3d}"
              + (f"; channel types {entry['channel_types']}"
                 if entry["channel_types"] else ""))

    published = result["published"]
    if published:
        print("\npublished causRCA CD-based RCA (same runs and labels)")
        for method in ("TRUE-GRAPH", "PCMCI"):
            if method in published:
                values = published[method]
                print(f"  {method:10s} MAP@3 coolant {values['coolant']:.3f} "
                      f"hydraulic {values['hydraulic']:.3f} "
                      f"probe {values['probe']:.3f}")

    print("\nworst subsystem: " + result["worst"])
    _print_confusion(result["worst_confusion"],
                    "confusion, expert graph, top-1")

    print("\nscore sensitivity (occupancy for binary, mean shift otherwise)")
    for key, _, _ in SUBSYSTEMS:
        print(f"  {key:9s} " + "  ".join(
            f"{method} {result['subsystems'][key]['sensitivity'][method]['top1']:.3f}"
            f"/{result['subsystems'][key]['sensitivity'][method]['top3']:.3f}"
            for method in ("expert", "normal", "all", "baseline")))
    print("  pooled   " + "  ".join(
        f"{method} {result['pooled_sensitivity'][method]['top1']:.3f}"
        f"/{result['pooled_sensitivity'][method]['top3']:.3f}"
        for method in ("expert", "normal", "all", "baseline")))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clone", type=Path, help="path to the causRCA clone")
    parser.add_argument("--json", type=Path, default=None)
    parser.add_argument("--no-sensitivity", action="store_true")
    parser.add_argument("--score", choices=SCORES, default="mean-shift",
                        help="anomaly score; type-aware is the specified protocol")
    parser.add_argument("--preonset", action="store_true",
                        help="also report edges learned on pre-injection normal data")
    args = parser.parse_args(argv)
    clone = args.clone.resolve()
    if not (clone / "data/expert_graph/expert_graph.gml").exists():
        print(f"BLOCKED: {clone} is not a causRCA clone")
        return 2

    warnings.simplefilter("ignore", ConstantInputWarning)
    result = run(clone, with_sensitivity=not args.no_sensitivity,
                 score=args.score)
    print_result(result)
    if args.preonset:
        configs, pcmci = transfer._configs(clone)
        print("\npre-onset normal-operation graph")
        preonset_check(clone, configs,
                       nx.read_gml(clone / "data/expert_graph/expert_graph.gml"),
                       transfer._selector(clone), pcmci["threshold"])
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        serial = {
            "score": result["score"],
            "pooled": result["pooled"],
            "pooled_single": result["pooled_single"],
            "pooled_sensitivity": result["pooled_sensitivity"],
            "subsystems": {
                key: {name: value for name, value in entry.items()
                      if name not in ("runs", "sensitivity", "sensitivity_runs")}
                for key, entry in result["subsystems"].items()},
            "worst": result["worst"],
        }
        args.json.write_text(json.dumps(serial, indent=2, default=int) + "\n",
                             encoding="utf-8")
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
