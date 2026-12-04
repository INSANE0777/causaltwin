# BH on the relaxation ladder: does FDR control cost recall?

Status: **measured**, 2026-12-05, base revision `2d6ca2a`. Companion to
`docs/relaxation-ladder.md`. That ladder showed the operating envelope of
shipped PCMCI+; this one asks whether the false-discovery gate from
`docs/discovery-fdr.md` may become the default. The gate is post-hoc: BH only
removes claims, and recall is the half of the score that is already fragile at
the weak end. So the question is not whether BH raises precision -- it does --
but what it deletes to get there.

Raw results: `docs/relaxation-ladder-bh.json`. Script:
`scripts/relaxation_ladder.py --fdr none | --fdr bh`.

## Setup

Both arms run the **whole existing ladder**, unchanged rungs and gate, twice:
`--fdr none` (arm A, shipped) and `--fdr bh` (arm B, `fdr_method='fdr_bh'`,
q = 0.05, not tuned). Same 20 seeds (1-20), same T = 4000 except the T rung,
same 8 workers, run back to back on the same machine. The script records the
seed in every result row, and the paired table zips A and B by seed.

The rungs that stress recall, as requested:

- nominal: rung 7, the 20-seed nominal distribution (rung 0 is the single
  seed-7 trace and is not used for the paired test)
- effect attenuation at |r| = 0.20, 0.15, 0.10 (rung 5, scales calibrated on
  the same held-out 20k-row trace as before; FDR does not touch calibration)
- Student-t innovations, nu = 3 (rung 4)
- T = 500 (rung 6)
- latent `maint_phi = 0.98` (rung 2b)
- all-lag-0 edges (rung 1)

`P` and `R` are the ladder's directed precision and skeleton-inclusive recall,
and `pass` is its unchanged gate: precision and recall both >= 0.80. For every
lagged true edge in these rungs the two recalls coincide. `ΔP` and `ΔR` below
are **means of the per-seed paired differences (B - A)**, not differences of
medians; the JSON also stores the median paired difference.

## Results

| rung | P A | P B | ΔP | R A | R B | ΔR | seeds R down | SHD A/B | found A/B | pass A/B |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nominal | 0.889 | 0.941 | +0.024 | 1.000 | 1.000 | +0.000 | 0/20 | 2/1 | 17.7/17.2 | 15/20 -> 17/20 |
| \|r\|=0.20 | 0.842 | 0.913 | +0.072 | 1.000 | 1.000 | -0.019 | 6/20 | 3/2 | 18.8/16.9 | 18/20 -> 20/20 |
| \|r\|=0.15 | 0.838 | 0.886 | +0.081 | 1.000 | 0.938 | -0.041 | 11/20 | 4/2 | 18.8/16.4 | 15/20 -> 20/20 |
| \|r\|=0.10 | 0.806 | 0.871 | +0.080 | 0.875 | 0.750 | -0.153 | 18/20 | 5/6 | 18.1/13.7 | 10/20 -> 7/20 |
| nu=3 | 0.842 | 0.889 | +0.047 | 1.000 | 1.000 | +0.000 | 0/20 | 3/2 | 18.9/17.8 | 16/20 -> 18/20 |
| T=500 | 0.821 | 0.882 | +0.038 | 0.938 | 0.938 | -0.028 | 9/20 | 4/3 | 18.2/16.9 | 11/20 -> 16/20 |
| maint_phi=0.98 | 0.762 | 0.762 | +0.025 | 1.000 | 1.000 | +0.000 | 0/20 | 5/5 | 21.2/20.5 | 7/20 -> 8/20 |
| all lag-0 | 0.866 | 0.866 | +0.014 | 0.781 | 0.781 | +0.000 | 0/20 | 6/6 | 15.2/14.9 | 10/20 -> 10/20 |

`P`, `R` and `SHD` are medians over 20 seeds; `found` is the mean number of
returned directed edges. `ΔP`/`ΔR` are paired means: at |r| = 0.10 the median
paired `ΔR` is -0.125, and the paired means are what the table shows. Full
per-seed rows and both complete arm payloads are in the JSON.

## Where BH is free, and where it is not

**Free (no true edge lost).** Nominal, nu = 3, `maint_phi = 0.98`, and the
all-lag-0 rung are recall-neutral on all 20 seeds. On nominal and nu = 3 the
precision gain is clean and SHD falls (2 -> 1 and 3 -> 2). On `maint_phi` the
true edges stay strong while the latent confounder only adds false positives,
so BH removes some of those and leaves recall at 1.000; the median precision
does not move, and pass goes 7/20 -> 8/20. The all-lag-0 rung is inert by
construction: tigramite's BH excludes contemporaneous tests, so the 0.781
median recall there is the orientation limit, not an FDR cost.

**Not free (true edges deleted).** The cost appears exactly when the stored
MCI p-value of a true edge becomes moderate, which only happens once the edge
itself is thin:

- **|r| = 0.10: the rung fails the gate.** Median recall falls 0.875 -> 0.750
  (mean -0.153, i.e. about 2.4 of 16 true edges), 18 of 20 seeds lose at least
  one true edge, and pass drops from 10/20 to 7/20. SHD *rises* 5 -> 6
  (mean 5.35 -> 5.75): the false positives BH removes are worth less than the
  true edges it deletes. Precision gains 0.065 median, less than the recall it
  costs.
- **|r| = 0.15: one edge, on 11 of 20 seeds.** Median recall 1.000 -> 0.938
  (mean -0.041), median SHD 4 -> 2. Pass rises 15/20 -> 20/20 only because
  precision was the binding side on the other seeds; the recall cost is real
  and is not visible in the pass count.
- **|r| = 0.20: one edge, on 6 of 20 seeds.** Median recall and pass are
  unchanged, mean recall -0.019. Even at the level the existing ladder calls
  robust, BH sometimes deletes a true edge.
- **T = 500: one edge, on 9 of 20 seeds.** Median recall is unchanged and pass
  improves 11/20 -> 16/20, but the mean recall cost (-0.028) is the same
  deletion on short traces.

The mechanism is visible in one trace. At |r| = 0.10, seed 3, BH drops five
true edges -- `filter_clog -> coolant_flow`, `filter_clog -> pressure`,
`pump_rpm -> power_draw`, `pump_rpm -> vibration`, `valve_pos -> pressure` --
whose stored MCI p-values are 0.0047-0.0204, so their BH q-values are
0.084-0.280 and the 0.05 gate removes them. Those p-values are far larger than
the marginal |r| ~ 0.10 would give (p ~ 1e-10): the MCI test conditions on a
selected parent set, and with a weak edge the stored p-value is a
selection-dependent quantity, not a clean marginal test. This is why the
nominal q = 0.05 is only approximate here, and why tuning q would not be
principled.

## Verdict

**Opt-in, not default.** BH is a precision win that is free on strong edges and
starts deleting true edges at |r| = 0.15; at |r| = 0.10 it loses two median
true edges, raises SHD, and turns a 10/20 pass into 7/20. The ladder's whole
point is that weak edges are in scope, so a default that costs recall there is
the wrong default. Keep `run(rows)` unchanged and pass
`fdr_method='fdr_bh'` where high precision matters more than the last edge.

This also narrows where the default could change: if a deployment only ever
saw nominal-strength edges, BH would be free (and better); the weak-edge rungs
are the counter-evidence. The T = 500 result is the ambiguous middle -- pass
rate improves, recall does not -- and is the one place a product decision
rather than a measurement could go either way.

Runtime: the full ladder took **110.6 s (A)** and **109.3 s (B)** with 8
workers; the correction is a sort on an existing fit, so it adds no measurable
time.

## Reproduce

Base revision `2d6ca2a`, Windows, Python 3.12.16, tigramite 5.2.10.1.

```
.venv\Scripts\python.exe scripts\relaxation_ladder.py --fdr none --jobs 8 --json <temp>\none.json
.venv\Scripts\python.exe scripts\relaxation_ladder.py --fdr bh --jobs 8 --json <temp>\bh.json
```

`docs/relaxation-ladder-bh.json` stores both arm payloads and the paired
summary; pairing is by the seed recorded in every result row, so the two runs
need not be ordered identically. The flag defaults to `none`, so a run without
`--fdr bh` is unchanged.
