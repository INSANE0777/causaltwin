"""CausalTwin HTTP API: five endpoints over one cached graph and model.

The page must not wait for the expensive part. Import builds the demo trace and
PCMCI+ (~1 s), serves /state and /graph from that partial cache, and starts a
daemon thread that finishes the LPCMCI confounder contrast, the fit, the model
countdown and the intervention search. `/state` reports `warming` and
`recommending`; `/recommend` returns a WARMING placeholder until the search is
done. Requests never repeat the pipeline.

The simulator is the oracle. It is imported in `_build` (startup only) and in
`/apply` (the one request path allowed to read it). `/apply` deep-copies the
cached plant twice -- recommended action and correlation-only baseline -- steps
both `HORIZON` times with the same clog injection, and reports both realised
risks. The cached plant is never mutated.

The countdown is a model forecast, not a trace extrapolation: each bootstrap
coefficient draw is rolled forward 600 steps with no action and one-step
residual noise, and the first step at risk >= 0.90 is recorded. Draws that never
cross are kept at 600 and counted. The old linear estimate stays in the payload
as `steps_to_failure_linear` for comparison and is never displayed.

Determinism: traces, bootstrap draws, the countdown noise and the ensembles all
use fixed seeds; /apply clones the same plant state each call.
"""

from __future__ import annotations

import copy
import logging
import math
import random
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from core.cost_model import cost
from core.discover import GraphResult, run, score, windowed
from core.model import _run, _support, ensemble, fit, rollout
from core.optimize import (
    ACTUATORS, DELTA, ENVELOPE, HORIZON, N_ROLLOUTS, Recommendation,
    _grid as _search_grid, search)

ROOT = Path(__file__).resolve().parents[1]
CALIB = ROOT / "calib.json"
STATIC = Path(__file__).resolve().parent / "static"

TAU = 0.30
FAULT_RATE = 0.0016
DISCOVERY_STEPS = 3000
FIT_SEED = 27
STATE_STEPS = 300
TREND_WINDOW = 120          # the linear comparison only
FAIL_RISK = 0.90
COUNTDOWN_STEPS = 600
COUNTDOWN_SEED = 0
# Certification is a twin measurement, not a model read: each rollout is a deep
# copy of the cached plant with its own fixed seed, so the sample is iid from
# the same state. The audit uses disjoint seed blocks.
CERT_SEED = 0

LOG = logging.getLogger("causaltwin.api")


class WhatIfBody(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    valve_pos: float | None = None
    pump_rpm: float | None = None


class ApplyBody(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    # None means "the cached recommendation"; {} means "hold the current
    # setpoints and run the plant forward" (a no-change closed-loop check).
    action: dict[str, float] | None = None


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


CACHE = Cache()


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


def _build() -> None:
    started = time.perf_counter()
    if not CALIB.is_file():
        raise RuntimeError(
            f"calib.json is required at {CALIB}; run `python -m sim.calibrate`")

    # Startup-only oracle import. No request path except /apply imports it.
    from sim import plant as oracle

    # Partial truth is ready first: the page gets risk, state and a PCMCI graph
    # while the model and the search warm in the background.
    plant, state_rows, _ = oracle.simulate(STATE_STEPS)
    CACHE.plant = plant
    CACHE.row = state_rows[-1]
    # Invariant: the optimiser sees observed channels only; the latent is never
    # exposed to it. `maint_age` is hidden and `failure_risk` is display-only;
    # the full row is kept separately for /state and never handed to the model.
    CACHE.last = {
        name: float(CACHE.row[name])
        for name in oracle.OBSERVED
        if name not in oracle.HIDDEN and name not in oracle.DISPLAY_ONLY
    }
    CACHE.steps_to_failure_linear = _steps_to_failure_linear(
        state_rows, CACHE.row["failure_risk"])
    # The admissible window is the plant envelope intersected with one
    # maintenance window of actuator travel -- the same axis the optimiser
    # searches. model.range is only the fit trace's dither band and is
    # deliberately not the gate: a certified action may sit outside it.
    CACHE.ranges = {
        name: [float(max(ENVELOPE[name][0], CACHE.last[name] - DELTA[name])),
               float(min(ENVELOPE[name][1], CACHE.last[name] + DELTA[name]))]
        for name in ACTUATORS
    }

    _, discovery_rows, _ = oracle.simulate(
        DISCOVERY_STEPS, fault_rate=0.0, drift=False, excite=True)
    try:
        CACHE.graph = score(run(discovery_rows, "pcmci"), oracle.GT_EDGES)
    except Exception:
        LOG.exception("PCMCI discovery failed; serving /state without a graph")
        CACHE.graph = GraphResult()
        CACHE.failed = True
        CACHE.warming = False
        CACHE.recommending = False
        return

    CACHE.timings["build_s"] = time.perf_counter() - started
    threading.Thread(target=_finish_warm, args=(oracle, discovery_rows),
                     name="causaltwin-warm", daemon=True).start()


def _finish_warm(oracle, discovery_rows: list[dict[str, float]]) -> None:
    warm_started = time.perf_counter()
    try:
        # LPCMCI is the latent-confounder contrast. Its bidirected claims are
        # kept only where PCMCI+ also leaves the same pair unresolved, which
        # drops LPCMCI's seed-specific spurious bidirected links without
        # consulting ground truth.
        try:
            lp = score(run(discovery_rows, "lpcmci"), oracle.GT_EDGES)
            unresolved = {tuple(sorted((src, dst)))
                          for src, dst, lag in CACHE.graph.indeterminate
                          if lag == 0}
            CACHE.graph.confounded = sorted(
                {tuple(p) for p in lp.confounded} & unresolved)
        except Exception:
            LOG.exception("LPCMCI contrast failed; serving the PCMCI+ graph alone")
            CACHE.graph.confounded = []

        # FR-3: the dynamic graph, computed once on the fault trace the AC-11
        # test uses (2,400 steps, three 800-step windows). Declared edges only;
        # a missing edge scores 0.0 rather than being silently dropped.
        _, window_rows, _ = oracle.simulate(
            2400, fault_rate=FAULT_RATE, drift=True, excite=True)
        wins = windowed(window_rows, size=800, stride=800)
        declared = [(s, d, lag) for s, d, lag, _ in oracle.GT_EDGES
                    if s not in oracle.HIDDEN and d not in oracle.HIDDEN]
        CACHE.windows = [
            {
                "t_end": int(min(800 + i * 800, len(window_rows))),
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
            600, fault_rate=FAULT_RATE, drift=True, sweep=True, seed=FIT_SEED)
        CACHE.fit_rows = fit_rows
        t_fit = time.perf_counter()
        model = fit(fit_rows, CACHE.graph)
        CACHE.model = model
        CACHE.timings["fit_s"] = time.perf_counter() - t_fit
        # Count the optimiser's actual candidate set, so the UI never hardcodes
        # a grid size that a later envelope change would contradict.
        CACHE.candidates = len(_search_grid(model, CACHE.last, 1))
        t_countdown = time.perf_counter()
        median, p05, p95, never, draws = _model_countdown(model, CACHE.last)
        CACHE.timings["countdown_s"] = time.perf_counter() - t_countdown
        CACHE.steps_to_failure = median
        CACHE.steps_to_failure_p05 = p05
        CACHE.steps_to_failure_p95 = p95
        CACHE.steps_to_failure_never = never
        CACHE.steps_to_failure_draws = draws
        CACHE.warming = False
        LOG.info("model ready: countdown %d (%d-%d), %d/%d capped",
                 median, p05, p95, never, draws)

        t_search = time.perf_counter()
        rec = _search_recommendation(model, CACHE.last, fit_rows)
        CACHE.certification_s = time.perf_counter() - t_search
        CACHE.timings["certification_s"] = CACHE.certification_s
        CACHE.baseline_p95 = rec.baseline.get("predicted_risk_p95")
        CACHE.rec = rec
        LOG.info("search ready: %s cost=%.2f candidates=%s m=%d p_upper=%s "
                 "baseline forecast p95=%.4f",
                 rec.status, rec.cost, CACHE.candidates, rec.m,
                 rec.p_upper, CACHE.baseline_p95)
    except Exception:
        LOG.exception("model or search warm failed; recommendation unavailable")
        CACHE.failed = True
    finally:
        CACHE.timings["warm_s"] = time.perf_counter() - warm_started
        CACHE.warming = False
        CACHE.recommending = False


def _twin_rollouts(action: dict[str, float]) -> list[float]:
    """`n` iid 120-step plant outcomes from the cached state.

    Each rollout is a deep copy with its own seed: the certificate is a
    finite-sample statement about the plant, not a read of the model ensemble.
    The same seed list is used for every action, so the comparison between
    screened actions is paired; within an action the draws are iid.
    """
    if CACHE.plant is None:
        raise RuntimeError("the twin is not built yet")
    values: list[float] = []
    for i in range(N_ROLLOUTS):
        clone = copy.deepcopy(CACHE.plant)
        clone.rng = random.Random(CERT_SEED + i)
        rows = clone.run(HORIZON, action=action, fault={"clog": FAULT_RATE})
        values.append(float(rows[-1]["failure_risk"]))
    return values


def _search_recommendation(model, last: dict[str, float],
                           fit_rows: list[dict[str, float]],
                           rollout=None) -> Recommendation:
    # Invariant: the optimiser sees observed channels only; the latent is never
    # exposed to it. `last` is built from OBSERVED in _build; this helper is the
    # single call site, so a test can spy on the argument it receives.
    return search(model, last, tau=TAU, rows=fit_rows,
                  rollout=_twin_rollouts if rollout is None else rollout)


def _support_json(action: dict[str, float]) -> dict:
    """Fitted-range annotation for an action `ensemble` scores.

    `ensemble` clips the mean to the fitted edge and only widens the interval,
    so this states where that edge is and how far the action sits beyond it.
    """
    factor, _ = _support(CACHE.model, action)
    ranges = {name: CACHE.model.range[name] for name in ACTUATORS}
    within = all(float(lo) <= float(action[name]) <= float(hi)
                 for name, (lo, hi) in ranges.items() if name in action)
    return {
        "support": {name: [round(float(lo), 4), round(float(hi), 4)]
                    for name, (lo, hi) in ranges.items()},
        "within_support": bool(within),
        "extrapolation_factor": round(float(factor), 6),
    }


def _rec_json(rec: Recommendation) -> dict:
    baseline = rec.baseline
    baseline_p95 = baseline.get("predicted_risk_p95")
    support = _support_json(rec.action)
    baseline_support = _support_json(baseline["action"])
    return {
        "status": rec.status,
        "action": {k: round(float(v), 6) for k, v in rec.action.items()},
        # Forecast diagnostics only; the certificate is p_upper.
        "predicted_risk": round(float(rec.predicted_risk), 6),
        "predicted_risk_p95": round(float(rec.predicted_risk_p95), 6),
        "certified": bool(rec.certified),
        "p_upper": (round(float(rec.p_upper), 6)
                    if rec.p_upper is not None else None),
        "n": int(rec.n),
        "delta": float(rec.delta),
        "alpha": float(rec.alpha),
        "m": int(rec.m),
        "k_a": int(rec.k_a) if rec.k_a is not None else None,
        "certificates": [
            {
                "action": {k: round(float(v), 6)
                           for k, v in cert.action.items()},
                "cost": round(float(cert.cost), 6),
                "predicted_risk": round(float(cert.predicted_risk), 6),
                "predicted_risk_p95": round(float(cert.predicted_risk_p95), 6),
                "k_a": int(cert.k_a),
                "n": int(cert.n),
                "delta": float(rec.delta),
                "m": int(rec.m),
                "rank": int(cert.rank) if cert.rank is not None else None,
                "level": (round(float(cert.level), 6)
                          if cert.level is not None else None),
                "p_upper": (round(float(cert.p_upper), 6)
                            if cert.p_upper is not None else None),
                "certified": bool(cert.certified),
            }
            for cert in rec.certificates
        ],
        "cost": round(float(rec.cost), 6),
        "candidates": CACHE.candidates,
        "screened": int(rec.m),
        "support": support["support"],
        "within_support": support["within_support"],
        "extrapolation_factor": support["extrapolation_factor"],
        "baseline": {
            "action": {k: round(float(v), 6)
                       for k, v in baseline["action"].items()},
            "predicted_risk": round(float(baseline["predicted_risk"]), 6),
            "predicted_risk_p95": (round(float(baseline_p95), 6)
                                   if baseline_p95 is not None else None),
            # A p95 forecast clearing tau is not a certificate; it is the
            # comparison diagnostic. Only the twin's p_upper certifies.
            "forecast_clears_tau": (bool(baseline_p95 <= TAU)
                                    if baseline_p95 is not None else None),
            "cost": round(float(baseline["cost"]), 6),
            "support": baseline_support["support"],
            "within_support": baseline_support["within_support"],
            "extrapolation_factor": baseline_support["extrapolation_factor"],
        },
        "frontier": [[round(float(c), 6), round(float(r), 6)]
                     for c, r in rec.frontier],
        "tau": TAU,
        "certification_seconds": (round(float(CACHE.certification_s), 3)
                                  if CACHE.certification_s is not None else None),
        "certification_n": N_ROLLOUTS,
    }


def _require_model() -> None:
    if CACHE.model is None:
        raise HTTPException(
            503, "the model is still warming; retry when /state says warming=false")


def _require_rec() -> None:
    if CACHE.rec is None:
        raise HTTPException(
            503, "the recommendation is still warming; retry when "
                 "/state says recommending=false")


def _checked(name: str, value: float) -> float:
    lo, hi = CACHE.ranges[name]
    if not lo <= value <= hi:
        raise HTTPException(
            422, f"{name}={value} is outside the admissible envelope [{lo}, {hi}]")
    return float(value)


def _pinned(provided: dict[str, float]) -> dict[str, float]:
    # Unmentioned actuators are held at their observed setting: the optimiser
    # scores k=1 the same way, so a what-if is comparable with the decision.
    action = {name: float(CACHE.last[name]) for name in ACTUATORS}
    action.update({k: float(v) for k, v in provided.items()})
    return {name: _checked(name, value) for name, value in action.items()}


_build()

app = FastAPI(title="CausalTwin", docs_url=None, redoc_url=None)


@app.exception_handler(RequestValidationError)
async def _validation_error(_request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default body echoes the rejected input; a NaN there is not JSON
    # compliant and turns a 422 into a 500. Keep location, message and type.
    return JSONResponse(status_code=422, content={"detail": [
        {"loc": list(err.get("loc", ())), "msg": err.get("msg", ""),
         "type": err.get("type", "")}
        for err in exc.errors()
    ]})


@app.get("/state")
def state() -> dict:
    events = [
        {"t": int(e["t"]), "type": str(e["type"])}
        for e in CACHE.plant.events[-20:]
    ]
    return {
        "t": int(CACHE.plant.t),
        "risk": round(float(CACHE.row["failure_risk"]), 6),
        "steps_to_failure": CACHE.steps_to_failure,
        "steps_to_failure_p05": CACHE.steps_to_failure_p05,
        "steps_to_failure_p95": CACHE.steps_to_failure_p95,
        "steps_to_failure_linear": CACHE.steps_to_failure_linear,
        "steps_to_failure_never": CACHE.steps_to_failure_never,
        "steps_to_failure_draws": CACHE.steps_to_failure_draws,
        "steps_to_failure_horizon": COUNTDOWN_STEPS,
        "countdown_method": "model",
        "events": events,
        "warming": CACHE.warming,
        "recommending": CACHE.recommending,
        "model_ready": CACHE.model is not None,
        "alive": not CACHE.plant.failed,
        "risk_index": round(float(CACHE.last["risk_index"]), 6),
        "tau": TAU,
        "ranges": CACHE.ranges,
        "candidates": CACHE.candidates,
        "certification_n": N_ROLLOUTS,
        "certification_seconds": (round(float(CACHE.certification_s), 3)
                                  if CACHE.certification_s is not None else None),
        "timings": {key: round(float(value), 3)
                    for key, value in CACHE.timings.items()},
        "actuators": {name: round(float(CACHE.last[name]), 4)
                      for name in ACTUATORS},
    }


@app.get("/graph")
def graph() -> dict:
    g = CACHE.graph
    return {
        "edges": [
            {
                "src": src,
                "dst": dst,
                "lag": int(lag),
                "strength": round(float(g.strength.get((src, dst, lag), 0.0)), 6),
            }
            for src, dst, lag in g.edges
        ],
        "confounded": [list(pair) for pair in g.confounded],
        "windows": CACHE.windows,
        "precision": round(float(g.precision), 4),
        "precision_all": round(float(g.precision_including_indeterminate), 4),
        "recall": round(float(g.recall), 4),
        "recall_directed": round(float(g.recall_directed), 4),
        "shd_directed": int(g.shd_directed),
        "shd_all": int(g.shd_all),
        "failed": bool(CACHE.failed),
    }


@app.post("/whatif")
def whatif(body: WhatIfBody) -> dict:
    _require_model()
    provided = {name: getattr(body, name) for name in ACTUATORS
                if getattr(body, name) is not None}
    action = _pinned(provided)
    key = (round(float(action["valve_pos"]), 6),
           round(float(action["pump_rpm"]), 6))
    cached = CACHE.whatif_cache.get(key)
    if cached is not None:
        return cached

    points = rollout(CACHE.model, CACHE.last, action, HORIZON)
    _, (lo, hi) = ensemble(CACHE.model, CACHE.last, action, HORIZON, n=24)
    trajectory = [{"t": 0, "risk": round(float(CACHE.row["failure_risk"]), 6)}]
    trajectory += [
        {"t": i + 1, "risk": round(float(row["failure_risk"]), 6)}
        for i, row in enumerate(points)
    ]
    payload = {
        "trajectory": trajectory,
        "final_risk": trajectory[-1]["risk"],
        "ci": [round(float(lo), 6), round(float(hi), 6)],
        "steps": HORIZON,
    }
    if len(CACHE.whatif_cache) >= 128:
        CACHE.whatif_cache.clear()
    CACHE.whatif_cache[key] = payload
    return payload


@app.post("/recommend")
def recommend() -> dict:
    if CACHE.rec is None:
        if CACHE.failed:
            raise HTTPException(503, "the intervention search failed at startup")
        return {"warming": True, "recommending": True, "status": "WARMING",
                "tau": TAU, "candidates": CACHE.candidates}
    return _rec_json(CACHE.rec)


@app.post("/apply")
def apply_endpoint(body: ApplyBody | None = None) -> dict:
    started = time.perf_counter()
    _require_rec()
    rec = CACHE.rec
    baseline = rec.baseline or {}
    baseline_action = {k: float(v) for k, v in baseline.get("action", {}).items()}
    baseline_pred = baseline.get("predicted_risk")
    baseline_cost = float(baseline.get("cost", 0.0))
    baseline_p95 = baseline.get("predicted_risk_p95")
    baseline_forecast = (bool(baseline_p95 <= TAU)
                         if baseline_p95 is not None else None)
    baseline_support = _support_json(baseline_action)

    def elapsed_ms() -> float:
        return round((time.perf_counter() - started) * 1000.0, 1)

    # Honesty guard: nothing was certified, so no intervention is applied.
    if rec.status != "RECOMMEND":
        return {
            "action": {},
            "baseline_action": baseline_action,
            "predicted_risk": None,
            "predicted_risk_p95": None,
            "certified": bool(rec.certified),
            "p_upper": (round(float(rec.p_upper), 6)
                        if rec.p_upper is not None else None),
            "n": int(rec.n),
            "delta": float(rec.delta),
            "m": int(rec.m),
            "k_a": int(rec.k_a) if rec.k_a is not None else None,
            "realised_risk": None,
            "baseline_predicted_risk": baseline_pred,
            "baseline_predicted_risk_p95": (round(float(baseline_p95), 6)
                                            if baseline_p95 is not None else None),
            "baseline_forecast_clears_tau": baseline_forecast,
            "baseline_realised_risk": None,
            "baseline_support": baseline_support["support"],
            "baseline_within_support": baseline_support["within_support"],
            "baseline_extrapolation_factor":
                baseline_support["extrapolation_factor"],
            "cost": 0.0,
            "baseline_cost": baseline_cost,
            "cost_ratio": None,
            "horizon": float(HORIZON),
            "horizon_steps": HORIZON,
            "tau": TAU,
            "within_ceiling": None,
            "elapsed_ms": elapsed_ms(),
            "reason": f"no recommendation: status {rec.status}",
        }

    # The oracle is read only here. The import is local so the boundary is
    # visible: startup builds the trace and certifies against clones; this
    # endpoint steps another pair of clones.
    from sim.plant import Plant

    if not isinstance(CACHE.plant, Plant):
        raise RuntimeError("cached plant is not a Plant")

    if body is None or body.action is None:
        action = {k: float(v) for k, v in rec.action.items()}
    else:
        extra = sorted(set(body.action) - set(ACTUATORS))
        if extra:
            raise HTTPException(422, f"unknown actuator(s): {extra}")
        action = _pinned(body.action)
    for name, value in action.items():
        _checked(name, float(value))
    baseline_action = _pinned(baseline_action)

    # The cached certificate belongs to the recommended action. A custom
    # what-if is measured and realised here, but it is not certified.
    matches = bool(rec.action) and all(
        abs(float(action[name]) - float(rec.action[name])) <= 1e-9
        for name in ACTUATORS)
    certified = bool(rec.certified and matches)
    p_upper = rec.p_upper if matches else None
    k_a = rec.k_a if matches else None

    # The recommended action's forecast was computed once at startup; do not
    # repeat a 200-member ensemble on the apply path. A custom action still
    # gets its own forecast, clearly marked as uncertified.
    if matches:
        mean, p95 = float(rec.predicted_risk), float(rec.predicted_risk_p95)
    else:
        mean, (_, p95) = ensemble(CACHE.model, CACHE.last, action, HORIZON)

    def realised(act: dict[str, float]) -> float:
        clone = copy.deepcopy(CACHE.plant)
        rows = clone.run(HORIZON, action=act, fault={"clog": FAULT_RATE})
        return float(rows[-1]["failure_risk"])

    causal_realised = realised(action)
    baseline_realised = realised(baseline_action)
    causal_cost = cost(action, CACHE.last)
    baseline_cost = cost(baseline_action, CACHE.last)
    support = _support_json(action)
    return {
        "action": {k: round(float(v), 6) for k, v in action.items()},
        "baseline_action": {k: round(float(v), 6)
                            for k, v in baseline_action.items()},
        # Forecast diagnostics for the applied action.
        "predicted_risk": round(float(mean), 6),
        "predicted_risk_p95": round(float(p95), 6),
        "certified": certified,
        "p_upper": (round(float(p_upper), 6)
                    if p_upper is not None else None),
        "n": int(rec.n),
        "delta": float(rec.delta),
        "m": int(rec.m),
        "k_a": k_a,
        "realised_risk": round(causal_realised, 6),
        "support": support["support"],
        "within_support": support["within_support"],
        "extrapolation_factor": support["extrapolation_factor"],
        "baseline_predicted_risk": (round(float(baseline_pred), 6)
                                    if baseline_pred is not None else None),
        "baseline_predicted_risk_p95": (round(float(baseline_p95), 6)
                                        if baseline_p95 is not None else None),
        "baseline_forecast_clears_tau": baseline_forecast,
        "baseline_realised_risk": round(baseline_realised, 6),
        "baseline_support": baseline_support["support"],
        "baseline_within_support": baseline_support["within_support"],
        "baseline_extrapolation_factor":
            baseline_support["extrapolation_factor"],
        "cost": round(float(causal_cost), 6),
        "baseline_cost": round(float(baseline_cost), 6),
        "cost_ratio": (round(baseline_cost / causal_cost, 6)
                       if causal_cost > 0 else None),
        "horizon": float(HORIZON),
        "horizon_steps": HORIZON,
        "tau": TAU,
        "within_ceiling": causal_realised <= TAU,
        "elapsed_ms": elapsed_ms(),
        "reason": (None if matches
                   else "applied action is not the certified recommendation"),
    }


app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")
