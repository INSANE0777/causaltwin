"""Contract tests for the five endpoints.

`app.api` builds the demo trace, recovers the graph, fits the model and runs the
cached intervention search at import time. That cost is paid once for the whole
module: the client fixture is module-scoped and every test reads the cache.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import HORIZON, app

ROOT = Path(__file__).resolve().parents[1]
API_SRC = (ROOT / "app" / "api.py").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_state_returns_risk_and_countdown(client):
    response = client.get("/state")
    assert response.status_code == 200
    state = response.json()

    assert state["t"] == 300                 # the demo cut, not a live clock
    assert state["alive"] is True
    assert 0.0 <= state["risk"] <= 1.0
    assert isinstance(state["risk_index"], float)

    steps = state["steps_to_failure"]
    assert steps is not None, "the demo cut is before failure; a trend must exist"
    assert isinstance(steps, int) and steps > 0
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

    # AC-5: scored against the declared graph, on a stationary trace.
    assert g["precision"] >= 0.80
    assert g["recall"] >= 0.80
    assert isinstance(g["shd_directed"], int)
    assert isinstance(g["shd_all"], int)
    assert g["shd_all"] >= g["shd_directed"]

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


def test_apply_returns_predicted_and_realised(client):
    rec = client.post("/recommend", json={}).json()
    response = client.post("/apply", json={"action": rec["action"]})
    assert response.status_code == 200
    applied = response.json()

    assert applied["horizon_steps"] == HORIZON
    assert applied["horizon"] == float(HORIZON)
    assert set(applied["action"]) == {"valve_pos", "pump_rpm"}
    assert applied["predicted_risk"] == pytest.approx(rec["predicted_risk"], abs=1e-5)
    assert applied["predicted_risk_p95"] == pytest.approx(
        rec["predicted_risk_p95"], abs=1e-5)

    assert 0.0 <= applied["realised_risk"] <= 1.0
    # AC-14: a certified recommendation survives contact with the oracle, and
    # the learned model was within ten points of it here.
    assert applied["realised_risk"] <= applied["tau"]
    assert applied["within_ceiling"] is True
    assert abs(applied["realised_risk"] - applied["predicted_risk"]) < 0.10

    # Determinism: the clone starts from the cached plant every time.
    again = client.post("/apply", json={"action": rec["action"]}).json()
    assert again["realised_risk"] == applied["realised_risk"]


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
