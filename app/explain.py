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

Spam costs nothing to refuse.  Three gates sit in front of the model, and any
one of them degrades to the template rather than to an error:

* the fact sheet is hashed and cached, so the same recommendation asked twice
  is answered from memory without a call;
* each caller gets `PER_IP_MAX` model calls per `WINDOW_S`, the rest served
  from the template;
* the process keeps a `MODEL_PER_HOUR` budget, which a serverless instance
  resets when it is recycled - a speed bump, not a quota system.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request

TIMEOUT_S = 8.0
MAX_TOKENS = 220      # completion ceiling per call
MAX_CHARS = 700       # whatever arrives, nothing longer is ever returned

WINDOW_S = 60.0          # per-caller window
PER_IP_MAX = 8           # model calls per caller per window
MODEL_PER_HOUR = 200     # per-process budget
CACHE_MAX = 64           # distinct fact sheets remembered

_LOCK = threading.Lock()
_CACHE: dict[str, dict] = {}          # facts hash -> response
_HITS: dict[str, list[float]] = {}    # caller -> recent call times
_BUDGET = {"hour": -1, "count": 0}

SYSTEM = (
    "You explain a control decision to a plant engineer. The user message is a "
    "JSON fact sheet and is the only source of numbers.\n"
    "Rules, in order of importance:\n"
    "1. Use only numbers present in the fact sheet. Never compute, estimate, "
    "round further, or invent one. If a value is null, leave its clause out "
    "instead of guessing.\n"
    "2. Two sentences, at most 45 words, plain declarative English.\n"
    "3. Do not repeat the current risk or the ceiling: they are already on the "
    "reader's screen.\n"
    "4. Sentence 1 is the certificate: p_upper percent, then `exceedances` "
    "exceedances in `rollouts` rollouts across `candidates` candidates.\n"
    "5. Sentence 2 is the action with its cost, then what the correlation-only "
    "baseline spends for the same standard. Compare by what each costs; never "
    "write 'times cheaper' or 'times lower'.\n"
    "6. No lists, no headings, no markdown, no exclamation marks, no marketing "
    "adjectives, no mention of being an AI or a model.\n"
    "7. If status is ABSTAIN, say in one sentence that nothing was certified "
    "and name no action."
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
        f"Certified at {f['p_upper_pct']}%, from {f['exceedances']} exceedances in "
        f"{f['rollouts']} rollouts across {f['candidates']} candidates. Setting "
        f"{parts} costs {f['cost']:g}, and the model forecasts "
        f"{f['predicted_pct']}%. The correlation-only baseline spends "
        f"{f['baseline_cost']:g} for the same certified standard."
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
    payload = {
        "model": model,
        "temperature": 0.0,
        "max_tokens": MAX_TOKENS,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(f, sort_keys=True)},
        ],
    }
    # Only sent when asked for: a non-reasoning model rejects an unknown field.
    effort = os.environ.get("EXPLAIN_REASONING_EFFORT")
    if effort:
        payload["reasoning_effort"] = effort
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as response:
        answer = json.loads(response.read().decode("utf-8"))
    return _clip(str(answer["choices"][0]["message"]["content"]).strip())


def _clip(text: str) -> str:
    """A runaway completion is trimmed to whole sentences, never mid-word."""
    if len(text) <= MAX_CHARS:
        return text
    cut = text[:MAX_CHARS]
    stop = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return (cut[:stop + 1] if stop > 0 else cut.rsplit(" ", 1)[0]).strip()


def _allowed(caller: str) -> str | None:
    """None when the caller may spend a call, else the reason it may not."""
    now = time.monotonic()
    hour = int(time.time() // 3600)
    with _LOCK:
        if _BUDGET["hour"] != hour:
            _BUDGET["hour"], _BUDGET["count"] = hour, 0
        if _BUDGET["count"] >= MODEL_PER_HOUR:
            return "budget"
        hits = [t for t in _HITS.get(caller, []) if now - t < WINDOW_S]
        if len(hits) >= PER_IP_MAX:
            _HITS[caller] = hits
            return "rate"
        hits.append(now)
        _HITS[caller] = hits
        _BUDGET["count"] += 1
        return None


def explain(rec: dict, state: dict, caller: str = "anonymous") -> dict:
    """Return `{text, source, model}`, never raising."""
    f = facts(rec, state)

    # The same recommendation produces the same paragraph: answer from memory.
    key = hashlib.sha256(
        json.dumps(f, sort_keys=True).encode("utf-8")).hexdigest()
    with _LOCK:
        hit = _CACHE.get(key)
    if hit is not None:
        return {**hit, "cached": True}

    reason = _allowed(caller)
    if reason is not None:
        return {"text": template(f), "source": "template",
                "model": None, "reason": reason}

    try:
        text = _request(f)
        answer = {"text": text, "source": "model", "model": _settings()[2]}
        with _LOCK:
            if len(_CACHE) >= CACHE_MAX:
                _CACHE.pop(next(iter(_CACHE)))
            _CACHE[key] = answer
        return answer
    except Exception as error:  # no key, no network, bad response: same answer
        return {"text": template(f), "source": "template",
                "model": None, "reason": type(error).__name__}
