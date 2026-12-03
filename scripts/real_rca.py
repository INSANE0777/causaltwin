"""Attribution on causRCA fault runs, against the labelled caused variable.

The discovery transfer test (``tier2_causrca.py``) shows what our PCMCI+ recovers
from causRCA data. This script scores the other half of the pipeline: given a
fault run and a graph, does the attribution rule return the variable causRCA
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
* two anomaly scores share one protocol, selected by ``--score``:
  ``mean-shift`` (the default, ``fault_rca``'s) is each channel's mean shift in
  pre-fault standard deviations; ``type-aware`` classifies each channel by its
  own pre-fault values. More than two distinct values is continuous and keeps
  the mean-shift z. At most two is a flag: the occupancy rate of the non-normal
  level is compared between the two windows by Fisher's exact two-proportion
  test, and its two-sided p is converted to the equivalent normal z,
  ``norm.isf(p / 2)``. Both are evidence on one probability scale.
* ``Z_MIN = 3.0`` from ``fault_rca`` is kept as the nominal level, but it is no
  longer a gate on the output. MAP@k consumes ranks, so zeroing a channel below
  the level throws away ordering information the metric can use. The only
  abstention rule is: if no channel clears the nominal level, return nothing.
  Every scorable channel otherwise participates in the ranking.
* ranking, source convention. Each channel gets a continuous source score

      min(z, CAP) - max(min(z[a], CAP) for a in ancestors(c))
                  + sum(max(min(z[d], CAP) - Z_MIN, 0) for d in children(c))

  The first term is its own evidence. The second demotes a channel whose
  anomaly is explained by a stronger upstream channel: it subtracts the most
  anomalous ancestor, which is the continuous form of "reject any with an
  anomalous ancestor". The third promotes a channel whose immediate effects
  carry anomaly, the continuous form of the root's descendant mass: a hinge
  ``max(z - Z_MIN, 0)``, so a child at the level adds nothing and one above it
  adds its excess, with no step. Children, not all reachable descendants, so a
  chain is not counted once per hop. Ties fall to ``z``, then the earlier first
  change, then name order.
* ranking, manipulated-state convention. causRCA asks which variable was
  *manipulated*; the source convention answers which *source* explains the
  anomaly and can prefer an ancestor (the transition command, the clamp). The
  manipulated-state convention keeps the same ranking but, when the highest
  ranked channel is an anomalous graph root (a command with no modelled
  driver) and has exactly one anomalous descendant that is not an Alarm
  channel, moves that descendant to the front: the manipulation is at the
  state, not at the command that drives it. Alarm channels are excluded
  because they observe an effect; they are not states that can be manipulated.
  Both conventions are reported for every graph and every score.
* first change, used only as a tie-break: for a flag it is the first sample at
  or after onset that leaves the pre-fault mode; for a continuous channel it is
  the first sample beyond 3 pre-fault SDs.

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

Uncertainty
-----------
The 100 runs are not independent: labels repeat across the runs of one
experiment, and there are only 19 experiments (15 distinct label tuples).
Confidence intervals therefore bootstrap over the 19 experiment clusters,
resampling clusters within each subsystem so the 4/9/6 design is preserved.
Each replicate contributes every run of every drawn experiment. The interval
is percentile, 95%, for our MAP@3 minus the published MAP@3 in the same cell;
it straddles zero exactly when the cell is a tie.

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
ALPHA = float(2 * norm.sf(Z_MIN))  # nominal level behind Z_MIN, for audit only
CAP = 1e6              # arithmetic cap; keeps inf-inf finite in mean-shift mode
BOOT_REPS = 10000
BOOT_SEED = 0
CONVENTIONS = ("source", "manipulated")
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


def _source_value(name: str, scores: dict[str, float],
                  ancestors: dict[str, set[str]],
                  children: dict[str, set[str]]) -> float:
    """Own anomaly, minus the best upstream explanation, plus immediate effects."""
    z = min(scores[name], CAP)
    upstream = max((min(scores[a], CAP) for a in ancestors[name] if a in scores),
                   default=0.0)
    downstream = sum(max(min(scores[d], CAP) - Z_MIN, 0.0)
                     for d in children[name] if d in scores)
    return z - upstream + downstream


def _prefer_manipulated_state(ranked: list[str], scores: dict[str, float], edges,
                              alarms: frozenset[str]) -> list[str]:
    """Prefer the state driven by the top source, when that source is a command.

    A command is a graph root: a channel with no modelled driver. A state has a
    modelled driver, so moving one of its descendants above it would answer a
    different question. Alarm channels are observations of an effect, not
    states that can be manipulated.
    """
    top = ranked[0]
    if scores[top] < Z_MIN:
        return ranked
    parents, children = _adjacency(edges)
    if parents.get(top):
        return ranked
    states = [name for name in _reachable(top, children)
              if name in scores and scores[name] >= Z_MIN and name not in alarms]
    if len(states) != 1:
        return ranked
    state = states[0]
    return [state] + [name for name in ranked if name != state]


def _rank(scores: dict[str, float], onset: dict[str, float], edges,
          convention: str = "source",
          alarms: frozenset[str] = frozenset()) -> tuple[list[str], str | None]:
    """Continuous ranking; returns (full list, top-1). No gate, one abstention."""
    if convention not in CONVENTIONS:
        raise ValueError(f"unknown convention {convention!r}; choose from {CONVENTIONS}")
    if not scores or max(scores.values()) < Z_MIN:
        return [], None
    parents, children = _adjacency(edges)
    ancestors = {name: _reachable(name, parents) for name in scores}
    kids = {name: children.get(name, set()) for name in scores}
    value = {name: _source_value(name, scores, ancestors, kids) for name in scores}
    ranked = sorted(scores, key=lambda name: (-value[name], -scores[name],
                                              onset[name]))
    if convention == "manipulated":
        ranked = _prefer_manipulated_state(ranked, scores, edges, alarms)
    return ranked, ranked[0]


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


def _published_row(published: dict, method: str, n_by_key: dict[str, int]) -> dict:
    """A published subsystem row plus its run-weighted pooled and macro means."""
    values = dict(published[method])
    total = sum(n_by_key.values())
    values["pooled"] = sum(values[key] * n_by_key[key] for key in n_by_key) / total
    values["macro"] = sum(values[key] for key in n_by_key) / len(n_by_key)
    return values


def _bootstrap(rows_by_key: dict[str, list[dict]],
               reps: int = BOOT_REPS, seed: int = BOOT_SEED) -> dict:
    """Stratified cluster bootstrap over experiments; 95% interval for MAP@3.

    Labels repeat across the runs of one experiment, so the run is not the
    sampling unit. Resampling the 19 experiments with replacement (stratified
    by subsystem so the 4/9/6 design is preserved) keeps those correlations.
    The interval is for our metric; subtract a fixed published value to get the
    interval for the difference.
    """
    keys = [key for key, _, _ in SUBSYSTEMS]
    groups = {key: sorted({row["group"] for row in rows_by_key[key]})
              for key in keys}
    rng = np.random.default_rng(seed)
    draws: dict[str, list[float]] = {name: [] for name in (*keys, "pooled", "macro")}
    for _ in range(reps):
        aps: dict[str, float] = {}
        sizes: dict[str, int] = {}
        for key in keys:
            options = groups[key]
            picked = rng.integers(0, len(options), size=len(options))
            sample = [row for index in picked for row in rows_by_key[key]
                      if row["group"] == options[index]]
            aps[key] = sum(row["ap3"] for row in sample) / len(sample)
            sizes[key] = len(sample)
        total = sum(sizes.values())
        draws["pooled"].append(sum(aps[key] * sizes[key] for key in keys) / total)
        draws["macro"].append(sum(aps[key] for key in keys) / len(keys))
        for key in keys:
            draws[key].append(aps[key])
    out = {}
    for name, values in draws.items():
        low, high = np.percentile(values, [2.5, 97.5])
        out[name] = {"lo": float(low), "hi": float(high)}
    return out


def _difference(interval: dict, value: float) -> dict:
    """Turn an interval for our metric into one for ours - a fixed value."""
    low = interval["lo"] - value
    high = interval["hi"] - value
    return {"lo": low, "hi": high, "tie": bool(low <= 0.0 <= high)}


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
    assert len(ranked) == len(scores)  # no channel is gated out
    only = {"a": 0.0, "b": 0.0, "c": 6.0}
    ranked, top = _rank(only, onset, edges)
    assert top == "c" and ranked[0] == "c"
    assert _rank({"a": 0.0, "b": 1.0}, onset, edges)[0] == []  # abstain
    # A sub-threshold source still enters the ranking and can precede its
    # stronger child, because the child's anomaly is explained by the parent.
    weak = {"a": 2.5, "b": 4.0}
    ranked, top = _rank(weak, {name: 0.0 for name in weak}, {("a", "b")})
    assert top == "a" and ranked == ["a", "b"]
    # Manipulated-state: only when the source has exactly one non-alarm state.
    pair = {"a": 5.0, "b": 6.0}
    ranked, top = _rank(pair, {name: 0.0 for name in pair}, {("a", "b")},
                        "manipulated")
    assert top == "b" and ranked == ["b", "a"]
    ranked, top = _rank(pair, {name: 0.0 for name in pair}, {("a", "b")},
                        "manipulated", frozenset({"b"}))
    assert top == "a"
    assert abs(_apk({"a", "b"}, ["a", "x", "b"], 3) - (1 + 2 / 3) / 2) < 1e-12

    # Type classification and the nominal level, on a 120 s synthetic episode.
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
        score: str = "mean-shift", with_bootstrap: bool = True,
        bootstrap_reps: int = BOOT_REPS) -> dict:
    _self_check()
    if score not in SCORES:
        raise ValueError(f"unknown score {score!r}; choose from {SCORES}")
    configs, pcmci = transfer._configs(clone)
    expert = nx.read_gml(clone / "data/expert_graph/expert_graph.gml")
    selector = transfer._selector(clone)
    result: dict = {"score": score, "subsystems": {},
                    "published": _published(clone)}
    methods = ("expert", "normal", "all", "baseline")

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

        rows: dict[str, list[dict]] = {method: [] for method in methods}
        state_rows: dict[str, list[dict]] = {method: []
                                             for method in methods
                                             if method != "baseline"}
        sensitivity: dict[str, list[dict]] = {method: []
                                              for method in methods}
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
            cluster = f"{key}/{exp.name}"
            for run_dir in sorted(exp.glob("run_*")):
                label_sizes[len(labels)] = label_sizes.get(len(labels), 0) + 1
                causes = json.loads(
                    (run_dir / "causes.json").read_text(encoding="utf-8"))
                raw = pd.read_csv(next(run_dir.glob("*.csv")))
                alarms = (frozenset(raw.loc[raw["type"] == "Alarm", "node"])
                          if "type" in raw.columns else frozenset())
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
                run_id = f"{exp.name}/{run_dir.name}"
                for method in rows:
                    edges = graphs.get(method, set())
                    if method == "baseline":
                        prediction = _baseline(scores, onset)
                    else:
                        prediction, _ = _rank(scores, onset, edges)
                    rows[method].append(
                        {"run": run_id, "group": cluster, "true": set(labels),
                         "pred": prediction,
                         "ap1": _apk(set(labels), prediction, 1),
                         "ap3": _apk(set(labels), prediction, 3)})
                    if method == "baseline":
                        continue
                    state, _ = _rank(scores, onset, edges, "manipulated", alarms)
                    state_rows[method].append(
                        {"run": run_id, "group": cluster, "true": set(labels),
                         "pred": state,
                         "ap1": _apk(set(labels), state, 1),
                         "ap3": _apk(set(labels), state, 3)})
                name_rows.append(
                    {"run": run_id, "true": set(labels),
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
                            {"run": run_id, "group": cluster,
                             "true": set(labels), "pred": prediction,
                             "ap1": _apk(set(labels), prediction, 1),
                             "ap3": _apk(set(labels), prediction, 3)})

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
            "metrics_state": {method: _metric(run_rows)
                              for method, run_rows in state_rows.items()},
            "metrics_single": {
                method: _metric([r for r in run_rows if len(r["true"]) == 1])
                for method, run_rows in rows.items()},
            "metrics_single_state": {
                method: _metric([r for r in run_rows if len(r["true"]) == 1])
                for method, run_rows in state_rows.items()},
            "baseline_name": _metric(name_rows),
            "sensitivity": {method: _metric(run_rows)
                            for method, run_rows in sensitivity.items()},
            "sensitivity_runs": sensitivity,
            "runs": rows,
            "runs_state": state_rows,
        }
        result["subsystems"][key] = entry

    def pooled_rows(field: str, method: str, single: bool = False) -> list[dict]:
        return [row for key, _, _ in SUBSYSTEMS
                for row in result["subsystems"][key][field][method]
                if not single or len(row["true"]) == 1]

    result["pooled"] = {method: _metric(pooled_rows("runs", method))
                        for method in methods}
    result["pooled_state"] = {
        method: _metric(pooled_rows("runs_state", method))
        for method in methods if method != "baseline"}
    result["pooled_single"] = {
        method: _metric(pooled_rows("runs", method, True))
        for method in methods}
    result["pooled_single_state"] = {
        method: _metric(pooled_rows("runs_state", method, True))
        for method in methods if method != "baseline"}
    result["pooled_sensitivity"] = {
        method: _metric(pooled_rows("sensitivity_runs", method))
        for method in methods}
    result["baseline_name"] = {
        key: result["subsystems"][key]["baseline_name"] for key, _, _ in SUBSYSTEMS}
    worst = _pick_worst(result["subsystems"])
    result["worst"] = worst
    result["worst_confusion"] = result["subsystems"][worst]["runs"]["expert"]

    published = result["published"]
    n_by_key = {key: len(result["subsystems"][key]["runs"]["expert"])
                for key, _, _ in SUBSYSTEMS}
    result["published_rows"] = {
        name: _published_row(published, name, n_by_key) for name in published}
    matrix = {
        "expert_source": ("runs", "expert"),
        "expert_manipulated": ("runs_state", "expert"),
        "normal_source": ("runs", "normal"),
        "normal_manipulated": ("runs_state", "normal"),
        "all_source": ("runs", "all"),
        "all_manipulated": ("runs_state", "all"),
    }
    result["matrix"] = {
        name: _metric(pooled_rows(field, method))
        for name, (field, method) in matrix.items()}
    result["matrix_cells"] = {}
    for name, (field, method) in matrix.items():
        cells = {key: _metric(result["subsystems"][key][field][method])["ap3"]
                 for key, _, _ in SUBSYSTEMS}
        pool = (result["pooled_state"] if field == "runs_state"
                else result["pooled"])[method]
        cells["pooled"] = pool["ap3"]
        cells["macro"] = sum(cells[key] for key in n_by_key) / len(n_by_key)
        result["matrix_cells"][name] = cells
    if with_bootstrap and published:
        boot = {}
        for name, (field, method) in matrix.items():
            by_key = {key: result["subsystems"][key][field][method]
                      for key, _, _ in SUBSYSTEMS}
            interval = _bootstrap(by_key, reps=bootstrap_reps)
            boot[name] = {
                "interval": interval,
                "point": result["matrix"][name],
                "vs": {ref: {cell: _difference(interval[cell], values[cell])
                             for cell in (*n_by_key, "pooled", "macro")}
                       for ref, values in result["published_rows"].items()},
            }
        result["bootstrap"] = boot
    return result


def _row(label: str, metric: dict) -> str:
    return (f"{label:22s} {metric['n']:3d} {metric['top1']:6.3f} "
            f"{metric['top3']:6.3f} {metric['ap1']:6.3f} {metric['ap3']:6.3f} "
            f"{metric['strict3']:7.3f}")


def _matrix_row(label: str, values: dict, published: dict, cvs: dict) -> str:
    cells = []
    for name in ("coolant", "hydraulic", "probe", "pooled", "macro"):
        value = values[name]
        difference = value - published[name]
        interval = cvs.get(name)
        if interval is None:
            cells.append(f"{value:5.3f} {difference:+.3f}")
        else:
            tag = "tie" if interval["tie"] else ("win" if interval["lo"] > 0
                                                  else "loss")
            cells.append(f"{value:5.3f} {difference:+.3f}"
                         f"[{interval['lo']:+.3f},{interval['hi']:+.3f}]{tag:>4s}")
    return f"{label:20s} " + " ".join(cells)


def print_result(result: dict) -> None:
    level = f"nominal z {Z_MIN:.1f} (exact p {ALPHA:.4f}); abstain only if none"
    print(f"causRCA attribution | labels = manipulatedVars | "
          f"score {result['score']} | {level} | window {WINDOW_S:.0f} s")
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
        for method in ("expert", "normal", "all"):
            print(_row("  " + method + "/manip", entry["metrics_state"][method]))
    print("-" * 78)
    for method in ("expert", "normal", "all", "baseline"):
        print(_row("pooled " + method, result["pooled"][method]))
    for method in ("expert", "normal", "all"):
        print(_row("pooled " + method + "/manip", result["pooled_state"][method]))

    print("\nsingle-label subset (one manipulated variable)")
    for method in ("expert", "normal", "all", "baseline"):
        print(_row("  " + method, result["pooled_single"][method]))
    for method in ("expert", "normal", "all"):
        print(_row("  " + method + "/manip", result["pooled_single_state"][method]))

    print("\nbaseline with name/column-order ties (no onset tie-break)")
    print("  " + "  ".join(
        f"{key} {result['baseline_name'][key]['top1']:.3f}"
        for key, _, _ in SUBSYSTEMS))

    print("\nlabel coverage and score saturation")
    for key, _, _ in SUBSYSTEMS:
        entry = result["subsystems"][key]
        coverage = entry["label_coverage"]
        print(f"  {key:9s} labels {coverage['instances']:3d}, absent "
              f"{coverage['absent_from_scorable']:2d}, below nominal "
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
        print("\nMAP@3: ours, difference (ours - published) [95% CI], verdict")
        if "bootstrap" in result:
            print("clusters: 4 coolant + 9 hydraulic + 6 probe = 19 experiments; "
                  "percentile bootstrap")
        else:
            print("bootstrap skipped; only point estimates are shown")
        labels = {"expert_source": "expert source",
                  "expert_manipulated": "expert manipulated",
                  "normal_source": "normal-op source",
                  "normal_manipulated": "normal-op manip",
                  "all_source": "all-data source",
                  "all_manipulated": "all-data manip"}
        for reference in ("TRUE-GRAPH", "PCMCI"):
            if reference not in result.get("published_rows", {}):
                continue
            published_row = result["published_rows"][reference]
            print(f"\nagainst {reference}")
            print(f"{'row':20s} " + " ".join(
                f"{name[:9]:>30s}" for name in
                ("coolant", "hydraulic", "probe", "pooled", "macro")))
            for name in ("expert_source", "expert_manipulated",
                         "normal_source", "normal_manipulated",
                         "all_source", "all_manipulated"):
                boot = result.get("bootstrap", {}).get(name)
                cvs = boot["vs"][reference] if boot else {}
                print(_matrix_row(labels[name], result["matrix_cells"][name],
                                  published_row, cvs))

    print("\nworst subsystem: " + result["worst"])
    _print_confusion(result["worst_confusion"],
                    "confusion, expert graph, source, top-1")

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
    parser.add_argument("--no-bootstrap", action="store_true",
                        help="skip the 10k cluster bootstrap")
    parser.add_argument("--bootstrap-reps", type=int, default=BOOT_REPS)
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
                 score=args.score, with_bootstrap=not args.no_bootstrap,
                 bootstrap_reps=args.bootstrap_reps)
    print_result(result)
    if args.preonset:
        configs, pcmci = transfer._configs(clone)
        print("\npre-onset normal-operation graph")
        preonset_check(clone, configs,
                       nx.read_gml(clone / "data/expert_graph/expert_graph.gml"),
                       transfer._selector(clone), pcmci["threshold"])
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        run_scores = []
        for key, entry in result["subsystems"].items():
            for field, convention in (("runs", "source"),
                                      ("runs_state", "manipulated")):
                for method, method_rows in entry[field].items():
                    for row in method_rows:
                        run_scores.append({
                            "subsystem": key, "group": row["group"],
                            "run": row["run"], "method": method,
                            "convention": convention,
                            "true": sorted(row["true"]),
                            "pred": row["pred"][:3],
                            "ap1": row["ap1"], "ap3": row["ap3"]})
        serial = {
            "score": result["score"],
            "published": result["published"],
            "published_rows": result.get("published_rows", {}),
            "matrix": result.get("matrix_cells", {}),
            "bootstrap": result.get("bootstrap", {}),
            "pooled": result["pooled"],
            "pooled_state": result["pooled_state"],
            "pooled_single": result["pooled_single"],
            "pooled_single_state": result["pooled_single_state"],
            "pooled_sensitivity": result["pooled_sensitivity"],
            "subsystems": {
                key: {name: value for name, value in entry.items()
                      if name not in ("runs", "runs_state", "sensitivity",
                                      "sensitivity_runs")}
                for key, entry in result["subsystems"].items()},
            "run_scores": run_scores,
            "worst": result["worst"],
        }
        args.json.write_text(json.dumps(serial, indent=2, default=int) + "\n",
                             encoding="utf-8")
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
