"""Contract tests for the five endpoints.

`conftest.py` points the precompute cache at a fresh path, so `app.api` takes
the cold path: import builds the demo trace and PCMCI+ (~1 s), then warms the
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
from core.optimize import ALPHA, FWER, N_ROLLOUTS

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

    # FR-1: the discrete event channel rides alongside the 1 Hz series.
    events = state["events"]
    assert events, "the demo trace emits at least the filter_changed event"
    assert len(events) <= 20
    assert [e["t"] for e in events] == sorted(e["t"] for e in events)
    assert any(e["type"] == "filter_changed" for e in events)

    # The gate is the plant envelope intersected with one window's travel, not
    # the fit trace's +/-9.6 dither band. That is what lets valve 65 through.
    assert state["ranges"]["valve_pos"] == pytest.approx([10.0, 100.0])
    assert state["ranges"]["pump_rpm"] == pytest.approx([1800.0, 2400.0])

    # The candidate count the UI displays comes from the optimiser's grid:
    # no action + 18 valve levels + 12 pump levels at this setpoint.
    assert state["candidates"] == 31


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

    # FR-3: the dynamic graph, computed once on the 2,400-step fault trace.
    windows = g["windows"]
    assert len(windows) == 3
    assert [w["t_end"] for w in windows] == [800, 1600, 2400]
    for window in windows:
        assert set(window) == {"t_end", "strength"}
        assert "pressure->risk_index" in window["strength"]
        assert "valve_pos->pressure" in window["strength"]
    early, late = windows[0]["strength"], windows[-1]["strength"]
    assert early["pressure->risk_index"] == pytest.approx(0.7178, abs=1e-3)
    assert late["pressure->risk_index"] == pytest.approx(0.3262, abs=1e-3)
    assert early["pressure->risk_index"] > late["pressure->risk_index"]
    assert early["valve_pos->pressure"] == pytest.approx(0.8453, abs=1e-3)
    assert late["valve_pos->pressure"] == pytest.approx(0.9738, abs=1e-3)


def test_twin_serves_the_design_page(client):
    response = client.get("/twin")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "CAUSALTWIN" in response.text


def test_whatif_is_fast(client):
    # AC-13 is a claim about the *computation*, so measure CPU time: wall-clock
    # under a loaded machine measures the scheduler, not the algorithm, and this
    # test has already failed once purely on contention. Every call is a cache
    # miss - a distinct setpoint each time - or it would time a dict lookup.
    durations = []
    wall = []
    payload = None
    for i in range(5):
        body = {"valve_pos": 60.0 + i, "pump_rpm": 2100.0}
        started = time.process_time()
        begun = time.perf_counter()
        response = client.post("/whatif", json=body)
        wall.append(time.perf_counter() - begun)
        durations.append(time.process_time() - started)
        assert response.status_code == 200
        payload = response.json()

    cpu = sorted(durations)[len(durations) // 2]
    assert cpu < 0.200, f"AC-13: what-if used {cpu * 1000:.0f} ms of CPU"
    # Generous wall ceiling: catches a pathological stall without making the
    # assertion hostage to whatever else is running on the box.
    assert max(wall) < 2.0, f"what-if wall time {max(wall) * 1000:.0f} ms"

    assert len(payload["trajectory"]) == payload["steps"] + 1
    assert payload["trajectory"][0]["t"] == 0
    assert payload["trajectory"][-1]["risk"] == pytest.approx(
        payload["final_risk"], abs=1e-9)
    lo, hi = payload["ci"]
    assert 0.0 <= lo <= hi <= 1.0


def test_whatif_cache_is_per_action(client):
    first = client.post("/whatif", json={"valve_pos": 60.0}).json()
    other = client.post("/whatif", json={"valve_pos": 70.0}).json()
    again = client.post("/whatif", json={"valve_pos": 60.0}).json()
    assert first == again
    assert first["final_risk"] != other["final_risk"]


def test_recommend_uses_fitted_rows(client):
    response = client.post("/recommend", json={})
    assert response.status_code == 200
    rec = response.json()

    assert rec["status"] == "RECOMMEND"
    assert rec["predicted_risk_p95"] <= rec["tau"]
    assert rec["certified"] is True
    assert "confidence" not in rec
    assert rec["p_upper"] <= ALPHA
    assert rec["n"] == N_ROLLOUTS
    assert rec["delta"] == FWER
    assert rec["m"] == len(rec["certificates"]) >= 1
    assert 0 <= rec["k_a"] <= rec["n"]
    for cert in rec["certificates"]:
        assert {"p_upper", "n", "delta", "m", "k_a", "action",
                "predicted_risk", "predicted_risk_p95", "certified",
                "rank", "level"} <= set(cert)
        assert cert["n"] == N_ROLLOUTS
        assert cert["delta"] == FWER
        assert cert["m"] == rec["m"]
        assert 0.0 <= cert["p_upper"] <= 1.0
    assert rec["action"]
    assert rec["candidates"] == 31

    # The widened grid picks the first certified valve step, not the edge of
    # the fit dither band (the old 64.75). Cost is the shared cost model's.
    assert rec["action"]["valve_pos"] == pytest.approx(65.0)
    assert rec["action"]["pump_rpm"] == pytest.approx(2100.0)
    assert rec["cost"] == pytest.approx(10.0)

    # Without `rows=fit_rows`, `search` degenerates to the no-action point and
    # the baseline has zero cost. A populated baseline proves the fit rows
    # reached the correlation-only model. It reaches the envelope, and the
    # sweep fit covers that envelope, so valve 100 is scored at 100 rather
    # than clipped: the baseline now predicts a lower risk and certifies.
    baseline = rec["baseline"]
    assert baseline["cost"] > 0
    assert baseline["action"] != rec["action"]
    assert baseline["action"]["valve_pos"] == pytest.approx(100.0)
    assert baseline["predicted_risk"] < rec["predicted_risk"]
    assert baseline["cost"] > rec["cost"]
    assert baseline["predicted_risk_p95"] <= rec["tau"]
    # A p95 clearing tau is a forecast; the twin certified the causal action.
    assert baseline["forecast_clears_tau"] is True
    assert "certified" not in baseline


def test_recommendation_reports_support(client):
    rec = client.post("/recommend", json={}).json()

    assert set(rec["support"]) == {"valve_pos", "pump_rpm"}
    for name in ("valve_pos", "pump_rpm"):
        lo, hi = CACHE.model.range[name]
        assert rec["support"][name] == pytest.approx([lo, hi], abs=1e-4)
        assert rec["support"][name][0] < rec["support"][name][1]

    # The sweep fit covers the search envelope: the recommendation is inside
    # the fitted range and needs no extrapolation.
    assert rec["within_support"] is True
    assert rec["extrapolation_factor"] == pytest.approx(1.0)
    assert rec["support"]["valve_pos"] == pytest.approx([10.0, 100.0])

    # The baseline carries its own annotation over the same fitted ranges.
    assert rec["baseline"]["support"] == rec["support"]
    assert set(rec["baseline"]) >= {
        "support", "within_support", "extrapolation_factor"}


def test_envelope_edge_is_within_support(client):
    rec = client.post("/recommend", json={}).json()
    baseline = rec["baseline"]

    # The correlation-only action brute-forces the valve to 100. The sweep fit
    # reaches that edge, so even the baseline is inside support: no clipping,
    # no extrapolation factor.
    assert baseline["action"]["valve_pos"] == pytest.approx(100.0)
    assert baseline["within_support"] is True
    assert baseline["extrapolation_factor"] == pytest.approx(1.0)

    applied = client.post("/apply", json={"action": rec["action"]}).json()
    assert applied["baseline_within_support"] is True
    assert applied["baseline_extrapolation_factor"] == pytest.approx(1.0)
    assert applied["baseline_support"] == baseline["support"]

    # The applied recommendation is inside support too.
    assert applied["within_support"] is True
    assert applied["extrapolation_factor"] == pytest.approx(1.0)


def test_action_inside_fitted_range_is_not_flagged(client):
    inside = {"valve_pos": 55.0, "pump_rpm": 2100.0}
    applied = client.post("/apply", json={"action": inside}).json()

    assert applied["within_support"] is True
    assert applied["extrapolation_factor"] == 1.0
    lo, hi = applied["support"]["valve_pos"]
    assert lo <= inside["valve_pos"] <= hi
    # Each action is judged on its own; the baseline now also fits.
    assert applied["baseline_within_support"] is True


def test_optimiser_sees_observed_channels_only(monkeypatch):
    """The latent confounder must never reach the optimiser's input row."""
    import app.api as api
    from sim.plant import OBSERVED

    captured = {}

    def spy(model, last, **kwargs):
        captured["last"] = dict(last)
        return api.CACHE.rec

    monkeypatch.setattr(api, "search", spy)
    api._search_recommendation(api.CACHE.model, api.CACHE.last, api.CACHE.fit_rows)

    last_passed_to_search = captured["last"]
    assert "maint_age" not in last_passed_to_search
    assert "failure_risk" not in last_passed_to_search
    assert set(last_passed_to_search) == set(OBSERVED)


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
    assert applied["p_upper"] == pytest.approx(rec["p_upper"], abs=1e-6)
    assert applied["n"] == N_ROLLOUTS
    assert applied["k_a"] == rec["k_a"]
    assert applied["m"] == rec["m"]
    assert applied["elapsed_ms"] >= 0.0
    assert applied["baseline_predicted_risk"] == pytest.approx(
        rec["baseline"]["predicted_risk"], abs=1e-5)
    assert applied["baseline_predicted_risk_p95"] == pytest.approx(
        rec["baseline"]["predicted_risk_p95"], abs=1e-5)

    # The /apply gate must accept every action on the searched envelope, not
    # just the old fit band. Valve 65 is outside model.range but inside this.
    state = client.get("/state").json()
    for name, value in applied["action"].items():
        lo, hi = state["ranges"][name]
        assert lo <= value <= hi

    # AC-14: the causal recommendation survives contact with the oracle; the
    # correlation-only action is run on a second clone from the same state.
    assert 0.0 <= applied["realised_risk"] <= 1.0
    assert 0.0 <= applied["baseline_realised_risk"] <= 1.0
    assert applied["realised_risk"] <= applied["tau"]
    assert applied["within_ceiling"] is True
    assert applied["reason"] is None

    # The honest result at full support: both sides certify, and the baseline
    # brute-forces valve 100 and wins on realised risk. The causal action is
    # still the cheap one. (Before the sweep fit, the baseline's valve-100
    # prediction was clipped to the 64.75 edge and it looked uncertified.)
    assert applied["predicted_risk_p95"] <= applied["tau"]
    assert applied["certified"] is True
    assert applied["p_upper"] <= ALPHA
    assert applied["baseline_predicted_risk_p95"] <= applied["tau"]
    assert applied["baseline_forecast_clears_tau"] is True
    assert applied["baseline_cost"] > applied["cost"]
    assert applied["baseline_realised_risk"] < applied["realised_risk"]

    # Costs come from the shared cost model and the ratio is computed from them.
    assert applied["cost"] == pytest.approx(rec["cost"], abs=1e-5)
    assert applied["baseline_cost"] == pytest.approx(
        rec["baseline"]["cost"], abs=1e-5)
    assert applied["cost_ratio"] == pytest.approx(
        applied["baseline_cost"] / applied["cost"], rel=1e-4)
    assert applied["cost_ratio"] == pytest.approx(4.5, abs=0.01)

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
        assert payload["certified"] is False
        assert payload["within_ceiling"] is None
        # The forced abstention is the causal status only: at full support the
        # correlation-only baseline's forecast p95 clears tau, but that is not
        # a twin certificate.
        assert payload["baseline_predicted_risk_p95"] <= payload["tau"]
        assert payload["baseline_forecast_clears_tau"] is True
        assert "ABSTAIN" in payload["reason"]
    finally:
        CACHE.rec.status = original


def test_unknown_body_returns_422(client):
    cases = [
        ("/whatif", {"valve_pos": "hot"}),
        ("/whatif", {"bogus": 1}),
        ("/whatif", {"valve_pos": 1e6}),
        ("/whatif", {"valve_pos": 150.0}),
        ("/apply", {"action": {"turbo": 1}}),
        ("/apply", {"action": {"valve_pos": "high"}}),
        ("/apply", {"action": {"valve_pos": 150.0}}),
        ("/apply", {"action": {"pump_rpm": 3000.0}}),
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
    # request-time guard inside /apply. Startup also certifies against deep
    # copies of the cached plant without a second import.
    apply_src = _endpoint_source("apply_endpoint")
    assert API_SRC.count("sim.plant") == apply_src.count("sim.plant") == 1
    for name in ("state", "graph", "whatif", "recommend"):
        body = _endpoint_source(name)
        assert "sim.plant" not in body
        assert "simulate(" not in body


def test_recommend_payload_has_no_confidence(client):
    rec = client.post("/recommend", json={}).json()
    assert "confidence" not in rec
    page = (ROOT / "design" / "causaltwin" / "index.html").read_text(encoding="utf-8")
    assert "rec.confidence" not in page
    assert "model confidence" not in page.lower()


def test_startup_reports_certification_timings(client):
    state = client.get("/state").json()
    assert state["certification_n"] == N_ROLLOUTS
    assert state["certification_seconds"] > 0.0
    for key in ("build_s", "fit_s", "certification_s", "warm_s"):
        assert key in state["timings"]
        assert state["timings"][key] >= 0.0


def test_explain_is_outside_the_decision_path(client):
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for name in ("core/optimize.py", "core/model.py", "core/discover.py",
                 "app/precompute.py"):
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        assert not any("explain" in m for m in imported), f"{name} imports the explainer"


def test_explain_falls_back_to_a_template_without_a_key(client, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("RIVER_API_KEY", raising=False)
    body = client.post("/explain", json={}).json()
    assert body["source"] == "template"
    assert body["model"] is None
    assert "exceedances" in body["text"]
    assert "%" in body["text"]
    # the template must quote the certificate, not paraphrase it
    rec = client.post("/recommend", json={}).json()
    assert str(rec["n"]) in body["text"]

def test_a_failed_search_reports_abstain_not_503(client, monkeypatch):
    # A sensor loss can leave the fitted model with no range for an actuator.
    # That is a "cannot answer", not a server error: the page has an ABSTAIN
    # state and a 503 would white-screen it.
    from app import api

    monkeypatch.setattr(api.CACHE, "rec", None)
    monkeypatch.setattr(api.CACHE, "failed", True)
    body = client.post("/recommend", json={}).json()
    assert body["status"] == "ABSTAIN"
    assert body["certified"] is False
    assert body["action"] == {}
    assert "actuator" in body["reason"]

def test_recommend_is_cached_and_fast(client):
    durations = []
    for _ in range(5):
        started = time.perf_counter()
        response = client.post("/recommend", json={})
        durations.append(time.perf_counter() - started)
        assert response.status_code == 200
    median = sorted(durations)[len(durations) // 2]
    assert median < 0.050, f"cached /recommend took {median * 1000:.1f} ms"


def test_apply_is_responsive(client):
    rec = client.post("/recommend", json={}).json()
    assert client.post("/apply", json={"action": rec["action"]}).status_code == 200
    durations = []
    for _ in range(5):
        started = time.perf_counter()
        response = client.post("/apply", json={"action": rec["action"]})
        durations.append(time.perf_counter() - started)
        assert response.status_code == 200
        assert response.json()["certified"] is True
    median = sorted(durations)[len(durations) // 2]
    assert median < 0.200, f"/apply took {median * 1000:.0f} ms"
