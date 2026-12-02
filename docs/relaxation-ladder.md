# Relaxation ladder: where PCMCI+ stops recovering the plant

The nominal gate trace is at ceiling: on seed 7, `T = 4000`, PCMCI+ scores
precision 1.000, recall 1.000 and directed SHD 0. That only shows the trace
matches the method's assumptions. This ladder measures the operating envelope
by degrading one property of the trace at a time and re-running the *existing*
`core.discover.run` and `core.discover.score`.

Run: 2026-12-02, branch `master`, `T = 4000`, seeds 1-20, 12 workers, 128.5 s
wall. Raw per-seed results and the calibrated rung-5 scales are in
`docs/relaxation-ladder.json`. The plant equations are a copy inside
`scripts/relaxation_ladder.py`; `tests/test_relaxation_ladder.py` checks that
copy bit-for-bit against `sim.plant.simulate` with every knob nominal.

## How to read the tables

`pass` counts seeds whose precision **and** recall are both at least 0.80. The
envelope statements use the **median** across 20 seeds, because one atypical
seed should not define a threshold; the pass count is shown beside every
median so a threshold that only half the seeds meet is not mistaken for a
robust one.

`SHD` is directed SHD; `SHD_all` also charges for skeleton and indeterminate
claims. `rev` counts directed claims that reverse a true edge at the same lag,
the specific failure the phi cap was justified by.

## Full ladder

### Rung 0: nominal

| case | n | P mean | P med | P min | R mean | R med | R min | SHD | SHD_all | rev | pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nominal | 1 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.00 | 2.00 | 0 | 1/1 |

Seed 7 is exact on directed edges. `SHD_all = 2` is the two unresolved
contemporaneous pairs (`vibration ↔ risk_index`, `compressor_duty ↔
filter_clog`), not a directed error.

### Rung 1: lag-0 edges

| case | n | P mean | P med | P min | R mean | R med | R min | SHD | SHD_all | rev | pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| one lag-0 edge | 20 | 0.880 | 0.889 | 0.737 | 0.975 | 1.000 | 0.875 | 2.65 | 5.10 | 1 | 15/20 |
| all lag-0 edges | 20 | 0.843 | 0.866 | 0.667 | 0.800 | 0.781 | 0.688 | 5.65 | 7.05 | 0 | 10/20 |

Naming a lag-0 edge does not collapse recovery. With one contemporaneous edge,
directed recall is 0.975 and the median gate holds (P 0.889 / R 1.000, 15/20).
With **every** observable edge contemporaneous it is still 0.800 mean directed
recall, but the median recall is 0.781, just below the 0.80 gate (P 0.843,
10/20). PCMCI+ orients most of them using the constraints from the rest of the
graph. The blanket v3 statement that a contemporaneous
link has no direction to recover is too strong for this trace; the defensible
version is that an *isolated* contemporaneous link has no direction without
extra assumptions. The cost is real but is in SHD, not recall: directed SHD
rises from 2.65 to 5.65 and `SHD_all` from 5.10 to 7.05.

### Rung 2: exogenous AR(1) persistence

| case | n | P mean | P med | P min | R mean | R med | R min | SHD | SHD_all | rev | pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| phi=0.00 | 20 | 0.823 | 0.817 | 0.714 | 0.947 | 0.938 | 0.875 | 4.20 | 6.90 | 1 | 11/20 |
| phi=0.50 | 20 | 0.856 | 0.882 | 0.714 | 0.963 | 0.938 | 0.938 | 3.35 | 5.80 | 1 | 14/20 |
| phi=0.85 | 20 | 0.895 | 0.889 | 0.750 | 0.981 | 1.000 | 0.938 | 2.30 | 4.80 | 0 | 15/20 |
| phi=0.95 | 20 | 0.914 | 0.915 | 0.750 | 0.988 | 1.000 | 0.938 | 1.80 | 4.25 | 2 | 18/20 |
| phi=0.98 | 20 | 0.883 | 0.842 | 0.762 | 0.984 | 1.000 | 0.938 | 2.45 | 4.85 | 0 | 17/20 |

Precision is not monotone in phi. White drivers (phi = 0.00) are the worst
case here (P 0.823); precision peaks at phi = 0.95 (0.914) and falls only to
0.883 at phi = 0.98. There are **no reverse-edge claims at phi = 0.98** across
20 seeds, and the median precision/recall are 0.842/1.000 with 17/20 seeds
passing. The 0.85 cap is a conservative design choice, not a cliff measured by
this rung.

### Rung 2b: which channel carries the memory?

| case | n | P mean | P med | P min | R mean | R med | R min | SHD | SHD_all | rev | pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| maint_phi=0.98 | 20 | 0.748 | 0.762 | 0.625 | 0.981 | 1.000 | 0.938 | 5.80 | 7.75 | 0 | 7/20 |
| exo+maint phi=0.98 | 20 | 0.758 | 0.762 | 0.640 | 0.984 | 1.000 | 0.938 | 5.40 | 7.60 | 0 | 6/20 |

The memory that hurts is the **hidden latent**, not the exogenous drivers.
`maint_phi = 0.98` alone drops median precision to 0.762 and passes only 7/20;
`exo_phi = 0.98` alone is 0.842 with 17/20. This is the measured support for
keeping `MAINT_AR` white (phi = 0), independent of the exogenous cap.

### Rung 3: `sigmoid(risk_index)` fed to discovery

| case | n | P mean | P med | P min | R mean | R med | R min | SHD | SHD_all | rev | pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| sigmoid(risk_index) | 20 | 0.814 | 0.821 | 0.682 | 0.981 | 1.000 | 0.938 | 4.05 | 6.45 | 0 | 12/20 |

Compared with the 20 nominal seeds (mean P 0.895, median 0.889, mean R 0.981,
SHD 2.30, 15/20 pass): the sigmoid channel costs **0.081 mean precision**
(median 0.889 -> 0.821) and **+1.75 SHD**, but leaves recall unchanged and
still passes the 0.80 median gate. It degrades gracefully rather than
collapsing. The linear `risk_index` channel is therefore a **precision
choice**, not a prerequisite for recovering the graph.

### Rung 4: Student-t innovations at matched variance

| case | n | P mean | P med | P min | R mean | R med | R min | SHD | SHD_all | rev | pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nu=5 | 20 | 0.864 | 0.865 | 0.714 | 0.988 | 1.000 | 0.938 | 2.85 | 5.70 | 0 | 15/20 |
| nu=3 | 20 | 0.850 | 0.842 | 0.696 | 0.994 | 1.000 | 0.938 | 3.05 | 5.70 | 1 | 16/20 |

The quick run's non-monotone result (nu=5 precision 0.667 vs nu=3 0.842) does
not reproduce. Over 20 seeds the two tails are statistically indistinguishable:
nu=5 is 0.014 better in mean precision, nu=3 passes one more seed, recall is
1.000 for both. The single-seed collapse was seed noise, not a tail penalty.

### Rung 5: every true edge attenuated to a target partial correlation

Each edge's scale is calibrated on a held-out 20,000-row trace. The scale
blends the edge's contribution towards its nominal value, so the child keeps
its operating point; a raw coefficient multiplier also shrinks the mean, which
drove `compressor_duty` into its clamp and made one edge unattenuable. At
scale 0 the edge contributes a constant at the nominal operating point.

| target | achieved abs(r) min/med/max | P mean | P med | R mean | R med | SHD | rev | pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.30 | 0.180 / 0.297 / 0.313 | 0.849 | 0.842 | 0.997 | 1.000 | 2.95 | 5 | 18/20 |
| 0.20 | 0.180 / 0.197 / 0.214 | 0.848 | 0.842 | 0.991 | 1.000 | 3.05 | 5 | 18/20 |
| 0.15 | 0.130 / 0.147 / 0.163 | 0.837 | 0.838 | 0.978 | 1.000 | 3.50 | 5 | 15/20 |
| 0.10 | 0.081 / 0.098 / 0.111 | 0.798 | 0.806 | 0.900 | 0.875 | 5.35 | 5 | 10/20 |
| 0.05 | 0.006 / 0.046 / 0.058 | 0.629 | 0.594 | 0.484 | 0.500 | 13.10 | 6 | 0/20 |

The minimum at 0.30 and 0.20 is 0.180, not the target: the weakest nominal edge
(`pump_rpm -> vibration`, |r| = 0.180) is already below the target and is left
alone by design. Every other edge is calibrated to the target.

By median, precision and recall hold down to **|r| = 0.10** (0.806 / 0.875), but
only 10/20 seeds pass there. The robust levels are |r| >= 0.15 for 75% of seeds
(15/20) and |r| >= 0.20 for 90% (18/20). At |r| = 0.05 recall collapses to
0.484. Attenuation also creates a handful of reverse claims (5-6 across 20 seeds
at every level), so SHD is not zero even where precision and recall pass.

### Rung 6: sample size

| case | n | P mean | P med | P min | R mean | R med | R min | SHD | SHD_all | rev | pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| T=500 | 20 | 0.832 | 0.821 | 0.650 | 0.941 | 0.938 | 0.812 | 4.15 | 6.05 | 1 | 11/20 |
| T=1000 | 20 | 0.868 | 0.882 | 0.714 | 0.953 | 0.938 | 0.875 | 3.15 | 5.40 | 0 | 17/20 |
| T=2000 | 20 | 0.877 | 0.886 | 0.696 | 0.966 | 0.938 | 0.938 | 2.85 | 5.55 | 2 | 16/20 |
| T=4000 | 20 | 0.895 | 0.889 | 0.750 | 0.981 | 1.000 | 0.938 | 2.30 | 4.80 | 0 | 15/20 |

Precision and SHD improve monotonically with T (mean P 0.832 -> 0.895, SHD
4.15 -> 2.30). The median gate is already met at T = 500, but only 11/20 seeds
pass there; the pass rate peaks at T = 1000 (17/20, 85%). If the requirement is
"80% of seeds pass", the envelope is **T >= 1000**, not T = 500.

### Rung 7: 20 nominal seeds

| case | n | P mean | P med | P min | R mean | R med | R min | SHD | SHD_all | rev | pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nominal | 20 | 0.895 | 0.889 | 0.750 | 0.981 | 1.000 | 0.938 | 2.30 | 4.80 | 0 | 15/20 |

The nominal trace is strong but not uniformly at ceiling: median precision
0.889, median recall 1.000, mean SHD 2.30, 15/20 seeds pass both gates, and only
7/20 are perfect. This is the honest distribution behind the single-seed
"1.000 / 1.000" headline.

## Operating envelope, one line per rung

- **Rung 0/7 (nominal):** seed 7 is exact (P/R 1.000, SHD 0); over 20 seeds the median is P 0.889 / R 1.000, with 15/20 passing and 7/20 perfect.
- **Rung 1 (lag-0):** one lag-0 edge holds by median (P 0.889 / R 1.000, 15/20); all-lag-0 is just below the median recall gate (median R 0.781, mean R 0.800, P 0.843, 10/20). The old "lag-0 cannot be oriented" claim is too strong: directed recall is 0.800 even with every observable edge contemporaneous.
- **Rung 2 (exogenous phi):** P/R hold through **phi = 0.98** (median P 0.842 / R 1.000, 0 reverse claims, 17/20 pass), but mean SHD <= 2 only through **phi = 0.95** (1.80; 2.45 at 0.98). The 0.85 cap is conservative either way.
- **Rung 2b (latent phi):** fails at `maint_phi = 0.98` (median P 0.762, 7/20 pass) while `exo_phi = 0.98` alone passes; keep the latent white.
- **Rung 3 (sigmoid channel):** holds at median P 0.821 / R 1.000 (12/20 pass), at a cost of 0.081 mean precision and +1.75 SHD; not a collapse, not free.
- **Rung 4 (Student-t tails):** nu = 5 holds at median P 0.865 / R 1.000 and nu = 3 at 0.842 / 1.000; no non-monotone tail penalty.
- **Rung 5 (effect):** holds by median down to **|r| = 0.10** (P 0.806 / R 0.875, 10/20 pass); robust at |r| >= 0.15 for 75% of seeds and |r| >= 0.20 for 90%.
- **Rung 6 (sample size):** holds by median at **T >= 500** (P 0.821 / R 0.938), but 80% of seeds need **T >= 1000** (17/20).

## Which stated justifications turned out to be false

### 1. "phi = 0.98 produced spurious reverse edges" — false for v4 at nominal T

This was the explicit justification for the 0.85 cap. Over 20 seeds at
`T = 4000`, phi = 0.98 produced **zero** reverse-edge claims (the 0.95 level
produced 2). Median precision/recall were 0.842/1.000 and 17/20 seeds passed.
Precision at 0.98 (mean 0.883) is below phi = 0.95 (0.914) but above phi = 0.00
(0.823). The v3 failure was measured on a different plant: contemporaneous
edges plus the sigmoid outcome. The cap may still be a reasonable safety
margin, but the reverse-edge justification does not survive this trace.

### 2. "The sigmoid outcome is unrecoverable" — false, but the linear channel is not free

`sigmoid(risk_index)` keeps recall at 1.000 and median precision at 0.821, so
the graph is still recoverable; this is not a collapse. But it costs 0.081 mean
precision and 1.75 SHD, and three fewer seeds pass. The linear channel is a
**precision choice**, not a necessity for identifiability. Calling it a mere
convenience overstates the gain; calling it required overstates the failure.

### 3. "Student-t nu = 5 is worse than nu = 3" — seed noise

The quick run's 0.667 vs 0.842 did not reproduce. Over 20 seeds, nu = 5 is
0.864 mean / 0.865 median precision and nu = 3 is 0.850 / 0.842; recall is
1.000 for both, and pass counts are 15/20 vs 16/20. There is no measured
non-monotone tail penalty at these values.

### 4. "A lag-0 edge has no direction to recover" — too strong as stated

Rung 1 recovers the direction of 80% of all-lag-0 edges. The accurate claim is
that an isolated contemporaneous link is not orientable without assumptions;
on this densely connected plant, the rest of the graph supplies enough
constraints for PCMCI+ to orient most of them. The earlier blanket statement
should be narrowed rather than repeated.

### 5. "The latent confounder must be white" — confirmed

Rung 2b is the one design justification the ladder strengthens: memory in
`maint_age` (phi = 0.98) drops median precision to 0.762 and passes only 7/20,
while the same phi in the exogenous drivers passes 17/20. `MAINT_AR = 0` is
supported by the measurement, not just by the argument about a directed lagged
proxy.

## Caveats

- Twenty seeds put a wide error bar on every median. The pass counts are part
  of the result, not a footnote; a median that passes while only half the seeds
  pass is not a robust envelope.
- Rung 5 calibrates one scale set per target on a synthetic 20,000-row trace
  and evaluates on 20 fresh seeds. The attenuation is linear for additive
  edges and factor-wise for `coolant_flow`; it preserves nominal operating
  points but cannot make a clamped channel attenuable.
- The degenerate-edge guard reports |r| = 0 when a scaled edge leaves a
  constant child or a constant parent. It is a measurement convention for an
  undefined partial correlation, not evidence that the edge is absent.
- `precision_skeleton` now returns 1.0 when there are no skeleton claims
  (`core/discover.py`, `test_precision_skeleton_is_perfect_when_nothing_is_claimed`).
  An empty claim set is perfect precision; 0.0 read as a failure beside the
  directed score.
- The discovery gate was **not** widened in response to any rung.
- `README.md` now carries the nominal distribution in "The proof", with a
  condensed version of the sentence below. `SPEC.md` was not edited.

## Candidate sentences for README/SPEC

**README:** "Across 20 seeds at T = 4000, median precision and recall stay at
or above 0.80 at phi = 0.98 (0.842/1.000, zero reverse edges), at T = 500
(0.821/0.938), and down to a true edge's |partial correlation| of 0.10
(0.806/0.875), though only 10/20 seeds pass at that last level."

**SPEC:** "The phi <= 0.85 cap is retained as a conservative choice, not a
measured requirement: at nominal T, phi = 0.98 produced zero reverse edges over
20 seeds (median precision 0.842, recall 1.000), falsifying the earlier
reverse-edge justification."

## Reproduce

```powershell
.\.venv\Scripts\python.exe scripts\relaxation_ladder.py --jobs 12 `
    --json docs\relaxation-ladder.json
```
