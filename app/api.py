"""CausalTwin HTTP API: five endpoints over one cached graph and model.

Startup is a cache read: `app/precompute.py` writes everything the API serves
(graph, model, fit rows, countdown, certificate) under `cache/` and reloads it
when the fingerprint matches. On a miss the old cold path runs unchanged:
import builds the demo trace and PCMCI+ (~1 s), serves /state and /graph from
that partial cache, and starts a daemon thread that finishes the LPCMCI
confounder contrast, the fit, the model countdown and the intervention search.
`/state` reports `warming` and `recommending`; `/recommend` returns a WARMING
placeholder until the search is done. Requests never repeat the pipeline.

The simulator is the oracle. `precompute` imports it for the build only, and
`/apply` is the one request path allowed to read it. `/apply` deep-copies the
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
import os
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict

from app import precompute
from app.precompute import Cache, COUNTDOWN_STEPS, FAULT_RATE, TAU
from core.cost_model import cost
from core.model import _support, ensemble, rollout
from core.optimize import (ACTUATORS, HORIZON, N_ROLLOUTS, Recommendation,
                           search)

TWIN = Path(__file__).resolve().parents[1] / "design" / "causaltwin" / "index.html"


class WhatIfBody(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    valve_pos: float | None = None
    pump_rpm: float | None = None


class ApplyBody(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    # None means "the cached recommendation"; {} means "hold the current
    # setpoints and run the plant forward" (a no-change closed-loop check).
    action: dict[str, float] | None = None


CACHE = Cache()


def _search_recommendation(model, last: dict[str, float],
                           fit_rows: list[dict[str, float]],
                           rollout=None) -> Recommendation:
    # Invariant: the optimiser sees observed channels only; the latent is never
    # exposed to it. `last` is built from OBSERVED in build_partial; this helper
    # is the single call site, so a test can spy on the argument it receives.
    twin = (lambda action: precompute.twin_rollouts(CACHE.plant, action)
            if rollout is None else rollout)
    return search(model, last, tau=TAU, rows=fit_rows, rollout=twin)


def _finish_warm(oracle, discovery_rows: list[dict[str, float]],
                 key: str) -> None:
    precompute.finish_warm(CACHE, oracle, discovery_rows,
                           _search_recommendation, key=key)


def _build() -> None:
    key = precompute.fingerprint()   # taken before the build; labels its payload

    def partial() -> None:
        built = precompute.build_partial(CACHE)
        if built is None:
            return
        oracle, discovery_rows = built
        if os.environ.get("VERCEL"):
            # A serverless instance freezes the moment the response is sent, so
            # a daemon thread would never finish. Pay the cost in this request:
            # the 300 s ceiling covers it, and later requests hit /tmp.
            _finish_warm(oracle, discovery_rows, key)
        else:
            threading.Thread(target=_finish_warm,
                             args=(oracle, discovery_rows, key),
                             name="causaltwin-warm", daemon=True).start()

    precompute.load_or_build(CACHE, partial)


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
            # A missing actuator cannot be searched, but "I cannot answer" is a
            # result, not a server error: the page renders ABSTAIN from this.
            return {
                "status": "ABSTAIN",
                "action": {},
                "certified": False,
                "reason": "no searchable actuator: the fitted model has no range for one",
                "tau": TAU,
                "candidates": 0,
            }
        return {"warming": True, "recommending": True, "status": "WARMING",
                "tau": TAU, "candidates": CACHE.candidates}
    return _rec_json(CACHE.rec)


@app.post("/explain")
def explain_endpoint(request: Request) -> dict:
    """Plain English for the finished recommendation. Never part of the decision."""
    if CACHE.rec is None:
        raise HTTPException(503, "no recommendation yet")
    from app import explain as explain_mod

    state = {"risk": float(CACHE.row["failure_risk"]), "tau": TAU}
    forwarded = request.headers.get("x-forwarded-for", "")
    caller = (forwarded.split(",")[0].strip()
              or (request.client.host if request.client else "anonymous"))
    return explain_mod.explain(_rec_json(CACHE.rec), state, caller=caller)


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


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    if not TWIN.is_file():
        raise HTTPException(404, "design/causaltwin/index.html is missing")
    return FileResponse(TWIN, media_type="text/html")


@app.get("/twin", include_in_schema=False)
def twin() -> FileResponse:
    return index()
