"""The explainer cannot leak a key and cannot produce an unbounded answer."""

from __future__ import annotations

import json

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


def test_the_payload_never_carries_the_key(monkeypatch):
    """Whatever is sent to the provider, the key lives only in a header."""
    monkeypatch.setenv("RIVER_API_KEY", "sk-THIS-MUST-NOT-APPEAR")
    monkeypatch.setenv("RIVER_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("RIVER_MODEL", "m")
    seen = {}

    class Fake:
        def __init__(self, req, timeout):
            seen["body"] = req.data.decode("utf-8")
            seen["url"] = req.full_url
            seen["auth"] = req.get_header("Authorization")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(
                {"choices": [{"message": {"content": "ok"}}]}).encode()

    monkeypatch.setattr(ex.urllib.request, "urlopen", Fake)
    ex.explain(REC, STATE, caller="1.1.1.1")
    assert "THIS-MUST-NOT-APPEAR" not in seen["body"]
    assert "THIS-MUST-NOT-APPEAR" not in seen["url"]
    assert seen["auth"] == "Bearer sk-THIS-MUST-NOT-APPEAR"


def test_a_runaway_answer_is_cut_at_a_sentence():
    runaway = ("Risk is high. " * 200).strip()
    out = ex._clip(runaway)
    assert len(out) <= ex.MAX_CHARS
    assert out.endswith(".")
    assert out.count("Risk is high.") >= 10


def test_a_short_answer_is_untouched():
    assert ex._clip("One sentence.") == "One sentence."


def test_a_failure_reason_is_a_class_name_not_a_message(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("RIVER_API_KEY", raising=False)
    monkeypatch.setattr(ex, "_CACHE", {})
    monkeypatch.setattr(ex, "_HITS", {})
    monkeypatch.setattr(ex, "_BUDGET", {"hour": -1, "count": 0})
    out = ex.explain(REC, STATE, caller="2.2.2.2")
    assert out["source"] == "template"
    assert out["reason"] == "RuntimeError"
    assert "key" not in out["reason"].lower()


def test_the_request_caps_completion_tokens(monkeypatch):
    monkeypatch.setenv("RIVER_API_KEY", "k")
    monkeypatch.setenv("RIVER_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("RIVER_MODEL", "m")
    seen = {}

    class Fake:
        def __init__(self, req, timeout):
            seen["body"] = json.loads(req.data.decode("utf-8"))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(
                {"choices": [{"message": {"content": "ok"}}]}).encode()

    monkeypatch.setattr(ex.urllib.request, "urlopen", Fake)
    ex._request(ex.facts(REC, STATE))
    assert seen["body"]["max_tokens"] == ex.MAX_TOKENS
    assert seen["body"]["temperature"] == 0
    assert "reasoning_effort" not in seen["body"], (
        "a reasoning parameter is only sent when explicitly configured")
