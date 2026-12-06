# The explainer

`POST /explain` turns the finished recommendation into three sentences of plain
English. It is deliberately **outside** the decision path: nothing in
`core/optimize.py`, `core/model.py`, `core/discover.py` or `app/precompute.py`
imports it, and a test asserts that by parsing their imports.

The recommendation is already computed and certified before this endpoint is
called. Removing `app/explain.py` would change no number in the system.

## Two modes

| mode | when | what you get |
|---|---|---|
| template | **default**, no key set | a deterministic paragraph built from the same numbers |
| model | `OPENAI_API_KEY` or `RIVER_API_KEY` set | an OpenAI-compatible chat completion |

A failure in model mode - no network, bad key, rate limit, malformed response,
eight-second timeout - falls back to the template. The endpoint never raises and
never returns an empty body.

## Configure it

Any OpenAI-compatible server. River, for example:

```powershell
$env:RIVER_API_KEY    = "…"
$env:RIVER_BASE_URL   = "https://api.river.ai/v1"
$env:RIVER_MODEL      = "deepseek-ai/DeepSeek-V4.1-Flash-1017"
```

or the OpenAI spellings:

```powershell
$env:OPENAI_API_KEY  = "…"
$env:OPENAI_BASE_URL = "https://api.openai.com/v1"
$env:OPENAI_MODEL    = "gpt-4o-mini"
```

**Never put the key in a tracked file.** `.env` is gitignored; the process
environment is the only place it belongs.

## Call it

```powershell
curl -s -X POST http://127.0.0.1:8010/explain
```

```json
{
  "text": "Risk now is 26.2 percent against a ceiling of 30.0 percent, so the
           recommended action is pump 2100 rpm with valve 65 percent at a cost
           of 10.0. The certificate gives p_upper 2.01 percent, from 2
           exceedances in 311 rollouts across 6 candidates. The model forecast
           is 10.1 percent, and the correlation-only baseline costs 45.0
           against 10.0 for the same standard.",
  "source": "model",
  "model": "deepseek-ai/DeepSeek-V4.1-Flash-1017"
}
```

`source` is `"template"` when no model answered. The `reason` field then carries
the exception class, never the message - a failed call must not leak a key or a
URL into a log.

## On the page

The recommendation block carries an **Explain this decision** link. It appears
only while the chip reads `LIVE` - in `SNAPSHOT` and `STALE` the page is showing
figures it cannot re-verify, so the explainer stays hidden. Clicking it replaces
the one-line summary in place with the paragraph and removes the link, so nothing
below shifts by more than the paragraph's own height.

If the request fails, the link reads `explainer unavailable` for two seconds and
returns. The recommendation is untouched either way.

## What it is allowed to say

Only the numbers in `facts()`: risk now, ceiling, the action, its cost, the
certificate (`p_upper`, exceedances, rollouts, candidates), the forecast, the
baseline's cost. `temperature: 0`, three sentences, and an instruction never to
write "times cheaper" - the baseline is compared by what it costs, not by a
multiplier that reads as an endorsement.

## What it cannot do

It cannot change the recommendation, certify anything, or run before the search.
It is a rendering layer over a decision that already exists, which is the only
kind of language model this project will accept.
