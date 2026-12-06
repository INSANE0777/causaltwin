"""The explainer's three gates: cache, per-caller window, process budget.

The point of these tests is that spam costs nothing to refuse - every gate
falls back to the template, never to an error, and the decision is untouched.
"""

from __future__ import annotations

import app.explain as ex


REC = {
    "status": "RECOMMEND",
    "action": {"valve_pos": 65.0, "pump_rpm": 2100.0},
    "cost": 10.0,
    "predicted_risk": 0.100866,
    "predicted_risk_p95": 0.165668,
    "certified": True,
    "p_upper": 0.020104,
    "k_a": 2,
    "n": 311,
    "m": 6,
    "tau": 0.30,
    "baseline": {"action": {"valve_pos": 100.0}, "cost": 45.0,
                 "realised_risk": 0.00006},
    "cost_ratio": 4.5,
}
STATE = {"risk": 0.262359, "tau": 0.30}


def _reset(monkeypatch):
    monkeypatch.setattr(ex, "_CACHE", {})
    monkeypatch.setattr(ex, "_HITS", {})
    monkeypatch.setattr(ex, "_BUDGET", {"hour": -1, "count": 0})


def test_the_same_recommendation_is_answered_from_memory(monkeypatch):
    _reset(monkeypatch)
    calls = []

    def fake(f):
        calls.append(f)
        return "a paragraph"

    monkeypatch.setattr(ex, "_request", fake)
    first = ex.explain(REC, STATE, caller="1.1.1.1")
    second = ex.explain(REC, STATE, caller="1.1.1.1")
    assert first["source"] == "model"
    assert second["cached"] is True
    assert len(calls) == 1, "the second ask must not reach the model"


def test_one_caller_is_cut_off_and_served_the_template(monkeypatch):
    _reset(monkeypatch)
    monkeypatch.setattr(ex, "_request", lambda f: "a paragraph")
    # a distinct fact sheet each time, so the cache cannot hide the limiter
    for i in range(ex.PER_IP_MAX):
        rec = {**REC, "cost": 10.0 + i / 1000.0}
        assert ex.explain(rec, STATE, caller="2.2.2.2")["source"] == "model"
    blocked = ex.explain({**REC, "cost": 99.0}, STATE, caller="2.2.2.2")
    assert blocked["source"] == "template"
    assert blocked["reason"] == "rate"


def test_a_different_caller_is_not_penalised(monkeypatch):
    _reset(monkeypatch)
    monkeypatch.setattr(ex, "_request", lambda f: "a paragraph")
    for i in range(ex.PER_IP_MAX):
        ex.explain({**REC, "cost": 11.0 + i / 1000.0}, STATE, caller="3.3.3.3")
    other = ex.explain({**REC, "cost": 12.9}, STATE, caller="4.4.4.4")
    assert other["source"] == "model"


def test_the_process_budget_stops_a_distributed_flood(monkeypatch):
    _reset(monkeypatch)
    monkeypatch.setattr(ex, "MODEL_PER_HOUR", 3)
    monkeypatch.setattr(ex, "_request", lambda f: "a paragraph")
    seen = [ex.explain({**REC, "cost": 20.0 + i / 100.0}, STATE,
                       caller=f"5.5.5.{i}")["source"] for i in range(4)]
    assert seen == ["model", "model", "model", "template"]


def test_the_template_never_reaches_the_cache(monkeypatch):
    _reset(monkeypatch)

    def boom(f):
        raise RuntimeError("down")

    monkeypatch.setattr(ex, "_request", boom)
    out = ex.explain(REC, STATE, caller="6.6.6.6")
    assert out["source"] == "template"
    assert ex._CACHE == {}, "a fallback must be retried, not remembered"


def test_explain_still_answers_with_no_caller(monkeypatch):
    _reset(monkeypatch)
    monkeypatch.setattr(ex, "_request", lambda f: "a paragraph")
    assert ex.explain(REC, STATE)["source"] == "model"
