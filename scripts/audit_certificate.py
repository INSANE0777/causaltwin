"""Audit the twin certificate against fresh plant rollouts.

The certificate is not a model statement.  For every audit state the
optimiser screens a few actions, the twin measures them, and the certificate
is checked against a validation sample drawn from seeds that were never used
for certification.  The model-p95 rule is re-run on the same states as the
negative control: a valid audit must catch it.

Protocol
--------
For each of ``--seeds`` independent paired seeds s (state and fit trace):

* state: ``simulate(300, seed=s)``;
* model: ``fit(simulate(600, fault_rate=.0016, drift=True, sweep=True,
  seed=s), graph)``, graph recovered once on the seed-7 stationary trace;
* certify at every tau with ``n`` twin rollouts from ``CERT_BASE``;
* validate every action the new certificate or the p95 rule certified with
  ``--validation`` fresh rollouts from ``VALID_BASE``.

The validation sample is fresh relative to certification.  A certificate is
false when the validation estimate ``p_a = P(L > tau)`` exceeds ``alpha``.
The Clopper-Pearson upper bound on the false-certificate rate is reported;
20 replications give a wide bound, which is stated rather than hidden.

Usage
-----
    python scripts/audit_certificate.py --quick
    python scripts/audit_certificate.py --jobs 4
    python scripts/audit_certificate.py --seeds 21-40 --validation 2000
"""

from __future__ import annotations

import argparse
import copy
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.discover import run                                    # noqa: E402
from core.model import fit                                      # noqa: E402
from core.optimize import (                                     # noqa: E402
    ALPHA, FWER, HORIZON, N_ROLLOUTS, certify, cp_upper, screen,
    score_grid)
from sim.plant import simulate                                  # noqa: E402

FAULT_RATE = 0.0016
CERT_BASE = 100_000
VALID_BASE = 900_000


def _last(row: dict[str, float]) -> dict[str, float]:
    """Observed channels only, the same invariant as app.api._build."""
    return {name: float(value) for name, value in row.items()
            if name not in ("maint_age", "failure_risk")}


def _graph():
    _, rows, _ = simulate(3000, fault_rate=0.0, drift=False, excite=True)
    return run(rows, "pcmci")


def _rollouts(plant, action: dict[str, float], n: int, base: int) -> list[float]:
    values: list[float] = []
    for i in range(n):
        clone = copy.deepcopy(plant)
        clone.rng = random.Random(base + i)
        rows = clone.run(HORIZON, action=action,
                         fault={"clog": FAULT_RATE})
        values.append(float(rows[-1]["failure_risk"]))
    return values


def _key(action: dict[str, float]) -> tuple:
    return tuple(sorted((str(k), float(v)) for k, v in action.items()))


def _p95_rule(scored, tau: float):
    """The old rule: every action whose model p95 clears tau is certified."""
    kept = [s for s in scored.scored if s[3][1] <= tau]
    if not kept:
        return [], None
    chosen = min(kept, key=lambda s: (s[1], s[3][1], _key(s[0])))
    return [_key(s[0]) for s in kept], _key(chosen[0])


def _run_seed(seed: int, graph, taus: list[float], n: int,
              n_validation: int) -> dict:
    plant, state_rows, _ = simulate(300, seed=seed)
    last = _last(state_rows[-1])
    _, fit_rows, _ = simulate(600, fault_rate=FAULT_RATE, drift=True,
                              sweep=True, seed=seed)
    model = fit(fit_rows, graph)
    scored = score_grid(model, last, fit_rows)

    cert_cache: dict[tuple, list[float]] = {}

    def twin(action):
        key = _key(action)
        if key not in cert_cache:
            cert_cache[key] = _rollouts(
                plant, action, n, CERT_BASE + seed * 100_000)
        return cert_cache[key]

    new: dict[float, dict] = {}
    p95: dict[float, dict] = {}
    for tau in taus:
        shortlist = screen(scored, tau)
        rec = certify(shortlist, scored, last, tau, twin, n=n,
                      alpha=ALPHA, delta=FWER)
        chosen = _key(rec.action) if rec.action else None
        new[tau] = {
            "status": rec.status,
            "chosen": chosen,
            "certified": [_key(c.action) for c in rec.certificates
                          if c.certified],
            "p_upper": rec.p_upper,
            "k_a": rec.k_a,
            "m": rec.m,
            "cost": rec.cost,
        }
        kept, pick = _p95_rule(scored, tau)
        p95[tau] = {"certified": kept, "chosen": pick}

    # Validate every action either rule could have certified, once per state.
    keys = sorted({key for row in new.values() for key in row["certified"]}
                  | {key for row in p95.values() for key in row["certified"]})
    actions = {_key(s[0]): s[0] for s in scored.scored}
    validation: dict[tuple, dict[float, float]] = {}
    for index, key in enumerate(keys):
        values = _rollouts(plant, actions[key], n_validation,
                           VALID_BASE + seed * 1_000_000 + index * 10_000)
        validation[key] = {tau: sum(value > tau for value in values)
                           / float(n_validation) for tau in taus}

    return {
        "seed": seed,
        "risk_now": float(state_rows[-1]["failure_risk"]),
        "new": {str(tau): new[tau] for tau in taus},
        "p95": {str(tau): p95[tau] for tau in taus},
        "validation": {str(key): {str(tau): p
                                  for tau, p in row.items()}
                       for key, row in validation.items()},
    }


def _parse_seeds(text: str) -> list[int]:
    if "-" in text:
        lo, hi = text.split("-", 1)
        return list(range(int(lo), int(hi) + 1))
    return [int(part) for part in text.split(",") if part.strip()]


def _rate(k: int, n: int) -> str:
    return f"{k}/{n}"


def _cp(k: int, n: int) -> str:
    if n == 0:
        return "—"
    return f"{100.0 * cp_upper(k, n, 0.95):.1f}%"


def _median(values: list[float]) -> float:
    return sorted(values)[len(values) // 2] if values else float("nan")


def _summary(results: list[dict], taus: list[float]) -> dict:
    n_seeds = len(results)
    table = {}
    for tau in taus:
        row = {"tau": tau, "new": {}, "p95": {}}
        new_cert = new_false_chosen = new_false_any = 0
        p95_cert = p95_false_chosen = p95_false_any = 0
        new_pa: list[float] = []
        p95_pa: list[float] = []
        costs: list[float] = []
        bound_miss = bound_hits = 0
        for result in results:
            new = result["new"][str(tau)]
            old = result["p95"][str(tau)]
            val = result["validation"]

            if new["chosen"] is not None:
                new_cert += 1
                p_a = val[str(new["chosen"])][str(tau)]
                new_pa.append(p_a)
                costs.append(new["cost"])
                new_false_chosen += int(p_a > ALPHA)
                new_false_any += int(any(
                    val[str(key)][str(tau)] > ALPHA
                    for key in new["certified"]))
                if new["p_upper"] is not None:
                    if new["p_upper"] >= p_a:
                        bound_hits += 1
                    else:
                        bound_miss += 1

            if old["chosen"] is not None:
                p95_cert += 1
                p_a = val[str(old["chosen"])][str(tau)]
                p95_pa.append(p_a)
                p95_false_chosen += int(p_a > ALPHA)
                p95_false_any += int(any(
                    val[str(key)][str(tau)] > ALPHA
                    for key in old["certified"]))

        row["new"] = {
            "certified": new_cert,
            "false_chosen": new_false_chosen,
            "false_any": new_false_any,
            "median_pa": _median(new_pa),
            "max_pa": max(new_pa) if new_pa else float("nan"),
            "median_cost": _median(costs),
            "min_cost": min(costs) if costs else float("nan"),
            "max_cost": max(costs) if costs else float("nan"),
            "bound_hits": bound_hits,
            "bound_misses": bound_miss,
        }
        row["p95"] = {
            "certified": p95_cert,
            "false_chosen": p95_false_chosen,
            "false_any": p95_false_any,
            "median_pa": _median(p95_pa),
            "max_pa": max(p95_pa) if p95_pa else float("nan"),
        }
        table[str(tau)] = row
    return {"n_seeds": n_seeds, "table": table}


def _print(summary: dict) -> None:
    n = summary["n_seeds"]
    table = summary["table"]
    print(f"\n## Twin certificate vs model-p95 negative control ({n} states)\n")
    print("| tau | new certified | new false (chosen) | new false (any) | "
          "new median p_a | new max p_a | median cost |")
    print("|---|---|---|---|---|---|---|")
    for tau in sorted(float(k) for k in table):
        row = table[str(tau)]["new"]
        print(f"| {tau:.2f} | {row['certified']}/{n} | "
              f"{row['false_chosen']}/{row['certified']} | "
              f"{row['false_any']}/{row['certified']} | "
              f"{100*row['median_pa']:.2f}% | {100*row['max_pa']:.2f}% | "
              f"{row['median_cost']:.1f} |")
    print("\n| tau | p95 certified | p95 false (chosen) | p95 false (any) | "
          "p95 median p_a | p95 max p_a |")
    print("|---|---|---|---|---|---|")
    for tau in sorted(float(k) for k in table):
        row = table[str(tau)]["p95"]
        print(f"| {tau:.2f} | {row['certified']}/{n} | "
              f"{row['false_chosen']}/{row['certified']} | "
              f"{row['false_any']}/{row['certified']} | "
              f"{100*row['median_pa']:.2f}% | {100*row['max_pa']:.2f}% |")

    print("\n### Replication at tau=0.30\n")
    row = table["0.3"]["new"]
    print(f"new certificate: {_rate(row['false_chosen'], row['certified'])} "
          f"certified actions with p_a > alpha; Clopper-Pearson upper "
          f"{_cp(row['false_chosen'], row['certified'])}")
    print(f"new certificate (family): {_rate(row['false_any'], row['certified'])} "
          f"with any certified action p_a > alpha; CP upper "
          f"{_cp(row['false_any'], row['certified'])}")
    print(f"bound coverage: p_upper >= p_a in "
          f"{_rate(row['bound_hits'], row['bound_hits'] + row['bound_misses'])}")
    old = table["0.3"]["p95"]
    print(f"model p95 (negative control): "
          f"{_rate(old['false_chosen'], old['certified'])} chosen actions "
          f"with p_a > alpha; CP upper "
          f"{_cp(old['false_chosen'], old['certified'])}; family "
          f"{_rate(old['false_any'], old['certified'])}; CP upper "
          f"{_cp(old['false_any'], old['certified'])}")
    print(f"\nCoverage at tau=0.30: {table['0.3']['new']['certified']}/{n} "
          f"states certified, median cost "
          f"{table['0.3']['new']['median_cost']:.1f} "
          f"(range {table['0.3']['new']['min_cost']:.1f}-"
          f"{table['0.3']['new']['max_cost']:.1f}).")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", default="21-40",
                        help="range or comma list, e.g. 21-40")
    parser.add_argument("--validation", type=int, default=2000)
    parser.add_argument("--taus", default="0.30,0.25,0.20,0.18,0.15")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--out", default="docs/certification.json")
    parser.add_argument("--quick", action="store_true",
                        help="3 seeds, 200 validation rollouts")
    args = parser.parse_args()

    seeds = _parse_seeds(args.seeds)
    taus = [float(t) for t in args.taus.split(",")]
    validation = args.validation
    if args.quick:
        seeds = seeds[:3]
        validation = 200

    graph = _graph()
    if args.jobs > 1:
        from joblib import Parallel, delayed
        results = Parallel(n_jobs=args.jobs)(
            delayed(_run_seed)(seed, graph, taus, N_ROLLOUTS, validation)
            for seed in seeds)
    else:
        results = [_run_seed(seed, graph, taus, N_ROLLOUTS, validation)
                   for seed in seeds]

    summary = _summary(results, taus)
    summary["design"] = {
        "alpha": ALPHA, "delta": FWER, "n": N_ROLLOUTS,
        "p_target": 0.02, "power": 0.90,
    }
    summary["seeds"] = seeds
    summary["validation_n"] = validation
    summary["per_seed"] = results
    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    _print(summary)
    print(f"\nraw results: {out}")


if __name__ == "__main__":
    main()
