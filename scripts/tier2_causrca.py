"""Transfer test: our PCMCI+ harness on the causRCA industrial dataset.

Usage
-----
    .\\.venv\\Scripts\\python.exe scripts/tier2_causrca.py data/causrca
    .\\.venv\\Scripts\\python.exe scripts/tier2_causrca.py data/causrca --subsystem coolant

Protocol
--------
Data selection is causRCA's own, read from ``eval/cd/cd_eval.py``:
the subsystem node list, all digital-twin runs that cover at least a third of
it, and the ten normal-operation files with the highest
``nodes_present * value_change_rate`` score. Rows are pruned to the node list.
This is the selection behind the paper's Table 3.

Preprocessing is causRCA's 500 ms zero-order-hold grid (``time_step_ms=500``):
every channel keeps its last published value until the next change. Their
``discretize.py`` cannot run on pandas 3 (it assigns floats into a string
column), so the grid is reimplemented here with the same convention.

Two methods are run on every selected dataset:

* ``ours`` - PCMCI+ via ``core.discover.run``: ParCorr, ``tau_min=0``,
  ``tau_max=2``, ``pc_alpha=0.05``. Constant channels are dropped because a
  partial correlation with a zero-variance channel is undefined.
* ``replicate`` - causRCA's ``PCMCIModel``: PCMCI (not PCMCI+),
  ``tau_max=1``, ``alpha=0.01``, ParCorr. Every lag's p-value is collapsed by
  taking the minimum over lags and thresholding at alpha; constants are kept,
  as in their code. Parameters and the vote threshold are parsed from
  ``eval/cd/cd_eval.py``. This row checks our preprocessing and scoring
  against their published number; it is not our method.

Per-dataset graphs are combined by majority voting, as in their
``CausalGraphLearner``: an edge is kept when it appears in at least 60% of the
datasets that contain both endpoints (the threshold in their PCMCI config).

Ground truth
------------
``data/expert_graph/expert_graph.gml`` restricted to the variables that occur
in the selected data and in the expert graph. Four nodes named in the coolant
config (``F_A_700311``, ``F_Transport_Ok``, ``CLT_A_700309``,
``CLT_Level_gt_Max``) occur in neither the data nor the graph, so no prediction
about them can be scored and they are dropped. This leaves 17 coolant
variables / 11 edges, 17 hydraulic / 18, 11 probe / 15. The expert graph is a
DAG: every truth edge is directed.

Metric convention
-----------------
* ``skeleton`` - direction ignored. A link at any lag counts once; a learned
  contemporaneous pair counts once even when both orientations are present.
* ``directed`` - a tigramite ``-->`` link at any lag. ``o->``/``x->`` count
  as skeleton claims even at a positive lag, matching ``core/discover.py``'s
  rule that only ``-->`` is a directed claim. No lagged ``o->``/``x->``
  appeared in these runs, so the choice does not move the numbers.
* ``SHD_directed`` = |predicted directed XOR truth directed|.
* ``SHD_skeleton`` = |predicted skeleton XOR truth skeleton|.
* Precision/recall/F1 are over the 17/17/11 scorable variables only.

The published comparison is the ``pcmci_default`` row of
``eval/cd/results/evaluation_results.csv`` (the file causRCA's README maps to
paper Table 3). Their model is PCMCI, not PCMCI+, so the row is labelled
``published PCMCI`` in the output.

Known limits, reported rather than hidden: the digital-twin files are fault
runs (the fault is injected mid-run), and the real-operation files are short
normal-operation windows. Neither is a single stationary trace, which is what
PCMCI+ assumes. The published pipeline has the same property.
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import logging
import sys
import warnings
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
from scipy.stats import ConstantInputWarning
from tigramite.data_processing import DataFrame
from tigramite.independence_tests.parcorr import ParCorr
from tigramite.pcmci import PCMCI

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.discover import (  # noqa: E402
    GraphResult, PC_ALPHA as OUR_PC_ALPHA, TAU_MAX as OUR_TAU_MAX,
    run as discover_run, score as discover_score)

TIME_STEP_S = 0.5
BOOL = {True: 1.0, False: 0.0, "True": 1.0, "False": 0.0}


def _configs(clone: Path) -> tuple[dict, dict]:
    """Literal-evaluate causRCA's dataset configs and PCMCI parameters."""
    src = (clone / "eval/cd/cd_eval.py").read_text(encoding="utf-8")
    tree = ast.parse(src)

    def assignment(name: str) -> ast.Assign:
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == name
                    for t in node.targets):
                return node
        raise RuntimeError(f"{name} not found in eval/cd/cd_eval.py")

    datasets = ast.literal_eval(assignment("DATASET_CONFIGS").value)

    model = assignment("MODEL_CONFIGS").value
    pcmci = None
    for key, value in zip(model.keys, model.values):
        if ast.literal_eval(key) == "pcmci_default":
            # model_class is a Name node; only the literal config is needed.
            pcmci = {ast.literal_eval(k): ast.literal_eval(v)
                     for k, v in zip(value.keys, value.values)
                     if ast.literal_eval(k) in ("params", "threshold")}
    if pcmci is None:
        raise RuntimeError("pcmci_default not found in eval/cd/cd_eval.py")
    return datasets, pcmci


def _selector(clone: Path):
    """Import causRCA's DatasetSelector without importing their heavy package."""
    path = clone / "data/select_datasets.py"
    spec = importlib.util.spec_from_file_location("causrca_select", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.DatasetSelector(
        dig_twin_dir=str(clone / "data/dig_twin"),
        real_op_dir=str(clone / "data/real_op"))


def _resample(raw: pd.DataFrame) -> pd.DataFrame:
    """causRCA's 500 ms zero-order hold, on pandas 3."""
    df = raw.copy()
    is_bool = df["type"].isin(["Binary", "Alarm"])
    numeric = pd.to_numeric(df["value"], errors="coerce")
    flag = df["value"].map(BOOL)
    df["value"] = np.where(is_bool, flag, numeric).astype(float)

    time_points = np.arange(0, df["time_s"].max() + TIME_STEP_S, TIME_STEP_S)
    columns = {}
    for node, part in df.groupby("node", sort=False):
        part = part.sort_values("time_s")
        series = pd.Series(part["value"].to_numpy(float),
                           index=part["time_s"].to_numpy(float))
        # pad, not ffill-after-reindex: change timestamps are off the grid.
        columns[node] = series.reindex(time_points, method="pad").bfill()
    out = pd.DataFrame(columns, index=time_points)
    return out.fillna(0.0)


def _our_graph(df: pd.DataFrame):
    """PCMCI+ through the repo harness; returns names, skeleton, directed."""
    rows = [{name: float(value) for name, value in zip(df.columns, record)}
            for record in df.to_numpy()]
    result = discover_run(rows, "pcmci", variables=list(df.columns))
    directed = {(src, dst) for src, dst, _lag in result.edges}
    skeleton = set(directed)
    skeleton |= {(src, dst) for src, dst, _lag in result.skeleton}
    skeleton |= {(src, dst) for src, dst, _lag in result.indeterminate}
    return result.variables, {frozenset(pair) for pair in skeleton}, directed


def _replicated_graph(df: pd.DataFrame, tau_max: int, alpha: float):
    """causRCA PCMCIModel.learn(): run_pcmci, min p over lags, directed."""
    names = list(df.columns)
    data = df.to_numpy(float)
    result = PCMCI(
        DataFrame(data), cond_ind_test=ParCorr(significance="analytic"),
        verbosity=0).run_pcmci(tau_max=tau_max, pc_alpha=alpha,
                               max_conds_dim=None)
    p_matrix = result["p_matrix"]
    directed = set()
    for cause in range(len(names)):
        for effect in range(len(names)):
            if cause == effect:
                continue
            if np.min(p_matrix[cause, effect, :]) < alpha:
                directed.add((names[cause], names[effect]))
    return names, {frozenset(pair) for pair in directed}, directed


def _majority(graphs, threshold: float):
    """Vote edges over datasets that contain both endpoints."""
    names = sorted({name for graph_names, _, _ in graphs for name in graph_names})
    skeleton, directed = set(), set()
    for i, left in enumerate(names):
        for right in names[i + 1:]:
            present = [g for g in graphs
                       if left in g[0] and right in g[0]]
            if not present:
                continue
            pair = frozenset((left, right))
            votes = sum(pair in g[1] for g in present) / len(present)
            if votes >= threshold:
                skeleton.add(pair)
    for cause in names:
        for effect in names:
            if cause == effect:
                continue
            present = [g for g in graphs
                       if cause in g[0] and effect in g[0]]
            if not present:
                continue
            votes = sum((cause, effect) in g[2] for g in present) / len(present)
            if votes >= threshold:
                directed.add((cause, effect))
                skeleton.add(frozenset((cause, effect)))
    return skeleton, directed


def _prf(tp: int, n_pred: int, n_truth: int) -> tuple[float, float, float]:
    precision = tp / n_pred if n_pred else 0.0
    recall = tp / n_truth if n_truth else 0.0
    f1 = (2 * precision * recall / (precision + recall)
          if precision + recall else 0.0)
    return precision, recall, f1


def _score(pred_skeleton, pred_directed, truth_edges, nodes):
    truth_skeleton = {frozenset(e) for e in truth_edges}
    truth_directed = set(truth_edges)
    skel = {pair for pair in pred_skeleton
            if all(name in nodes for name in pair)}
    direct = {(src, dst) for src, dst in pred_directed
              if src in nodes and dst in nodes}

    s_tp = len(skel & truth_skeleton)
    s_precision, s_recall, s_f1 = _prf(s_tp, len(skel), len(truth_skeleton))
    d_tp = len(direct & truth_directed)
    d_precision, d_recall, d_f1 = _prf(d_tp, len(direct), len(truth_directed))

    # Use the repo harness's supplied-truth path for the directed numbers, so
    # the transfer script and the plant score share one implementation.
    scored = discover_score(
        GraphResult(edges=[(src, dst, 0) for src, dst in direct],
                    variables=list(nodes)),
        [(src, dst, 0) for src, dst in truth_directed],
        unobservable=set(), confounded_truth=set())
    assert (scored.precision, scored.recall_directed, scored.f1) == (
        d_precision, d_recall, d_f1)

    return {
        "skel_n": len(skel), "skel_tp": s_tp,
        "skel_p": s_precision, "skel_r": s_recall, "skel_f1": s_f1,
        "shd_skel": len(skel ^ truth_skeleton),
        "dir_n": len(direct), "dir_tp": d_tp,
        "dir_p": d_precision, "dir_r": d_recall, "dir_f1": d_f1,
        "shd_dir": scored.shd_directed,
        "reversed": len({(dst, src) for src, dst in direct} & truth_directed),
        "dir_tp_edges": sorted(direct & truth_directed),
    }


def _published(clone: Path, subsystem: str) -> dict | None:
    path = clone / "eval/cd/results/evaluation_results.csv"
    table = pd.read_csv(path)
    table.columns = [column.strip() for column in table.columns]
    hit = table[(table["dataset"].str.strip() == subsystem)
                & (table["model"].str.strip() == "pcmci_default")]
    if hit.empty:
        return None
    row = hit.iloc[0]
    return {"f1": float(row["F1"]), "precision": float(row["precision"]),
            "recall": float(row["recall"]), "shd": int(row["shd"]),
            "nnz": int(row["nnz"])}


def _fmt_range(values) -> str:
    values = list(values)
    return f"{min(values)}-{int(np.median(values))}-{max(values)}"


def run_subsystem(clone: Path, key: str, configs: dict, pcmci: dict):
    config = configs[key]
    logging.disable(logging.CRITICAL)
    selector = _selector(clone)
    dig, real = selector.select_datasets(
        include_dig_twin=True, include_real_op=True,
        dig_twin_subdirs=config["dig_twin_subdirs"],
        node_filter=config["selected_nodes"],
        real_op_top_n=config["real_op_top_n"],
        prune_dig_twin_by_nodes=config["prune_dig_twin_by_nodes"],
        prune_real_op_by_nodes=config["prune_real_op_by_nodes"])
    logging.disable(logging.NOTSET)

    frames, sources = [], []
    for source, datasets in (("dig_twin", dig), ("real_op", real)):
        for raw in datasets:
            frame = _resample(raw)
            if len(frame) and frame.shape[1] >= 2:
                frames.append(frame)
                sources.append(source)

    ours, replicated = [], []
    for frame in frames:
        names, skeleton, directed = _our_graph(frame)
        ours.append((names, skeleton, directed))
        names, skeleton, directed = _replicated_graph(
            frame, pcmci["params"]["tau_max"], pcmci["params"]["alpha"])
        replicated.append((names, skeleton, directed))

    # The expert graph is a DAG; restrict to variables present in the data.
    graph = nx.read_gml(clone / "data/expert_graph/expert_graph.gml")
    union = {name for names, _, _ in ours for name in names}
    nodes = {name for name in union if name in graph}
    truth_edges = {(str(src), str(dst)) for src, dst in graph.subgraph(nodes).edges()}

    published = _published(clone, key)
    rows = []
    for label, graphs in (("ours PCMCI+", ours),
                          ("replicate PCMCI", replicated)):
        skeleton, directed = _majority(graphs, pcmci["threshold"])
        metrics = _score(skeleton, directed, truth_edges, nodes)
        rows.append({"method": label, **metrics})

    return {
        "key": key,
        "selected_nodes": len(config["selected_nodes"]),
        "varying": [len(names) for names, _, _ in ours],
        "T": [len(frame) for frame in frames],
        "sources": {source: sources.count(source)
                    for source in ("dig_twin", "real_op")},
        "nodes": len(nodes),
        "truth_edges": len(truth_edges),
        "published": published,
        "rows": rows,
    }


def print_result(result: dict):
    print(f"\n=== {result['key']} ===")
    print(f"selected nodes {result['selected_nodes']}; "
          f"scorable {result['nodes']} / truth edges {result['truth_edges']}; "
          f"datasets {result['sources']['dig_twin']} dig_twin + "
          f"{result['sources']['real_op']} real_op")
    print(f"varying channels per run {_fmt_range(result['varying'])}; "
          f"T per run {_fmt_range(result['T'])}")
    published = result["published"]
    if published:
        print(f"published PCMCI (Table 3): F1 {published['f1']:.4f} "
              f"precision {published['precision']:.3f} "
              f"recall {published['recall']:.3f} "
              f"SHD {published['shd']} nnz {published['nnz']}")
    header = (f"{'method':16} {'dir_n':>5} {'dir_P':>6} {'dir_R':>6} "
              f"{'dir_F1':>7} {'SHDd':>4} | {'skel_n':>6} {'skel_P':>6} "
              f"{'skel_R':>6} {'skel_F1':>7} {'SHDs':>4} {'rev':>3}")
    print(header)
    print("-" * len(header))
    for row in result["rows"]:
        print(f"{row['method']:16} {row['dir_n']:5d} {row['dir_p']:6.3f} "
              f"{row['dir_r']:6.3f} {row['dir_f1']:7.3f} {row['shd_dir']:4d} | "
              f"{row['skel_n']:6d} {row['skel_p']:6.3f} {row['skel_r']:6.3f} "
              f"{row['skel_f1']:7.3f} {row['shd_skel']:4d} "
              f"{row['reversed']:3d}")
    for row in result["rows"]:
        if row["dir_tp_edges"]:
            found = ", ".join(f"{src}->{dst}" for src, dst in row["dir_tp_edges"])
            print(f"  {row['method']} directed TPs: {found}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clone", type=Path, help="path to the causRCA clone")
    parser.add_argument("--subsystem", default="all",
                        choices=["all", "coolant", "hydraulic", "probe"])
    args = parser.parse_args(argv)
    clone = args.clone.resolve()
    if not (clone / "data/expert_graph/expert_graph.gml").exists():
        print(f"BLOCKED: {clone} is not a causRCA clone")
        return 2

    warnings.simplefilter("ignore", ConstantInputWarning)
    configs, pcmci = _configs(clone)
    keys = (["coolant", "hydraulic", "probe"] if args.subsystem == "all"
            else [args.subsystem])
    print(f"causRCA transfer test | ours: PCMCI+ ParCorr tau_max={OUR_TAU_MAX} "
          f"alpha={OUR_PC_ALPHA} | vote {pcmci['threshold']}")
    print("replicate: causRCA PCMCIModel "
          f"tau_max={pcmci['params']['tau_max']} alpha={pcmci['params']['alpha']} "
          "(PCMCI, min p over lags)")
    print("directed = '-->' only; 'o->'/'x->' at lag 0 are skeleton-only | "
          "SHDd = directed, SHDs = direction-ignoring")
    for key in keys:
        print_result(run_subsystem(clone, key, configs, pcmci))
    return 0


if __name__ == "__main__":
    sys.exit(main())
