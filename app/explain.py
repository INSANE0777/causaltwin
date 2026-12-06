"""Plain-English explanation of a finished recommendation.

Deliberately **outside** the decision path: nothing here is imported by
`core/optimize.py`, `core/model.py`, `core/discover.py` or
`app/precompute.py`, and the recommendation is already computed and certified
before this module is ever called.  A test asserts that.

Two modes, and the page does not depend on either:

* no `OPENAI_API_KEY` (the default) - a deterministic template built from the
  numbers, so the endpoint always answers and never costs money;
* `OPENAI_API_KEY` set - an OpenAI-compatible chat completion, with any
  failure falling back to the same template.

`OPENAI_BASE_URL` (default `https://api.openai.com/v1`) and `OPENAI_MODEL`
(default `gpt-4o-mini`) point it at any compatible server, including a local
one.  The call uses `urllib` so the dependency list does not grow.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

TIMEOUT_S = 8.0
MAX_TOKENS = 220

SYSTEM = (
    "You explain a control decision to a plant engineer. Use only the numbers "
    "given; never invent, round differently, or derive a new one. Three "
    "sentences, plain declarative English, no marketing, no exclamation marks, "
    "no bullet points.\n"
    "Sentence 1: risk now, the ceiling, and the action with its cost.\n"
    "Sentence 2: the certificate - p_upper percent, from `exceedances` "
    "exceedances in `rollouts` rollouts across `candidates` candidates.\n"
    "Sentence 3: the model forecast and what the correlation-only baseline "
    "costs for the same standard.\n"
    "Never write 'times lower' or 'times cheaper'; say the baseline costs X "
    "against Y. If status is ABSTAIN, say plainly that nothing was certified "
    "and do not name an action."
)


def facts(rec: dict, state: dict) -> dict:
    """The only numbers the explanation is allowed to use."""
    tau = rec.get("tau", state.get("tau"))
    facts = {
        "status": rec.get("status"),
        "ceiling_pct": None if tau is None else round(float(tau) * 100.0, 1),
        "risk_now_pct": None if state.get("risk") is None
        else round(float(state["risk"]) * 100.0, 1),
        "action": rec.get("action") or {},
        "cost": rec.get("cost"),
        "predicted_pct": None if rec.get("predicted_risk") is None
        else round(float(rec["predicted_risk"]) * 100.0, 1),
        "predicted_p95_pct": None if rec.get("predicted_risk_p95") is None
        else round(float(rec["predicted_risk_p95"]) * 100.0, 1),
        "certified": rec.get("certified"),
        "p_upper_pct": None if rec.get("p_upper") is None
        else round(float(rec["p_upper"]) * 100.0, 2),
        "exceedances": rec.get("k_a"),
        "rollouts": rec.get("n"),
        "candidates": rec.get("m"),
        "baseline_action": (rec.get("baseline") or {}).get("action"),
        "baseline_cost": (rec.get("baseline") or {}).get("cost"),
        "baseline_realised_pct": None
        if (rec.get("baseline") or {}).get("realised_risk") is None
        else round(float(rec["baseline"]["realised_risk"]) * 100.0, 4),
        "cost_ratio": rec.get("cost_ratio"),
    }
    return facts


def template(f: dict) -> str:
    """Deterministic sentence, used when no model is configured or it fails."""
    if f["status"] != "RECOMMEND":
        return (
            f"Nothing on the grid certifies at a {f['ceiling_pct']}% ceiling, so "
            "the system abstains rather than returning the least-bad option."
        )
    move = f["action"]
    parts = ", ".join(f"{k} {v:g}" for k, v in sorted(move.items()))
    return (
        f"Risk is {f['risk_now_pct']}% now and the ceiling is {f['ceiling_pct']}%. "
        f"Setting {parts} costs {f['cost']:g} and is certified at "
        f"{f['p_upper_pct']}%, from {f['exceedances']} exceedances in "
        f"{f['rollouts']} rollouts across {f['candidates']} candidates. "
        f"The model forecasts {f['predicted_pct']}%; the correlation-only "
        f"baseline spends {f['baseline_cost']:g} for the same certified standard."
    )


def _settings() -> tuple[str, str, str]:
    """(key, base_url, model) from the environment, OpenAI- or River-named."""
    key = os.environ.get("OPENAI_API_KEY") or os.environ.get("RIVER_API_KEY")
    if not key:
        raise RuntimeError("no OPENAI_API_KEY or RIVER_API_KEY")
    base = (os.environ.get("OPENAI_BASE_URL")
            or os.environ.get("RIVER_BASE_URL")
            or "https://api.openai.com/v1").rstrip("/")
    model = (os.environ.get("OPENAI_MODEL")
             or os.environ.get("RIVER_MODEL")
             or "gpt-4o-mini")
    return key, base, model


def _request(f: dict) -> str:
    key, base, model = _settings()
    body = json.dumps({
        "model": model,
        "temperature": 0.0,
        "max_tokens": MAX_TOKENS,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(f, sort_keys=True)},
        ],
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return str(payload["choices"][0]["message"]["content"]).strip()


def explain(rec: dict, state: dict) -> dict:
    """Return `{text, source, model}`, never raising."""
    f = facts(rec, state)
    try:
        text = _request(f)
        return {"text": text, "source": "model",
                "model": _settings()[2]}
    except Exception as error:  # no key, no network, bad response: same answer
        return {"text": template(f), "source": "template",
                "model": None, "reason": type(error).__name__}
