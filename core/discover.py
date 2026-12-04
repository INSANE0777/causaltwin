"""Causal discovery: PCMCI+ (primary) with LPCMCI for the confounder contrast.

The plant's transport delay is at most 2 steps, so `tau_max = 2`: searching a
third lag only adds multiple-testing load (SPEC risk 2). `tau_min = 0` is kept
so LPCMCI can still express a bidirected contemporaneous pair — the hidden
`maint_age` confounds `vibration` and `risk_index` at the same step.

The plant's rows also carry the hidden `maint_age` state and the display-only
`failure_risk`; neither is a sensor channel and both are stripped before
discovery. `tau` in tigramite is exactly the ground truth's `lag n = t-n -> t`
(proved in test_lag_convention).

Passing `variables=` overrides that plant-specific strip, and passing `truth=`
plus `unobservable=`/`confounded_truth=` to `score` scores an external graph.
The defaults keep the plant call sites unchanged.

PAG marks are scored by claim strength. `-->` is a directed claim and the only
kind that can be a directed true positive. `o->`/`x->` are skeleton claims: they
count toward skeleton-inclusive recall, never toward directed precision or
recall. `o-o`/`x-x` are indeterminate and count as errors in
`precision_including_indeterminate`. `<->` claims latent confounding, scored
against the single declared pair.

Heterogeneous input is optional and off by default. `run(..., events=...)`
adds one step indicator per event type (see `event_channels`), and
`run(..., type_aware=True)` swaps ParCorr for `TypeAwareParCorr`, which uses
Fisher's exact two-proportion test for a binary-binary pair. Neither argument
is used by the shipped call sites, so `run(rows)` is unchanged. On the plant
no channel has fewer than three distinct values, so the type-aware branch never
fires; the assertion in `scripts/heterogeneous_ingestion.py` checks that the
graph is identical with and without it.

False-discovery control is also optional and off by default:
`run(..., fdr_method='fdr_bh')` asks tigramite for the Benjamini-Hochberg
adjusted MCI p-matrix and then drops every claim whose q-value exceeds
`PC_ALPHA`. The second step is required: `run_pcmciplus` corrects the reported
p-matrix *after* its skeleton graph has been built, so the graph it returns is
identical to the uncorrected one (measured in `scripts/discovery_fdr.py`).
Plain `run_pcmci` corrects before thresholding and would not need this.
`fdr_method=None` keeps `run(rows)` bit-identical.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

import numpy as np
from scipy.stats import fisher_exact, norm
from tigramite.data_processing import DataFrame
from tigramite.independence_tests.parcorr import ParCorr
from tigramite.lpcmci import LPCMCI
from tigramite.pcmci import PCMCI

from sim.plant import DISPLAY_ONLY, GT_EDGES, HIDDEN

TAU_MAX = 2
# The conventional 5% CI-test size, fixed before scoring so AC-5 cannot be
# met by tuning the test to the trace.
PC_ALPHA = 0.05


def _latent_pairs() -> set[tuple[str, str]]:
    """Observed variables that share a lag-0 hidden parent are confounded."""
    children: dict[str, set[str]] = {}
    for src, dst, lag, *_ in GT_EDGES:
        if lag != 0:
            continue
        hidden, child = (src, dst) if src in HIDDEN else (dst, src)
        if hidden in HIDDEN and child not in HIDDEN:
            children.setdefault(hidden, set()).add(child)
    return {
        tuple(sorted(pair))
        for kids in children.values()
        for pair in combinations(sorted(kids), 2)
    }


# The declared latent pair, derived from the plant rather than restated.
TRUTH_CONFOUNDED = _latent_pairs()
# Every tigramite PAG mark, scored by the strength of the claim it makes.
# A ``None`` kind is the reverse cell of a contemporaneous link, which the
# forward cell already recorded.
MARK_KIND = {
    "-->": "directed", "o->": "skeleton", "x->": "skeleton",
    "o-o": "indet", "x-x": "indet",
    "<--": None, "<-o": None, "<-x": None, "<->": "conf",
}


@dataclass
class GraphResult:
    edges: list[tuple[str, str, int]] = field(default_factory=list)
    confounded: list[tuple[str, str]] = field(default_factory=list)
    shd_directed: int = 0
    shd_all: int = 0
    precision: float = 0.0
    recall: float = 0.0
    f1: float = 0.0
    # Weaker claims stay visible instead of being dropped, so a method cannot
    # get them for free.
    skeleton: list[tuple[str, str, int]] = field(default_factory=list)
    indeterminate: list[tuple[str, str, int]] = field(default_factory=list)
    variables: list[str] = field(default_factory=list)
    strength: dict[tuple[str, str, int], float] = field(default_factory=dict)
    precision_including_indeterminate: float = 0.0
    precision_skeleton: float = 0.0
    recall_directed: float = 0.0
    confounded_tp: int = 0
    confounded_fp: int = 0
    confounded_precision: float = 0.0


def _series(rows: list[dict[str, float]],
            variables: list[str] | None = None) -> tuple[list[str], np.ndarray]:
    if variables is None:
        names = [k for k in rows[0] if k not in HIDDEN and k not in DISPLAY_ONLY]
    else:
        names = list(variables)
        missing = [v for v in names if v not in rows[0]]
        if missing:
            raise ValueError(f"variables missing from rows: {missing}")
    data = np.asarray([[r[v] for v in names] for r in rows], dtype=float)
    # A constant channel has no defined partial correlation; drop it rather
    # than let ParCorr emit NaN. A clamped channel keeps only float-roundoff
    # variance, so compare against a small epsilon, not exactly zero.
    keep = [i for i in range(len(names)) if data[:, i].std() > 1e-9]
    return [names[i] for i in keep], data[:, keep]


def channel_kind(values) -> str:
    """Classify a channel by its distinct values in the fit window.

    At most two distinct values is binary (a flag or indicator); more is
    continuous. This is the classification `scripts/real_rca.py` uses for its
    type-aware anomaly score; it lives here so discovery can apply the same
    definition without importing a script.
    """
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    return "binary" if np.unique(values).size <= 2 else "continuous"


def two_proportion_z(table) -> float:
    """Exact two-proportion test of a 2x2 table, as a signed normal z.

    Fisher's exact two-sided p is converted to the equivalent normal z,
    ``norm.isf(p / 2)``, so a caller that gates on ``PC_ALPHA`` tests the
    exact p at that nominal level. The sign is the direction of the difference
    in the second column's proportions; it is zero when the p is one.
    """
    table = np.asarray(table, dtype=int)
    if table.shape != (2, 2):
        raise ValueError(f"expected a 2x2 table, got {table.shape}")
    if np.any(table.sum(axis=0) == 0) or np.any(table.sum(axis=1) == 0):
        return 0.0
    p = float(fisher_exact(table).pvalue)
    z = float(norm.isf(p / 2.0))
    n0, n1 = table[0].sum(), table[1].sum()
    delta = table[0, 1] / n0 - table[1, 1] / n1
    return z if delta >= 0 else -z


def _two_by_two(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Counts of the two binary channels' levels, levels in sorted order."""
    levels_x, levels_y = np.unique(x), np.unique(y)
    return np.array([[np.count_nonzero((x == a) & (y == b)) for b in levels_y]
                     for a in levels_x])


class TypeAwareParCorr(ParCorr):
    """ParCorr, with the exact two-proportion test for a binary-binary pair.

    A channel with at most two distinct values in the fit window is binary and
    ParCorr's Student-t reference, which assumes linear-Gaussian data, is then
    wrong. For a pair with two binary endpoints and no conditions, the test is
    Fisher's exact 2x2 on the two channels; its two-sided p is turned into the
    equivalent normal z and returned as the p-value, so PCMCI's ``pc_alpha``
    gate is unchanged. Conditional tests keep ParCorr: an exact two-proportion
    test has no continuous-conditioning analogue, and inventing one would be a
    different method.
    """

    def _get_p_value(self, val, array, xyz, T, dim,
                     data_type=None, sig_override=None):
        # No conditions: rows are exactly X and Y. A condition that was
        # removed as constant leaves the same two useful rows and carries no
        # information, so it is also safe to test exactly.
        if array.shape[0] == 2:
            x, y = array[0], array[1]
            if (channel_kind(x) == "binary" and channel_kind(y) == "binary"
                    and np.unique(x).size == 2 and np.unique(y).size == 2):
                z = two_proportion_z(_two_by_two(x, y))
                return float(2.0 * norm.sf(abs(z)))
        return super()._get_p_value(
            val, array, xyz, T, dim, data_type, sig_override)


def event_channels(rows: list[dict[str, float]], events: list[dict],
                   t0: int = 1) -> tuple[list[str], np.ndarray]:
    """One step indicator per event type, aligned to `rows`.

    Row i is the sample at ``t0 + i``. The indicator is 0 before the event's
    ``t`` and 1 from that row onward. A step, not a fixed-width pulse: a fault
    onset is a regime change that persists, and a pulse would add a width to
    tune. A narrow pulse would also be constant for almost the whole trace,
    which ParCorr handles badly (see the module note in
    ``docs/heterogeneous-ingestion.md``).

    The trace is not modified; `events` may be empty, in which case there are
    no columns. Event types are sorted so the column order is deterministic.
    """
    for event in events:
        if "t" not in event or "type" not in event:
            raise ValueError(f"event needs 't' and 'type': {event!r}")
    types = sorted({str(event["type"]) for event in events})
    if not types:
        return [], np.zeros((len(rows), 0))
    data = np.zeros((len(rows), len(types)))
    for j, kind in enumerate(types):
        for event in events:
            if str(event["type"]) == kind:
                start = max(0, int(event["t"]) - int(t0))
                data[start:, j] = 1.0
    return types, data


def _with_event_channels(rows: list[dict[str, float]], events: list[dict],
                         t0: int = 1) -> tuple[list[dict[str, float]], list[str]]:
    names, data = event_channels(rows, events, t0)
    if not names:
        return rows, names
    clash = [name for name in names if name in rows[0]]
    if clash:
        raise ValueError(f"event names collide with channels: {clash}")
    out = [dict(row) for row in rows]
    for j, name in enumerate(names):
        for i, row in enumerate(out):
            row[name] = float(data[i, j])
    return out, names


def _extract(graph: np.ndarray, values: np.ndarray, names: list[str],
             q_matrix: np.ndarray | None = None,
             alpha: float | None = None) -> GraphResult:
    """Read a tigramite graph into directed, skeleton and indeterminate links.

    graph[i, j, tau] links i at t-tau to j at t. At tau == 0 the reverse cell
    holds the mirror of a contemporaneous link ('<--' mirrors '-->', '<-o'
    mirrors 'o->', and o-o/x-x/<-> are symmetric), so only one orientation is
    kept. `strength` is |val_matrix| for every admitted link, directed or not.
    When `q_matrix` is given, a claim whose adjusted p-value exceeds `alpha`
    is dropped; this is the BH gate PCMCI+ itself does not apply to its graph.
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
                if link in MARK_KIND:
                    kind = MARK_KIND[link]
                elif link:
                    raise ValueError(
                        f"unhandled mark {link!r} at ({i},{j},{tau})")
                else:
                    continue
                if q_matrix is not None and q_matrix[i, j, tau] > alpha:
                    continue
                if kind == "directed":
                    edge = (names[i], names[j], tau)
                    directed.add(edge)
                    strength[edge] = value
                elif kind == "skeleton":
                    edge = (names[i], names[j], tau)
                    skeleton.add(edge)
                    strength.setdefault(edge, value)
                elif kind == "indet":
                    if tau == 0:
                        lo, hi = sorted((names[i], names[j]))
                        edge = (lo, hi, 0)
                    else:
                        edge = (names[i], names[j], tau)
                    indeterminate.add(edge)
                    strength.setdefault(edge, value)
                elif kind == "conf":
                    confounded.add(tuple(sorted((names[i], names[j]))))

    return GraphResult(
        edges=sorted(directed),
        skeleton=sorted(skeleton),
        indeterminate=sorted(indeterminate),
        confounded=sorted(confounded),
        variables=names,
        strength=strength,
    )


def run(rows: list[dict[str, float]], method: str = "pcmci",
        variables: list[str] | None = None, events: list[dict] | None = None,
        t0: int = 1, type_aware: bool = False,
        fdr_method: str | None = None) -> GraphResult:
    if method not in ("lpcmci", "pcmci"):
        raise ValueError(f"unknown method {method!r}; use 'lpcmci' or 'pcmci'")
    if fdr_method and method != "pcmci":
        raise ValueError("fdr_method is only wired for PCMCI+")
    if events is not None:
        rows, added = _with_event_channels(rows, events, t0)
        if variables is not None and added:
            variables = list(variables) + [name for name in added
                                           if name not in variables]
    names, data = _series(rows, variables)
    frame = DataFrame(data)
    test = TypeAwareParCorr() if type_aware else ParCorr()
    fdr = fdr_method or "none"
    if method == "pcmci":
        res = PCMCI(frame, cond_ind_test=test, verbosity=0).run_pcmciplus(
            tau_min=0, tau_max=TAU_MAX, pc_alpha=PC_ALPHA, fdr_method=fdr)
    else:
        res = LPCMCI(frame, cond_ind_test=test, verbosity=0).run_lpcmci(
            tau_min=0, tau_max=TAU_MAX, pc_alpha=PC_ALPHA)
    return _extract(res["graph"], res["val_matrix"], names,
                    q_matrix=res["p_matrix"] if fdr != "none" else None,
                    alpha=PC_ALPHA)


def score(found: GraphResult, truth, unobservable=None,
          confounded_truth=None) -> GraphResult:
    # Edges touching a hidden or display-only variable are not discoverable
    # sensor channels and cannot be scored. An external graph supplies its own
    # strip set (usually empty) and latent pairs.
    if unobservable is None:
        unobservable = HIDDEN | DISPLAY_ONLY
    if confounded_truth is None:
        confounded_truth = TRUTH_CONFOUNDED
    variables = set(found.variables)
    truth_edges = {
        (str(src), str(dst), int(lag))
        for src, dst, lag, *_ in truth
        if src not in unobservable and dst not in unobservable
        # A channel `_series` dropped was never scored, so its truth edges
        # must not count against recall either.
        and str(src) in variables and str(dst) in variables
    }

    got = set(found.edges)
    tp = len(got & truth_edges)
    precision = tp / len(got) if got else 0.0
    recall_directed = tp / len(truth_edges) if truth_edges else 0.0

    # A skeleton claim may satisfy skeleton-inclusive recall, never directed
    # precision or recall.
    skeleton = set(found.skeleton)
    tp_skeleton = len(skeleton & truth_edges)
    recall = ((tp + tp_skeleton) / len(truth_edges)) if truth_edges else 0.0
    # F1 stays directed-only so a skeleton claim cannot lift it.
    f1 = (2 * precision * recall_directed / (precision + recall_directed)
          if precision + recall_directed else 0.0)

    # Indeterminate links are claims too; counting them in the denominator
    # stops a method from buying silence by refusing to orient.
    indeterminate = set(found.indeterminate)
    denom = len(got) + len(indeterminate)
    precision_including_indeterminate = tp / denom if denom else 0.0
    # No skeleton claims is perfect precision: there are no wrong claims to
    # charge, and 0.0 would read as a failure beside the directed score.
    precision_skeleton = tp_skeleton / len(skeleton) if skeleton else 1.0

    found_conf = set(found.confounded)
    conf_tp = len(found_conf & confounded_truth)
    conf_fp = len(found_conf - confounded_truth)
    conf_precision = conf_tp / (conf_tp + conf_fp) if conf_tp + conf_fp else 0.0

    shd_directed = len(got ^ truth_edges)
    shd_all = (shd_directed + len(indeterminate)
               + len(skeleton - truth_edges))
    return GraphResult(
        edges=sorted(got),
        confounded=sorted(found_conf),
        shd_directed=shd_directed,
        shd_all=shd_all,
        precision=precision,
        recall=recall,
        f1=f1,
        skeleton=sorted(found.skeleton),
        indeterminate=sorted(indeterminate),
        variables=list(found.variables),
        strength=dict(found.strength),
        precision_including_indeterminate=precision_including_indeterminate,
        precision_skeleton=precision_skeleton,
        recall_directed=recall_directed,
        confounded_tp=conf_tp,
        confounded_fp=conf_fp,
        confounded_precision=conf_precision,
    )


def windowed(rows: list[dict[str, float]], size: int = 800,
             stride: int = 400) -> list[GraphResult]:
    if size > len(rows):
        raise ValueError(f"window size {size} exceeds {len(rows)} rows")
    return [run(rows[start:start + size])
            for start in range(0, len(rows) - size + 1, stride)]
