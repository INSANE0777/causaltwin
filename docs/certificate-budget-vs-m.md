# What a certificate costs when the screen proposes more actions

Status: **measured**, pure arithmetic on the shipped design
(`scripts/certificate_budget_vs_m.py`, `core.optimize.design_n`). No simulation,
no new statistics, no change to `ALPHA`, `DELTA`, `P_TARGET`, `POWER` or
`N_ROLLOUTS`. Nothing in `core/`, `sim/`, `app/`, `tests/`, `README.md`,
`SPEC.md` or `docs/certification-budget.md` was touched.

The question: `n = 311` is quoted as a fixed price, with no statement of what
happens if the search proposes more than six actions. For a family of `m`,
Holm certifies at level `1 - delta/(m - rank)`, so the strictest test is rank 0
at `delta/m`, and its design is
`design_n(alpha=0.05, delta=0.05/m, p_target=0.02, power=0.90)`. The family
costs `n_m * m` rollouts. That is the whole curve.

## The check fails: 311 is not the strict m = 6 design

The brief said the design at `m = 6` must return `n = 311, c = 9`. It does not:

| call | result |
|---|---|
| `design_n(0.05, 0.05, 0.02, 0.90)` | **311, 9** — the shipped design |
| `design_n(0.05, 0.05/6, 0.02, 0.90)` | **511, 14** — the strict m = 6 design |

Both are correct for their own delta. `N_ROLLOUTS = 311` was solved at
`delta = FWER`, which is the level of the **last** Holm rank
(`1 - 0.05/(6 - 5) = 0.95`), and `_holm` reuses the same `n` at every rank. The
rank-0 level for six actions is `1 - 0.05/6 = 0.99167`, and its design is
`511`: at `n = 311` the largest count that clears 5% at that level is 6, and
`P(Bin(311, 0.02) <= 6) = 0.571`, not 0.90.

This is not a validity failure. The bound `_holm` computes at rank 0 is a valid
99.17% one-sided bound, and FWER is still controlled by construction. What is
overstated is the **power** of the pre-registered design at rank 0: 311 buys
90.2% power only at the loosest rank, which is the rank that decides last.
Nothing was adjusted to hide this; the strict curve below re-solves `n` at
`delta/m` as specified, and the shipped fixed-`n` rule is priced separately.

## The curve

`n_m` is the exact one-sided binomial design at the rank-0 level `1 - 0.05/m`;
`c_m` is its critical count; `total` is `n_m * m`; `power` is
`P(Bin(n_m, 0.02) <= c_m)` and `size` is `P(Bin(n_m, 0.05) <= c_m)`. Ranks 0,
1 and `m-1` show the Holm level of the same family. `m = 6` is the product,
`m = 31` is the full one-window grid.

| m | n_m | c_m | total rollouts | power | size | Holm rank 0 | rank 1 | rank m-1 |
|---|---|---|---|---|---|---|---|---|
| 1 | 311 | 9 | 311 | 90.22% | 4.9650% | 0.950000 | — | 0.950000 |
| 2 | 390 | 11 | 780 | 90.41% | 2.4540% | 0.975000 | 0.950000 | 0.950000 |
| 4 | 469 | 13 | 1,876 | 90.75% | 1.2300% | 0.987500 | 0.983333 | 0.950000 |
| **6** | **511** | **14** | **3,066** | **90.67%** | **0.8206%** | **0.991667** | **0.990000** | **0.950000** |
| 8 | 548 | 15 | 4,384 | 91.17% | 0.6230% | 0.993750 | 0.992857 | 0.950000 |
| 12 | 591 | 16 | 7,092 | 91.03% | 0.4070% | 0.995833 | 0.995455 | 0.950000 |
| 16 | 628 | 17 | 10,048 | 91.51% | 0.3100% | 0.996875 | 0.996667 | 0.950000 |
| 24 | 670 | 18 | 16,080 | 91.52% | 0.2080% | 0.997917 | 0.997826 | 0.950000 |
| 30 | 679 | 18 | 20,370 | 90.67% | 0.1650% | 0.998333 | 0.998276 | 0.950000 |
| **31** | **680** | **18** | **21,080** | **90.57%** | **0.1610%** | **0.998387** | **0.998333** | **0.950000** |
| 50 | 726 | 19 | 36,300 | 90.25% | 0.0980% | 0.999000 | 0.998980 | 0.950000 |

Every row holds its own size (`size <= 0.05/m`) and its own power
(`power >= 0.90`); the script asserts both. Power is marginal by construction,
not by a grid artefact: `design_n` searches integer `n`, so the realised power
lands just above 0.90 and jumps in steps (90.22% at `m = 1`, 90.25% at
`m = 50`). The extra 0.2 points at `m = 1` are the smallest headroom on the
curve. No `m` on the curve or below is infeasible inside `max_n = 2000`; the
largest, `m = 247`, needs `n = 894`.

The last-rank column is always `0.95`, and that is exactly the level the
shipped 311 was designed for. The strict curve is the price of extending that
90% power to the rank that decides.

### What the fixed n = 311 actually buys

The shipped rule keeps `n = 311` for every action. At rank 0 the level tightens
with `m`, so the largest certifiable count falls and the power with it:

| m | n | max k at rank 0 | rank-0 power | total rollouts |
|---|---|---|---|---|
| 1 | 311 | 9 | 90.2% | 311 |
| 2 | 311 | 7 | 71.4% | 622 |
| 4 | 311 | 7 | 71.4% | 1,244 |
| **6** | **311** | **6** | **57.1%** | **1,866** |
| 8 | 311 | 6 | 57.1% | 2,488 |
| 12 | 311 | 5 | 40.9% | 3,732 |
| 16 | 311 | 5 | 40.9% | 4,976 |
| 24 | 311 | 5 | 40.9% | 7,464 |
| 30 | 311 | 5 | 40.9% | 9,330 |
| **31** | **311** | **5** | **40.9%** | **9,641** |
| 50 | 311 | 4 | 25.4% | 15,550 |

This is the honest reading of the product's own `m = 6` row: the family price
is `311 x 6 = 1,866` rollouts, and the first action tested has to come in at
`k_a <= 6` of 311 to clear 5% at level `0.99167`. At a true 2% exceedance that
happens 57.1% of the time. The `docs/certification-budget.md` measurement
passes because its counts are `0` or `2`, far inside the `k <= 6` line; the
pre-registration's 90.2% power is not what a rank-0 action with a true 2% rate
gets.

## The exponent is 1.215, not 1 and not 2

Least squares on `log(total)` against `log(m)` over the ten requested points
(`m = 1..50`) gives

    total ~ 336 * m^1.215,   R^2 = 0.9991

so the cost is superlinear and below quadratic. The local slope between
`m = 30` and `m = 50` is 1.13, so 1.215 is a chord across the range, not an
asymptote. From 6 to 31 actions the total grows 6.88x against 5.17x for a
purely linear rule, and the price per action rises from 511 to 680.

The shape has a reason. The rank-0 size budget is `0.05/m`, so its normal
quantile grows like `sqrt(log m)`, and the design is roughly
`n ~ (a + b sqrt(log m))^2`; multiplied by `m`, that is superlinear but
flattening in log-log. The shipped fixed-`n` rule, by contrast, is exactly
`m^1` by construction — which is why it is cheap and why its rank-0 power
falls.

## The product's point and m = 31

At `m = 6` the certificate costs **1,866** rollouts as shipped (`311 x 6`)
against **3,066** at the strict level (`511 x 6`), a factor of 1.64. The product
pays the first price today.

At `m = 31` — every candidate in the one-window grid, no screen at all — the
strict certificate costs **680 x 31 = 21,080** rollouts, 11.3x the product's
1,866 and 6.9x its own strict six-action price. The other option, keeping 311
per action, costs **9,641** rollouts and leaves rank-0 power at **40.9%**: an
action with a true 2% rate would be certified less than half the time.

So the six-candidate screen is **load-bearing for the budget, not a
convenience**. `SCREEN_K = 6` is what keeps the certificate at 1,866 rollouts
and the rank-0 test at 57% rather than 41%. Removing the screen multiplies the
bill by 11 (to keep 90% power) or cuts the decision's power by a third (to keep
the bill).

## Does a wider search buy anything?

For the six actions the screen already proposes, no: the certificate is a
statement about a fixed set of actions, and adding actions cannot add evidence
about any of them. What widening does is change the family the step-down
corrects over, and the correction is charged at the *first* rank, where the
decision is made. The cheapest action is ranked first; at `m = 6` it may carry
`k_a = 6` and certify, at `m = 31` the same count fails because rank 0 allows
only `k <= 5`. Widening can therefore **lose** a certificate the product
already had, while costing more.

It buys coverage of actions the screen currently drops, and that coverage is
paid for in full: the one-window grid (31) at 90% rank-0 power is 21,080
rollouts, and the natural next step, the `k = 2` grid of 19 x 13 = 247 pairs,
is **894 x 247 = 220,818** rollouts — 72x the current strict six-action price,
or 76,817 at 311 each with 13.0% rank-0 power. None of those is a certificate
anyone would buy for a proposal stage that is allowed to be wrong.

The defensible design is the one shipped: keep the proposal set small, spend
the certificate on the few actions the model believes, and widen the *screen*
only if a measured power loss is acceptable — which is a change to
`SCREEN_K`, `ALPHA` or `DELTA`, i.e. a separate pre-registration decision, not
a free search.

## One paragraph for the README (not applied)

> A certificate's price grows superlinearly with the number of screened
> actions: re-solving the exact design at the strictest Holm level costs 511
> rollouts per action for the product's six-candidate screen (3,066 total), 680
> for the full 31-action one-window grid (21,080 total), and 894 for the
> 247-action `k = 2` grid (220,818 total), a fitted exponent of 1.22 on total
> rollouts (`R^2 = 0.999`). The shipped 311 is the design at the loosest rank
> (`1 - delta`), not the strictest (`1 - delta/m`), so the six-action family
> costs 1,866 rollouts and certifies rank 0 at level 0.99167, where a true 2%
> action is caught 57% of the time rather than 90%. Widening the screen is
> therefore not free coverage: keeping 90% power on 31 actions costs 21,080
> rollouts, and keeping 311 per action drops rank-0 power to 41%.

## Reproduce

```powershell
.\.venv\Scripts\python.exe scripts\certificate_budget_vs_m.py
```

Writes `docs/certificate-budget-vs-m.json` and
`docs/certificate-budget-vs-m.svg` and prints the table above. The script
imports `design_n`, `_binom_cdf` and `cp_upper` from `core.optimize` and
changes none of them. An `m` that cannot be designed inside `max_n = 2000`
is emitted as `"feasible": false`; the cap is never raised.
