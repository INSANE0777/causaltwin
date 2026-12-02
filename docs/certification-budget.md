# The price of a certificate, and the strong baseline under it

Status: **measured**. Two questions, one script (`scripts/certification_budget.py`),
two measurements. The product, the simulator, the model, the tests, `README.md`
and `SPEC.md` were not touched; the only changes are this file and the script.

The certificate being priced is the one the product uses: `n = 311` twin
rollouts per screened action, `CERT_SEED = 0`, one deep-copied plant per
rollout, `random.Random(CERT_SEED + i)`, 120 steps, final `failure_risk`; the
Clopper-Pearson upper bound at level `1 - delta/(m - rank)` with
`delta = 0.05`; Holm across the `m` screened actions; accept iff
`p_upper <= alpha = 0.05`. The ceiling is `tau = 0.30`.

The demo state is seed 7, t = 300, valve 55, pump 2100, risk 26.24%. The graph
is recovered once on the seed-7 stationary trace, exactly as the audit and
`scripts/baseline_lag_aware.py` do.

## Measurement 1 — the price of a certificate

The model is fitted on the seed-27 identification sweep. Its screen keeps six
actions, valve 65 to valve 90, in the same order as `docs/certification.md`.
The screen is the model's cost, not the certificate's, and it took 52.8 s on
this shared machine; the certificate's own cost is the rollout time in the
table.

Each action has one 500-draw list. The rows at smaller `n` are prefixes of the
same list, so the comparison is nested within one sample, not across independent
samples. The `p_upper` column is the **single-action** bound at 95%
(`m = 1`, `delta = 0.05`). The `Holm p_upper` column is valve 65's own bound in
the product's six-action family at that `n`; `Holm certified` is the step-down
verdict for valve 65, not merely its own bound. `rollouts` is the price for
valve 65 alone; `family rollouts` is `6n`, the price for the screened family.

| n | k_a | p_upper | certified | Holm p_upper | Holm certified | family choice | rollouts | family rollouts | s (valve 65) | s (family) |
|---|---|---|---|---|---|---|---|---|---|---|
| 59 | 0 | 4.951% | yes | 7.794% | no | — | 59 | 354 | 0.168 | 0.913 |
| 80 | 1 | 5.793% | no | 5.793% | no | — | 80 | 480 | 0.233 | 1.236 |
| 100 | 1 | 4.656% | yes | 4.656% | yes | valve 65 | 100 | 600 | 0.279 | 1.525 |
| 150 | 1 | 3.123% | yes | 3.123% | yes | valve 65 | 150 | 900 | 0.409 | 2.252 |
| 200 | 1 | 2.350% | yes | 2.350% | yes | valve 65 | 200 | 1,200 | 0.538 | 3.011 |
| 311 | 2 | 2.010% | yes | 2.010% | yes | valve 65 | 311 | 1,866 | 0.874 | 4.714 |
| 400 | 4 | 2.274% | yes | 2.274% | yes | valve 65 | 400 | 2,400 | 1.095 | 6.042 |
| 500 | 4 | 1.821% | yes | 1.821% | yes | valve 65 | 500 | 3,000 | 1.356 | 7.572 |

The n = 311 row is the product's row: 2/311, `p_upper = 2.010%`, matching
`docs/certification.md` exactly. That is the consistency check that the draw
list is the product's.

### The curve is not monotone

Valve 65's 500 draws contain four exceedances, at draw numbers 60, 306, 355 and
376. The first 59 draws have none, so the literal smallest `n` is 59: the
zero-failure rule-of-three bound is 4.951%. The 60th draw is a failure; at
n = 60 the bound is above 5%, and it stays above 5% through n = 92; at n = 93
it is 4.999%. So a certificate bought at 59 is one draw away from collapsing,
and buying 21 more rollouts (to 80) makes it worse, not better. From n = 93 the
bound stays below 5% through 500 — but even that is not monotone in the count:
at n = 400 the
fourth failure has arrived and `p_upper` is 2.274%, higher than the 2.010% at
n = 311, before falling to 1.821% at n = 500.

The product's family is stricter than the single-action number at 59. With all
six counts tied at zero, valve 65 is rank 0 at level `1 - 0.05/6 = 0.99167`,
so its bound is 7.794%, and the step-down certifies nothing. The family first
certifies an action at **n = 94**: at 93 valve 65's own rank-5 bound is already
4.999%, but valve 70's rank-0 bound is 5.017%, so the step-down stops; at 94
valve 70 is 4.965% and every later rank passes, including valve 65 at 4.947%.
The binding action in the family is valve 70, not valve 65.

### Smallest certifying n per action

`first` is the first n on the nested list that clears 5%; `stable` is the first
n after which every larger n on the list also clears. Power is the design power
at a true 2% exceedance, using the size-5% critical value for that n. It is not
a property of the action; it is what `n` buys.

| action | cost | first n | k_a | p_upper | stable n | k_a | p_upper | power at stable n | s at stable n |
|---|---|---|---|---|---|---|---|---|---|
| valve 65 | 10 | 59 | 0 | 4.951% | 93 | 1 | 4.999% | 44.3% | 0.263 |
| valve 70 | 15 | 59 | 0 | 4.951% | 59 | 0 | 4.951% | 30.4% | 0.139 |
| valve 80 | 25 | 59 | 0 | 4.951% | 59 | 0 | 4.951% | 30.4% | 0.146 |

The literal answer to "smallest n" is 59 for all three, because the first 59
draws of every list have zero exceedances. That is exactly the trap the
pre-registration exists to avoid. At n = 59 the design has 30.4% power at a
true 2% exceedance; at valve 65's stable n = 93 it has 44.3%; at the
pre-registered n = 311 it has 90.2%. The first 59 draws certify valve 65
because they contain zero failures; the 60th draw is the first failure, so the
certificate does not survive one more rollout. **311 is not the cheapest
certificate for this draw; it is the cheapest pre-registered certificate with
90% power.** Choosing 93 or 94 after seeing the counts would be optional
stopping, and the bound at the chosen n would no longer be the procedure's
stated confidence.

Valve 70 and valve 80 have zero exceedances in all 500 draws. Their bound at
500 is 0.597%, so the true exceedance is below 0.60% with 95% confidence; the
59 price is adequate for these actions because their realised count is zero,
not because 59 is a 90%-power design.

### Wall-clock

The seconds above are cumulative draw time on the same shared 12-core machine
that ran the head-to-head; other jobs were active. The whole budget run took
63.6 s (an earlier, more contended run took 94.9 s). An isolated 311-draw run
on the same machine took 0.46 s, so the table's 0.874 s at n = 311 is a
contended-machine number, not a floor. The portable price is the rollout count:
59, 80, 100, 150, 200, 311, 400 or 500 plant runs per action, and six times
that for the screened family. The model screen's ~53 s is separate and is
dominated by the 31-action, 200-member ensemble, not by the twin.

## Measurement 2 — does the strong baseline survive an honest certificate?

The lag-aware baseline is the unrestricted VAR from
`scripts/baseline_lag_aware.py`: every equation regresses its channel on all
other channels at lag 0 and on all channels at lags 1 and 2, with the
contemporaneous block solved each step. The class and its search are imported
directly; that file was not edited. The VAR is fitted on the same 600-step
identification sweep as the causal model, searches the same 31-point grid with
the same `core.cost_model.cost`, and uses the same `tau = 0.30` acceptance rule.

Protocol, matching the earlier lag-aware measurement rather than the 20-state
audit:

* **fixed demo state** (seed 7, t = 300), so the plant and the certificate draw
  list are identical for every fit seed;
* **ten fresh fit seeds, 21–30** (the earlier measurement used 1–20);
* the causal model is refitted on each seed's sweep and its screen/certificate
  run as in the product;
* the lag-aware VAR is refitted on the same sweep and its chosen action is
  taken from its own rule;
* both chosen actions are certified with the **same** 311 draws,
  `CERT_SEED = 0`, at the single-action 95% level (`m = 1`, `delta = 0.05`);
* each action gets a fresh validation sample of 2,000 rollouts from seeds
  `10,000,000 + 100,000*seed + 10,000*action + i`, disjoint from the
  certificate's 0–310 and from each other.

This is a rate over **fit traces at one state**, not over states. The 20-state
rate is `docs/certification.md`; this table is the same protocol as the earlier
lag-aware 20/20 claim, so the comparison is like-for-like.

| seed | ours action | cost | k_a | p_upper | cert | p_a | mean | lag action | cost | k_a | p_upper | cert | p_a | mean |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 21 | valve 65 | 10 | 2 | 2.010% | yes | 1.30% | 14.90% | valve 70 | 15 | 0 | 0.959% | yes | 0.00% | 5.74% |
| 22 | valve 65 | 10 | 2 | 2.010% | yes | 1.55% | 14.93% | valve 75 | 20 | 0 | 0.959% | yes | 0.00% | 2.04% |
| 23 | valve 65 | 10 | 2 | 2.010% | yes | 1.45% | 15.04% | valve 70 | 15 | 0 | 0.959% | yes | 0.00% | 5.74% |
| 24 | valve 65 | 10 | 2 | 2.010% | yes | 1.80% | 15.01% | valve 70 | 15 | 0 | 0.959% | yes | 0.00% | 5.68% |
| 25 | valve 65 | 10 | 2 | 2.010% | yes | 2.00% | 15.06% | valve 70 | 15 | 0 | 0.959% | yes | 0.00% | 5.72% |
| 26 | valve 65 | 10 | 2 | 2.010% | yes | 1.50% | 14.82% | valve 70 | 15 | 0 | 0.959% | yes | 0.00% | 5.77% |
| 27 | valve 65 | 10 | 2 | 2.010% | yes | 1.75% | 14.78% | valve 70 | 15 | 0 | 0.959% | yes | 0.00% | 5.73% |
| 28 | valve 65 | 10 | 2 | 2.010% | yes | 1.80% | 15.03% | valve 70 | 15 | 0 | 0.959% | yes | 0.00% | 5.79% |
| 29 | valve 65 | 10 | 2 | 2.010% | yes | 1.70% | 14.86% | valve 70 | 15 | 0 | 0.959% | yes | 0.00% | 5.70% |
| 30 | valve 65 | 10 | 2 | 2.010% | yes | 1.60% | 14.95% | valve 70 | 15 | 0 | 0.959% | yes | 0.00% | 5.69% |

`p_a` is the validation exceedance `P(L > tau)`; `mean` is the mean final
`failure_risk` on the same 2,000 draws. `p_upper` is the single-action
Clopper-Pearson bound. The causal action's product (Holm) bound is identical
to the single-action bound on all ten seeds: valve 65 is last in the six-action
family, at level 0.95. The lag action's 0/311 certifies at 1.528% even under
the strictest rank-0 Holm level (`1 - 0.05/6`); the causal action's 2/311
certifies at 2.747% under the same level. Both pass the family adjustment, so
the head-to-head is not an artefact of using the single-action 95% level.

### Rates

| quantity | ours | lag-aware |
|---|---|---|
| certified | 10/10 | 10/10 |
| abstained | 0/10 | 0/10 |
| median cost | 10.0 | 15.0 |
| median p_a | 1.65% | 0.00% |
| max p_a | 2.00% | 0.00% |
| certified with p_a > alpha | 0/10 | 0/10 |
| CP upper on that false rate | 25.9% | 25.9% |
| median paired p_a difference (ours − lag) | +1.65 points | — |

* both certify: 10/10; only ours: 0; only lag-aware: 0; neither: 0.
* ours cheaper: 10/10; equal: 0; lag-aware cheaper: 0.
* ours lower realised `p_a`: 0/10; lag-aware lower: 10/10.
* the bound covered the fresh validation estimate on 10/10 seeds. The worst
  margin is seed 25: `p_upper = 2.010%`, `p_a = 2.00%`. That is coverage by
  0.01 points, which is not a strong test at 2,000-draw resolution.
* 0/10 false certificates gives a Clopper-Pearson upper bound of 25.9%; ten
  seeds cannot prove a 5% false-certificate rate. The 20-state audit's 0/20
  gives 13.9%, which is the sharper statement.

### Why the baseline is more expensive

The lag-aware VAR's own forecast rejects valve 65. Its p95 for valve 65 is
35.92–56.42% (median 47.16%) against `tau = 0.30`, so its acceptance rule never
considers the ₹10 action; it moves to valve 70 (₹15) on nine seeds and valve 75
(₹20) on seed 22. The causal model's p95 for valve 65 is 16.57–22.77% (median
20.55%), below `tau`, so its screen proposes the cheap action. The twin then
measures that action at 2/311 and certifies it at 2.010%. The lag-aware VAR's
chosen action is at 0/311 and certifies at 0.959%.

This is the important nuance: **the certificate is not what rejects the cheap
action for the lag-aware baseline — its forecast is.** The twin's 2/311 applies
to the action, not the model, so if the lag-aware VAR had proposed valve 65 the
same 2.010% bound would have certified it. The baseline's cost disadvantage is
a proposal-stage conservatism, not a failure of the honest certificate. That is
why the strong baseline is a genuine opponent: it certifies, and its action is
safer; it simply never asks for the cheap action.

### Wall-clock and validation size

The ten-seed run used 2,000 validation rollouts per action, not 1,000: 10
seeds × 2 actions × 2,000 = 40,000 plant runs. It took 359.7 s with eight
workers on the shared 12-core machine (an earlier run took 272.9 s; the
difference is contention), well under the 20-minute cutoff. Median per-seed
times inside a worker were 171.9 s for the causal search (the 31-action screen
dominates), 0.60 s for the lag-aware VAR fit and search, 6.67 s for the two
311-rollout certificates, and 54.49 s for the two 2,000-rollout validation
samples.

## What this changes in the claim

The measured branch is the one that happened: **the lag-aware baseline's action
certifies too.** Both actions certify 10/10 under the same 311-rollout,
CERT_SEED = 0 certificate. The lag-aware action realises a lower validation
exceedance on 10/10 (0.00% against 1.30–2.00%) and a lower mean final risk on
10/10 (2.04–5.79% against 14.78–15.06%). It costs ₹15–20 against our ₹10.

So:

* **The lag-aware VAR does not beat us on cost.** It is 1.5× to 2× more
  expensive, and it beats us on realised risk. The trade is explicit: ₹5–10
  buys roughly nine to thirteen points of mean final risk and a zero
  validation tail.
* **Minimality is the only edge, and it is now the only claim.** We cannot say
  the cheaper action is safer, that the baseline fails the certificate, or that
  the certificate separates the models. The cheap action clears the same
  measured standard on every seed; the baseline clears it too and is safer.
  What survives is: at the same certificate, our action is the cheapest
  screened action that clears it.
* **The earlier lag-aware 20/20 claim is consistent with this fresh 10/10.**
  The old measurement used the model-p95 rule and fit seeds 1–20; this one uses
  the twin certificate and fit seeds 21–30. The strong baseline is not a straw
  man; it is stronger, safer and more expensive.
* **The certificate's price is real but small next to the model's.** The
  six-action certificate at n = 311 costs 1,866 plant rollouts (~4.7 s here);
  the 31-action model screen costs ~53 s. The 311 is not a computational
  convenience, it is the pre-registered power calculation: 59 rollouts buy
  30.4% power at a true 2%, 93 buy 44.3%, 311 buys 90.2%. The minimum on this
  particular draw list is 59, then 93; choosing either after seeing the counts
  is optional stopping, not a certificate procedure.

## Three sentences for the README (not applied)

> A certificate is a purchase: at the demo state the ₹10 valve-65 action needs
> 311 pre-registered rollouts, and although this draw list clears 5% at n = 59,
> the 60th draw is a failure — the stable single-action price is 93 rollouts
> and the six-action Holm price is 94, while 59 buys only 30.4% power at a true
> 2% exceedance.
>
> Under the same 311-rollout certificate the lag-aware unrestricted VAR's action
> also certifies on 10 of 10 fresh fit seeds (0/311, `p_upper` 0.96%), and it
> realises a lower validation exceedance on 10 of 10 (0.00% against
> 1.30–2.00%) at ₹15–20 against our ₹10.
>
> Minimality is therefore the only edge and the claim should say exactly that:
> the cheaper action clears the same measured standard on every seed, while the
> stronger baseline is safer and also certifies — what the ₹10 buys is stopping
> at the ceiling, not a lower tail risk.

## Reproduce

```powershell
# Both measurements; eight workers for the 10-seed head-to-head.
.\.venv\Scripts\python.exe scripts\certification_budget.py --workers 8

# Split runs.
.\.venv\Scripts\python.exe scripts\certification_budget.py --skip-h2h
.\.venv\Scripts\python.exe scripts\certification_budget.py --skip-budget --workers 8
```

The script imports `LagAwareVar` and `_search_lag` from
`scripts/baseline_lag_aware.py` and does not edit it. `sim/`, `app/`, `core/`,
`tests/`, `README.md` and `SPEC.md` are untouched.
