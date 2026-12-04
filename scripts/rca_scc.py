"""Attribution in cyclic graphs: condense SCCs, then shortlist inside a cycle.

The causRCA rule (``scripts/real_rca.py``) subtracts a channel's strongest
ancestor and adds its immediate children's excess. Its hard form
(``scripts/tep_rca.py``) rejects any channel with an anomalous ancestor. In a
directed acyclic graph those are the same statement at different strengths.
In a cyclic graph the hard form is vacuous: every node in a cycle has every
other node in the cycle as an ancestor, so an anomalous cycle rejects its own
root. The TEP discovery graph is exactly that case (a 38-node
strongly connected component holding eight of the nine labelled sensors), and
the rule returns the label 0 times in 6,500 runs.

This module changes the shape of the answer, not the threshold. Schkoda and
Janzing (arXiv:2510.06995, 2025) show that in a cyclic graph with linear
structural equations the identifiable set is a shortlist: the true root causes
together with their parents lying on a cycle. A single node is not identifiable
inside a cycle, so returning one is the wrong question.

Rule
----
1. Condense the graph into strongly connected components (SCCs). The
   condensation is a DAG, where ancestry is a partial order.
2. Score a channel exactly as ``real_rca._source_value`` does, except that the
   ancestor term only considers ancestors in a *different* SCC:

       min(z, CAP) - max(min(z[a], CAP) for a outside the SCC)
                   + sum(max(min(z[d], CAP) - Z_MIN, 0) for d in children)

   Across components this is the existing continuous ancestor rejection; a
   node whose upstream explanation lives in another component is still
   demoted. Inside a component no ancestor is subtracted, because none is
   identifiable as the cause: the node and its cycle-parents are
   observationally equivalent under the structural equations.
3. Rank all channels by that value. The top-ranked channel selects its SCC;
   the reported answer is that SCC's top-k channels, k = min(SCC size, 5),
   in the same order. For a singleton SCC the shortlist is the single node,
   which is the existing answer.
4. If the anomalous set spans several components, the cross-component order is
   unchanged: whichever component's best channel ranks first selects the
   shortlist, and the other components are ranked behind it. The manipulated
   convention applies ``real_rca._prefer_manipulated_state`` unchanged.

Identity on a DAG
-----------------
When every SCC is a singleton, the same-SCC ancestor set is empty for every
node, so the score is ``real_rca._source_value`` term for term, the shortlist
is one node, and the output is exactly ``real_rca._rank``'s. ``--target
causrca`` asserts this on every one of the 100 causRCA runs, both conventions
and both scores, and re-checks the published expert-graph MAP@3 values
(0.993 / 0.882 / 0.627, pooled 0.823). The synthetic plant graph is also a
DAG, so ``fault_rca``'s 60/60 is reproduced by the same reduction.

Usage
-----
    .\\.venv\\Scripts\\python.exe scripts/rca_scc.py all
    .\\.venv\\Scripts\\python.exe scripts/rca_scc.py tep --edges data/tep/discovery.json
    .\\.venv\\Scripts\\python.exe scripts/rca_scc.py causrca data/causrca
    .\\.venv\\Scripts\\python.exe scripts/rca_scc.py synthetic
    .\\.venv\\Scripts\\python.exe scripts/rca_scc.py all --json docs/rca-scc.json
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
from scipy.stats import ConstantInputWarning

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import real_rca as base  # noqa: E402

MAX_K = 5
# Pre-registered onset protocol (docs/rca-scc.md section 4): the fault is
# injected at 0-based index 20, i.e. `sample` column 21; W = 20 samples = 1 h.
ONSET_INDEX = 20
ONSET_WINDOW = 20
PUBLISHED_AP3 = {"coolant": 0.993, "hydraulic": 0.882, "probe": 0.627,
                 "pooled": 0.823}


def scc_structure(edges, nodes=()) -> dict:
    """SCC ids, condensation-ordered ancestry, and the graph's shape.

    ``ancestors`` and ``descendants`` keep ``real_rca._reachable``'s semantics
    (a node on a cycle can reach itself). The ranking removes same-SCC members
    from the ancestor term, so that self-reference never subtracts a node's
    own evidence. Every channel in ``nodes`` gets an entry, including isolated
    channels that appear in no edge.
    """
    graph = nx.DiGraph()
    graph.add_nodes_from(nodes)
    graph.add_edges_from((src, dst) for src, dst in edges)
    members = sorted(nx.strongly_connected_components(graph),
                     key=lambda component: sorted(component)[0])
    comp = {name: index for index, component in enumerate(members)
            for name in component}
    parents, children = base._adjacency(edges)
    ancestors = {name: base._reachable(name, parents) for name in graph}
    descendants = {name: base._reachable(name, children) for name in graph}
    return {
        "nodes": list(graph.nodes),
        "edges": len(graph.edges),
        "components": [sorted(component) for component in members],
        "sizes": [len(component) for component in members],
        "comp": comp,
        "parents": parents,
        "children": children,
        "ancestors": ancestors,
        "descendants": descendants,
        "sources": sorted(name for name in graph if graph.in_degree(name) == 0),
    }


def _value(name: str, scores: dict[str, float], structure: dict,
           z_min: float) -> float:
    """Own anomaly, minus the best ancestor outside the SCC, plus child excess."""
    comp = structure["comp"]
    own = min(scores[name], base.CAP)
    upstream = max(
        (min(scores[a], base.CAP) for a in structure["ancestors"].get(name, ())
         if a in scores and comp[a] != comp[name]),
        default=0.0)
    downstream = sum(
        max(min(scores[d], base.CAP) - z_min, 0.0)
        for d in structure["children"].get(name, ()) if d in scores)
    return own - upstream + downstream


def rank_scc(scores: dict[str, float], onset: dict[str, float], edges,
             convention: str = "source",
             alarms: frozenset[str] = frozenset(),
             z_min: float = base.Z_MIN, max_k: int = MAX_K,
             structure: dict | None = None) -> dict:
    """Rank channels and return the selected SCC's top-k shortlist.

    ``structure`` may be passed when the graph is fixed across runs; it is
    derived from ``edges`` otherwise. The result's ``ranked`` is the global
    order used for top-1/top-3, ``shortlist`` is the identifiable answer, and
    ``scc``/``k``/``scc_size`` identify it. An empty result means no channel
    cleared ``z_min`` (abstention), exactly as ``real_rca._rank``.
    """
    if convention not in base.CONVENTIONS:
        raise ValueError(f"unknown convention {convention!r}; "
                         f"choose from {base.CONVENTIONS}")
    if not scores or max(scores.values()) < z_min:
        return {"ranked": [], "top1": None, "shortlist": [], "scc": None,
                "k": 0, "scc_size": 0, "values": {}}
    structure = structure or scc_structure(edges, scores)
    values = {name: _value(name, scores, structure, z_min) for name in scores}
    ranked = sorted(scores, key=lambda name: (-values[name], -scores[name],
                                              onset[name]))
    if convention == "manipulated":
        ranked = base._prefer_manipulated_state(ranked, scores, edges, alarms)
    chosen = structure["comp"][ranked[0]]
    members = [name for name in ranked if structure["comp"][name] == chosen]
    k = min(len(members), max_k)
    return {"ranked": ranked, "top1": ranked[0], "shortlist": members[:k],
            "scc": chosen, "k": k, "scc_size": len(members),
            "values": values}


def _topk(rows: list[dict]) -> float:
    return (sum(any(name in row["true"] for name in row["shortlist"])
                for row in rows) / len(rows) if rows else 0.0)


def _with_topk(metric: dict, rows: list[dict]) -> dict:
    metric = dict(metric)
    metric["topk"] = _topk(rows)
    metric["shortlist_mean"] = (
        sum(len(row["shortlist"]) for row in rows) / len(rows) if rows else 0.0)
    returned = [len(row["shortlist"]) for row in rows if row["shortlist"]]
    metric["shortlist_mean_returned"] = (
        sum(returned) / len(returned) if returned else 0.0)
    metric["abstained"] = (sum(not row["shortlist"] for row in rows)
                           / len(rows) if rows else 0.0)
    metric["abstained_right"] = sum(not row["shortlist"] for row in rows)
    metric["top1_right"] = sum(
        bool(row["pred"]) and row["pred"][0] in row["true"] for row in rows)
    metric["top3_right"] = sum(
        any(name in row["true"] for name in row["pred"][:3]) for row in rows)
    metric["topk_right"] = sum(
        any(name in row["true"] for name in row["shortlist"]) for row in rows)
    return metric


def _scc_report(structure: dict, labels: dict[str, str]) -> dict:
    """Human- and JSON-sized SCC summary: sizes, labels, sources."""
    comp = structure["comp"]
    report = {
        "n_nodes": len(structure["nodes"]),
        "n_edges": structure["edges"],
        "n_components": len(structure["components"]),
        "nontrivial": [
            {"size": size, "nodes": members,
             "labels": sorted({name for name in labels.values()
                               if comp[name] == index})}
            for index, (size, members) in enumerate(
                zip(structure["sizes"], structure["components"])) if size > 1],
        "singletons": sum(size == 1 for size in structure["sizes"]),
        "labels": {fault: {"sensor": sensor, "scc": comp[sensor],
                           "scc_size": structure["sizes"][comp[sensor]]}
                   for fault, sensor in labels.items()},
        "sources": [{"node": name,
                     "descendants": len(structure["descendants"][name])}
                    for name in structure["sources"]],
    }
    return report


def _self_check() -> None:
    """The reduction and the cycle case, offline."""
    scores = {"a": 5.0, "b": 4.0, "c": 6.0}
    onset = {name: 0.0 for name in scores}
    edges = {("a", "b"), ("b", "c")}
    new = rank_scc(scores, onset, edges)
    old, old_top = base._rank(scores, onset, edges)
    assert new["ranked"] == old and new["top1"] == old_top
    assert new["shortlist"] == [old_top] and new["k"] == 1
    for convention in base.CONVENTIONS:
        new = rank_scc(scores, onset, edges, convention)
        old, old_top = base._rank(scores, onset, edges, convention)
        assert new["ranked"] == old and new["top1"] == old_top
    # A two-node cycle: the old hard rule rejects both nodes and abstains; the
    # SCC rule ranks both and returns the pair as its shortlist.
    cycle = {("a", "b"), ("b", "a")}
    cycle_scores = {"a": 10.0, "b": 9.0, "c": 0.0}
    new = rank_scc(cycle_scores, onset, cycle)
    assert new["top1"] == "a" and new["shortlist"] == ["a", "b"]
    assert new["k"] == 2
    # The ancestor term still demotes across components: c is upstream of the
    # cycle, so both nodes subtract c, but neither subtracts its same-SCC
    # parent (a is b's parent, b is a's parent; both stay at 12).
    up = {("c", "a"), ("a", "b"), ("b", "a")}
    new = rank_scc({"a": 10.0, "b": 9.0, "c": 4.0}, onset, up)
    assert new["values"]["a"] == 10.0 - 4.0 + 6.0
    assert new["values"]["b"] == 9.0 - 4.0 + 7.0
    assert new["top1"] == "a" and new["shortlist"] == ["a", "b"]
    # The cap is five, and a singleton graph keeps the existing shortlist.
    big = {f"n{i}": 5.0 + i for i in range(8)}
    ring = {(f"n{i}", f"n{(i + 1) % 8}") for i in range(8)}
    new = rank_scc(big, {name: 0.0 for name in big}, ring)
    assert new["k"] == MAX_K and len(new["shortlist"]) == MAX_K
    # Abstention is unchanged.
    assert rank_scc({"a": 0.0, "b": 1.0}, onset, edges)["ranked"] == []


def causrca_identity(clone: Path, score: str = "type-aware") -> dict:
    """Prove the rule reduces to ``real_rca._rank`` on the causRCA DAG.

    Rebuilds each subsystem's expert graph exactly as ``real_rca.run`` does,
    then compares the full ranked list, the top-1 and the singleton shortlist
    for every run, both conventions, against ``real_rca._rank``. Raises if the
    graph has a non-trivial SCC (the identity claim would not apply) or if any
    run differs.
    """
    import tier2_causrca as transfer

    configs, _ = transfer._configs(clone)
    expert = nx.read_gml(clone / "data/expert_graph/expert_graph.gml")
    selector = transfer._selector(clone)
    result: dict = {"clone": _path_label(clone), "score": score, "subsystems": {},
                    "runs": 0, "comparisons": 0, "mismatches": [],
                    "metrics": {}}
    rows_by_key: dict[str, dict[str, list[dict]]] = {}
    for key, group, _ in base.SUBSYSTEMS:
        config = configs[key]
        dig, real = base._select(selector, config, True, True)
        every = base._frames(dig + real)
        union = {name for frame in every for name in frame.columns}
        nodes = sorted(name for name in union if name in expert)
        expert_edges = {(str(src), str(dst))
                        for src, dst in expert.subgraph(nodes).edges()}
        structure = scc_structure(expert_edges, nodes)
        if any(size > 1 for size in structure["sizes"]):
            raise RuntimeError(f"{key}: expert graph is not a DAG; "
                               f"SCC sizes {structure['sizes']}")
        rows: dict[str, list[dict]] = {convention: []
                                       for convention in base.CONVENTIONS}
        for exp in sorted((clone / "data/dig_twin" / group).glob("exp_*")):
            if not exp.is_dir():
                continue
            description = json.loads(
                (exp / f"{exp.name}_description.json").read_text(
                    encoding="utf-8"))
            labels = tuple(description["manipulatedVars"])
            for run_dir in sorted(exp.glob("run_*")):
                result["runs"] += 1
                causes = json.loads(
                    (run_dir / "causes.json").read_text(encoding="utf-8"))
                raw = pd.read_csv(next(run_dir.glob("*.csv")))
                alarms = (frozenset(raw.loc[raw["type"] == "Alarm", "node"])
                          if "type" in raw.columns else frozenset())
                frame = transfer._resample(raw)
                frame = frame[[name for name in frame.columns
                               if name in nodes]]
                scores, onset, _ = base._score(
                    frame, causes["cause_start_at"], causes["diagnosis_at"],
                    score)
                for convention in base.CONVENTIONS:
                    result["comparisons"] += 1
                    old, old_top = base._rank(
                        scores, onset, expert_edges, convention, alarms)
                    new = rank_scc(scores, onset, expert_edges, convention,
                                   alarms, structure=structure)
                    run_id = f"{exp.name}/{run_dir.name}"
                    if new["ranked"] != old or new["top1"] != old_top:
                        result["mismatches"].append(
                            {"run": f"{key}/{run_id}",
                             "convention": convention, "old": old,
                             "new": new["ranked"]})
                    if new["shortlist"] != ([old_top] if old_top else []):
                        result["mismatches"].append(
                            {"run": f"{key}/{run_id}",
                             "convention": convention, "shortlist":
                             new["shortlist"], "old_top": old_top})
                    rows[convention].append({
                        "run": f"{key}/{run_id}", "group": f"{key}/{exp.name}",
                        "true": set(labels), "pred": new["ranked"],
                        "shortlist": new["shortlist"],
                        "ap1": base._apk(set(labels), new["ranked"], 1),
                        "ap3": base._apk(set(labels), new["ranked"], 3)})
        rows_by_key[key] = rows
        result["subsystems"][key] = {
            "nodes": len(nodes), "edges": len(expert_edges),
            "scc_sizes": structure["sizes"],
            "metrics": {convention: _with_topk(base._metric(rows[convention]),
                                              rows[convention])
                        for convention in base.CONVENTIONS},
        }
    for convention in base.CONVENTIONS:
        rows = [row for key, _, _ in base.SUBSYSTEMS
                for row in rows_by_key[key][convention]]
        result["metrics"][convention] = _with_topk(base._metric(rows), rows)
    if result["mismatches"]:
        raise RuntimeError(f"causRCA identity failed on "
                           f"{len(result['mismatches'])} comparisons")
    # The identity is per-run; these are the published numbers it must carry.
    # The published values are the type-aware specification only.
    if score == "type-aware":
        for key, _, _ in base.SUBSYSTEMS:
            value = result["subsystems"][key]["metrics"]["source"]["ap3"]
            assert round(value, 3) == PUBLISHED_AP3[key], (key, value)
        pooled = result["metrics"]["source"]["ap3"]
        assert round(pooled, 3) == PUBLISHED_AP3["pooled"], pooled
    return result


def _path_label(path: Path) -> str:
    """Repo-relative POSIX path for a report, or the absolute path if outside."""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def _tep_discovery(data_dir: Path, edges_path: Path | None) -> dict:
    """The cached graph if given, otherwise a fresh PCMCI+ run."""
    import tep_rca as tep
    if edges_path is not None:
        cached = json.loads(edges_path.read_text(encoding="utf-8"))
        return {"elapsed_s": cached.get("elapsed_s"),
                "n_edges": cached["n_edges"],
                "variables": cached["variables"],
                "edges": cached["edges"],
                "cached": _path_label(edges_path)}
    return tep._discover(tep._normal_frame(data_dir))


def _tep_evaluate(post, label: str, structure: dict, edges, mean, sd,
                  methods) -> tuple[dict[str, list[dict]], dict]:
    """Rank one protocol's post-window means; rows plus the per-fault entry."""
    import tep_rca as tep

    counts = {"runs": 0, "label_anomalous": 0, "label_rejected": 0,
              "label_rejected_outside": 0, "label_in_selected_scc": 0,
              "top1": {}, "k_sum": 0, "rank": [], "scc_rank": []}
    local: dict[str, list[dict]] = {method: [] for method in methods}
    for index in range(post.shape[0]):
        scores = tep._score(post[index], mean, sd)
        onset = {name: 0.0 for name in scores}
        anomalous = {name for name, value in scores.items()
                     if value >= tep.Z_MIN}
        hard, _ = tep._graph_rank(
            scores, structure["ancestors"], structure["descendants"])
        continuous, _ = base._rank(scores, onset, edges, "source")
        source = rank_scc(scores, onset, edges, "source", structure=structure)
        manipulated = rank_scc(scores, onset, edges, "manipulated",
                               structure=structure)
        predictions = {"hard": hard, "continuous": continuous,
                       "scc_source": source["ranked"],
                       "scc_manipulated": manipulated["ranked"]}
        shortlists = {"hard": hard[:1], "continuous": continuous[:1],
                      "scc_source": source["shortlist"],
                      "scc_manipulated": manipulated["shortlist"]}
        for method in methods:
            prediction = predictions[method]
            local[method].append({
                "run": index, "true": {label}, "pred": prediction[:3],
                "shortlist": shortlists[method],
                "ap1": base._apk({label}, prediction, 1),
                "ap3": base._apk({label}, prediction, 3)})
        counts["runs"] += 1
        counts["label_anomalous"] += int(label in anomalous)
        counts["label_rejected"] += int(
            bool(structure["ancestors"][label] & anomalous))
        counts["label_rejected_outside"] += int(any(
            structure["comp"][ancestor] != structure["comp"][label]
            for ancestor in structure["ancestors"][label] & anomalous))
        counts["label_in_selected_scc"] += int(
            structure["comp"][label] == source["scc"])
        counts["k_sum"] += source["k"]
        if source["ranked"]:
            counts["rank"].append(source["ranked"].index(label) + 1)
            members = [name for name in source["ranked"]
                       if structure["comp"][name] == structure["comp"][label]]
            counts["scc_rank"].append(members.index(label) + 1)
        top = source["top1"] or "(abstain)"
        counts["top1"][top] = counts["top1"].get(top, 0) + 1
    entry = {
        "runs": counts["runs"],
        "label_anomalous": counts["label_anomalous"] / counts["runs"],
        "label_rejected": counts["label_rejected"] / counts["runs"],
        "label_rejected_outside": (counts["label_rejected_outside"]
                                   / counts["runs"]),
        "label_in_selected_scc": (counts["label_in_selected_scc"]
                                  / counts["runs"]),
        "shortlist_mean": counts["k_sum"] / counts["runs"],
        "median_label_rank": (float(np.median(counts["rank"]))
                              if counts["rank"] else None),
        "median_label_scc_rank": (float(np.median(counts["scc_rank"]))
                                  if counts["scc_rank"] else None),
        "top1": sorted(counts["top1"].items(),
                       key=lambda item: -item[1])[:5],
        "metrics": {method: _with_topk(base._metric(local[method]),
                                       local[method])
                    for method in methods},
    }
    return local, entry


def _tep_summary(rows: dict[str, list[dict]], faults: dict[int, dict],
                 methods, families: dict[str, list[int]]) -> dict:
    """Pooled, family and per-fault records for one protocol."""
    pooled = {method: _with_topk(base._metric(rows[method]), rows[method])
              for method in methods}
    family_metrics = {
        name: {method: _weighted(faults, members, method)
               for method in methods}
        for name, members in families.items()}
    return {"pooled": pooled, "families": family_metrics,
            "per_fault": faults}


def run_tep(data_dir: Path, edges_path: Path | None = None,
            max_runs: int = 500) -> dict:
    """TEP at the pre-registered onset window and the previous late window.

    Onset is 0-based index 20 (``sample`` 21), W = 20 samples; the reference is
    the six fault-free runs at the same ``[20, 40)`` indices. The late window is
    the previous protocol, unchanged. Both share the graph, gate and SCC rule.
    """
    import tep_rca as tep

    tep._self_check()
    normal = tep._normal_frame(data_dir)
    values = normal.to_numpy(float)
    late_mean = values.mean(axis=0)
    late_sd = values.std(axis=0, ddof=0)
    # Pre-registered onset reference: the six fault-free runs at the same
    # 0-based indices as the post window, pooled per channel.
    runs = values.reshape(tep.NORMAL_RUNS, -1, len(tep.VARS))
    reference = runs[:, ONSET_INDEX:ONSET_INDEX + ONSET_WINDOW, :]
    flat = reference.reshape(-1, len(tep.VARS))
    onset_mean = flat.mean(axis=0)
    onset_sd = flat.std(axis=0, ddof=0)
    discovery = _tep_discovery(data_dir, edges_path)
    edges = [(edge["src"], edge["dst"]) for edge in discovery["edges"]]
    structure = scc_structure(edges, tep.VARS)
    labels = {fault: value[1] for fault, value in tep.FAULTS.items()}
    faulty = tep._load(data_dir / tep.DATA_FILES["faulty_training"][0],
                       tep.DATA_FILES["faulty_training"][1],
                       tep.DATA_FILES["faulty_training"][2])

    methods = ("hard", "continuous", "scc_source", "scc_manipulated")
    families = {
        "step": [fault for fault in tep.FAULTS if fault in (1, 2, 3, 4, 5, 6, 7)],
        "random": [fault for fault in tep.FAULTS if fault in (9, 10, 11, 12)],
        "sticking": [fault for fault in tep.FAULTS if fault in (14, 15)],
    }
    protocols = {
        name: {"rows": {method: [] for method in methods}, "faults": {}}
        for name in ("late", "onset")}
    for fault in tep.FAULTS:
        arrays = tep._fault_arrays(faulty, fault)[:max_runs]
        label = labels[fault]
        meta = {"description": tep.FAULTS[fault][0], "sensor": label,
                "arguable": tep.FAULTS[fault][2],
                "scc_size": structure["sizes"][structure["comp"][label]]}
        windows = (
            ("late", arrays[:, -tep.WINDOW:, :].mean(axis=1),
             late_mean, late_sd),
            ("onset", arrays[:, ONSET_INDEX:ONSET_INDEX + ONSET_WINDOW,
                             :].mean(axis=1), onset_mean, onset_sd),
        )
        for protocol, post, mean, sd in windows:
            local, entry = _tep_evaluate(
                post, label, structure, edges, mean, sd, methods)
            entry.update(meta)
            protocols[protocol]["faults"][fault] = entry
            for method in methods:
                protocols[protocol]["rows"][method].extend(local[method])

    result = {
        "data": {"dir": _path_label(data_dir), "normal_runs": tep.NORMAL_RUNS,
                 "T": len(normal), "z_min": tep.Z_MIN, "max_runs": max_runs},
        "protocol": {
            "onset": {
                "index0": ONSET_INDEX,
                "sample_column": ONSET_INDEX + 1,
                "window": ONSET_WINDOW,
                "post": f"[{ONSET_INDEX}, {ONSET_INDEX + ONSET_WINDOW})",
                "reference": "six fault-free runs, same 0-based indices "
                             f"[{ONSET_INDEX}, {ONSET_INDEX + ONSET_WINDOW})",
            },
            "late": {
                "window": tep.WINDOW,
                "post": "last 60 samples (sample 441..500)",
                "reference": "3000-sample fault-free mean/sd",
            },
        },
        "discovery": {"n_edges": discovery["n_edges"],
                      "elapsed_s": discovery.get("elapsed_s"),
                      "cached": discovery.get("cached"),
                      "variables": discovery.get("variables")},
        "scc": _scc_report(structure, labels),
    }
    for protocol in ("late", "onset"):
        result[protocol] = _tep_summary(
            protocols[protocol]["rows"], protocols[protocol]["faults"],
            methods, families)
    return result


def _weighted(faults: dict, members: list[int], method: str) -> dict:
    """Run-weighted pool of per-fault metrics (no per-run rows kept)."""
    total = sum(faults[fault]["runs"] for fault in members)
    out = {}
    for key in ("top1", "top3", "ap1", "ap3", "topk", "shortlist_mean",
                "shortlist_mean_returned", "abstained"):
        out[key] = sum(faults[fault]["metrics"][method][key]
                       * faults[fault]["runs"] for fault in members) / total
    for key in ("top1_right", "top3_right", "topk_right", "abstained_right"):
        out[key] = sum(faults[fault]["metrics"][method][key]
                       for fault in members)
    out["n"] = total
    return out


def run_synthetic(seeds: int = 20) -> dict:
    """The plant's three fault modes: old graph rule and the SCC reranking."""
    import fault_rca as fm
    from core.discover import run as discover
    from sim.plant import OBSERVED, simulate

    _, clean, _ = simulate(fm.DISCOVERY_STEPS, fault_rate=0.0, drift=False,
                           excite=True)
    graph = discover(clean, "pcmci")
    graph_edges = list(graph.edges)
    edges = [(src, dst) for src, dst, _lag in graph_edges]
    structure = scc_structure(edges, OBSERVED)
    chosen = fm.SEEDS[:seeds]
    scores: dict[str, list[dict[str, float]]] = {kind: [] for kind in fm.FAULTS}
    old_preds: dict[str, list[str | None]] = {kind: [] for kind in fm.FAULTS}
    new_preds: dict[str, list[str | None]] = {kind: [] for kind in fm.FAULTS}
    corr_preds: dict[str, list[str | None]] = {kind: [] for kind in fm.FAULTS}
    for kind in fm.FAULTS:
        for seed in chosen:
            _, rows, _ = simulate(
                fm.STEPS, fault=kind, fault_rate=fm.FAULT_RATE,
                fault_from=fm.FAULT_FROM, drift=False, excite=True, seed=seed)
            z = fm.anomaly_scores(rows)
            onset = {name: 0.0 for name in z}
            scores[kind].append(z)
            old_preds[kind].append(fm.graph_root(z, graph_edges))
            new_preds[kind].append(
                rank_scc(z, onset, edges, structure=structure)["top1"])
            corr_preds[kind].append(fm.top_channel(z))
    total = len(fm.FAULTS) * len(chosen)
    old_right = sum(pred == fm.ROOT[kind] for kind in fm.FAULTS
                    for pred in old_preds[kind])
    new_right = sum(pred == fm.ROOT[kind] for kind in fm.FAULTS
                    for pred in new_preds[kind])
    corr_right = sum(pred == fm.ROOT[kind] for kind in fm.FAULTS
                     for pred in corr_preds[kind])
    per_fault = {}
    for kind in fm.FAULTS:
        per_fault[kind] = {
            "root": fm.ROOT[kind],
            "old_graph_accuracy": (sum(pred == fm.ROOT[kind]
                                       for pred in old_preds[kind])
                                   / len(chosen)),
            "scc_accuracy": (sum(pred == fm.ROOT[kind]
                                 for pred in new_preds[kind])
                             / len(chosen)),
            "correlation_accuracy": (sum(pred == fm.ROOT[kind]
                                         for pred in corr_preds[kind])
                                     / len(chosen)),
        }
    return {
        "seeds": len(chosen), "steps": fm.STEPS, "fault_from": fm.FAULT_FROM,
        "fault_rate": fm.FAULT_RATE, "discovery_steps": fm.DISCOVERY_STEPS,
        "graph": {"n_nodes": len(structure["nodes"]),
                  "n_edges": structure["edges"],
                  "nontrivial": [members for members in structure["components"]
                                 if len(members) > 1],
                  "sources": structure["sources"]},
        "old_graph": {"right": old_right, "total": total,
                      "accuracy": old_right / total},
        "scc": {"right": new_right, "total": total,
                "accuracy": new_right / total},
        "correlation": {"right": corr_right, "total": total,
                        "accuracy": corr_right / total},
        "per_fault": per_fault,
        "signature_median_z": {
            kind: {name: float(np.median([z[name] for z in scores[kind]]))
                   for name in fm.SIGNATURE_CHANNELS}
            for kind in fm.FAULTS},
    }


def print_tep(result: dict) -> None:
    data, scc = result["data"], result["scc"]
    print(f"\nTEP | 13 faults x {data['max_runs']} runs | "
          f"z >= {data['z_min']:.1f}")
    print(f"protocols: late {result['protocol']['late']['window']} samples "
          f"({result['protocol']['late']['post']}); onset "
          f"{result['protocol']['onset']['window']} samples "
          f"({result['protocol']['onset']['post']}, sample column "
          f"{result['protocol']['onset']['sample_column']})")
    print(f"graph: {scc['n_nodes']} nodes, {scc['n_edges']} edges, "
          f"{scc['n_components']} SCCs "
          f"({scc['singletons']} singleton, "
          f"{len(scc['nontrivial'])} non-trivial)")
    for entry in scc["nontrivial"]:
        print(f"  SCC size {entry['size']:2d}: labels {entry['labels']}")
    print("  sources: " + ", ".join(
        f"{entry['node']} ({entry['descendants']} descendants)"
        for entry in scc["sources"]))
    print(f"\nSCC source, per fault: late | onset (counts out of 500)")
    print(f"{'fault':6s} {'sensor':9s} {'SCC':>4s} | {'z':>5s} {'t1':>4s} "
          f"{'t3':>4s} {'tk':>4s} | {'z':>5s} {'t1':>4s} {'t3':>4s} {'tk':>4s}")
    print("-" * 74)
    for fault, late in result["late"]["per_fault"].items():
        onset = result["onset"]["per_fault"][fault]
        lm = late["metrics"]["scc_source"]
        om = onset["metrics"]["scc_source"]
        print(f"IDV{fault:<3d} {late['sensor']:9s} {late['scc_size']:4d} | "
              f"{late['label_anomalous']:5.2f} {lm['top1_right']:4d} "
              f"{lm['top3_right']:4d} {lm['topk_right']:4d} | "
              f"{onset['label_anomalous']:5.2f} {om['top1_right']:4d} "
              f"{om['top3_right']:4d} {om['topk_right']:4d}")
    print("-" * 74)
    print(f"{'protocol':7s} {'method':26s} {'top1':>6s} {'top3':>6s} "
          f"{'topk':>6s} {'MAP@1':>6s} {'MAP@3':>6s} {'abstain':>7s}")
    labels = {"hard": "hard ancestor rule",
              "continuous": "continuous (all ancestors)",
              "scc_source": "SCC source",
              "scc_manipulated": "SCC manipulated"}
    for protocol in ("late", "onset"):
        for method, label in labels.items():
            metric = result[protocol]["pooled"][method]
            print(f"{protocol:7s} {label:26s} {metric['top1']:6.3f} "
                  f"{metric['top3']:6.3f} {metric['topk']:6.3f} "
                  f"{metric['ap1']:6.3f} {metric['ap3']:6.3f} "
                  f"{metric['abstained']:7.3f}")
    print("\nfamilies, SCC source (top1/top3/topk counts)")
    for name in ("step", "random", "sticking"):
        late = result["late"]["families"][name]["scc_source"]
        onset = result["onset"]["families"][name]["scc_source"]
        print(f"  {name:9s} n={late['n']:4d}  late "
              f"{late['top1_right']}/{late['top3_right']}/{late['topk_right']}"
              f"  onset {onset['top1_right']}/{onset['top3_right']}/"
              f"{onset['topk_right']}")
    late = result["late"]["pooled"]["scc_source"]
    onset = result["onset"]["pooled"]["scc_source"]
    print(f"\nSCC source top-1: late {late['top1_right']}/{late['n']}, "
          f"onset {onset['top1_right']}/{onset['n']}")


def print_causrca(result: dict) -> None:
    print(f"\ncausRCA identity | score {result['score']} | "
          f"{result['runs']} runs x 2 conventions = "
          f"{result['comparisons']} comparisons")
    print("subsystem  nodes edges  SCC sizes             top1   top3   topk "
          "  MAP@3")
    for key, _, _ in base.SUBSYSTEMS:
        entry = result["subsystems"][key]
        metric = entry["metrics"]["source"]
        sizes = entry["scc_sizes"]
        shape = (f"{len(sizes)} singletons" if all(size == 1 for size in sizes)
                 else str(sizes))
        print(f"{key:9s}  {entry['nodes']:4d} {entry['edges']:5d}  "
              f"{shape:22s} {metric['top1']:5.3f}  "
              f"{metric['top3']:5.3f}  {metric['topk']:5.3f}  "
              f"{metric['ap3']:5.3f}")
    metric = result["metrics"]["source"]
    print(f"{'pooled':9s}  {result['runs']:4d}       "
          f"{'':22s} {metric['top1']:5.3f}  {metric['top3']:5.3f}  "
          f"{metric['topk']:5.3f}  {metric['ap3']:5.3f}")
    print(f"mismatches: {len(result['mismatches'])}")
    print("published expert source MAP@3: "
          + ", ".join(f"{key} {PUBLISHED_AP3[key]:.3f}"
                      for key, _, _ in base.SUBSYSTEMS)
          + f", pooled {PUBLISHED_AP3['pooled']:.3f}")


def print_synthetic(result: dict) -> None:
    graph = result["graph"]
    print(f"\nsynthetic plant | {result['seeds']} seeds x 3 fault modes")
    print(f"graph: {graph['n_nodes']} nodes, {graph['n_edges']} edges, "
          f"non-trivial SCCs {graph['nontrivial'] or 'none (DAG)'}")
    print(f"  sources: {graph['sources']}")
    print(f"  old graph rule {result['old_graph']['right']}/"
          f"{result['old_graph']['total']}; SCC rule "
          f"{result['scc']['right']}/{result['scc']['total']}; "
          f"correlation {result['correlation']['right']}/"
          f"{result['correlation']['total']}")


def _json_default(value):
    if isinstance(value, set):
        return sorted(value)
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    return str(value)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", nargs="?", default="all",
                        choices=("tep", "causrca", "synthetic", "all"))
    parser.add_argument("clone", nargs="?", type=Path, default=None,
                        help="causRCA clone (default data/causrca)")
    parser.add_argument("--data", type=Path, default=ROOT / "data/tep")
    parser.add_argument("--edges", type=Path, default=None,
                        help="cached TEP discovery JSON; default uses "
                             "data/tep/discovery.json when present")
    parser.add_argument("--max-runs", type=int, default=500)
    parser.add_argument("--score", choices=base.SCORES, default="type-aware")
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args(argv)
    warnings.simplefilter("ignore", ConstantInputWarning)
    _self_check()
    result: dict = {}
    wants = (("tep", "causrca", "synthetic")
             if args.target == "all" else (args.target,))
    if "causrca" in wants:
        clone = (args.clone or ROOT / "data/causrca").resolve()
        if not (clone / "data/expert_graph/expert_graph.gml").exists():
            print(f"BLOCKED: {clone} is not a causRCA clone")
            return 2
        try:
            identity = causrca_identity(clone, args.score)
        except RuntimeError as error:
            print(f"BLOCKED: {error}")
            return 2
        result["causrca"] = identity
        print_causrca(identity)
    if "tep" in wants:
        data_dir = args.data.resolve()
        edges_path = args.edges
        if edges_path is None:
            cached = data_dir / "discovery.json"
            edges_path = cached if cached.exists() else None
        try:
            tep_result = run_tep(data_dir, edges_path, args.max_runs)
        except FileNotFoundError as error:
            print(f"BLOCKED: {error}")
            return 2
        result["tep"] = tep_result
        print_tep(tep_result)
    if "synthetic" in wants:
        synthetic = run_synthetic()
        result["synthetic"] = synthetic
        print_synthetic(synthetic)
        if synthetic["old_graph"]["accuracy"] != 1.0:
            print("WARNING: fault_rca.graph_root is no longer 60/60")
        if synthetic["scc"]["accuracy"] != 1.0:
            print("WARNING: the SCC rule does not reproduce 60/60")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, indent=2,
                                        default=_json_default) + "\n",
                             encoding="utf-8")
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
