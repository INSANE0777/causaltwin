"""Measure whether event channels and type-aware scoring change discovery.

The shipped discovery ingests continuous channels only. This script adds the
two optional inputs from FR-1's heterogeneous branch and measures them without
touching the shipped path:

* A (control) - channels only, ``simulate(4000, fault_rate=0.0, drift=False,
  excite=True)``. This is the trace every published discovery number uses.
* B - A plus event indicators. The stationary trace emits no events, so this
  is the null test: the helper adds no columns and the graph must be identical.
* C - channels plus event indicators on a fault trace,
  ``simulate(4000, fault_rate=0.0016, drift=True, excite=True)``, where
  ``filter_changed`` actually fires at t=120.
* D - the same fault trace, channels only. C is not comparable to A: the trace
  changed as well as the inputs. D isolates the event effect, and the report
  prints C - D separately from C - A.

Event indicators are steps, one column per event type, 0 before the event's
``t`` and 1 from that row onward (``core.discover.event_channels``). A fixed
pulse would add a width to tune and would be constant for almost the whole
trace; the step has no such parameter and matches the persistent regime change
a fault onset causes.

Scoring is ``core.discover.score`` against ``GT_EDGES``. Event indicators have
no declared edge: any edge touching one is a false claim against the declared
graph, not a true positive. That is deliberate, so event ingestion cannot
score itself as correct by construction. Edges are also counted separately as
event and physical, and every edge added or lost is named.

Run:
    .\\.venv\\Scripts\\python.exe scripts/heterogeneous_ingestion.py
    .\\.venv\\Scripts\\python.exe scripts/heterogeneous_ingestion.py --json docs/heterogeneous-ingestion.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from scipy.stats import fisher_exact, norm
from tigramite.data_processing import DataFrame
from tigramite.independence_tests.parcorr import ParCorr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.discover import (  # noqa: E402
    PC_ALPHA, TAU_MAX, TypeAwareParCorr, channel_kind, event_channels, run,
    score, two_proportion_z)
from sim.plant import DISPLAY_ONLY, GT_EDGES, HIDDEN, simulate  # noqa: E402

STEPS = 4000
SEED = 7
FAULT_RATE = 0.0016
CASES = ("A", "B", "C", "D")


def _gt_edges(variables) -> set[tuple[str, str, int]]:
    """Declared edges over the channels that discovery actually kept."""
    variables = set(variables)
    return {(str(src), str(dst), int(lag))
            for src, dst, lag, *_ in GT_EDGES
            if str(src) in variables and str(dst) in variables}


def _event_names(rows, events) -> list[str]:
    if not events:
        return []
    names, _ = event_channels(rows, events)
    return names


def _summary(found, scored, event_names) -> dict:
    edges = set(found.edges)
    events = {edge for edge in edges
              if edge[0] in event_names or edge[1] in event_names}
    physical = edges - events
    truth = _gt_edges(found.variables)
    tp = len(physical & truth)
    return {
        "edges": len(edges),
        "event_edges": len(events),
        "physical_edges": len(physical),
        "physical_tp": tp,
        "physical_fp": len(physical - truth),
        "physical_fn": len(truth - physical),
        "shd_directed": scored.shd_directed,
        "shd_all": scored.shd_all,
        "precision": scored.precision,
        "precision_physical": tp / len(physical) if physical else 0.0,
        "recall": scored.recall,
        "recall_directed": scored.recall_directed,
        "f1": scored.f1,
        "skeleton": len(found.skeleton),
        "indeterminate": len(found.indeterminate),
    }


def _kind(edge, event_names, truth) -> str:
    if edge[0] in event_names or edge[1] in event_names:
        return "event"
    return "gt" if edge in truth else "other"


def _diff(before, after, event_names) -> dict:
    truth = _gt_edges(before.variables) | _gt_edges(after.variables)

    def row(edge, sign, strength):
        return {"edge": list(edge), "kind": _kind(edge, event_names, truth),
                "strength": float(strength)}

    return {
        "appeared": [row(edge, "+", after.strength.get(edge, 0.0))
                     for edge in sorted(set(after.edges) - set(before.edges))],
        "disappeared": [row(edge, "-", before.strength.get(edge, 0.0))
                        for edge in sorted(set(before.edges) - set(after.edges))],
    }


def _event_stats(rows, events) -> dict:
    names, data = event_channels(rows, events)
    stats = {}
    for j, name in enumerate(names):
        column = data[:, j]
        onsets = sorted(int(event["t"]) for event in events
                        if str(event["type"]) == name)
        modal = max(float(np.mean(column == level)) for level in np.unique(column))
        stats[name] = {
            "events": len(onsets),
            "first_t": onsets[0],
            "ones": int(column.sum()),
            "fraction_ones": float(column.mean()),
            "modal_fraction": modal,
            "constant_99pct": bool(modal >= 0.99),
        }
    return stats


def _check_event_helper(rows, events, control) -> dict:
    """Alignment, identity and collision checks for the event helper."""
    names, data = event_channels(rows, events)
    expected = np.zeros(len(rows))
    expected[max(0, int(events[0]["t"]) - 1):] = 1.0
    assert names == sorted({str(event["type"]) for event in events})
    assert np.array_equal(data[:, 0], expected)

    tiny = [{"t": i + 1} for i in range(5)]
    tiny_names, tiny_data = event_channels(tiny, [{"t": 3, "type": "x"}])
    assert tiny_names == ["x"]
    assert tiny_data[:, 0].tolist() == [0.0, 0.0, 1.0, 1.0, 1.0]

    shifted_names, shifted_data = event_channels(
        tiny, [{"t": 5, "type": "x"}], t0=3)
    assert shifted_names == ["x"]
    assert shifted_data[:, 0].tolist() == [0.0, 0.0, 1.0, 1.0, 1.0]

    assert event_channels(tiny, [])[0] == []
    assert run(control, events=[]) == run(control)

    original_keys = set(control[0])
    run(control, events=[{"t": 1, "type": "filter_changed"}])
    assert set(control[0]) == original_keys, "event helper mutated the input rows"

    collided = False
    try:
        run(control, events=[{"t": 1, "type": "pressure"}])
    except ValueError:
        collided = True
    assert collided, "an event name colliding with a channel was not rejected"

    malformed = False
    try:
        event_channels(tiny, [{"type": "x"}])
    except ValueError:
        malformed = True
    assert malformed, "an event without 't' was not rejected"

    return {
        "step_alignment": True,
        "t0_alignment": True,
        "empty_is_identity": True,
        "no_mutation": True,
        "collision_rejected": True,
        "malformed_rejected": True,
    }


def _check_type_aware(control, control_found, fault_rows, fault_found,
                      event_found, fault_events) -> dict:
    """Prove the branch is a no-op on the plant and fires on a binary pair."""
    channels = [name for name in control[0]
                if name not in HIDDEN and name not in DISPLAY_ONLY]
    kinds = {name: channel_kind([row[name] for row in control])
             for name in channels}
    all_continuous = all(kind == "continuous" for kind in kinds.values())

    repeat = run(control)
    repeat_identical = repeat == control_found
    repeat_edges = set(repeat.edges) == set(control_found.edges)
    aware_control = run(control, type_aware=True)
    noop_control = aware_control == control_found
    aware_edges = set(aware_control.edges) == set(control_found.edges)
    noop_fault = run(fault_rows, type_aware=True) == fault_found
    noop_events = run(fault_rows, events=fault_events, type_aware=True) == event_found
    no_event_channel_is_binary_only = kinds == {
        name: "continuous" for name in channels}

    # The exact branch must actually fire when both endpoints are binary.
    rng = np.random.default_rng(0)
    x = (rng.random(500) < 0.4).astype(float)
    y = (rng.random(500) < 0.3 + 0.4 * x).astype(float)
    table = np.array([[np.count_nonzero((x == a) & (y == b)) for b in (0.0, 1.0)]
                      for a in (0.0, 1.0)])
    p_fisher = float(fisher_exact(table).pvalue)
    z = two_proportion_z(table)
    p_exact = float(2.0 * norm.sf(abs(z)))
    frame = DataFrame(np.column_stack([x, y]))
    test = TypeAwareParCorr()
    test.dataframe = frame
    _, p_test = test.run_test(X=[(0, 0)], Y=[(1, 0)], Z=[])
    base = ParCorr()
    base.dataframe = frame
    _, p_base = base.run_test(X=[(0, 0)], Y=[(1, 0)], Z=[])
    branch_fires = (
        channel_kind(x) == channel_kind(y) == "binary"
        and abs(p_exact - p_fisher) <= 1e-12
        and abs(float(p_test) - p_fisher) <= 1e-12
        and abs(float(p_base) - p_fisher) > 1e-12
        and abs(z) > 0.0
    )
    assert all_continuous
    assert repeat_identical and repeat_edges
    assert noop_control and aware_edges
    assert noop_fault and noop_events and branch_fires
    return {
        "channel_kinds": kinds,
        "all_plant_channels_continuous": all_continuous,
        "no_binary_channel_assertion": bool(
            all_continuous and no_event_channel_is_binary_only),
        "control_repeat_identical": bool(repeat_identical),
        "control_edge_set_identical": bool(repeat_edges),
        "type_aware_noop_control": bool(noop_control),
        "type_aware_edge_set_identical": bool(aware_edges),
        "type_aware_noop_fault": bool(noop_fault),
        "type_aware_noop_with_events": bool(noop_events),
        "binary_branch_matches_fisher": bool(branch_fires),
        "synthetic": {
            "n": 500,
            "fisher_p": p_fisher,
            "exact_p": p_exact,
            "z": z,
            "run_test_p": float(p_test),
            "parcorr_p": float(p_base),
        },
    }


def measure() -> dict:
    _, control, control_events = simulate(
        STEPS, fault_rate=0.0, drift=False, excite=True, seed=SEED)
    _, fault, fault_events = simulate(
        STEPS, fault_rate=FAULT_RATE, drift=True, excite=True, seed=SEED)

    found = {
        "A": run(control),
        "B": run(control, events=control_events),
        "C": run(fault, events=fault_events),
        "D": run(fault),
    }
    scored = {key: score(found[key], GT_EDGES) for key in CASES}
    case_rows = {"A": control, "B": control, "C": fault, "D": fault}
    case_events = {"A": [], "B": control_events,
                   "C": fault_events, "D": []}
    events = {key: _event_names(case_rows[key], case_events[key])
              for key in CASES}
    trace = {"A": "stationary", "B": "stationary",
             "C": "fault", "D": "fault"}
    summary = {key: _summary(found[key], scored[key], events[key])
               for key in CASES}
    diffs = {
        "A_to_B": _diff(found["A"], found["B"], events["B"]),
        "A_to_C": _diff(found["A"], found["C"], events["C"]),
        "D_to_C": _diff(found["D"], found["C"], events["C"]),
        "A_to_D": _diff(found["A"], found["D"], events["D"]),
    }
    helper = _check_event_helper(control, fault_events, control)
    type_aware = _check_type_aware(
        control, found["A"], fault, found["D"], found["C"], fault_events)

    return {
        "protocol": {
            "steps": STEPS,
            "seed": SEED,
            "fault_rate": FAULT_RATE,
            "pc_alpha": PC_ALPHA,
            "tau_max": TAU_MAX,
            "method": "pcmci",
            "stationary": "simulate(4000, fault_rate=0.0, drift=False, excite=True)",
            "fault": "simulate(4000, fault_rate=0.0016, drift=True, excite=True)",
            "event_indicator": "step, 1 from the event's t onward",
        },
        "events": {"stationary": control_events, "fault": fault_events},
        "cases": {key: {
            "trace": trace[key],
            "event_names": events[key],
            "event_stats": _event_stats(case_rows[key], case_events[key]),
            "metrics": summary[key],
            "edges": [list(edge) for edge in found[key].edges],
            "skeleton": [list(edge) for edge in found[key].skeleton],
            "indeterminate": [list(edge) for edge in found[key].indeterminate],
        } for key in CASES},
        "diffs": diffs,
        "event_helper": helper,
        "type_aware": type_aware,
    }


def print_result(result: dict) -> None:
    print(f"heterogeneous ingestion | PCMCI+ | T={result['protocol']['steps']} "
          f"seed={result['protocol']['seed']} | pc_alpha="
          f"{result['protocol']['pc_alpha']} tau_max={result['protocol']['tau_max']}")
    print("\ncase trace       event  edges  event  physical  TP  FP  FN  SHD "
          "SHD_all  precision  recall  recall_dir     F1")
    print("-" * 104)
    for key in CASES:
        entry = result["cases"][key]
        m = entry["metrics"]
        print(f"{key:4s} {entry['trace']:11s} {len(entry['event_names']):5d} "
              f"{m['edges']:6d} {m['event_edges']:6d} {m['physical_edges']:9d} "
              f"{m['physical_tp']:3d} {m['physical_fp']:3d} {m['physical_fn']:3d} "
              f"{m['shd_directed']:4d} {m['shd_all']:7d} {m['precision']:10.3f} "
              f"{m['recall']:7.3f} {m['recall_directed']:10.3f} {m['f1']:6.3f}")

    labels = {
        "A_to_B": "A -> B (events, stationary)",
        "A_to_C": "A -> C (events + fault trace)",
        "D_to_C": "D -> C (event effect, same trace)",
        "A_to_D": "A -> D (trace effect, no events)",
    }
    print("\nedge-set differences, named")
    for key in ("A_to_B", "A_to_C", "D_to_C", "A_to_D"):
        diff = result["diffs"][key]
        print(f"  {labels[key]}: "
              f"{len(diff['appeared'])} appear, "
              f"{len(diff['disappeared'])} disappear")
        for row in diff["appeared"]:
            print(f"    + {tuple(row['edge'])}  {row['kind']:<6s} "
                  f"|r|={row['strength']:.3f}")
        for row in diff["disappeared"]:
            print(f"    - {tuple(row['edge'])}  {row['kind']:<6s} "
                  f"|r|={row['strength']:.3f}")

    print("\nevent columns")
    for key in ("B", "C"):
        for name, stats in result["cases"][key]["event_stats"].items():
            print(f"  {key} {name:22s} events {stats['events']} first t="
                  f"{stats['first_t']} ones {stats['ones']}/{STEPS} "
                  f"({stats['fraction_ones']:.3f}) modal fraction "
                  f"{stats['modal_fraction']:.3f}")

    t = result["type_aware"]
    print("\ntype-aware branch")
    print(f"  plant channels all continuous: {t['all_plant_channels_continuous']}")
    print(f"  control twice identical:       {t['control_repeat_identical']}")
    print(f"  type-aware no-op (control):    {t['type_aware_noop_control']}")
    print(f"  type-aware no-op (fault):      {t['type_aware_noop_fault']}")
    print(f"  type-aware no-op (events):     {t['type_aware_noop_with_events']}")
    print(f"  binary pair fires exact test:  {t['binary_branch_matches_fisher']} "
          f"(Fisher p={t['synthetic']['fisher_p']:.3e}, "
          f"z={t['synthetic']['z']:.3f})")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path,
                        default=ROOT / "docs/heterogeneous-ingestion.json")
    args = parser.parse_args(argv)
    result = measure()
    print_result(result)
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
