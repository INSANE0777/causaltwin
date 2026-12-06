"""On-disk cache for everything the API computes at startup.

The cold path is ~45 s, dominated by PCMCI+/LPCMCI, the fit, the 600-step model
countdown and 311 twin rollouts per screened action. That work is deterministic
given the sources, `calib.json`, the fixed seeds and the package versions, so it
is computed once, written atomically to `cache/startup.pkl`, and reloaded as-is.

The key is a SHA-256 fingerprint, not a timestamp: the hashed sources, every
build parameter that reaches a number, and the Python/tigramite/numpy versions.
The fingerprint is the second line of the cache file and is checked before the
payload is unpickled, so a stale, corrupt or half-written file is a rebuild,
never a silently wrong answer.

`python -m app.precompute` builds (or verifies) the cache ahead of time, so the
deployment step can run before anyone opens the page.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import logging
import math
import os
import pickle
import platform
import random
import sys
import tempfile
import time
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any

import numpy as np

from core.discover import (PC_ALPHA, TAU_MAX, GraphResult, run, score,
                           windowed)
from core.model import (BOOTSTRAP_BLOCK, BOOTSTRAP_DRAWS, BOOTSTRAP_SEED,
                        _run, fit)
from core.optimize import (ACTUATORS, ALPHA, DELTA, ENVELOPE, FWER, GRID,
                           HORIZON, N_ROLLOUTS, SCREEN_K, SCREEN_MARGIN,
                           Recommendation, _grid as _search_grid, search)

ROOT = Path(__file__).resolve().parents[1]
CALIB = ROOT / "calib.json"
# Vercel's filesystem is read-only except /tmp, so the cache moves there on its
# own rather than depending on an environment variable being remembered.
_DEFAULT_CACHE = (Path("/tmp/causaltwin") / "startup.pkl"
                  if os.environ.get("VERCEL") else ROOT / "cache" / "startup.pkl")
CACHE_PATH = Path(os.environ.get("CAUSALTWIN_CACHE", _DEFAULT_CACHE))
CACHE_HEADER = "causaltwin-cache"
# Bump when the payload layout changes; the fingerprint covers it, so an old
# file is a rebuild rather than an unpickling surprise.
CACHE_FORMAT = 1

TAU = 0.30
FAULT_RATE = 0.0016
PLANT_SEED = 7
DISCOVERY_STEPS = 3000
FIT_SEED = 27
FIT_STEPS = 600
STATE_STEPS = 300
TREND_WINDOW = 120          # the linear comparison only
FAIL_RISK = 0.90
COUNTDOWN_STEPS = 600
COUNTDOWN_SEED = 0
WINDOW_STEPS = 2400
WINDOW_SIZE = 800
# Certification is a twin measurement, not a model read: each rollout is a deep
# copy of the cached plant with its own fixed seed, so the sample is iid from
# the same state. The audit uses disjoint seed blocks.
CERT_SEED = 0

LOG = logging.getLogger("causaltwin.precompute")

# Every source whose content can move a cached number. sim/calibrate.py is
# included because sim.plant takes its z-scores and calib path from it.
HASHED_FILES: dict[str, Path] = {
    name: ROOT / name
    for name in (
        "sim/plant.py",
        "sim/calibrate.py",
        "core/discover.py",
        "core/model.py",
        "core/optimize.py",
        "core/cost_model.py",
        "app/api.py",
        "app/precompute.py",
        "calib.json",
    )
}

# Everything `_build` + `_finish_warm` produce that a request reads. The
# what-if memo is per-process and rebuilt on demand.
PERSISTED = (
    "row", "last", "plant", "graph", "windows", "model", "rec", "ranges",
    "candidates", "baseline_p95", "fit_rows", "steps_to_failure",
    "steps_to_failure_p05", "steps_to_failure_p95",
    "steps_to_failure_linear", "steps_to_failure_never",
    "steps_to_failure_draws", "certification_s", "timings",
)


@dataclass
class Cache:
    row: dict[str, float] = field(default_factory=dict)   # display row (has failure_risk)
    last: dict[str, float] = field(default_factory=dict)  # observed only
    plant: Any = None
    graph: GraphResult = field(default_factory=GraphResult)
    windows: list[dict] = field(default_factory=list)
    model: Any = None
    rec: Recommendation | None = None
    ranges: dict[str, list[float]] = field(default_factory=dict)
    candidates: int | None = None
    baseline_p95: float | None = None
    fit_rows: list[dict[str, float]] = field(default_factory=list)
    steps_to_failure: int | None = None
    steps_to_failure_p05: int | None = None
    steps_to_failure_p95: int | None = None
    steps_to_failure_linear: int | None = None
    steps_to_failure_never: int | None = None
    steps_to_failure_draws: int | None = None
    certification_s: float | None = None
    timings: dict[str, float] = field(default_factory=dict)
    # Deterministic what-if responses, keyed by the pinned actuator pair. The
    # model and last row are frozen after startup, so a repeat is a cache hit.
    whatif_cache: dict[tuple[float, float], dict] = field(default_factory=dict)
    warming: bool = True          # model + countdown not ready
    recommending: bool = True     # intervention search not ready
    failed: bool = False


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _dist_version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "unknown"


def fingerprint() -> str:
    """SHA-256 over the hashed sources, every build parameter and versions.

    Content, not mtime: editing a file without changing its timestamp changes
    the key, and touching a file without changing its bytes does not.
    """
    from sim.plant import SWEEP_DWELL, SWEEP_LEVELS

    doc = {
        "format": CACHE_FORMAT,
        "files": {name: _sha256(path) for name, path in HASHED_FILES.items()},
        "discovery": {
            "seed": PLANT_SEED, "steps": DISCOVERY_STEPS,
            "tau_max": TAU_MAX, "pc_alpha": PC_ALPHA,
            "fault_rate": 0.0, "drift": False, "excite": True,
        },
        "demo": {
            "seed": PLANT_SEED, "steps": STATE_STEPS,
            "fault_rate": FAULT_RATE, "drift": True,
            "fail_risk": FAIL_RISK, "trend_window": TREND_WINDOW,
        },
        "windows": {
            "seed": PLANT_SEED, "steps": WINDOW_STEPS,
            "fault_rate": FAULT_RATE, "drift": True, "excite": True,
            "size": WINDOW_SIZE, "stride": WINDOW_SIZE,
        },
        "fit": {
            "seed": FIT_SEED, "steps": FIT_STEPS, "fault_rate": FAULT_RATE,
            "drift": True, "sweep": True,
            "sweep_levels": SWEEP_LEVELS, "sweep_dwell": SWEEP_DWELL,
            "n_draws": BOOTSTRAP_DRAWS, "bootstrap_seed": BOOTSTRAP_SEED,
            "bootstrap_block": BOOTSTRAP_BLOCK,
        },
        "countdown": {
            "steps": COUNTDOWN_STEPS, "seed": COUNTDOWN_SEED,
            "fail_risk": FAIL_RISK,
        },
        "certification": {
            "n": N_ROLLOUTS, "alpha": ALPHA, "delta": FWER, "tau": TAU,
            "horizon": HORIZON, "screen_k": SCREEN_K,
            "screen_margin": SCREEN_MARGIN, "seed": CERT_SEED,
            "grid": GRID, "envelope": ENVELOPE, "travel": DELTA,
        },
        "versions": {
            "python": platform.python_version(),
            "tigramite": _dist_version("tigramite"),
            "numpy": np.__version__,
        },
    }
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def save(cache: Cache, path: Path | None = None, key: str | None = None) -> None:
    """Write the cache atomically: temp file in the same dir, then replace.

    `key` is the fingerprint taken before the build started. Passing it means a
    source edit that lands mid-build labels the payload with the old key, so the
    next load rebuilds instead of serving mixed-generation numbers.
    """
    path = Path(path or CACHE_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {name: getattr(cache, name) for name in PERSISTED}
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp",
                                    dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(f"{CACHE_HEADER} {CACHE_FORMAT}\n".encode("ascii"))
            fh.write(f"{key or fingerprint()}\n".encode("ascii"))
            pickle.dump(payload, fh, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load(cache: Cache, path: Path | None = None) -> bool:
    """Populate `cache` from disk iff the fingerprint matches. Never raises."""
    path = Path(path or CACHE_PATH)
    try:
        with open(path, "rb") as fh:
            header = fh.readline().decode("ascii").strip()
            if header != f"{CACHE_HEADER} {CACHE_FORMAT}":
                LOG.info("cache format %r is not %s; rebuilding", header,
                         CACHE_FORMAT)
                return False
            stored = fh.readline().decode("ascii").strip()
            if stored != fingerprint():
                LOG.info("cache fingerprint mismatch; rebuilding")
                return False
            payload = pickle.load(fh)
        if not isinstance(payload, dict):
            return False
        values = {name: payload[name] for name in PERSISTED}
    except FileNotFoundError:
        return False
    except Exception:
        LOG.warning("cache at %s is unreadable; rebuilding", path,
                    exc_info=True)
        return False
    for name, value in values.items():
        setattr(cache, name, value)
    cache.whatif_cache.clear()
    cache.warming = False
    cache.recommending = False
    cache.failed = False
    return True


def load_or_build(cache: Cache, build) -> bool:
    """Return True on a valid hit; otherwise run `build` and return False."""
    if load(cache):
        return True
    build()
    return False


def _steps_to_failure_linear(rows: list[dict[str, float]], risk_now: float,
                             window: int = TREND_WINDOW) -> int | None:
    """The previous point estimate: linear extrapolation of risk_index."""
    if risk_now >= FAIL_RISK:
        return 0
    ys = [float(r["risk_index"]) for r in rows[-window:]]
    n = len(ys)
    if n < 3:
        return None
    mx = (n - 1) / 2.0
    my = sum(ys) / n
    sxx = sum((i - mx) ** 2 for i in range(n))
    slope = sum((i - mx) * (y - my) for i, y in enumerate(ys)) / sxx
    if slope <= 0.0:
        return None
    target = math.log(FAIL_RISK / (1.0 - FAIL_RISK))
    return max(0, math.ceil((target - ys[-1]) / slope))


def _model_countdown(model, last: dict[str, float]
                     ) -> tuple[int, int, int, int, int]:
    """Median/p05/p95 crossing step over the fitted bootstrap draws.

    Actuators are pinned at their observed settings: "no action" means the
    operator holds the loop, the same intervention the optimiser's no-change
    candidate scores and the plant actually performs. Each draw is also given
    one-step residual noise, so the interval carries parameter and process
    uncertainty. A draw that never crosses within COUNTDOWN_STEPS stays at the
    cap instead of vanishing from the distribution.
    """
    pinned = {name: float(last[name]) for name in ACTUATORS}
    n_draw = min((len(v) for v in model.coef_draws.values()), default=0)
    draws = n_draw or 1
    rng = np.random.default_rng(COUNTDOWN_SEED)
    times: list[int] = []
    never = 0
    for i in range(draws):
        coefs = ({var: model.coef_draws[var][i % n_draw] for var in model.parents}
                 if n_draw else None)

        def noise(var: str) -> float:
            return float(rng.normal(0.0, model.resid[var]))

        rows = _run(model, last, pinned, COUNTDOWN_STEPS, noise=noise,
                    coefs=coefs)
        crossing = next(
            (j + 1 for j, row in enumerate(rows) if row["failure_risk"] >= FAIL_RISK),
            None)
        if crossing is None:
            never += 1
            times.append(COUNTDOWN_STEPS)
        else:
            times.append(crossing)
    arr = np.asarray(times, dtype=float)
    return (int(round(np.percentile(arr, 50))),
            int(round(np.percentile(arr, 5))),
            int(round(np.percentile(arr, 95))), never, draws)


def twin_rollouts(plant, action: dict[str, float]) -> list[float]:
    """`n` iid 120-step plant outcomes from the cached state.

    Each rollout is a deep copy with its own seed: the certificate is a
    finite-sample statement about the plant, not a read of the model ensemble.
    The same seed list is used for every action, so the comparison between
    screened actions is paired; within an action the draws are iid.
    """
    if plant is None:
        raise RuntimeError("the twin is not built yet")
    values: list[float] = []
    for i in range(N_ROLLOUTS):
        clone = copy.deepcopy(plant)
        clone.rng = random.Random(CERT_SEED + i)
        rows = clone.run(HORIZON, action=action, fault={"clog": FAULT_RATE})
        values.append(float(rows[-1]["failure_risk"]))
    return values


def default_search(cache: Cache):
    """The CLI's search: same seeds and twin as the API's wrapper."""
    def search_recommendation(model, last, fit_rows):
        return search(model, last, tau=TAU, rows=fit_rows,
                      rollout=lambda action: twin_rollouts(cache.plant, action))
    return search_recommendation


def build_partial(cache: Cache):
    """Demo trace + PCMCI+ (the ~1 s partial cache), or None if discovery fails."""
    started = time.perf_counter()
    if not CALIB.is_file():
        raise RuntimeError(
            f"calib.json is required at {CALIB}; run `python -m sim.calibrate`")

    # Startup-only oracle import. No request path except /apply imports it.
    from sim import plant as oracle

    # Partial truth is ready first: the page gets risk, state and a PCMCI graph
    # while the model and the search warm in the background.
    plant, state_rows, _ = oracle.simulate(STATE_STEPS, seed=PLANT_SEED)
    cache.plant = plant
    cache.row = state_rows[-1]
    # Invariant: the optimiser sees observed channels only; the latent is never
    # exposed to it. `maint_age` is hidden and `failure_risk` is display-only;
    # the full row is kept separately for /state and never handed to the model.
    cache.last = {
        name: float(cache.row[name])
        for name in oracle.OBSERVED
        if name not in oracle.HIDDEN and name not in oracle.DISPLAY_ONLY
    }
    cache.steps_to_failure_linear = _steps_to_failure_linear(
        state_rows, cache.row["failure_risk"])
    # The admissible window is the plant envelope intersected with one
    # maintenance window of actuator travel -- the same axis the optimiser
    # searches. model.range is only the fit trace's dither band and is
    # deliberately not the gate: a certified action may sit outside it.
    cache.ranges = {
        name: [float(max(ENVELOPE[name][0], cache.last[name] - DELTA[name])),
               float(min(ENVELOPE[name][1], cache.last[name] + DELTA[name]))]
        for name in ACTUATORS
    }

    _, discovery_rows, _ = oracle.simulate(
        DISCOVERY_STEPS, seed=PLANT_SEED, fault_rate=0.0, drift=False,
        excite=True)
    try:
        cache.graph = score(run(discovery_rows, "pcmci"), oracle.GT_EDGES)
    except Exception:
        LOG.exception("PCMCI discovery failed; serving /state without a graph")
        cache.graph = GraphResult()
        cache.failed = True
        cache.warming = False
        cache.recommending = False
        return None

    cache.timings["build_s"] = time.perf_counter() - started
    return oracle, discovery_rows


def finish_warm(cache: Cache, oracle, discovery_rows,
                search_recommendation=None, *, key: str | None = None) -> None:
    """The background half: LPCMCI, windows, fit, countdown, certificate."""
    if search_recommendation is None:
        search_recommendation = default_search(cache)
    warm_started = time.perf_counter()
    try:
        # LPCMCI is the latent-confounder contrast. Its bidirected claims are
        # kept only where PCMCI+ also leaves the same pair unresolved, which
        # drops LPCMCI's seed-specific spurious bidirected links without
        # consulting ground truth.
        try:
            lp = score(run(discovery_rows, "lpcmci"), oracle.GT_EDGES)
            unresolved = {tuple(sorted((src, dst)))
                          for src, dst, lag in cache.graph.indeterminate
                          if lag == 0}
            cache.graph.confounded = sorted(
                {tuple(p) for p in lp.confounded} & unresolved)
        except Exception:
            LOG.exception("LPCMCI contrast failed; serving the PCMCI+ graph alone")
            cache.graph.confounded = []

        # FR-3: the dynamic graph, computed once on the fault trace the AC-11
        # test uses (2,400 steps, three 800-step windows). Declared edges only;
        # a missing edge scores 0.0 rather than being silently dropped.
        _, window_rows, _ = oracle.simulate(
            WINDOW_STEPS, seed=PLANT_SEED, fault_rate=FAULT_RATE, drift=True,
            excite=True)
        wins = windowed(window_rows, size=WINDOW_SIZE, stride=WINDOW_SIZE)
        declared = [(s, d, lag) for s, d, lag, _ in oracle.GT_EDGES
                    if s not in oracle.HIDDEN and d not in oracle.HIDDEN]
        cache.windows = [
            {
                "t_end": int(min(WINDOW_SIZE + i * WINDOW_SIZE,
                                 len(window_rows))),
                "strength": {
                    f"{s}->{d}": round(float(g.strength.get((s, d, lag), 0.0)), 4)
                    for s, d, lag in declared
                },
            }
            for i, g in enumerate(wins)
        ]

        # A fault-carrying trace keeps the clog ramp in the fitted AR term
        # (core/model.py: fitting on the stationary trace loses the demo regime).
        # The fit trace sweeps the actuator envelope rather than dithering:
        # identification needs range coverage, and `excite`'s +/- dither band
        # cannot support the optimiser's grid. Discovery and demo keep `excite`.
        _, fit_rows, _ = oracle.simulate(
            FIT_STEPS, fault_rate=FAULT_RATE, drift=True, sweep=True,
            seed=FIT_SEED)
        cache.fit_rows = fit_rows
        t_fit = time.perf_counter()
        model = fit(fit_rows, cache.graph)
        cache.model = model
        cache.timings["fit_s"] = time.perf_counter() - t_fit
        # Count the optimiser's actual candidate set, so the UI never hardcodes
        # a grid size that a later envelope change would contradict.
        cache.candidates = len(_search_grid(model, cache.last, 1))
        t_countdown = time.perf_counter()
        median, p05, p95, never, draws = _model_countdown(model, cache.last)
        cache.timings["countdown_s"] = time.perf_counter() - t_countdown
        cache.steps_to_failure = median
        cache.steps_to_failure_p05 = p05
        cache.steps_to_failure_p95 = p95
        cache.steps_to_failure_never = never
        cache.steps_to_failure_draws = draws
        cache.warming = False
        LOG.info("model ready: countdown %d (%d-%d), %d/%d capped",
                 median, p05, p95, never, draws)

        t_search = time.perf_counter()
        rec = search_recommendation(model, cache.last, fit_rows)
        cache.certification_s = time.perf_counter() - t_search
        cache.timings["certification_s"] = cache.certification_s
        cache.baseline_p95 = rec.baseline.get("predicted_risk_p95")
        cache.rec = rec
        LOG.info("search ready: %s cost=%.2f candidates=%s m=%d p_upper=%s "
                 "baseline forecast p95=%.4f",
                 rec.status, rec.cost, cache.candidates, rec.m,
                 rec.p_upper, cache.baseline_p95)
    except Exception:
        LOG.exception("model or search warm failed; recommendation unavailable")
        cache.failed = True
    finally:
        cache.timings["warm_s"] = time.perf_counter() - warm_started
        cache.warming = False
        cache.recommending = False
        if not cache.failed and cache.rec is not None:
            try:
                save(cache, key=key)
                LOG.info("precompute cache written to %s", CACHE_PATH)
            except Exception:
                LOG.exception("could not write the precompute cache")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.precompute",
        description="Build the deterministic startup cache ahead of deployment.")
    parser.add_argument("--force", action="store_true",
                        help="rebuild even when the cache is valid")
    args = parser.parse_args(argv)

    cache = Cache()
    key = fingerprint()
    if not args.force and load(cache):
        print(f"cache hit: {CACHE_PATH}")
        print(f"fingerprint: {key}")
        return 0

    built = build_partial(cache)
    if built is None:
        print("build failed during discovery", file=sys.stderr)
        return 1
    oracle, discovery_rows = built
    finish_warm(cache, oracle, discovery_rows, key=key)
    if cache.failed or cache.rec is None:
        print("build failed during warm", file=sys.stderr)
        return 1
    print(f"cache written: {CACHE_PATH}")
    print(f"fingerprint: {fingerprint()}")
    print(f"status={cache.rec.status} p_upper={cache.rec.p_upper} "
          f"warm_s={cache.timings.get('warm_s', 0.0):.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
