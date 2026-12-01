"""Contract tests for the five endpoints.

`app.api` builds the demo trace and PCMCI+ at import (~1 s), then warms the
LPCMCI contrast, the fit, the model countdown and the intervention search in a
daemon thread. The client fixture waits for that warm once for the module; every
test then reads the cache. The whole file is deterministic because the traces,
bootstrap draws, countdown noise and ensembles use fixed seeds.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import CACHE, COUNTDOWN_STEPS, HORIZON, app

ROOT = Path(__file__).resolve().parents[1]
API_SRC = (ROOT / "app" / "api.py").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        deadline = time.time() + 180
        while (CACHE.warming or CACHE.recommending) and time.time() < deadline:
            time.sleep(0.2)
        assert not CACHE.warming and not CACHE.recommending, (
            "background warm did not finish within 180 s")
        assert CACHE.model is not None, "model warm failed"
        assert CACHE.rec is not None, "intervention search warm failed"
        yield c


def test_state_returns_risk_and_countdown(client):
    response = client.get("/state")
    assert response.status_code == 200
    state = response.json()

    assert state["t"] == 300                 # the demo cut, not a live clock
    assert state["alive"] is True
    assert 0.0 <= state["risk"] <= 1.0
    assert isinstance(state["risk_index"], float)
    assert state["warming"] is False
    assert state["recommending"] is False
    assert state["model_ready"] is True

    assert state["countdown_method"] == "model"
    assert state["steps_to_failure_horizon"] == COUNTDOWN_STEPS
    median = state["steps_to_failure"]
    p05 = state["steps_to_failure_p05"]
    p95 = state["steps_to_failure_p95"]
    assert isinstance(median, int) and median > 0
    assert isinstance(p05, int) and isinstance(p95, int)
    assert p05 <= median <= p95
    assert isinstance(state["steps_to_failure_never"], int)
    assert state["steps_to_failure_draws"] > 0
    # The old point estimate is kept for comparison, not displayed.
    assert state["steps_to_failure_linear"] is not None
    assert state["steps_to_failure_linear"] != median

    assert set(state["ranges"]) == {"valve_pos", "pump_rpm"}
    for lo, hi in state["ranges"].values():
        assert lo < hi


def test_graph_reports_scores_and_edges(client):
    response = client.get("/graph")
    assert response.status_code == 200
    g = response.json()

    assert g["failed"] is False
    assert len(g["edges"]) >= 10             # 16 of 16 observable edges measured
    for edge in g["edges"]:
        assert set(edge) == {"src", "dst", "lag", "strength"}
        assert edge["lag"] in (1, 2)
        assert edge["strength"] > 0.0

    # AC-5: directed scores. The all-claims denominator includes the three
    # indeterminate pairs, so the flattering half is never shown alone.
    assert g["precision"] == 1.0
    assert g["precision_all"] == pytest.approx(16 / 19, abs=0.01)
    assert g["precision_all"] < g["precision"]
    assert g["recall"] >= 0.80
    assert g["shd_directed"] == 0
    assert g["shd_all"] == 3
    assert g["shd_all"] > g["shd_directed"]

    # AC-6: the latent pair is presented as a pair, never as a directed edge.
    pairs = {tuple(sorted(pair)) for pair in g["confounded"]}
    assert ("risk_index", "vibration") in pairs
    assert not any(
        {edge["src"], edge["dst"]} == {"risk_index", "vibration"}
        for edge in g["edges"]
    )


def test_whatif_is_fast(client):
    body = {"valve_pos": 60.0, "pump_rpm": 2100.0}
    assert client.post("/whatif", json=body).status_code == 200  # warm the path

    durations = []
    payload = None
    for _ in range(5):
        started = time.perf_counter()
        response = client.post("/whatif", json=body)
        durations.append(time.perf_counter() - started)
        assert response.status_code == 200
        payload = response.json()

    median = sorted(durations)[len(durations) // 2]
    assert median < 0.200, f"AC-13: what-if took {median * 1000:.0f} ms"

    assert len(payload["trajectory"]) == payload["steps"] + 1
    assert payload["trajectory"][0]["t"] == 0
    assert payload["trajectory"][-1]["risk"] == pytest.approx(
        payload["final_risk"], abs=1e-9)
    lo, hi = payload["ci"]
    assert 0.0 <= lo <= hi <= 1.0


def test_recommend_uses_fitted_rows(client):
    response = client.post("/recommend", json={})
    assert response.status_code == 200
    rec = response.json()

    assert rec["status"] == "RECOMMEND"
    assert rec["predicted_risk_p95"] <= rec["tau"]
    assert rec["confidence"] > 0.9
    assert rec["action"]

    # Without `rows=fit_rows`, `search` degenerates to the no-action point and
    # the baseline has zero cost. A populated, worse baseline proves the fit
    # rows reached the correlation-only model.
    baseline = rec["baseline"]
    assert baseline["cost"] > 0
    assert baseline["action"] != rec["action"]
    assert baseline["predicted_risk"] > rec["predicted_risk"]
    assert baseline["cost"] > rec["cost"]


def test_apply_returns_both_realised_risks(client):
    rec = client.post("/recommend", json={}).json()
    response = client.post("/apply", json={"action": rec["action"]})
    assert response.status_code == 200
    applied = response.json()

    assert applied["horizon_steps"] == HORIZON
    assert applied["horizon"] == float(HORIZON)
    assert set(applied["action"]) == {"valve_pos", "pump_rpm"}
    assert set(applied["baseline_action"]) == {"valve_pos", "pump_rpm"}
    assert applied["action"]["valve_pos"] == pytest.approx(
        rec["action"]["valve_pos"], abs=1e-5)
    assert applied["baseline_action"]["pump_rpm"] == pytest.approx(
        rec["baseline"]["action"]["pump_rpm"], abs=1e-5)
    assert applied["predicted_risk"] == pytest.approx(
        rec["predicted_risk"], abs=1e-5)
    assert applied["predicted_risk_p95"] == pytest.approx(
        rec["predicted_risk_p95"], abs=1e-5)
    assert applied["baseline_predicted_risk"] == pytest.approx(
        rec["baseline"]["predicted_risk"], abs=1e-5)

    # AC-14: the causal recommendation survives contact with the oracle; the
    # correlation-only action is run on a second clone from the same state.
    assert 0.0 <= applied["realised_risk"] <= 1.0
    assert 0.0 <= applied["baseline_realised_risk"] <= 1.0
    assert applied["realised_risk"] <= applied["tau"]
    assert applied["within_ceiling"] is True
    assert applied["baseline_realised_risk"] > applied["realised_risk"]
    assert applied["reason"] is None

    # Costs come from the shared cost model and the ratio is computed from them.
    assert applied["cost"] == pytest.approx(rec["cost"], abs=1e-5)
    assert applied["baseline_cost"] == pytest.approx(
        rec["baseline"]["cost"], abs=1e-5)
    assert applied["cost_ratio"] == pytest.approx(
        applied["baseline_cost"] / applied["cost"], rel=1e-4)

    # Determinism: both clones start from the cached plant every time.
    again = client.post("/apply", json={"action": rec["action"]}).json()
    assert again["realised_risk"] == applied["realised_risk"]
    assert again["baseline_realised_risk"] == applied["baseline_realised_risk"]


def test_apply_abstain_guard(client):
    original = CACHE.rec.status
    CACHE.rec.status = "ABSTAIN"
    try:
        response = client.post("/apply", json={})
        assert response.status_code == 200
        payload = response.json()
        assert payload["realised_risk"] is None
        assert payload["baseline_realised_risk"] is None
        assert payload["within_ceiling"] is None
        assert "ABSTAIN" in payload["reason"]
    finally:
        CACHE.rec.status = original


def test_unknown_body_returns_422(client):
    cases = [
        ("/whatif", {"valve_pos": "hot"}),
        ("/whatif", {"bogus": 1}),
        ("/whatif", {"valve_pos": 1e6}),
        ("/apply", {"action": {"turbo": 1}}),
        ("/apply", {"action": {"valve_pos": "high"}}),
    ]
    for path, body in cases:
        response = client.post(path, json=body)
        assert response.status_code == 422, f"{path} {body} -> {response.status_code}"

    # A non-finite number is not valid JSON, but Starlette's parser accepts the
    # literal; the endpoint must reject it before it reaches the model.
    response = client.post(
        "/whatif", content='{"pump_rpm": NaN}',
        headers={"Content-Type": "application/json"})
    assert response.status_code == 422


def _endpoint_source(name: str) -> str:
    start = API_SRC.index(f"def {name}(")
    tail = API_SRC[start + 1:]
    match = re.search(r"\n(?:@|def |app\.mount)", tail)
    return API_SRC[start:start + 1 + match.start()] if match else API_SRC[start:]


def test_api_does_not_import_sim_outside_apply():
    # The oracle import is textual and counted: startup builds the demo trace
    # via `from sim import plant`, while the only `sim.plant` literal is the
    # request-time guard inside /apply. No other endpoint can reach it.
    apply_src = _endpoint_source("apply_endpoint")
    assert API_SRC.count("sim.plant") == apply_src.count("sim.plant") == 1
    for name in ("state", "graph", "whatif", "recommend"):
        body = _endpoint_source(name)
        assert "sim.plant" not in body
        assert "simulate(" not in body
