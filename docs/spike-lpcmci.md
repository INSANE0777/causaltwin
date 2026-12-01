# Spike — LPCMCI feasibility

**Date:** 1 Dec 2026 · **Machine:** Windows, CPython 3.12.16, uv venv
**Script:** `scripts/spike_discover.py` (throwaway)

## Question

Does LPCMCI recover a 12-variable time series fast enough to sit inside the 30-second
pipeline budget? A reviewer predicted it would not.

## Measured

| T | vars | tau_max | PCMCI+ | LPCMCI | Verdict |
|---|---|---|---|---|---|
| 400 | 12 | 2 | 0.9 s | **2.3 s** | GO |
| 2000 | 12 | 3 | 2.2 s | **11.2 s** | GO |

Scaling is roughly linear in T, as expected: the number of conditional-independence tests is
fixed by variables × lags, and each test costs O(T).

## Decision

**GO on speed.** The reviewer's concern that LPCMCI "likely breaks the 30-second requirement"
is **rejected** — measured at 11.2 s for the exact configuration the plan specifies.

## Still open

**Recall is unmeasured.** This spike ran on the v1 plant, whose trace is non-stationary, has
constant actuators, and contains a true `vibration → failure_risk` edge. The recovery number
from this run would be meaningless.

Recall can only be measured after **Task 1** (plant v3) lands: stationary, `fault_rate=0`,
`drift=False`, `excite=True`.

## Secondary finding

tigramite's own documentation marks LPCMCI **EXPERIMENTAL**:

> "LPCMCI is an algorithm for causal discovery in large-scale time series that allows for
> latent confounders ... This method is still EXPERIMENTAL."

That is a real risk to the claim, and it belongs in the README's limitations section either
way. Mitigation if recall disappoints: FCI via `causal-learn`, reported honestly.

## Gate status

- Speed: **PASS** (11.2 s)
- Recall: **BLOCKED on Task 1**
