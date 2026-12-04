"""Relaxation ladder: where does PCMCI+ stop recovering the plant?

The nominal gate trace is at ceiling (SHD 0, precision 1.00, recall 1.00), which
by itself only shows that the trace matches the method's assumptions. This
script measures the operating envelope instead: each rung degrades one property
of the gate trace builder and re-runs the *existing* discovery (`core.discover.run`)
and the *existing* scorer (`core.discover.score`).

The plant equations are copied here rather than edited in `sim/plant.py`, so the
ladder is an artefact of this file. The copy is verified bit-for-bit against
`sim.plant.simulate` by `tests/test_relaxation_ladder.py` when every knob is at
its nominal value.

Rungs:
  1. lag-0    one observable edge, then every observable edge, contemporaneous
  2. phi      exogenous AR(1) persistence swept over {0.0, 0.5, 0.85, 0.95, 0.98}
  3. risk     sigmoid(risk_index) fed to discovery instead of the linear index
  4. tails    Student-t innovations at matched variance (nu = 5, 3)
  5. effect   every edge attenuated to a target partial correlation, 20 seeds
  6. T        sample size {500, 1000, 2000, 4000}, 20 seeds each
  7. seeds    20 nominal seeds, reported as a distribution

Rungs 1-4, 6 and 7 report a 20-seed distribution; rung 5 calibrates one
per-edge scale set per target on a held-out 20k-row trace. The attenuation
keeps each child at its nominal operating point: scaling a raw coefficient
would shrink the mean as well as the association, which drove `compressor_duty`
into its clamp and made one edge unattenuable.

Run (full ladder, ~2-3 minutes on 12 cores):
    .venv\\Scripts\\python.exe scripts\\relaxation_ladder.py \\
        --json docs\\relaxation-ladder.json

Smoke test (~1 minute):
    .venv\\Scripts\\python.exe scripts\\relaxation_ladder.py --quick

The tables are printed as Markdown; `--json` writes the per-seed results and
the calibrated scales. `docs/relaxation-ladder.md` is written from that JSON.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

# Single-threaded BLAS: the ladder parallelises over traces, not inside one.
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402
from joblib import Parallel, delayed  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.discover import TAU_MAX, run, score  # noqa: E402
from sim.plant import (  # noqa: E402
    AMBIENT_AR, CLOG_AR, GT_EDGES, HIDDEN, LOAD_AR, MAINT_AR, NOMINAL,
    OBSERVED, PUMP_DITHER, PUMP_DITHER_BOUND, RISK_IDX_NOISE, VALVE_DITHER,
    VALVE_DITHER_BOUND, W_MAINT, W_PRESSURE, W_SUPPLY, _load_calib,
    _shorter_memory, zscore)
from core.cost_model import (  # noqa: E402
    PUMP_MAX, PUMP_MIN, VALVE_MAX, VALVE_MIN)

# ---------------------------------------------------------------------------
# Nominal configuration (the same trace the app warms on)
# ---------------------------------------------------------------------------
NOMINAL_T = 4000          # tests/test_discover.py uses 4000; app uses 3000
NOMINAL_SEED = 7
LADDER_SEEDS = list(range(1, 21))
CAL_SEED = 12345
CAL_T = 20000
RUNG5_LEVELS = (0.30, 0.20, 0.15, 0.10, 0.05)

OBS_EDGES = [(s, d, lag) for s, d, lag, _ in GT_EDGES
             if s not in HIDDEN and d not in HIDDEN]
NOMINAL_LAG = {(s, d): lag for s, d, lag in OBS_EDGES}


def _clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else hi if x > hi else x


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


# ---------------------------------------------------------------------------
# Trace builder: a copy of sim.plant with three knobs.
# ---------------------------------------------------------------------------
@dataclass
class Variant:
    """One rung's perturbation of the trace builder.

    lag0      observable (src, dst) pairs moved from t-lag to t.
    exo_phi   AR(1) phi for ambient_temp, load and filter_clog (None = nominal).
    maint_phi AR(1) phi for the hidden maint_age noise (None = nominal white).
    risk_sigmoid  feed sigmoid(risk_index) to discovery instead of the index.
    t_nu      Student-t innovation degrees of freedom (None = Gaussian).
    scales    per-edge structural coefficient multiplier in (0, 1].
    """

    lag0: frozenset = frozenset()
    exo_phi: float | None = None
    maint_phi: float | None = None
    risk_sigmoid: bool = False
    t_nu: float | None = None
    scales: dict = field(default_factory=dict)


class LadderPlant:
    """`sim.plant.Plant` with the equations exposed to the ladder knobs."""

    def __init__(self, seed: int, variant: Variant):
        self.v = variant
        self.rng = random.Random(seed)
        self.noise = 0.01
        self.calib = _load_calib()
        self.b0 = math.log(0.03 / (1.0 - 0.03)) - (
            W_SUPPLY * zscore(NOMINAL["supply_temp"], self.calib["supply_temp"])
            + W_PRESSURE * zscore(NOMINAL["pressure"], self.calib["pressure"])
            + W_MAINT * NOMINAL["maint_age"]
        )
        self.ambient_ar = (_shorter_memory(AMBIENT_AR, variant.exo_phi)
                           if variant.exo_phi is not None else AMBIENT_AR)
        self.load_ar = (_shorter_memory(LOAD_AR, variant.exo_phi)
                        if variant.exo_phi is not None else LOAD_AR)
        self.clog_ar = (_shorter_memory(CLOG_AR, variant.exo_phi)
                        if variant.exo_phi is not None else CLOG_AR)
        self.maint_ar = (_shorter_memory(MAINT_AR, variant.maint_phi)
                         if variant.maint_phi is not None else MAINT_AR)
        self.ambient = self._ar_start(NOMINAL["ambient_temp"], self.ambient_ar)
        self.load = self._ar_start(NOMINAL["load"], self.load_ar)
        self.maint_noise = self._ar_start(0.0, self.maint_ar)
        self.clog_noise = self._ar_start(0.0, self.clog_ar)
        self.hist: list[dict[str, float]] = []
        self.t = 0
        self.s: dict[str, float] = {}

    # -- noise ------------------------------------------------------------
    def _noise(self, sd: float) -> float:
        if self.v.t_nu is None:
            return self.rng.gauss(0.0, sd)
        nu = self.v.t_nu
        z = self.rng.gauss(0.0, 1.0)
        chi2 = self.rng.gammavariate(nu / 2.0, 2.0)
        # unit-variance Student-t, then matched to the Gaussian innovation sd
        return sd * (z / math.sqrt(chi2 / nu)) * math.sqrt((nu - 2.0) / nu)

    def _ar_start(self, centre: float, ar: tuple[float, float]) -> float:
        phi, sd = ar
        return centre + self._noise(sd / math.sqrt(1.0 - phi * phi))

    def _ar_step(self, prev: float, centre: float, ar: tuple[float, float]) -> float:
        phi, sd = ar
        return centre + phi * (prev - centre) + self._noise(sd)

    def _lag(self, var: str, k: int) -> float:
        idx = len(self.hist) - k
        return self.hist[idx][var] if idx >= 0 else NOMINAL[var]

    def _val(self, var: str, lag: int) -> float:
        # A contemporaneous value must already exist in the topological order
        # (or be an exogenous/hidden variable written before the process block).
        return self.s[var] if lag == 0 else self._lag(var, lag)

    def _edge_lag(self, src: str, dst: str) -> int:
        return 0 if (src, dst) in self.v.lag0 else NOMINAL_LAG[(src, dst)]

    def _k(self, src: str, dst: str) -> float:
        return self.v.scales.get((src, dst), 1.0)

    def _attenuated(self, k: float, coef: float, value: float,
                    nominal: float) -> float:
        """Scale an edge's contribution without moving the operating point.

        A raw ``k * coef * value`` shrinks the mean too; coolant_flow is far
        from zero, so that alone pushes supply_temp up and saturates
        compressor_duty at 1. Blending towards the nominal contribution keeps
        the child where the plant was built, so the rung measures edge strength
        rather than a new operating point. k == 1 stays bit-identical.
        """
        if k == 1.0:
            return coef * value
        return coef * (nominal + k * (value - nominal))

    def _dither(self, prev: float, centre: float, ar: tuple[float, float],
                bound: float) -> float:
        phi, sd = ar
        return _clamp(centre + phi * (prev - centre) + self._noise(sd),
                      centre - bound, centre + bound)

    # -- one step ---------------------------------------------------------
    def step(self) -> dict[str, float]:
        prev = self.hist[-1] if self.hist else NOMINAL
        self.t += 1
        s: dict[str, float] = {}
        self.s = s

        if (self.t - 1) % 5 == 0:
            self.ambient = _clamp(
                self._ar_step(self.ambient, 22.0, self.ambient_ar), 10, 40)
        s["ambient_temp"] = self.ambient
        self.load = _clamp(self._ar_step(self.load, 55.0, self.load_ar), 10, 100)
        s["load"] = self.load

        self.maint_noise = self._ar_step(self.maint_noise, 0.0, self.maint_ar)
        s["maint_age"] = _clamp(
            NOMINAL["maint_age"] + self.maint_noise, 0, 1)

        self.clog_noise = self._ar_step(self.clog_noise, 0.0, self.clog_ar)
        s["filter_clog"] = _clamp(
            NOMINAL["filter_clog"] + self.clog_noise, 0, 0.98)

        valve = self._dither(prev["valve_pos"], NOMINAL["valve_pos"],
                             VALVE_DITHER, VALVE_DITHER_BOUND)
        pump = self._dither(prev["pump_rpm"], NOMINAL["pump_rpm"],
                            PUMP_DITHER, PUMP_DITHER_BOUND)
        s["pump_rpm"] = _clamp(pump, PUMP_MIN, PUMP_MAX)
        s["valve_pos"] = _clamp(valve, VALVE_MIN, VALVE_MAX)

        def n(scale: float) -> float:
            return self._noise(0.01 * scale)

        # coolant_flow's parent effects are multiplicative, so attenuation moves
        # each factor towards its nominal value instead of scaling a coefficient.
        pump_v = self._val("pump_rpm", self._edge_lag("pump_rpm", "coolant_flow"))
        clog_v = self._val("filter_clog", self._edge_lag("filter_clog", "coolant_flow"))
        valve_v = self._val("valve_pos", self._edge_lag("valve_pos", "coolant_flow"))
        kp = self._k("pump_rpm", "coolant_flow")
        kc = self._k("filter_clog", "coolant_flow")
        kv = self._k("valve_pos", "coolant_flow")
        if kp == 1.0 and kc == 1.0 and kv == 1.0:
            s["coolant_flow"] = (
                0.55 * (pump_v / 1000.0)
                * (1.0 - 0.60 * clog_v)
                * (0.35 + 0.65 * (valve_v / 100.0))
                + n(0.5)
            )
        else:
            pump_f = 1.155 + kp * (0.55 * (pump_v / 1000.0) - 1.155)
            clog_f = 0.91 + kc * ((1.0 - 0.60 * clog_v) - 0.91)
            valve_f = 0.7075 + kv * ((0.35 + 0.65 * (valve_v / 100.0)) - 0.7075)
            s["coolant_flow"] = pump_f * clog_f * valve_f + n(0.5)

        s["supply_temp"] = (
            18.0
            + self._attenuated(
                self._k("ambient_temp", "supply_temp"), 0.25,
                self._val("ambient_temp", self._edge_lag("ambient_temp", "supply_temp")),
                22.0)
            + self._attenuated(
                self._k("load", "supply_temp"), 0.06,
                self._val("load", self._edge_lag("load", "supply_temp")), 55.0)
            - self._attenuated(
                self._k("coolant_flow", "supply_temp"), 6.0,
                self._val("coolant_flow", self._edge_lag("coolant_flow", "supply_temp")),
                0.733)
            + n(3)
        )
        s["pressure"] = (
            5.00
            + self._attenuated(
                self._k("coolant_flow", "pressure"), 1.60,
                self._val("coolant_flow", self._edge_lag("coolant_flow", "pressure")),
                0.733)
            - self._attenuated(
                self._k("valve_pos", "pressure"), 0.03,
                self._val("valve_pos", self._edge_lag("valve_pos", "pressure")), 55.0)
            + self._attenuated(
                self._k("filter_clog", "pressure"), 1.20,
                self._val("filter_clog", self._edge_lag("filter_clog", "pressure")), 0.15)
            + n(1)
        )
        s["vibration"] = (
            -0.84
            + self._attenuated(
                self._k("pump_rpm", "vibration"), 0.80,
                self._val("pump_rpm", self._edge_lag("pump_rpm", "vibration")) / 1000.0,
                2.1)
            + 1.50 * s["maint_age"]
            + n(2)
        )
        s["compressor_duty"] = _clamp(
            0.55
            + self._k("supply_temp", "compressor_duty") * 0.30
            * (self._val("supply_temp",
                         self._edge_lag("supply_temp", "compressor_duty")) - 22.40)
            + n(3), 0, 1)
        s["power_draw"] = (
            1.80
            + self._attenuated(
                self._k("compressor_duty", "power_draw"), 3.50,
                self._val("compressor_duty",
                          self._edge_lag("compressor_duty", "power_draw")), 0.55)
            + self._attenuated(
                self._k("pump_rpm", "power_draw"), 0.60,
                self._val("pump_rpm", self._edge_lag("pump_rpm", "power_draw")) / 1000.0,
                2.1)
            + self._attenuated(
                self._k("coolant_flow", "power_draw"), 12.0,
                self._val("coolant_flow", self._edge_lag("coolant_flow", "power_draw")),
                0.733)
            + n(5)
        )

        idx = (
            self.b0
            + self._attenuated(
                self._k("supply_temp", "risk_index"), W_SUPPLY,
                zscore(self._val("supply_temp",
                                 self._edge_lag("supply_temp", "risk_index")),
                       self.calib["supply_temp"]),
                zscore(NOMINAL["supply_temp"], self.calib["supply_temp"]))
            + self._attenuated(
                self._k("pressure", "risk_index"), W_PRESSURE,
                zscore(self._val("pressure",
                                 self._edge_lag("pressure", "risk_index")),
                       self.calib["pressure"]),
                zscore(NOMINAL["pressure"], self.calib["pressure"]))
            + W_MAINT * s["maint_age"]
        )
        raw = idx + self._noise(RISK_IDX_NOISE)
        s["failure_risk"] = _sigmoid(raw)
        # Rung 3: discovery sees the squashed display channel, not the index.
        s["risk_index"] = s["failure_risk"] if self.v.risk_sigmoid else raw

        self.hist.append(s)
        if len(self.hist) > 8:
            self.hist.pop(0)
        return s


def build_rows(T: int, seed: int, variant: Variant | None = None
               ) -> list[dict[str, float]]:
    plant = LadderPlant(seed, variant or Variant())
    return [plant.step() for _ in range(T)]


def lag0_truth(moved: set[tuple[str, str]]) -> list[tuple[str, str, int, float]]:
    return [(s, d, 0 if (s, d) in moved else lag, c)
            for s, d, lag, c in GT_EDGES]


# ---------------------------------------------------------------------------
# Partial correlation of each true edge given the other parents of its child
# ---------------------------------------------------------------------------
def edge_stats(rows: list[dict[str, float]]
               ) -> dict[tuple[str, str, int], tuple[float, float, float, float]]:
    """(b, sd_x, residual sd, r) for every observable true edge."""
    names = list(OBSERVED)
    arr = np.array([[r[v] for v in names] for r in rows], dtype=float)
    col = {v: i for i, v in enumerate(names)}
    parents: dict[str, list[tuple[str, int]]] = {}
    for s, d, lag, _ in GT_EDGES:
        if s not in HIDDEN and d not in HIDDEN:
            parents.setdefault(d, []).append((s, lag))
    t = np.arange(TAU_MAX, len(rows))
    out = {}
    for s, d, lag in OBS_EDGES:
        others = [p for p in parents[d] if p != (s, lag)]
        y = arr[t, col[d]]
        x = arr[t - lag, col[s]]
        design = [np.ones(len(t))] + [arr[t - l, col[o]] for o, l in others]
        q, _ = np.linalg.qr(np.column_stack(design))
        xr = x - q @ (q.T @ x)
        yr = y - q @ (q.T @ y)
        sx = float(x.std())
        if float(y.std()) == 0.0 or sx == 0.0 or float(xr @ xr) == 0.0:
            # A constant regressor has no slope, and a constant child has no
            # residual to correlate with. The scale removed all of this edge's
            # variation; that is zero association, not a division by 0.
            out[(s, d, lag)] = (0.0, sx, 0.0, 0.0)
            continue
        b = float(xr @ yr / (xr @ xr))
        e = yr - b * xr
        dof = len(t) - len(design) - 1
        se = float(math.sqrt(float(e @ e) / dof))
        # A fully attenuated edge can leave both b*sx and se at exactly zero
        # (the child carries no residual variation in this projection). The
        # partial correlation is then undefined, not infinite: report no
        # association and let discovery score the degenerate scale.
        num = b * sx
        den = math.hypot(num, se)
        r = num / den if den else 0.0
        out[(s, d, lag)] = (b, sx, se, r)
    return out


def _odds(r: float) -> float:
    return r / math.sqrt(max(1e-12, 1.0 - r * r))


def _scale_for(target: float, b: float, sx: float, se: float) -> float:
    """k such that |partial corr| of a coefficient scaled by k equals target."""
    return target * se / (abs(b) * sx * math.sqrt(1.0 - target * target))


def attenuation(target: float, rounds: int = 2) -> tuple[dict, dict]:
    """Per-edge scale factors, plus the achieved stats on a held-out seed."""
    base = edge_stats(build_rows(CAL_T, CAL_SEED))
    scales = {}
    for edge, (b, sx, se, r0) in base.items():
        # An edge already weaker than the target cannot be scaled down to it.
        # The builder keys a scale by (src, dst); the lag is fixed by the rung.
        scales[(edge[0], edge[1])] = (
            _scale_for(target, b, sx, se) if abs(r0) > target else 1.0)
    for _ in range(rounds):
        got = edge_stats(build_rows(CAL_T, CAL_SEED, Variant(scales=scales)))
        for edge, (b, sx, se, r0) in base.items():
            key = (edge[0], edge[1])
            if abs(r0) <= target:
                continue
            want = math.copysign(target, r0)
            achieved = got[edge][3]
            # No measurable association means the scale has already gone too
            # far (or the channel is saturated). Shrinking it further cannot
            # recover the target; leave it and let the rung report the miss.
            if not math.isfinite(achieved) or achieved == 0.0:
                continue
            ratio = _odds(want) / _odds(achieved)
            scales[key] = min(1.0, max(1e-4, scales[key] * ratio))
    achieved = edge_stats(build_rows(CAL_T, CAL_SEED + 1, Variant(scales=scales)))
    return scales, achieved


# ---------------------------------------------------------------------------
# Running a case
# ---------------------------------------------------------------------------
def _run_case(variant: Variant, seed: int, T: int, truth: list,
              fdr_method: str | None = None) -> dict[str, float]:
    result = score(run(build_rows(T, seed, variant), fdr_method=fdr_method),
                   truth)
    truth_set = {(str(s), str(d), int(lag)) for s, d, lag, *_ in truth}
    # A claim that reverses a true edge at the same lag is the specific
    # failure the phi cap was justified by, so count it separately.
    reverse = {(d, s, lag) for s, d, lag in truth_set}
    return {
        "seed": seed,
        "precision": result.precision,
        "recall": result.recall,
        "recall_directed": result.recall_directed,
        "f1": result.f1,
        "shd_directed": result.shd_directed,
        "shd_all": result.shd_all,
        "precision_skeleton": result.precision_skeleton,
        "precision_incl_indet": result.precision_including_indeterminate,
        "n_directed": len(result.edges),
        "n_skeleton": len(result.skeleton),
        "n_indeterminate": len(result.indeterminate),
        "n_reverse": sum(1 for e in result.edges if e in reverse),
    }


def run_batch(cases: list[tuple[Variant, int, int, list]],
              jobs: int, fdr_method: str | None = None
              ) -> list[dict[str, float]]:
    return Parallel(n_jobs=jobs)(
        delayed(_run_case)(v, seed, T, truth, fdr_method)
        for v, seed, T, truth in cases)


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def _agg(ms: list[dict[str, float]]) -> dict[str, float]:
    ps = [m["precision"] for m in ms]
    rs = [m["recall"] for m in ms]
    rds = [m["recall_directed"] for m in ms]
    fs = [m["f1"] for m in ms]
    ss = [float(m["shd_directed"]) for m in ms]
    revs = [int(m["n_reverse"]) for m in ms]
    return {
        "n": len(ms),
        "p_mean": _mean(ps), "p_med": float(np.median(ps)), "p_min": min(ps),
        "r_mean": _mean(rs), "r_med": float(np.median(rs)), "r_min": min(rs),
        "rd_mean": _mean(rds), "f_mean": _mean(fs),
        "shd_mean": _mean(ss), "shd_max": max(ss),
        "reverse": sum(revs), "reverse_max": max(revs),
        "pass": sum(p >= 0.80 and r >= 0.80 for p, r in zip(ps, rs)),
    }


def _group(labels: list[str], results: list[dict]
           ) -> list[tuple[str, list[dict]]]:
    order = list(dict.fromkeys(labels))
    return [(lab, [m for l, m in zip(labels, results) if l == lab])
            for lab in order]


AGG_HEADER = ("| case | n | P mean | P min | R mean | R min | R_dir | F1 | "
              "SHD mean | rev | pass |\n"
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")


def _fmt_agg(label: str, ms: list[dict[str, float]]) -> str:
    a = _agg(ms)
    return (f"| {label} | {a['n']} | {a['p_mean']:.3f} | {a['p_min']:.3f} | "
            f"{a['r_mean']:.3f} | {a['r_min']:.3f} | {a['rd_mean']:.3f} | "
            f"{a['f_mean']:.3f} | {a['shd_mean']:.2f} | {a['reverse']} | "
            f"{a['pass']}/{a['n']} |")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--quick", action="store_true",
                    help="T=1000 and 5 seeds; smoke test only")
    ap.add_argument("--fdr", choices=("none", "bh"), default="none",
                    help="BH-correct the PCMCI+ MCI p-values at q=0.05")
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()

    T = 1000 if args.quick else NOMINAL_T
    seeds = LADDER_SEEDS[:5] if args.quick else LADDER_SEEDS
    jobs = args.jobs
    fdr_method = "fdr_bh" if args.fdr == "bh" else None
    out: dict = {"config": {"T": T, "seeds": seeds,
                            "nominal_seed": NOMINAL_SEED,
                            "fdr": args.fdr,
                            "fdr_method": fdr_method or "none",
                            "rung5_levels": list(RUNG5_LEVELS)}}
    start_all = time.perf_counter()
    print(f"fdr: {args.fdr}")

    def do(label: str, cases: list[tuple[Variant, int, int, list]],
           labels: list[str]) -> list[tuple[str, list[dict]]]:
        start = time.perf_counter()
        results = run_batch(cases, jobs, fdr_method)
        groups = _group(labels, results)
        out[label] = {
            "labels": labels,
            "results": results,
            "summary": {lab: _agg(ms) for lab, ms in groups},
        }
        print(f"\n### {label}  ({time.perf_counter() - start:.1f}s)")
        print(AGG_HEADER)
        for lab, ms in groups:
            print(_fmt_agg(lab, ms))
        return groups

    # 0. nominal ---------------------------------------------------------
    do("rung 0: nominal", [(Variant(), NOMINAL_SEED, T, GT_EDGES)], ["nominal"])

    # 1. lag-0 edges -----------------------------------------------------
    one = {("pressure", "risk_index")}
    all_obs = {(s, d) for s, d, _ in OBS_EDGES}
    cases, labels = [], []
    for name, moved in (("one lag-0 edge", one), ("all lag-0 edges", all_obs)):
        for seed in seeds:
            cases.append((Variant(lag0=frozenset(moved)), seed, T,
                          lag0_truth(moved)))
            labels.append(name)
    g1 = do("rung 1: lag-0 edges", cases, labels)
    for name, ms in g1:
        a = _agg(ms)
        print(f"rung 1 {name}: directed recall {a['rd_mean']:.3f}, "
              f"skeleton-inclusive recall {a['r_mean']:.3f}, "
              f"SHD_all mean {_mean([m['shd_all'] for m in ms]):.1f}")

    # 2. persistence -----------------------------------------------------
    phis = (0.0, 0.5, 0.85, 0.95, 0.98)
    cases, labels = [], []
    for p in phis:
        for seed in seeds:
            cases.append((Variant(exo_phi=p), seed, T, GT_EDGES))
            labels.append(f"phi={p:.2f}")
    g2 = do("rung 2: exogenous AR phi", cases, labels)

    # Which channel carries the memory? Both diagnostics at the worst phi,
    # over the same seeds as the exogenous sweep.
    cases, labels = [], []
    for name, variant in (
            ("maint_phi=0.98", Variant(maint_phi=0.98)),
            ("exo+maint phi=0.98", Variant(exo_phi=0.98, maint_phi=0.98))):
        for seed in seeds:
            cases.append((variant, seed, T, GT_EDGES))
            labels.append(name)
    do("rung 2b: phi=0.98 channel", cases, labels)

    # 3. risk channel ----------------------------------------------------
    cases = [(Variant(risk_sigmoid=True), seed, T, GT_EDGES) for seed in seeds]
    g3 = do("rung 3: sigmoid risk channel", cases,
            ["sigmoid(risk_index)"] * len(seeds))

    # 4. noise tails -----------------------------------------------------
    cases, labels = [], []
    for nu in (5.0, 3.0):
        for seed in seeds:
            cases.append((Variant(t_nu=nu), seed, T, GT_EDGES))
            labels.append(f"nu={nu:.0f}")
    g4 = do("rung 4: Student-t innovations", cases, labels)

    # 5. effect attenuation ----------------------------------------------
    print("\n### rung 5: effect attenuation (20 seeds per level)")
    r5 = []
    out["rung 5"] = {"levels": {}}
    for target in RUNG5_LEVELS:
        start = time.perf_counter()
        scales, achieved = attenuation(target)
        rs = [achieved[e][3] for e in OBS_EDGES]
        cases = [(Variant(scales=dict(scales)), s, T, GT_EDGES) for s in seeds]
        ms = run_batch(cases, jobs, fdr_method)
        out["rung 5"]["levels"][f"{target:.2f}"] = {
            "scales": {f"{s}->{d}": k for (s, d), k in scales.items()},
            "achieved_r": {f"{s}->{d}@{l}": r for (s, d, l), (_, _, _, r)
                           in achieved.items()},
            "results": ms,
            "summary": _agg(ms),
        }
        r5.append((target, rs, scales, ms))
        print(f"\ntarget |r|={target:.2f}  achieved |r| min/median/max = "
              f"{min(abs(x) for x in rs):.3f}/"
              f"{float(np.median(np.abs(rs))):.3f}/"
              f"{max(abs(x) for x in rs):.3f}  "
              f"({time.perf_counter() - start:.1f}s)")
        print(AGG_HEADER)
        print(_fmt_agg(f"|r|={target:.2f}", ms))

    # break point: first target (descending) whose median P or R is below 0.80
    break_at = None
    for target, rs, scales, ms in r5:
        a = _agg(ms)
        if a["p_med"] < 0.80 or a["r_med"] < 0.80:
            break_at = target
            break
    print(f"\nrung 5 break: first target level with median precision or recall "
          f"< 0.80 is |r|={break_at}")

    # 6. sample size -----------------------------------------------------
    cases, labels = [], []
    for tt in (500, 1000, 2000, 4000):
        for seed in seeds:
            cases.append((Variant(), seed, tt, GT_EDGES))
            labels.append(f"T={tt}")
    g6 = do("rung 6: sample size", cases, labels)

    # 7. seed distribution ----------------------------------------------
    cases = [(Variant(), s, T, GT_EDGES) for s in seeds]
    g7 = do("rung 7: 20 nominal seeds", cases, ["nominal"] * len(seeds))
    a7 = _agg(g7[0][1])
    print(f"rung 7: precision mean/median/min/max "
          f"{a7['p_mean']:.3f}/{a7['p_med']:.3f}/{a7['p_min']:.3f}/"
          f"{max(m['precision'] for m in g7[0][1]):.3f}; recall "
          f"{a7['r_mean']:.3f}/{a7['r_med']:.3f}/{a7['r_min']:.3f}/"
          f"{max(m['recall'] for m in g7[0][1]):.3f}; "
          f"SHD mean/max {a7['shd_mean']:.2f}/{a7['shd_max']:.0f}; "
          f"F1 mean {a7['f_mean']:.3f}; "
          f"pass {a7['pass']}/{a7['n']}; "
          f"perfect {sum(m['precision'] == 1.0 and m['recall'] == 1.0
                         for m in g7[0][1])}/{a7['n']}")

    # ------------------------------------------------------------------
    # Operating envelope, printed from the same aggregates as the tables.
    # ------------------------------------------------------------------
    print("\n## Operating envelope (median precision and recall >= 0.80)")
    s2 = out["rung 2: exogenous AR phi"]["summary"]
    ok_phi = [p for p in phis
              if s2[f"phi={p:.2f}"]["p_med"] >= 0.80
              and s2[f"phi={p:.2f}"]["r_med"] >= 0.80]
    print(f"rung 2 phi: holds through phi={max(ok_phi) if ok_phi else None}; "
          f"at 0.98 P={s2['phi=0.98']['p_med']:.3f} "
          f"R={s2['phi=0.98']['r_med']:.3f}, "
          f"reverse claims {s2['phi=0.98']['reverse']} "
          f"(max {s2['phi=0.98']['reverse_max']}/seed), "
          f"pass {s2['phi=0.98']['pass']}/{s2['phi=0.98']['n']}")

    s7 = out["rung 7: 20 nominal seeds"]["summary"]["nominal"]
    s3 = out["rung 3: sigmoid risk channel"]["summary"]["sigmoid(risk_index)"]
    print(f"rung 3 sigmoid vs nominal: dP={s3['p_mean'] - s7['p_mean']:+.3f}, "
          f"dR={s3['r_mean'] - s7['r_mean']:+.3f}, "
          f"dSHD={s3['shd_mean'] - s7['shd_mean']:+.2f}, "
          f"pass {s3['pass']}/{s3['n']} vs {s7['pass']}/{s7['n']}")

    s4 = out["rung 4: Student-t innovations"]["summary"]
    print(f"rung 4 nu=5 vs nu=3: P {s4['nu=5']['p_med']:.3f} vs "
          f"{s4['nu=3']['p_med']:.3f}, R {s4['nu=5']['r_med']:.3f} vs "
          f"{s4['nu=3']['r_med']:.3f}, pass {s4['nu=5']['pass']}/{s4['nu=5']['n']} "
          f"vs {s4['nu=3']['pass']}/{s4['nu=3']['n']}")

    s5 = out["rung 5"]["levels"]
    ok_r5 = [t for t in RUNG5_LEVELS
             if s5[f"{t:.2f}"]["summary"]["p_med"] >= 0.80
             and s5[f"{t:.2f}"]["summary"]["r_med"] >= 0.80]
    print(f"rung 5 effect: holds down to target |r|="
          f"{min(ok_r5) if ok_r5 else None}; "
          f"at 0.30 P={s5['0.30']['summary']['p_med']:.3f} "
          f"R={s5['0.30']['summary']['r_med']:.3f}, "
          f"at 0.20 P={s5['0.20']['summary']['p_med']:.3f} "
          f"R={s5['0.20']['summary']['r_med']:.3f}")

    s6 = out["rung 6: sample size"]["summary"]
    ok_t = [t for t in (500, 1000, 2000, 4000)
            if s6[f"T={t}"]["p_med"] >= 0.80 and s6[f"T={t}"]["r_med"] >= 0.80]
    print(f"rung 6 T: holds at T>={min(ok_t) if ok_t else None}; "
          f"T=500 P={s6['T=500']['p_med']:.3f} R={s6['T=500']['r_med']:.3f}")

    print(f"\ntotal wall {time.perf_counter() - start_all:.1f}s")
    if args.json:
        out["config"]["total_wall_s"] = time.perf_counter() - start_all
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(out, indent=2), encoding="utf-8")
        print(f"wrote {args.json}")


if __name__ == "__main__":
    main()
