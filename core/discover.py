"""Causal discovery: PCMCI+ (primary) with LPCMCI for the confounder contrast.

The plant's transport delay is at most 2 steps, so `tau_max = 2`: searching a
third lag only adds multiple-testing load (SPEC risk 2). `tau_min = 0` is kept
so LPCMCI can still express a bidirected contemporaneous pair — the hidden
`maint_age` confounds `vibration` and `risk_index` at the same step.

The plant's rows also carry the hidden `maint_age` state and the display-only
`failure_risk`; neither is a sensor channel and both are stripped before
discovery. `tau` in tigramite is exactly the ground truth's `lag n = t-n -> t`
(proved in test_lag_convention).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from tigramite.data_processing import DataFrame
from tigramite.independence_tests.parcorr import ParCorr
from tigramite.lpcmci import LPCMCI
from tigramite.pcmci import PCMCI

from sim.plant import DISPLAY_ONLY, HIDDEN

TAU_MAX = 2
PC_ALPHA = 0.05


@dataclass
class GraphResult:
    edges: list[tuple[str, str, int]] = field(default_factory=list)
    confounded: list[tuple[str, str]] = field(default_factory=list)
    shd: int = 0
    precision: float = 0.0
    recall: float = 0.0
    f1: float = 0.0


def _series(rows: list[dict[str, float]]) -> tuple[list[str], np.ndarray]:
    names = [k for k in rows[0] if k not in HIDDEN and k not in DISPLAY_ONLY]
    return names, np.asarray([[r[v] for v in names] for r in rows], dtype=float)


def _extract(graph: np.ndarray, names: list[str]) -> tuple[list[tuple[str, str, int]],
                                                          list[tuple[str, str]]]:
    """Read a tigramite graph into directed edges and bidirected pairs.

    graph[i, j, tau] links i at t-tau to j at t. '-->' and 'o->' carry an
    arrowhead at j, so both are directed links; 'o->' additionally allows a
    latent confounder on the same adjacency. '<->' is a bidirected pair with no
    ancestral direction. At tau == 0 the reverse cell holds the mirror '<--',
    which is skipped so each contemporaneous link is counted once. 'o-o' and
    'x-x' are unoriented/conflicting and are not admitted as edges.
    """
    edges: set[tuple[str, str, int]] = set()
    confounded: set[tuple[str, str]] = set()
    for tau in range(graph.shape[2]):
        for i in range(len(names)):
            for j in range(len(names)):
                if i == j:                     # autocorrelation is not a GT edge
                    continue
                link = str(graph[i, j, tau])
                if link in ("-->", "o->"):
                    edges.add((names[i], names[j], tau))
                elif link == "<->":
                    confounded.add(tuple(sorted((names[i], names[j]))))
    return sorted(edges), sorted(confounded)


def run(rows: list[dict[str, float]], method: str = "pcmci") -> GraphResult:
    if method not in ("lpcmci", "pcmci"):
        raise ValueError(f"unknown method {method!r}; use 'lpcmci' or 'pcmci'")
    names, data = _series(rows)
    frame = DataFrame(data)
    if method == "pcmci":
        res = PCMCI(frame, cond_ind_test=ParCorr(), verbosity=0).run_pcmciplus(
            tau_min=0, tau_max=TAU_MAX, pc_alpha=PC_ALPHA)
    else:
        res = LPCMCI(frame, cond_ind_test=ParCorr(), verbosity=0).run_lpcmci(
            tau_min=0, tau_max=TAU_MAX, pc_alpha=PC_ALPHA)
    edges, confounded = _extract(res["graph"], names)
    return GraphResult(edges=edges, confounded=confounded)


def score(found: GraphResult, truth) -> GraphResult:
    # Edges touching a hidden variable are unobservable and cannot be scored.
    truth_edges = {
        (str(src), str(dst), int(lag))
        for src, dst, lag, *_ in truth
        if src not in HIDDEN and dst not in HIDDEN
    }
    got = set(found.edges)
    tp = len(got & truth_edges)
    precision = tp / len(got) if got else 0.0
    recall = tp / len(truth_edges) if truth_edges else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return GraphResult(
        edges=list(found.edges),
        confounded=list(found.confounded),
        shd=len(got ^ truth_edges),
        precision=precision,
        recall=recall,
        f1=f1,
    )


def windowed(rows: list[dict[str, float]], size: int = 800,
             stride: int = 400) -> list[GraphResult]:
    return [run(rows[start:start + size])
            for start in range(0, len(rows) - size + 1, stride)]
