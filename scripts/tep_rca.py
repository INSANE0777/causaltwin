"""Root-cause attribution on the Tennessee Eastman Process benchmark.

The causRCA experiment (``scripts/real_rca.py``) scored a rule on binary
occupancy flags and instantaneous control logic. This script applies the same
statistic and the same source rule to 52 continuous analog channels and 20
step/random/drift faults, to see whether the rule transfers or was a property
of causRCA's fault shape.

Protocol
--------
* Data: Rieth et al. (2017), Harvard Dataverse doi:10.7910/DVN/6C3JR1,
  training files only. 500 fault-free runs of 500 samples and 500 runs for
  each of IDV(1)..IDV(20), sampled every 3 minutes.
* Normal reference: the first six fault-free runs concatenated, T = 3000,
  52 variables. The concatenation is of independent stationary runs; the
  seams are a known, stated property, not a simulated transient.
* Anomaly score: for each fault run, the last ``WINDOW`` samples (60 samples =
  3 h) are compared with the normal reference's mean in normal-reference
  standard deviations, ``|mean(post) - mean(normal)| / sd(normal)``. This is
  ``real_rca._anomaly``'s mean-shift statistic with the normal run as the
  reference window. ``Z_MIN = 3.0`` is imported from ``real_rca`` unchanged.
* Graph rule: a channel is rejected when any of its ancestors is anomalous
  (z >= Z_MIN); among survivors, the channel with the most anomalous
  descendants wins, ties by own z then name. Rejected channels are not
  eligible for top-3. If a cycle leaves no survivor, the rule abstains and
  the run is scored as a miss.
* Baseline: the most anomalous channel, no graph. Ties by name.
* Labels: the sensor that most directly observes the fault's manipulated
  input. The full table, including every arguable mapping, is ``FAULTS``
  below and is printed by ``--mapping``. Faults with no defensible single
  sensor are excluded and listed.

Discovery
---------
PCMCI+ with ParCorr, ``tau_min=0``, ``tau_max=2``, ``pc_alpha=0.05``, the same
settings as ``core.discover.run``, plus ``max_conds_dim=3`` and
``max_conds_py=max_conds_px=max_conds_px_lagged=3``. The caps are runtime
concessions, not attribution parameters: the uncapped 52-variable PC phase was
still testing conditioning sets of 14 variables after 14 minutes, and the
first capped run still regressed on 53 predictors because tigramite adds all
lagged parents. TEP has no ground-truth graph, so discovery is reported
(edges, strengths, wall time) but not scored: there is no precision, recall or
SHD to compute.

Usage
-----
    .\\.venv\\Scripts\\python.exe scripts/tep_rca.py
    .\\.venv\\Scripts\\python.exe scripts/tep_rca.py --edges data/tep/discovery.json
    .\\.venv\\Scripts\\python.exe scripts/tep_rca.py --json $env:TEMP\\tep-rca.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyreadr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tigramite.data_processing import DataFrame  # noqa: E402
from tigramite.independence_tests.parcorr import ParCorr  # noqa: E402
from tigramite.pcmci import PCMCI  # noqa: E402

from core.discover import _extract  # noqa: E402
from real_rca import Z_MIN, _apk, _metric  # noqa: E402

VARS = [f"xmeas_{i}" for i in range(1, 42)] + [f"xmv_{i}" for i in range(1, 12)]
NORMAL_RUNS = 6          # 6 x 500 = 3000 samples
WINDOW = 60              # samples; fixed before scoring, 3 h at 3 min sampling
CAP = 1e6
DATA_FILES = {
    "fault_free_training": ("TEP_FaultFree_Training.RData", "fault_free_training",
                            "ec126484534331f85001d8c4ebce6d17"),
    "faulty_training": ("TEP_Faulty_Training.RData", "faulty_training",
                        "c5f594d54c47e620ff877feb58407fda"),
}

# fault ID -> (description, mapped sensor, arguable, note)
FAULTS = {
    1: ("A/C feed ratio, B composition constant (stream 4)", "xmeas_23", True,
        "stream 4 has no composition sensor; A in reactor feed is the nearest "
        "single analyzer. xmeas_25 (C) and xmeas_4 (stream 4 flow) are "
        "equally defensible."),
    2: ("B composition, A/C ratio constant (stream 4)", "xmeas_24", True,
        "B is measured in reactor feed, downstream of stream 4 mixing."),
    3: ("D feed temperature (stream 2)", "xmeas_2", True,
        "no temperature sensor on stream 2; the flow of the affected stream "
        "is the nearest measurement. xmeas_9 (reactor temperature) is the "
        "effect-side alternative."),
    4: ("Reactor cooling water inlet temperature", "xmeas_21", True,
        "the inlet temperature is not measured; reactor cooling water outlet "
        "temperature is the only sensor on that stream."),
    5: ("Condenser cooling water inlet temperature", "xmeas_22", True,
        "the inlet temperature is not measured; separator cooling water "
        "outlet temperature is the only sensor on that stream."),
    6: ("A feed loss (stream 1)", "xmeas_1", False,
        "A feed flow directly measures stream 1."),
    7: ("C header pressure loss, reduced stream 4 availability", "xmeas_4", True,
        "the header pressure is not measured; the stream 4 flow is the "
        "nearest observable. xmeas_6 (reactor feed rate) is downstream."),
    9: ("D feed temperature, random variation (stream 2)", "xmeas_2", True,
        "same mapping and caveat as IDV(3)."),
    10: ("C feed temperature, random variation (stream 4)", "xmeas_4", True,
         "no stream 4 temperature sensor; the stream 4 flow is the nearest "
         "measurement of the affected stream."),
    11: ("Reactor cooling water inlet temperature, random variation",
         "xmeas_21", True,
         "same mapping and caveat as IDV(4)."),
    12: ("Condenser cooling water inlet temperature, random variation",
         "xmeas_22", True,
         "same mapping and caveat as IDV(5)."),
    14: ("Reactor cooling water valve sticking", "xmv_10", True,
         "xmv_10 is the valve command, not the measured valve position; "
         "xmeas_21 is the effect-side alternative."),
    15: ("Condenser cooling water valve sticking", "xmv_11", True,
         "xmv_11 is the valve command, not the measured valve position; "
         "xmeas_22 is the effect-side alternative."),
}
EXCLUDED = {
    8: "A, B and C feed composition vary together (stream 4); no single "
       "analyzer observes the three-vector input.",
    13: "reaction kinetics drift is a rate parameter, not a stream or valve; "
        "no sensor observes it directly.",
    16: "undisclosed fault; no defensible mapping.",
    17: "undisclosed fault; no defensible mapping.",
    18: "undisclosed fault; no defensible mapping.",
    19: "undisclosed fault; no defensible mapping.",
    20: "undisclosed fault; no defensible mapping.",
    21: "not present in the Rieth et al. training files (IDV 1-20 only).",
}


def _md5(path: Path) -> str:
    import hashlib
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _load(path: Path, key: str, md5: str) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"missing {path}; see docs/tep-rca.md")
    digest = _md5(path)
    if digest != md5:
        raise ValueError(f"{path.name} md5 {digest} != {md5}")
    return pyreadr.read_r(str(path))[key]


def _normal_frame(data_dir: Path) -> pd.DataFrame:
    frame = _load(data_dir / DATA_FILES["fault_free_training"][0],
                  DATA_FILES["fault_free_training"][1],
                  DATA_FILES["fault_free_training"][2])
    if sorted(frame.faultNumber.unique()) != [0]:
        raise ValueError("fault-free file contains a faulty run")
    parts = [frame.loc[frame.simulationRun == run, VARS].to_numpy(float)
             for run in range(1, NORMAL_RUNS + 1)]
    series = np.vstack(parts)
    return pd.DataFrame(series, columns=VARS)


def _discover(frame: pd.DataFrame) -> dict:
    started = time.perf_counter()
    res = PCMCI(DataFrame(frame.to_numpy(float)),
                cond_ind_test=ParCorr(), verbosity=0).run_pcmciplus(
                    tau_min=0, tau_max=2, pc_alpha=0.05, max_conds_dim=3,
                    max_conds_py=3, max_conds_px=3, max_conds_px_lagged=3)
    result = _extract(res["graph"], res["val_matrix"], VARS)
    elapsed = time.perf_counter() - started
    edges = [{"src": src, "dst": dst, "lag": int(lag),
              "strength": float(result.strength.get((src, dst, lag), 0.0))}
             for src, dst, lag in result.edges]
    edges.sort(key=lambda edge: -edge["strength"])
    return {"elapsed_s": elapsed, "n_edges": len(edges),
            "variables": list(result.variables), "edges": edges,
            "skeleton": [list(edge) for edge in result.skeleton],
            "indeterminate": [list(edge) for edge in result.indeterminate]}


def _adjacency(edges) -> tuple[dict, dict]:
    parents: dict[str, set[str]] = {}
    children: dict[str, set[str]] = {}
    for src, dst in edges:
        parents.setdefault(dst, set()).add(src)
        children.setdefault(src, set()).add(dst)
    return parents, children


def _reachable(start: str, links: dict[str, set[str]]) -> set[str]:
    seen: set[str] = set()
    stack = list(links.get(start, ()))
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        stack.extend(links.get(node, ()))
    seen.discard(start)
    return seen


def _descendants(edges) -> dict[str, set[str]]:
    _, children = _adjacency(edges)
    return {name: _reachable(name, children) for name in VARS}


def _graph_rank(scores: dict[str, float], ancestors: dict[str, set[str]],
                descendants: dict[str, set[str]]) -> tuple[list[str], bool]:
    """Reject any channel with an anomalous ancestor; rank survivors by mass.

    All channels start as candidates. A channel with an anomalous ancestor is
    rejected. A survivor is retained only if it is itself anomalous or has an
    anomalous descendant: a channel at the normal level with no anomalous
    descendant is not a causal claim. With an empty graph every anomalous
    channel survives and the ranking is the baseline ranking by z, which is
    the collapse the experiment predicts. A cycle that rejects every retained
    channel is an abstention, not a fallback.
    """
    anomalous = {name for name, value in scores.items() if value >= Z_MIN}
    if not anomalous:
        return [], True
    survivors = [name for name in scores
                 if not (ancestors[name] & anomalous)]
    survivors = [name for name in survivors
                 if name in anomalous or (descendants[name] & anomalous)]
    if not survivors:
        return [], True
    ranked = sorted(
        survivors,
        key=lambda name: (-len(descendants[name] & anomalous),
                          -scores[name], name))
    return ranked, False


def _baseline_rank(scores: dict[str, float]) -> list[str]:
    return sorted(scores, key=lambda name: (-scores[name], name))


def _score(post_mean: np.ndarray, mean: np.ndarray,
           sd: np.ndarray) -> dict[str, float]:
    delta = np.abs(post_mean - mean)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.where(delta < 1e-12, 0.0,
                     np.where(sd > 1e-12, delta / np.maximum(sd, 1e-12),
                              np.inf))
    return {name: float(min(value, CAP)) for name, value in zip(VARS, z)}


def _self_check() -> None:
    scores = {name: 0.0 for name in VARS}
    scores.update({"xmeas_1": 10.0, "xmeas_2": 9.0, "xmeas_3": 9.5})
    edges = {("xmeas_1", "xmeas_2"), ("xmeas_2", "xmeas_3")}
    parents, children = _adjacency(edges)
    ancestors = {name: _reachable(name, parents) for name in VARS}
    descendants = {name: _reachable(name, children) for name in VARS}
    ranked, abstained = _graph_rank(scores, ancestors, descendants)
    assert not abstained
    assert ranked == ["xmeas_1"]           # the two descendants are rejected
    assert _baseline_rank(scores)[0] == "xmeas_1"
    # Empty graph: every anomalous channel survives at zero descendant mass, so
    # the graph row is the baseline row restricted to the anomalous channels.
    empty = {name: set() for name in VARS}
    ranked, _ = _graph_rank(scores, empty, empty)
    assert ranked == ["xmeas_1", "xmeas_3", "xmeas_2"]
    assert ranked[:3] == _baseline_rank(scores)[:3]
    # A cycle leaves no survivor: the rule abstains rather than inventing one.
    cycle = {("xmeas_1", "xmeas_2"), ("xmeas_2", "xmeas_1")}
    parents, children = _adjacency(cycle)
    ancestors = {name: _reachable(name, parents) for name in VARS}
    descendants = {name: _reachable(name, children) for name in VARS}
    cycle_scores = {name: 0.0 for name in VARS}
    cycle_scores.update({"xmeas_1": 10.0, "xmeas_2": 9.0})
    ranked, abstained = _graph_rank(cycle_scores, ancestors, descendants)
    assert abstained and ranked == []
    # The anomaly score is the normal-reference mean shift, in normal SDs.
    z = _score(np.array([11.0] * 52), np.zeros(52), np.ones(52))
    assert z["xmeas_1"] == 11.0
    z = _score(np.zeros(52), np.zeros(52), np.zeros(52))
    assert z["xmeas_1"] == 0.0
    assert _apk({"xmeas_1"}, ["xmeas_1", "x"], 3) == 1.0


def _fault_arrays(frame: pd.DataFrame, fault: int) -> np.ndarray:
    part = frame.loc[frame.faultNumber == fault]
    runs = sorted(part.simulationRun.unique())
    blocks = []
    for run in runs:
        block = part.loc[part.simulationRun == run].sort_values("sample")
        if len(block) != 500:
            raise ValueError(f"IDV({fault}) run {run} has {len(block)} samples")
        blocks.append(block[VARS].to_numpy(float))
    return np.stack(blocks)


def _mapping_rows() -> list[dict]:
    return [{"id": fault, "description": desc, "sensor": sensor,
             "arguable": arguable, "note": note}
            for fault, (desc, sensor, arguable, note) in FAULTS.items()]


def run(data_dir: Path, edges_path: Path | None = None,
        max_runs: int = 500) -> dict:
    _self_check()
    normal = _normal_frame(data_dir)
    mean = normal.to_numpy(float).mean(axis=0)
    sd = normal.to_numpy(float).std(axis=0, ddof=0)
    if edges_path is not None:
        cached = json.loads(edges_path.read_text(encoding="utf-8"))
        discovery = {"elapsed_s": cached.get("elapsed_s"),
                     "n_edges": cached["n_edges"],
                     "variables": cached["variables"],
                     "edges": cached["edges"],
                     "cached": str(edges_path)}
    else:
        discovery = _discover(normal)
    edges = [(edge["src"], edge["dst"]) for edge in discovery["edges"]]
    parents, children = _adjacency(edges)
    ancestors = {name: _reachable(name, parents) for name in VARS}
    descendants = {name: _reachable(name, children) for name in VARS}

    faulty = _load(data_dir / DATA_FILES["faulty_training"][0],
                   DATA_FILES["faulty_training"][1],
                   DATA_FILES["faulty_training"][2])
    rows = {fault: {"graph": [], "baseline": []} for fault in FAULTS}
    counts = {fault: {"runs": 0, "abstained": 0, "survivors": [],
                      "anomalous": 0, "rejected": 0, "survived": 0,
                      "top1": {}}
              for fault in FAULTS}
    for fault in FAULTS:
        arrays = _fault_arrays(faulty, fault)[:max_runs]
        post = arrays[:, -WINDOW:, :].mean(axis=1)
        start = time.perf_counter()
        label = FAULTS[fault][1]
        for index in range(post.shape[0]):
            scores = _score(post[index], mean, sd)
            anomalous = {name for name, value in scores.items()
                         if value >= Z_MIN}
            if label in anomalous:
                counts[fault]["anomalous"] += 1
            if ancestors[label] & anomalous:
                counts[fault]["rejected"] += 1
            graph, abstained = _graph_rank(scores, ancestors, descendants)
            if label in graph:
                counts[fault]["survived"] += 1
            top = graph[0] if graph else "(abstain)"
            counts[fault]["top1"][top] = counts[fault]["top1"].get(top, 0) + 1
            rows[fault]["graph"].append(
                {"run": index, "true": {FAULTS[fault][1]},
                 "pred": graph[:3], "ap1": _apk({FAULTS[fault][1]}, graph, 1),
                 "ap3": _apk({FAULTS[fault][1]}, graph, 3)})
            rows[fault]["baseline"].append(
                {"run": index, "true": {FAULTS[fault][1]},
                 "pred": _baseline_rank(scores)[:3],
                 "ap1": _apk({FAULTS[fault][1]},
                             _baseline_rank(scores), 1),
                 "ap3": _apk({FAULTS[fault][1]},
                             _baseline_rank(scores), 3)})
            counts[fault]["runs"] += 1
            counts[fault]["abstained"] += int(abstained)
            counts[fault]["survivors"].append(len(graph))
        counts[fault]["score_s"] = time.perf_counter() - start

    per_fault = {
        fault: {"description": FAULTS[fault][0], "sensor": FAULTS[fault][1],
                "arguable": FAULTS[fault][2],
                "graph": _metric(rows[fault]["graph"]),
                "baseline": _metric(rows[fault]["baseline"]),
                "runs": counts[fault]["runs"],
                "abstained": counts[fault]["abstained"],
                "survivors_mean": float(np.mean(counts[fault]["survivors"])),
                "survivors_min": int(np.min(counts[fault]["survivors"])),
                "survivors_max": int(np.max(counts[fault]["survivors"])),
                "label_anomalous": (counts[fault]["anomalous"]
                                    / counts[fault]["runs"]),
                "label_rejected": (counts[fault]["rejected"]
                                   / counts[fault]["runs"]),
                "label_survived": (counts[fault]["survived"]
                                   / counts[fault]["runs"]),
                "graph_top1": sorted(counts[fault]["top1"].items(),
                                     key=lambda item: -item[1])[:5],
                "score_s": counts[fault]["score_s"]}
        for fault in FAULTS}
    pooled = {}
    for method in ("graph", "baseline"):
        pooled[method] = _metric([row for fault in FAULTS
                                  for row in rows[fault][method]])
    families = {
        "step": [f for f in FAULTS if f in (1, 2, 3, 4, 5, 6, 7)],
        "random": [f for f in FAULTS if f in (9, 10, 11, 12)],
        "sticking": [f for f in FAULTS if f in (14, 15)],
    }
    family_metrics = {
        name: {method: _metric([row for fault in members
                                for row in rows[fault][method]])
               for method in ("graph", "baseline")}
        for name, members in families.items()}
    return {
        "data": {"dir": str(data_dir), "normal_runs": NORMAL_RUNS,
                 "T": len(normal), "window_samples": WINDOW,
                 "z_min": Z_MIN, "max_runs": max_runs},
        "discovery": discovery, "mapping": _mapping_rows(),
        "excluded": [{"id": key, "reason": value}
                     for key, value in EXCLUDED.items()],
        "pooled": pooled, "families": family_metrics,
        "per_fault": per_fault,
        "run_scores": {str(fault): {"graph": rows[fault]["graph"],
                                    "baseline": rows[fault]["baseline"]}
                       for fault in FAULTS},
    }


def print_result(result: dict) -> None:
    discovery = result["discovery"]
    print(f"TEP attribution | z >= {Z_MIN:.1f} | last {WINDOW} samples "
          f"| normal T={result['data']['T']}")
    elapsed = discovery.get("elapsed_s")
    print(f"discovery: PCMCI+ ParCorr tau_max=2 alpha=0.05, 52 vars, "
          f"{discovery['n_edges']} edges"
          + (f", {elapsed:.1f} s" if elapsed is not None else ""))
    print("\nfault  sensor      arg  graph top1/top3   base top1/top3   "
          "anom/rej/surv  abstain")
    print("-" * 92)
    for fault, entry in result["per_fault"].items():
        graph, baseline = entry["graph"], entry["baseline"]
        print(f"IDV{fault:>2d} {entry['sensor']:<11s} "
              f"{str(entry['arguable'])[0]:<4s} "
              f"{graph['top1']:.3f}/{graph['top3']:.3f}      "
              f"{baseline['top1']:.3f}/{baseline['top3']:.3f}      "
              f"{entry['label_anomalous']:.2f}/{entry['label_rejected']:.2f}/"
              f"{entry['label_survived']:.2f}   {entry['abstained']:4d}")
    print("-" * 92)
    for method in ("graph", "baseline"):
        metric = result["pooled"][method]
        print(f"pooled {method:9s} n={metric['n']:4d}  top1 {metric['top1']:.3f}"
              f"  top3 {metric['top3']:.3f}  AP@3 {metric['ap3']:.3f}")
    print("\nfamilies (graph / baseline top1, top3)")
    for name, entry in result["families"].items():
        graph, baseline = entry["graph"], entry["baseline"]
        print(f"  {name:9s} n={graph['n']:4d}  "
              f"{graph['top1']:.3f}/{graph['top3']:.3f}   "
              f"{baseline['top1']:.3f}/{baseline['top3']:.3f}")
    print("\ntop 20 discovered edges by |partial correlation|")
    for edge in discovery["edges"][:20]:
        print(f"  {edge['src']:>10s} -> {edge['dst']:<10s} lag {edge['lag']} "
              f"|val| {edge['strength']:.4f}")
    print("\nexcluded faults: " + ", ".join(
        f"IDV({row['id']})" for row in result["excluded"]))


def print_mapping() -> None:
    print("fault  description                                      sensor    "
          "arguable  note")
    for row in _mapping_rows():
        print(f"IDV{row['id']:>2d} {row['description'][:50]:<50s} "
              f"{row['sensor']:<9s} {str(row['arguable']):<8s} {row['note']}")
    for fault, reason in EXCLUDED.items():
        print(f"IDV{fault:>2d} EXCLUDED: {reason}")


def _json_default(value):
    if isinstance(value, set):
        return sorted(value)
    return float(value)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data/tep")
    parser.add_argument("--edges", type=Path, default=None,
                        help="cached discovery JSON; skips PCMCI+")
    parser.add_argument("--json", type=Path, default=None)
    parser.add_argument("--max-runs", type=int, default=500,
                        help="cap fault runs per family (default all 500)")
    parser.add_argument("--mapping", action="store_true")
    args = parser.parse_args(argv)
    if args.mapping:
        print_mapping()
        return 0
    result = run(args.data.resolve(), args.edges, args.max_runs)
    print_result(result)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, indent=2,
                                        default=_json_default) + "\n",
                             encoding="utf-8")
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
