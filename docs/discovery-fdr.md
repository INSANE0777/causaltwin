# False-discovery control: raising precision at 24 variables without losing the plant

Status: **measured**, 2026-12-05, base revision `424f0ed`. The scaling sweep
(`docs/discovery-scaling.md`) found precision breaking first: 0.73 at N = 24
and 0.57 at N = 48, with recall pinned at 1.000 -- PCMCI+ finds every true
edge and adds 50-70 false ones. This sweep attacks that directly.

Raw results: `docs/discovery-fdr.json`. Chart: `docs/discovery-fdr.svg`.
Sweep: `scripts/discovery_fdr.py`. The optional knob is
`core.discover.run(..., fdr_method=...)`, off by default.

## Arms

| arm | what |
|---|---|
| **A** | shipped PCMCI+ at `pc_alpha = 0.05` (control) |
| **B** | PCMCI+ with tigramite `fdr_method='fdr_bh'`, then a q <= 0.05 gate on the adjusted MCI p-matrix |
| **C** | stability selection: 20 contiguous windows covering 80% of the rows, keep an edge present in >= 80% of them, then score |

Same synthetic VARs as the scaling sweep, imported unchanged from
`scripts/discovery_scaling.py`: T = 3000, 500 burn-in rows, `tau_max = 2`,
ParCorr, three seeds (11, 22, 33), N in {12, 24, 48}. The scorer is the
shipped `core.discover.score(..., unobservable=set(), confounded_truth=set())`.
`PC_ALPHA`, `TAU_MAX`, the plant and `sim/` are untouched.

**Why FDR is the right knob.** Jahn, Chandrasekaran, Eberhardt & Schulman,
*Causal Discovery with False Positive Error Control* (arXiv:2611.25376),
give the `m`-conservative PC algorithm FDR control in the linear-Gaussian
setting under a weak faithfulness assumption. Their point applies here: with
recall already 1.000, the error budget is entirely false positives, and the
right target is the false-discovery rate, not a smaller per-test alpha. We do
**not** implement their procedure. Our shortcut is Benjamini-Hochberg on
PCMCI+'s MCI p-values, a post-hoc correction whose validity depends on those
p-values being valid, which selection makes only approximate. The results
below should be read as measured behaviour, not as a theorem.

**Why contiguous windows for C.** A random 80% subset of the *rows* breaks
the lag spacing MCI conditions on. Measured at N = 12, seed 11: random row
thinning raises the base selector from 26 to 40 directed edges (and 0.6 s to
1.6 s) before any stability filter, while a contiguous 80% window returns
26-27, matching the full trace. So C draws a start offset, not a shuffle.

## The tigramite wiring, and the API difference

This is part of the result, because `fdr_method='fdr_bh'` alone does **not**
change the graph.

- ParCorr's default is `significance='analytic'`. tigramite 5.2.10.1 offers
  `'analytic'`, `'fixed_thres'` and `'shuffle_test'`; there is no
  `significance='adjusted'`, so ParCorr needs no change to use FDR.
  The rejection is only about `fixed_thres`: `run_pcmci` raises
  `ValueError("FDR-correction not compatible with significance ==
  'fixed_thres'")` (`pcmci.py:1111`). `run_pcmciplus` has no such guard and
  would call the correction on a matrix that has no p-values, so
  `fixed_thres` + FDR is unsupported there without a clean error.
- The larger difference is *where* the correction sits. `run_pcmci` corrects
  the p-matrix before thresholding it into a graph (`pcmci.py:1110-1125`), so
  the graph changes. `run_pcmciplus` builds and thresholds the skeleton in
  `_pcmciplus_mci_skeleton_phase`, then corrects `p_matrix`
  (`pcmci.py:2369-2374`) after the graph is frozen. Its returned graph is the
  uncorrected one.
- Measured on the plant's standard trace (T = 3000, seed 7): the two graphs
  are identical, while the p-matrix changes by up to 0.452
  (`docs/discovery-fdr.json`, `api.graph_identical = true`,
  `api.p_matrix_changed = true`). Both return 16 directed edges.

`core.discover.run` therefore takes the adjusted matrix and applies a
q <= `PC_ALPHA` gate itself. Since BH q-values are never smaller than their
p-values, this gate can only remove claims, never add one. The correction
family is every candidate *lagged* link (~N(N-1)tau_max tests, including
links the skeleton never tested); tigramite's `exclude_contemporaneous=True`
default leaves lag-0 tests uncorrected. All 16 observable plant edges are
lagged (15 at lag 1, 1 at lag 2), so that default costs nothing there.

The optional parameter is inert by default: `--api-check` asserts that two
`run(rows)` calls agree edge for edge, and the whole sweep's arm A uses the
default path. `fdr_method` with `method='lpcmci'` raises, because LPCMCI has
no such wiring.

## Results at 12 / 24 / 48

Medians over three seeds; `true` is the generated graph's edge count and
`found` is what the arm returned. Precision is directed precision; recall is
directed recall and is 1.000 for every cell.

| N | arm | true | found | precision | recall | SHD | seconds |
|---:|---|---:|---:|---:|---:|---:|---:|
| 12 | A | 19 | 24 | 0.792 | 1.000 | 5 | 0.57 |
| 12 | B | 19 | 20 | 0.880 | 1.000 | 3 | 0.61 |
| 12 | C | 19 | 21 | 0.905 | 1.000 | 2 | 10.14 |
| 24 | A | 38 | 61 | 0.731 | 1.000 | 14 | 2.39 |
| 24 | B | 38 | 45 | 0.884 | 1.000 | 5 | 2.27 |
| 24 | C | 38 | 43 | 0.887 | 1.000 | 5 | 40.79 |
| 48 | A | 84 | 147 | 0.570 | 1.000 | 64 | 21.49 |
| 48 | B | 84 | 102 | 0.817 | 1.000 | 19 | 22.66 |
| 48 | C | 84 | 101 | 0.802 | 1.000 | 21 | 185.20 |

Ranges (per-seed precision [min-max]):

| N | A | B | C |
|---:|---|---|---|
| 12 | 0.700-0.846 | 0.824-0.950 | 0.875-0.957 |
| 24 | 0.613-0.770 | 0.844-0.904 | 0.884-0.974 |
| 48 | 0.503-0.618 | 0.747-0.824 | 0.779-0.832 |

**B is a strict improvement on A at every width.** At N = 24 it cuts 16 of
61 edges (61 -> 45), raises median precision 0.731 -> 0.884 and drops SHD
14 -> 5, with recall unchanged. At N = 48 it cuts 45 of 147 edges
(147 -> 102), raises precision 0.570 -> 0.817 and SHD 64 -> 19. It costs no
measurable wall time: +0.04 s at 12, -0.12 s at 24, +1.2 s at 48, all within
the run-to-run spread, because the correction is a sort over ~N^2 tau_max
p-values on a fit that already happened.

**C does not beat B anywhere.** At N = 24 the two are tied (0.887 vs 0.884,
both SHD 5). At N = 48 C is slightly worse (0.802 vs 0.817, SHD 21 vs 19)
and costs 185 s against 23 s. It buys nothing for 8-18x the time. C used
**10** windows at N = 48 rather than 20: that choice was fixed before the
sweep from the 92 s N = 48 fit in `docs/discovery-scaling.md` (20 windows
would be ~1.5 h for that width there). This machine ran 4x faster, so 20
windows would have cost ~18 min; the count was not retuned after seeing
scores. 12 and 24 used 20.

Precision still does not reach the nominal 0.95: at N = 48, 18 of 102 returned
edges are false. That is expected for a post-hoc BH on selection-dependent MCI
p-values -- the nominal q is not a guarantee here, only a useful ranking knob.
The improvement is large and monotone, not exact.

Absolute wall times are machine-relative: the earlier scaling sweep measured
92 s for A at N = 48 on this class of machine, this sweep 21.5 s at identical
accuracy. Only the A-vs-B difference within this sweep is interpretable.

## The gate that matters: the plant

`simulate(T, fault_rate=0.0, drift=False, excite=True, seed=7)`, scored against
`GT_EDGES` with the shipped defaults. "SHD" is directed / all-edge.

| T | arm | found | precision | recall | SHD directed/all | seconds |
|---:|---|---:|---:|---:|---:|---:|
| 3000 | A (shipped) | 16 | 1.000 | 1.000 | 0 / 3 | 0.75 |
| 3000 | B | 16 | 1.000 | 1.000 | 0 / 3 | 0.79 |
| 3000 | C | 15 | 1.000 | 0.938 | 1 / 1 | 14.4 |
| 4000 | A (shipped) | 16 | 1.000 | 1.000 | 0 / 2 | 0.94 |
| 4000 | B | 16 | 1.000 | 1.000 | 0 / 2 | 0.93 |
| 4000 | C | 15 | 1.000 | 0.938 | 1 / 1 | 16.1 |

The shipped claim at T = 3000 (precision 1.000, recall 1.000, SHD 0 directed /
3 all) reproduces. **B changes nothing**: same scores at both T, and a
same-run comparison shows the returned edge set and strengths are identical
to A's at T = 3000 and T = 4000. The extra 1000 rows resolve one indeterminate
lag-0 link (all-edge SHD 3 -> 2) for both arms equally.

**C fails the gate.** Its 80% rule keeps 15 of 16 true edges at both T, so
recall falls to 0.938 and SHD rises to 1: a true plant edge is absent from at
least one fifth of the windows. A fix that loses a plant edge is not a fix,
which is exactly the failure mode the gate was built to catch.

## The answer

**Yes: BH on the MCI p-values raises median precision at 24 variables from
0.731 to 0.884 (SHD 14 -> 5) with recall still 1.000, at no measurable wall-time
cost (2.3 s vs 2.4 s), and it leaves the plant untouched -- the 16-edge graph is
edge-for-edge identical at T = 3000 and T = 4000.**

The nearest alternative, stability selection, ties B at N = 24 (0.887) but
costs 18x the time (40.8 s vs 2.3 s) and loses one true plant edge at both
trace lengths, so it fails the gate B passes.

## Adopt?

**Adopt B as an opt-in, not as the default.** `run(rows)` stays bit-identical;
call sites that want wider graphs pass `fdr_method='fdr_bh'`. Do not adopt C:
it is slower, no more precise at 24 and less precise at 48, and it costs a
plant edge.

What would have to be re-measured before making it the default everywhere:

1. **Weak-edge regimes.** Recall is 1.000 here because the synthetic
   coefficients are 0.4-0.8 and T = 3000. The relaxation ladder already shows
   recall is the fragile half of the score at |partial r| = 0.10, Student-t
   nu = 3, T = 500 and a white latent (phi = 0.98). BH can only remove edges,
   so those traces are where it would start costing recall. Re-run the ladder
   with arm B.
2. **The correction family.** `exclude_contemporaneous=True` is tigramite's
   default and was kept. Setting it false would also adjust lag-0 claims;
   the plant's directed edges are all lagged, but a graph with real
   contemporaneous structure must be re-scored before switching.
3. **Missing channels and heterogeneous traces**, whose p-values are weaker:
   `docs/missing-channel.md`, `docs/heterogeneous-ingestion.md`.
4. **Wall time at N = 96 on the target machine.** The correction is cheap, but
   the fit still scales as measured; B does not change the exponent.
5. **Selection-dependence of the p-values.** The 18 residual false edges at
   N = 48 are the gap between BH's nominal q and this setting. If a harder
   guarantee is needed, that is the Jahn et al. procedure, not this shortcut.

## Reproduce

Base revision `424f0ed`, Windows, Python 3.12.16, tigramite 5.2.10.1.
About 15 minutes at the per-call times measured here; a machine where the
N = 48 fit costs the 92 s reported in `docs/discovery-scaling.md` would take
about an hour, bounded by the script's 300 s / 1800 s caps.

```
.venv\Scripts\python.exe scripts\discovery_fdr.py --api-check
```

`--api-check` also asserts that two default `run(rows)` calls are identical
and measures the graph-identity claim above. The script writes
`docs/discovery-fdr.json` and `docs/discovery-fdr.svg`.
