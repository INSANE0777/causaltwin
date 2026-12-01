"""Causal discovery: PCMCI+ (primary) with LPCMCI for the confounder contrast.

The plant's transport delay is at most 2 steps, so `tau_max = 2`: searching a
third lag only adds multiple-testing load (SPEC risk 2). `tau_min = 0` is kept
so LPCMCI can still express a bidirected contemporaneous pair — the hidden
`maint_age` confounds `vibration` and `risk_index` at the same step.

The plant's rows also carry the hidden `maint_age` state and the display-only
`failure_risk`; neither is a sensor channel and both are stripped before
discovery. `tau` in tigramite is exactly the ground truth's `lag n = t-n -> t`
(proved in test_lag_convention).

PAG marks are scored by claim strength. `-->` is a directed claim and the only
kind that can be a directed true positive. `o->` is a skeleton claim: it counts
toward skeleton-inclusive recall, never toward directed precision or recall.
`o-o`/`x-x` are indeterminate and count as errors in
`precision_including_indeterminate`. `<->` claims latent confounding, scored
against the single declared pair.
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
# The only declared latent pair. Pairs are stored sorted (see `_extract`).
TRUTH_CONFOUNDED = {tuple(sorted(("vibration", "risk_index")))}


@dataclass
class GraphResult:
    edges: list[tuple[str, str, int]] = field(default_factory=list)
    confounded: list[tuple[str, str]] = field(default_factory=list)
    shd: int = 0
    precision: float = 0.0
    recall: float = 0.0
    f1: float = 0.0
    # New scoring detail: keeps the weaker claims visible instead of dropping
    # them, so a method cannot get them for free.
    skeleton: list[tuple[str, str, int]] = field(default_factory=list)
    indeterminate: list[tuple[str, str, int]] = field(default_factory=list)
    confounded_found: list[tuple[str, str]] = field(default_factory=list)
    strength: dict[tuple[str, str, int], float] = field(default_factory=dict)
    precision_including_indeterminate: float = 0.0
    recall_directed: float = 0.0
    confounded_tp: int = 0
    confounded_fp: int = 0
    confounded_precision: float = 0.0

    def __post_init__(self) -> None:
        # `confounded` predates `confounded_found`; keep them as one value.
        if self.confounded and not self.confounded_found:
            self.confounded_found = list(self.confounded)
        elif self.confounded_found and not self.confounded:
            self.confounded = list(self.confounded_found)


def _series(rows: list[dict[str, float]]) -> tuple[list[str], np.ndarray]:
    names = [k for k in rows[0] if k not in HIDDEN and k not in DISPLAY_ONLY]
    data = np.asarray([[r[v] for v in names] for r in rows], dtype=float)
    # A constant channel has no defined partial correlation; drop it rather
    # than let ParCorr emit NaN. A clamped channel keeps only float-roundoff
    # variance, so compare against a small epsilon, not exactly zero.
    keep = [i for i in range(len(names)) if data[:, i].std() > 1e-9]
    return [names[i] for i in keep], data[:, keep]


def _extract(graph: np.ndarray, values: np.ndarray, names: list[str]) -> GraphResult:
    """Read a tigramite graph into directed, skeleton and indeterminate links.

    graph[i, j, tau] links i at t-tau to j at t. At tau == 0 the reverse cell
    holds the mirror of a contemporaneous link ('<--' mirrors '-->', '<-o'
    mirrors 'o->', and o-o/x-x/<-> are symmetric), so only one orientation is
    kept. `strength` is |val_matrix| for every admitted link, directed or not.
    """
    directed: set[tuple[str, str, int]] = set()
    skeleton: set[tuple[str, str, int]] = set()
    indeterminate: set[tuple[str, str, int]] = set()
    confounded: set[tuple[str, str]] = set()
    strength: dict[tuple[str, str, int], float] = {}

    for tau in range(graph.shape[2]):
        for i in range(len(names)):
            for j in range(len(names)):
                if i == j:                     # autocorrelation is not a GT edge
                    continue
                link = str(graph[i, j, tau])
                value = abs(float(values[i, j, tau]))
                if link == "-->":
                    edge = (names[i], names[j], tau)
                    directed.add(edge)
                    strength[edge] = value
                elif link == "o->":
                    edge = (names[i], names[j], tau)
                    skeleton.add(edge)
                    strength.setdefault(edge, value)
                elif link in ("o-o", "x-x"):
                    if tau == 0:
                        lo, hi = sorted((names[i], names[j]))
                        edge = (lo, hi, 0)
                    else:
                        edge = (names[i], names[j], tau)
                    indeterminate.add(edge)
                    strength.setdefault(edge, value)
                elif link == "<->":
                    confounded.add(tuple(sorted((names[i], names[j]))))

    return GraphResult(
        edges=sorted(directed),
        skeleton=sorted(skeleton),
        indeterminate=sorted(indeterminate),
        confounded_found=sorted(confounded),
        strength=strength,
    )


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
    return _extract(res["graph"], res["val_matrix"], names)


def score(found: GraphResult, truth) -> GraphResult:
    # Edges touching a hidden or display-only variable are not discoverable
    # sensor channels and cannot be scored.
    unobservable = HIDDEN | DISPLAY_ONLY
    truth_edges = {
        (str(src), str(dst), int(lag))
        for src, dst, lag, *_ in truth
        if src not in unobservable and dst not in unobservable
    }

    got = set(found.edges)
    tp = len(got & truth_edges)
    precision = tp / len(got) if got else 0.0
    recall_directed = tp / len(truth_edges) if truth_edges else 0.0

    # A skeleton claim may satisfy skeleton-inclusive recall, never directed
    # precision or recall.
    tp_skeleton = len(set(found.skeleton) & truth_edges)
    recall = ((tp + tp_skeleton) / len(truth_edges)) if truth_edges else 0.0
    # F1 stays directed-only so a skeleton claim cannot lift it.
    f1 = (2 * precision * recall_directed / (precision + recall_directed)
          if precision + recall_directed else 0.0)

    # Indeterminate links are claims too; counting them in the denominator
    # stops a method from buying silence by refusing to orient.
    indeterminate = set(found.indeterminate)
    denom = len(got) + len(indeterminate)
    precision_including_indeterminate = tp / denom if denom else 0.0

    found_conf = set(found.confounded_found or found.confounded)
    conf_tp = len(found_conf & TRUTH_CONFOUNDED)
    conf_fp = len(found_conf - TRUTH_CONFOUNDED)
    conf_precision = conf_tp / (conf_tp + conf_fp) if conf_tp + conf_fp else 0.0

    return GraphResult(
        edges=sorted(got),
        confounded=sorted(found_conf),
        shd=len(got ^ truth_edges),
        precision=precision,
        recall=recall,
        f1=f1,
        skeleton=sorted(found.skeleton),
        indeterminate=sorted(indeterminate),
        confounded_found=sorted(found_conf),
        strength=dict(found.strength),
        precision_including_indeterminate=precision_including_indeterminate,
        recall_directed=recall_directed,
        confounded_tp=conf_tp,
        confounded_fp=conf_fp,
        confounded_precision=conf_precision,
    )


def windowed(rows: list[dict[str, float]], size: int = 800,
             stride: int = 400) -> list[GraphResult]:
    return [run(rows[start:start + size])
            for start in range(0, len(rows) - size + 1, stride)]
