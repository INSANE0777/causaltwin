"""CausalTwin HTTP API: five endpoints over one cached graph and model.

Startup (import time) pays the pipeline once: a stationary excited trace is
discovered with PCMCI+, LPCMCI is run for the latent-confounder contrast, a
structural model is fitted on a fault-carrying trace, and the minimal
intervention is searched on that model. Requests never repeat any of it.

The simulator is the oracle. It is imported in `_build` (startup only) and in
`/apply` (the one request path allowed to read it). `/apply` deep-copies the
cached plant, steps the clone `HORIZON` times with the action pinned and the
same clog injection the demo ran with, then reports predicted vs realised. The
cached plant is never mutated, so repeated applies agree exactly.

Determinism: the traces, the bootstrap draws and the ensemble seeds are fixed;
`/whatif` and `/apply` clone the same state each call.
"""

from __future__ import annotations

import copy
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from core.discover import GraphResult, run, score
from core.model import ensemble, fit, rollout
from core.optimize import ACTUATORS, HORIZON, Recommendation, search

ROOT = Path(__file__).resolve().parents[1]
CALIB = ROOT / "calib.json"
STATIC = Path(__file__).resolve().parent / "static"

TAU = 0.30
FAULT_RATE = 0.0016
DISCOVERY_STEPS = 3000
FIT_SEED = 27
STATE_STEPS = 300
# Two minutes of observed risk_index, in logit units, extrapolated linearly.
# The clog ramp is close to linear there; a shorter window is too noisy.
TREND_WINDOW = 120
FAIL_RISK = 0.90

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
    last: dict[str, float] = field(default_factory=dict)
    plant: Any = None
    graph: GraphResult = field(default_factory=GraphResult)
    model: Any = None
    rec: Recommendation | None = None
    ranges: dict[str, list[float]] = field(default_factory=dict)
    steps_to_failure: int | None = None
    failed: bool = False


CACHE = Cache()


def _steps_to_failure(rows: list[dict[str, float]], risk_now: float,
                      window: int = TREND_WINDOW) -> int | None:
    """Linear extrapolation of risk_index to the first step at risk >= 0.90."""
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


def _build() -> None:
    if not CALIB.is_file():
        raise RuntimeError(
            f"calib.json is required at {CALIB}; run `python -m sim.calibrate`")

    # Startup-only oracle import. No request path except /apply imports it.
    from sim import plant as oracle

    # The demo plant is built first so /state works even if discovery fails.
    plant, state_rows, _ = oracle.simulate(STATE_STEPS)
    CACHE.plant = plant
    CACHE.last = state_rows[-1]
    CACHE.steps_to_failure = _steps_to_failure(
        state_rows, CACHE.last["failure_risk"])

    # Discovery needs a stationary, excited trace: no drift, no fault.
    _, discovery_rows, _ = oracle.simulate(
        DISCOVERY_STEPS, fault_rate=0.0, drift=False, excite=True)
    try:
        graph = score(run(discovery_rows, "pcmci"), oracle.GT_EDGES)
    except Exception:
        LOG.exception("discovery failed; serving /state only")
        CACHE.graph = GraphResult()
        CACHE.failed = True
        return

    # LPCMCI is the latent-confounder contrast. Its bidirected claims are kept
    # only where PCMCI+ also leaves the same pair unresolved, which drops
    # LPCMCI's seed-specific spurious bidirected links without consulting GT.
    try:
        lp = score(run(discovery_rows, "lpcmci"), oracle.GT_EDGES)
        unresolved = {tuple(sorted((src, dst)))
                      for src, dst, lag in graph.indeterminate if lag == 0}
        graph.confounded = sorted({tuple(p) for p in lp.confounded} & unresolved)
    except Exception:
        LOG.exception("LPCMCI contrast failed; serving the PCMCI+ graph alone")
        graph.confounded = []
    CACHE.graph = graph

    # A fault-carrying trace keeps the clog ramp in the fitted AR term
    # (core/model.py: fitting on the stationary trace loses the demo regime).
    _, fit_rows, _ = oracle.simulate(
        600, fault_rate=FAULT_RATE, drift=True, excite=True, seed=FIT_SEED)
    try:
        model = fit(fit_rows, graph)
        rec = search(model, CACHE.last, tau=TAU, rows=fit_rows)
    except Exception:
        LOG.exception("fit/search failed; /recommend and /whatif unavailable")
        CACHE.failed = True
        return

    CACHE.model = model
    CACHE.rec = rec
    CACHE.ranges = {
        name: [float(model.range[name][0]), float(model.range[name][1])]
        for name in ACTUATORS
    }


def _rec_json(rec: Recommendation) -> dict:
    return {
        "status": rec.status,
        "action": {k: round(float(v), 6) for k, v in rec.action.items()},
        "predicted_risk": round(float(rec.predicted_risk), 6),
        "predicted_risk_p95": round(float(rec.predicted_risk_p95), 6),
        "confidence": round(float(rec.confidence), 6),
        "cost": round(float(rec.cost), 6),
        "baseline": {
            "action": {k: round(float(v), 6)
                       for k, v in rec.baseline["action"].items()},
            "predicted_risk": round(float(rec.baseline["predicted_risk"]), 6),
            "cost": round(float(rec.baseline["cost"]), 6),
        },
        "frontier": [[round(float(c), 6), round(float(r), 6)]
                     for c, r in rec.frontier],
        "tau": TAU,
    }


def _require_model() -> None:
    if CACHE.model is None or CACHE.rec is None:
        raise HTTPException(
            503, "the fit or the intervention search failed at startup; "
                 "see the server log")


def _checked(name: str, value: float) -> float:
    lo, hi = CACHE.ranges[name]
    if not lo <= value <= hi:
        raise HTTPException(
            422, f"{name}={value} is outside the fitted range [{lo}, {hi}]")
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
    return {
        "t": int(CACHE.plant.t),
        "risk": round(float(CACHE.last["failure_risk"]), 6),
        "steps_to_failure": CACHE.steps_to_failure,
        "alive": not CACHE.plant.failed,
        "risk_index": round(float(CACHE.last["risk_index"]), 6),
        # The UI needs the fitted bounds and the current setpoints to bound its
        # sliders; these are the same numbers the search used.
        "tau": TAU,
        "ranges": CACHE.ranges,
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
        "precision": round(float(g.precision), 4),
        "recall": round(float(g.recall), 4),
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

    points = rollout(CACHE.model, CACHE.last, action, HORIZON)
    _, (lo, hi) = ensemble(CACHE.model, CACHE.last, action, HORIZON, n=24)
    trajectory = [{"t": 0, "risk": round(float(CACHE.last["failure_risk"]), 6)}]
    trajectory += [
        {"t": i + 1, "risk": round(float(row["failure_risk"]), 6)}
        for i, row in enumerate(points)
    ]
    return {
        "trajectory": trajectory,
        "final_risk": trajectory[-1]["risk"],
        "ci": [round(float(lo), 6), round(float(hi), 6)],
        "steps": HORIZON,
    }


@app.post("/recommend")
def recommend() -> dict:
    _require_model()
    return _rec_json(CACHE.rec)  # type: ignore[arg-type]


@app.post("/apply")
def apply_endpoint(body: ApplyBody | None = None) -> dict:
    _require_model()
    # The oracle is read only here. The import is local so the boundary is
    # visible: startup builds the trace, this endpoint steps a clone of it.
    from sim.plant import Plant

    if not isinstance(CACHE.plant, Plant):
        raise RuntimeError("cached plant is not a Plant")

    if body is None or body.action is None:
        action = (dict(CACHE.rec.action) if CACHE.rec and CACHE.rec.action
                  else {name: float(CACHE.last[name]) for name in ACTUATORS})
    else:
        extra = sorted(set(body.action) - set(ACTUATORS))
        if extra:
            raise HTTPException(422, f"unknown actuator(s): {extra}")
        action = _pinned(body.action)
    for name, value in action.items():
        _checked(name, float(value))

    mean, (_, p95) = ensemble(CACHE.model, CACHE.last, action, HORIZON)
    clone = copy.deepcopy(CACHE.plant)
    rows = clone.run(HORIZON, action=action, fault={"clog": FAULT_RATE})
    realised = float(rows[-1]["failure_risk"])
    return {
        "action": {k: round(float(v), 6) for k, v in action.items()},
        "predicted_risk": round(float(mean), 6),
        "predicted_risk_p95": round(float(p95), 6),
        "realised_risk": round(realised, 6),
        "horizon": float(HORIZON),
        "horizon_steps": HORIZON,
        "tau": TAU,
        "within_ceiling": realised <= TAU,
    }


app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")
