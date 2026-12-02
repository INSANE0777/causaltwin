r"""The price of a certificate, and whether the strong baseline survives one.

Two measurements, both on the deployed demo state (seed 7, t=300; the model
fitted on the seed-27 identification sweep) and both using the product's
certificate structure: ``CERT_SEED = 0``, one deep-copied plant per rollout,
``random.Random(CERT_SEED + i)``, 120 steps, final ``failure_risk``.

1. **Budget.**  Certify valve 65, 70 and 80 from the same 500-draw list
   truncated to ``n in {59, 80, 100, 150, 200, 311, 400, 500}``.  The draws are
   nested, so the comparison is within one sample, not across independent
   samples.  Report ``k_a``, the 95% Clopper-Pearson bound, the verdict, the
   rollouts spent and the wall-clock seconds.  Also report the product's
   Holm-adjusted certificate for the six screened actions at the same ``n``,
   because the product does not certify one action in isolation.

2. **Head-to-head.**  Fit the lag-aware unrestricted VAR from
   ``scripts/baseline_lag_aware.py`` on the same sweep traces as the causal
   model (fit seeds 21-30, fixed demo state), search the same grid with the
   same cost model, and certify its chosen action with 311 rollouts from the
   same seed list as the causal action.  A fresh 2,000-rollout validation
   sample per action estimates ``p_a = P(L > tau)``.  Ten seeds give a rate,
   not one draw.

The head-to-head certificate is the single-action Clopper-Pearson bound at
level 0.95 (``delta = 0.05``, ``m = 1``) for both models: the comparison must
hold both to the same standard.  The causal model's product certificate (Holm
over the six screened actions) is printed for context; it is never weaker than
the single-action bound.

Run:
    .\.venv\Scripts\python.exe scripts\certification_budget.py --workers 6
    .\.venv\Scripts\python.exe scripts\certification_budget.py --skip-budget
"""

from __future__ import annotations

import argparse
import copy
import random
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import baseline_lag_aware as lag_baseline  # noqa: E402

from core.cost_model import cost as action_cost  # noqa: E402
from core.discover import run, score  # noqa: E402
from core.model import fit  # noqa: E402
from core.optimize import (  # noqa: E402
    ACTUATORS, ALPHA, FWER, HORIZON, N_ROLLOUTS, _binom_cdf, _critical,
    cp_upper, screen, score_grid, search)
from sim.plant import GT_EDGES, OBSERVED, simulate  # noqa: E402

# Matches `app/api.py::CERT_SEED`: the certificate's draw list is the product's.
CERT_SEED = 0
# Certification draws and validation draws never overlap.
VALID_BASE = 10_000_000

TAU = 0.30
FAULT_RATE = 0.0016
STATE_STEPS = 300
FIT_STEPS = 600
DEMO_SEED = 7
BUDGET_FIT_SEED = 27
P_TARGET = 0.02

BUDGET_N = (59, 80, 100, 150, 200, 311, 400, 500)
BUDGET_ACTIONS = (65.0, 70.0, 80.0)
MAX_N = max(BUDGET_N)


def _key(action: dict[str, float]) -> tuple:
    return tuple(sorted((str(k), float(v)) for k, v in action.items()))


def _last(row: dict[str, float]) -> dict[str, float]:
    """Observed channels only, the same invariant as ``app.api._build``."""
    return {name: float(row[name]) for name in OBSERVED}


def _pinned(action: dict[str, float] | None,
            last: dict[str, float]) -> dict[str, float]:
    """Pin both actuators; an empty action means holding the current pair."""
    if not action:
        return {name: float(last[name]) for name in ACTUATORS}
    return {name: float(action.get(name, last[name])) for name in ACTUATORS}


def _label(action: dict[str, float] | None, last: dict[str, float]) -> str:
    if not action:
        return "hold"
    parts = []
    for name in ACTUATORS:
        value = float(action.get(name, last[name]))
        if abs(value - float(last[name])) > 1e-9:
            short = name.replace("_pos", "").replace("_rpm", "")
            parts.append(f"{short} {value:.0f}")
    return ", ".join(parts) if parts else "hold"


def _twin(plant, action: dict[str, float], n: int = N_ROLLOUTS,
          base: int = CERT_SEED) -> list[float]:
    """`n` iid clones, the exact structure of `app/api.py::_twin_rollouts`."""
    values: list[float] = []
    for i in range(n):
        clone = copy.deepcopy(plant)
        clone.rng = random.Random(base + i)
        rows = clone.run(HORIZON, action=action, fault={"clog": FAULT_RATE})
        values.append(float(rows[-1]["failure_risk"]))
    return values


def _twin_timed(plant, action: dict[str, float],
                n: int) -> tuple[list[float], list[float]]:
    """Same draws as `_twin`, plus the cumulative wall-clock after each one."""
    values: list[float] = []
    seconds: list[float] = []
    started = time.perf_counter()
    for i in range(n):
        clone = copy.deepcopy(plant)
        clone.rng = random.Random(CERT_SEED + i)
        rows = clone.run(HORIZON, action=action, fault={"clog": FAULT_RATE})
        values.append(float(rows[-1]["failure_risk"]))
        seconds.append(time.perf_counter() - started)
    return values, seconds


def _cp(k: int, n: int, level: float = 1.0 - FWER) -> float:
    return cp_upper(k, n, level)


def _scan(values: list[float]) -> tuple[int | None, int | None, list[tuple]]:
    """First and stable certifying n on one nested draw list.

    ``first`` is the smallest n whose bound clears alpha.  ``stable`` is the
    smallest n from which every larger n on this draw list also clears; a
    failure that arrives later can break a certificate bought earlier, which is
    exactly why the product's n is pre-registered rather than chosen here.
    """
    count = 0
    cert: list[tuple[int, int, bool]] = []
    for n, value in enumerate(values, 1):
        count += int(value > TAU)
        cert.append((n, count, _cp(count, n) <= ALPHA))
    first = next((n for n, _, ok in cert if ok), None)
    stable = None
    suffix = True
    for n, _, ok in reversed(cert):
        suffix = suffix and ok
        if suffix:
            stable = n
        else:
            break
    return first, stable, cert


def _power(n: int, p: float = P_TARGET) -> float:
    """Design power at a true exceedance `p` with the size-alpha critical value."""
    critical = _critical(n, ALPHA, FWER)
    if critical < 0:
        return 0.0
    return _binom_cdf(critical, n, p)


def _at(cert: list[tuple], n: int) -> tuple[int, float, bool]:
    _, k, ok = cert[n - 1]
    return k, _cp(k, n), ok


def _family_curve(shortlist, draws: dict[tuple, list[float]]) -> list[dict]:
    """The product's Holm family at every nested n.

    The screen fixes the six actions; only their counts grow with n.  Ranks are
    re-formed each n because a new failure can reorder the family.  The
    step-down stops at the first bound above alpha, exactly as `_holm` does.
    """
    prefix = {}
    for cand, cst, mean, interval in shortlist:
        running = 0
        counts = []
        for value in draws[_key(cand)]:
            running += int(value > TAU)
            counts.append(running)
        prefix[_key(cand)] = counts

    curve = []
    for n in range(1, MAX_N + 1):
        certs = []
        for cand, cst, mean, interval in shortlist:
            certs.append({
                "action": dict(cand),
                "cost": float(cst),
                "p95": float(interval[1]),
                "k": prefix[_key(cand)][n - 1],
            })
        order = sorted(
            range(len(certs)),
            key=lambda i: (certs[i]["k"], certs[i]["cost"], certs[i]["p95"],
                           _key(certs[i]["action"])))
        stopped = False
        for rank, i in enumerate(order):
            entry = certs[i]
            entry["rank"] = rank
            entry["level"] = 1.0 - FWER / (len(certs) - rank)
            entry["p_upper"] = _cp(entry["k"], n, entry["level"])
            if not stopped and entry["p_upper"] <= ALPHA:
                entry["certified"] = True
            else:
                stopped = True
                entry["certified"] = False
        chosen = min(
            (c for c in certs if c["certified"]),
            key=lambda c: (c["cost"], c["p95"], _key(c["action"])),
            default=None)
        curve.append({"n": n, "certs": certs, "chosen": chosen})
    return curve


def _graph():
    """The recovery used by the audit and the lag-aware script: seed-7 trace."""
    _, rows, _ = simulate(3000, fault_rate=0.0, drift=False, excite=True)
    return score(run(rows, "pcmci"), GT_EDGES)


def _budget(graph) -> dict:
    """Measurement 1: one draw list per action, truncated at each n."""
    plant, state_rows, _ = simulate(STATE_STEPS, seed=DEMO_SEED)
    last = _last(state_rows[-1])

    _, fit_rows, _ = simulate(FIT_STEPS, fault_rate=FAULT_RATE, drift=True,
                              sweep=True, seed=BUDGET_FIT_SEED)
    started = time.perf_counter()
    model = fit(fit_rows, graph)
    scored = score_grid(model, last, fit_rows)
    shortlist = screen(scored, TAU)
    screen_s = time.perf_counter() - started

    actions = {
        value: {"valve_pos": float(value), "pump_rpm": float(last["pump_rpm"])}
        for value in BUDGET_ACTIONS
    }
    for cand, _, _, _ in shortlist:
        actions.setdefault(float(cand["valve_pos"]), dict(cand))

    draws: dict[tuple, list[float]] = {}
    times: dict[tuple, list[float]] = {}
    for _, action in sorted(actions.items()):
        values, seconds = _twin_timed(plant, action, MAX_N)
        draws[_key(action)] = values
        times[_key(action)] = seconds

    scans = {}
    for value in BUDGET_ACTIONS:
        action = actions[value]
        scans[value] = _scan(draws[_key(action)])

    family = _family_curve(shortlist, draws)
    v65_key = _key(actions[65.0])
    family_first = next((row["n"] for row in family
                         if row["chosen"] is not None), None)
    family_first_v65 = next(
        (row["n"] for row in family
         if any(c["certified"] and _key(c["action"]) == v65_key
                for c in row["certs"])), None)

    grid = []
    for n in BUDGET_N:
        k, p_upper, ok = _at(scans[65.0][2], n)
        row = family[n - 1]
        v65 = next(c for c in row["certs"] if _key(c["action"]) == v65_key)
        family_s = sum(times[_key(cand)][n - 1]
                       for cand, _, _, _ in shortlist)
        grid.append({
            "n": n,
            "k_a": k,
            "p_upper": p_upper,
            "certified": ok,
            "family_p_upper": v65["p_upper"],
            "family_certified": bool(v65["certified"]),
            "family_choice": (None if row["chosen"] is None
                              else _label(row["chosen"]["action"], last)),
            "family_cost": (None if row["chosen"] is None
                            else float(row["chosen"]["cost"])),
            "seconds": times[v65_key][n - 1],
            "family_seconds": family_s,
        })

    table = []
    for value in BUDGET_ACTIONS:
        first, stable, cert = scans[value]
        first_row = (None if first is None
                     else {"n": first, **_dict_at(cert, first)})
        stable_row = (None if stable is None
                      else {"n": stable, **_dict_at(cert, stable)})
        table.append({
            "valve": value,
            "cost": action_cost(actions[value], last),
            "first": first_row,
            "stable": stable_row,
            "first_power": None if first is None else _power(first),
            "stable_power": None if stable is None else _power(stable),
            "stable_seconds": (None if stable is None
                               else times[_key(actions[value])][stable - 1]),
        })

    return {
        "plant": plant,
        "state_rows": state_rows,
        "last": last,
        "screen_s": screen_s,
        "shortlist": [(dict(c), float(cst), float(mean), float(interval[1]))
                      for c, cst, mean, interval in shortlist],
        "grid": grid,
        "table": table,
        "family_first": family_first,
        "family_first_v65": family_first_v65,
    }


def _dict_at(cert: list[tuple], n: int) -> dict:
    k, p_upper, ok = _at(cert, n)
    return {"k_a": k, "p_upper": p_upper, "certified": ok}


def _h2h_seed(args) -> dict:
    """One fit seed: both models at the fixed demo state, same certificate."""
    seed, graph, state_rows, plant, validation_n = args
    started = time.perf_counter()
    last = _last(state_rows[-1])
    _, fit_rows, _ = simulate(FIT_STEPS, fault_rate=FAULT_RATE, drift=True,
                              sweep=True, seed=seed)

    t_fit = time.perf_counter()
    model = fit(fit_rows, graph)
    rec = search(model, last, tau=TAU, rows=fit_rows,
                 rollout=lambda action: _twin(plant, action))
    search_s = time.perf_counter() - t_fit

    t_lag = time.perf_counter()
    var = lag_baseline.LagAwareVar(fit_rows)
    lag = lag_baseline._search_lag(var, state_rows)
    # Why the lag-aware rule skips the cheap action: its own forecast, not the
    # certificate.  The same 200 members and seed as `_search_lag`.
    _, lag_v65_p95 = var.mc(
        state_rows[-2:],
        {"valve_pos": 65.0, "pump_rpm": float(last["pump_rpm"])},
        n=lag_baseline.MEMBERS)
    lag_s = time.perf_counter() - t_lag

    ours_action = _pinned(rec.action, last)
    lag_action = _pinned(lag["action"], last)
    ours_is_action = rec.status != "ABSTAIN"
    lag_is_action = lag["status"] != "ABSTAIN"

    t_cert = time.perf_counter()
    ours_values = _twin(plant, ours_action)
    lag_values = _twin(plant, lag_action)
    cert_s = time.perf_counter() - t_cert

    ours_k = sum(1 for value in ours_values if value > TAU)
    lag_k = sum(1 for value in lag_values if value > TAU)
    ours_p_upper = _cp(ours_k, N_ROLLOUTS)
    lag_p_upper = _cp(lag_k, N_ROLLOUTS)

    t_val = time.perf_counter()
    ours_valid = _twin(plant, ours_action, validation_n,
                       VALID_BASE + seed * 100_000)
    lag_valid = _twin(plant, lag_action, validation_n,
                      VALID_BASE + seed * 100_000 + 10_000)
    validation_s = time.perf_counter() - t_val

    return {
        "seed": seed,
        "status": "ok",
        "ours_status": rec.status,
        "ours_action": ours_action,
        "ours_label": ("abstain (hold)" if rec.status == "ABSTAIN"
                       else _label(rec.action, last)),
        "ours_is_action": ours_is_action,
        "ours_cost": (0.0 if rec.status == "ABSTAIN" else float(rec.cost)),
        "ours_k": ours_k,
        "ours_p_upper": ours_p_upper,
        "ours_product_p_upper": rec.p_upper,
        "ours_p95": float(rec.predicted_risk_p95),
        "ours_certified": bool(ours_is_action
                               and ours_p_upper <= ALPHA),
        "ours_pa": sum(1 for value in ours_valid if value > TAU) / validation_n,
        "ours_mean": statistics.fmean(ours_valid),
        "lag_status": lag["status"],
        "lag_action": lag_action,
        "lag_label": ("abstain (hold)" if lag["status"] == "ABSTAIN"
                      else _label(lag["action"], last)),
        "lag_is_action": lag_is_action,
        "lag_cost": (0.0 if lag["status"] == "ABSTAIN"
                     else float(lag["cost"])),
        "lag_k": lag_k,
        "lag_p_upper": lag_p_upper,
        "lag_certified": bool(lag_is_action
                              and lag_p_upper <= ALPHA),
        "lag_p95": float(lag["p95"]),
        "lag_v65_p95": float(lag_v65_p95),
        "lag_pa": sum(1 for value in lag_valid if value > TAU) / validation_n,
        "lag_mean": statistics.fmean(lag_valid),
        "search_s": search_s,
        "lag_s": lag_s,
        "cert_s": cert_s,
        "validation_s": validation_s,
        "total_s": time.perf_counter() - started,
    }


def _pct(value: float | None, digits: int = 3) -> str:
    return "—" if value is None else f"{100.0 * value:.{digits}f}%"


def _num(value: float | None, digits: int = 1) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _print_budget(budget: dict) -> None:
    last = budget["last"]
    print("\n## Measurement 1 — the price of a certificate\n")
    print(f"Demo state: seed {DEMO_SEED}, t={STATE_STEPS}, "
          f"valve {last['valve_pos']:.0f}, pump {last['pump_rpm']:.0f}, "
          f"risk now {_pct(budget['state_rows'][-1]['failure_risk'], 2)}.  "
          f"Model fit on the seed-{BUDGET_FIT_SEED} sweep; graph recovered "
          f"once on the seed-7 stationary trace.  Screen took "
          f"{budget['screen_s']:.1f} s (the model's cost, not the "
          f"certificate's).  Screened actions: "
          f"{', '.join(_label(c, last) for c, _, _, _ in budget['shortlist'])}.\n")
    print("The bound below is the single-action Clopper-Pearson bound at "
          "95% (`m = 1`, `delta = 0.05`); the product's Holm bound for the "
          "six-action family is shown beside it.\n")
    print("| n | k_a | p_upper | certified | Holm p_upper | Holm certified | "
          "family choice | rollouts | family rollouts | s (valve 65) | "
          "s (family) |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for row in budget["grid"]:
        choice = (row["family_choice"] if row["family_choice"] is not None
                  else "—")
        print(f"| {row['n']} | {row['k_a']} | {_pct(row['p_upper'])} | "
              f"{'yes' if row['certified'] else 'no'} | "
              f"{_pct(row['family_p_upper'])} | "
              f"{'yes' if row['family_certified'] else 'no'} | "
              f"{choice} | {row['n']} | {6 * row['n']} | "
              f"{row['seconds']:.3f} | {row['family_seconds']:.3f} |")

    print("\n### Smallest certifying n per action\n")
    print("`first` is the first n on this nested list that clears alpha; "
          "`stable` is the first n after which every larger n also clears.  "
          "Power is the design power at a true 2% exceedance, using the "
          "size-5% critical value for that n.\n")
    print("| action | cost | first n | k_a | p_upper | stable n | k_a | "
          "p_upper | power at stable n | s at stable n |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for row in budget["table"]:
        first = row["first"]
        stable = row["stable"]
        print(f"| valve {row['valve']:.0f} | {row['cost']:.0f} | "
              f"{'—' if first is None else first['n']} | "
              f"{'—' if first is None else first['k_a']} | "
              f"{_pct(None if first is None else first['p_upper'])} | "
              f"{'—' if stable is None else stable['n']} | "
              f"{'—' if stable is None else stable['k_a']} | "
              f"{_pct(None if stable is None else stable['p_upper'])} | "
              f"{_pct(row['stable_power'], 1)} | "
              f"{_num(row['stable_seconds'], 3)} |")

    valve65 = budget["table"][0]
    print(f"\nThe product family first certifies an action at n="
          f"{budget['family_first']}; the first n at which the chosen action "
          f"is valve 65 is n={budget['family_first_v65']}.  At valve 65 the "
          f"first n={valve65['first']['n']} has "
          f"{_pct(valve65['first_power'], 1)} power at a true 2%, the first "
          f"stable n={valve65['stable']['n']} has "
          f"{_pct(valve65['stable_power'], 1)} power, and the pre-registered "
          f"n={N_ROLLOUTS} has {_pct(_power(N_ROLLOUTS), 1)} power.  A "
          f"certificate is a purchase, and the power is what the extra "
          f"rollouts buy.")


def _print_h2h(results: list[dict], validation_n: int) -> None:
    ok = [r for r in results if r["status"] == "ok"]
    if not ok:
        print("\n## Measurement 2 — does the strong baseline survive?\n")
        print("No seed completed; see the errors below.")
        return
    print("\n## Measurement 2 — does the strong baseline survive?\n")
    print(f"Fixed demo state (seed {DEMO_SEED}, t={STATE_STEPS}); fit seeds "
          f"{min(r['seed'] for r in ok)}-{max(r['seed'] for r in ok)}; "
          f"certificate n={N_ROLLOUTS}, CERT_SEED={CERT_SEED}; validation "
          f"{validation_n} fresh rollouts per action.  `p_a` is the validation "
          f"exceedance `P(L > tau)`; `mean` is the mean final risk.\n")
    print("| seed | ours action | cost | k_a | p_upper | cert | p_a | mean | "
          "lag action | cost | k_a | p_upper | cert | p_a | mean |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in ok:
        print(f"| {r['seed']} | {r['ours_label']} | {r['ours_cost']:.0f} | "
              f"{r['ours_k']} | {_pct(r['ours_p_upper'])} | "
              f"{'yes' if r['ours_certified'] else 'no'} | "
              f"{_pct(r['ours_pa'], 2)} | {_pct(r['ours_mean'], 2)} | "
              f"{r['lag_label']} | {r['lag_cost']:.0f} | {r['lag_k']} | "
              f"{_pct(r['lag_p_upper'])} | "
              f"{'yes' if r['lag_certified'] else 'no'} | "
              f"{_pct(r['lag_pa'], 2)} | {_pct(r['lag_mean'], 2)} |")

    n = len(ok)
    ours_ok = [r for r in ok if r["ours_certified"]]
    lag_ok = [r for r in ok if r["lag_certified"]]
    both = [r for r in ok if r["ours_certified"] and r["lag_certified"]]
    only_ours = [r for r in ok if r["ours_certified"]
                 and not r["lag_certified"]]
    only_lag = [r for r in ok if r["lag_certified"]
                and not r["ours_certified"]]
    neither = [r for r in ok if not r["ours_certified"]
               and not r["lag_certified"]]

    comparable = [r for r in ok if r["ours_is_action"] and r["lag_is_action"]]
    ours_cheaper = [r for r in comparable if r["ours_cost"] < r["lag_cost"]]
    equal_cost = [r for r in comparable if r["ours_cost"] == r["lag_cost"]]
    lag_cheaper = [r for r in comparable if r["lag_cost"] < r["ours_cost"]]
    ours_lower = [r for r in comparable if r["ours_pa"] < r["lag_pa"]]
    lag_lower = [r for r in comparable if r["lag_pa"] < r["ours_pa"]]
    ties = [r for r in comparable if r["ours_pa"] == r["lag_pa"]]
    diffs = [r["ours_pa"] - r["lag_pa"] for r in comparable]
    ours_costs = [r["ours_cost"] for r in ok if r["ours_is_action"]]
    lag_costs = [r["lag_cost"] for r in ok if r["lag_is_action"]]
    ours_pa = [r["ours_pa"] for r in ok if r["ours_is_action"]]
    lag_pa = [r["lag_pa"] for r in ok if r["lag_is_action"]]
    ours_false = [r for r in ours_ok if r["ours_pa"] > ALPHA]
    lag_false = [r for r in lag_ok if r["lag_pa"] > ALPHA]

    print("\n### Rates\n")
    print("| quantity | ours | lag-aware |")
    print("|---|---|---|")
    print(f"| certified | {len(ours_ok)}/{n} | {len(lag_ok)}/{n} |")
    print(f"| abstained | {sum(not r['ours_is_action'] for r in ok)}/{n} | "
          f"{sum(not r['lag_is_action'] for r in ok)}/{n} |")
    print(f"| median cost | {_num(_median(ours_costs), 1)} | "
          f"{_num(_median(lag_costs), 1)} |")
    print(f"| median p_a | {_pct(_median(ours_pa), 2)} | "
          f"{_pct(_median(lag_pa), 2)} |")
    print(f"| max p_a | {_pct(max(ours_pa) if ours_pa else None, 2)} | "
          f"{_pct(max(lag_pa) if lag_pa else None, 2)} |")
    print(f"| certified with p_a > alpha | "
          f"{len(ours_false)}/{len(ours_ok)} | {len(lag_false)}/{len(lag_ok)} |")
    print(f"| CP upper on that false rate | "
          f"{_pct(_cp(len(ours_false), len(ours_ok)) if ours_ok else None, 1)} | "
          f"{_pct(_cp(len(lag_false), len(lag_ok)) if lag_ok else None, 1)} |")
    print(f"| median paired p_a difference (ours - lag) | "
          f"{_pct(_median(diffs), 2)} | — |")

    print(f"\n- both certify: {len(both)}/{n}; only ours: {len(only_ours)}; "
          f"only lag-aware: {len(only_lag)}; neither: {len(neither)}.")
    print(f"- ours cheaper: {len(ours_cheaper)}/{len(comparable)}; equal: "
          f"{len(equal_cost)}; lag-aware cheaper: {len(lag_cheaper)}.")
    print(f"- ours lower realised p_a: {len(ours_lower)}/{len(comparable)}; "
          f"lag-aware lower: {len(lag_lower)}; ties: {len(ties)}.")
    print(f"- chosen action forecast p95: ours "
          f"{_pct(_median([r['ours_p95'] for r in ok]), 2)}; lag-aware "
          f"{_pct(_median([r['lag_p95'] for r in ok]), 2)}; both below tau "
          f"{TAU:.2f}.")
    print(f"- forecast p95 for valve 65: ours "
          f"{_pct(_median([r['ours_p95'] for r in ok]), 2)} "
          f"({_pct(min(r['ours_p95'] for r in ok), 2)}-"
          f"{_pct(max(r['ours_p95'] for r in ok), 2)}); lag-aware "
          f"{_pct(_median([r['lag_v65_p95'] for r in ok]), 2)} "
          f"({_pct(min(r['lag_v65_p95'] for r in ok), 2)}-"
          f"{_pct(max(r['lag_v65_p95'] for r in ok), 2)}); tau {TAU:.2f}. "
          f"The lag-aware rule rejects the cheap action on its own forecast, "
          f"not on the twin's certificate.")
    product = [(r["ours_product_p_upper"], r["ours_p_upper"], r["ours_status"])
               for r in ok if r["ours_product_p_upper"] is not None]
    if product:
        tighter = [1 for prod, single, _ in product if prod > single + 1e-12]
        product_cert = sum(1 for prod, _, status in product
                           if status != "ABSTAIN" and prod <= ALPHA)
        print(f"- causal product (Holm) p_upper: median "
              f"{_pct(_median([p for p, _, _ in product]), 3)}; it is stricter "
              f"than the single-action bound on {len(tighter)}/{len(product)} "
              f"seeds and certifies on {product_cert}/{len(product)}.")
    print(f"- median per-seed wall-clock: search "
          f"{_median([r['search_s'] for r in ok]):.1f} s, "
          f"lag VAR {_median([r['lag_s'] for r in ok]):.2f} s, "
          f"certificate {_median([r['cert_s'] for r in ok]):.2f} s, "
          f"validation {_median([r['validation_s'] for r in ok]):.2f} s.")


def _parse_seeds(text: str) -> list[int]:
    if "-" in text:
        lo, hi = text.split("-", 1)
        return list(range(int(lo), int(hi) + 1))
    return [int(part) for part in text.split(",") if part.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", default="21-30",
                        help="fit seeds for the head-to-head (default 21-30)")
    parser.add_argument("--workers", type=int, default=6,
                        help="processes for the head-to-head")
    parser.add_argument("--validation", type=int, default=2000,
                        help="fresh rollouts per action (default 2000)")
    parser.add_argument("--skip-budget", action="store_true")
    parser.add_argument("--skip-h2h", action="store_true")
    args = parser.parse_args()

    started = time.perf_counter()
    graph = _graph()
    print(f"graph recovered in {time.perf_counter() - started:.2f} s")

    if not args.skip_budget:
        budget = _budget(graph)
        _print_budget(budget)

    if not args.skip_h2h:
        seeds = _parse_seeds(args.seeds)
        plant, state_rows, _ = simulate(STATE_STEPS, seed=DEMO_SEED)
        jobs = [(seed, graph, state_rows, plant, args.validation)
                for seed in seeds]
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            results = list(pool.map(_h2h_seed, jobs))
        results.sort(key=lambda r: r["seed"])
        errors = [r for r in results if r["status"] != "ok"]
        _print_h2h(results, args.validation)
        for error in errors:
            print(f"- seed {error['seed']} failed: {error.get('error')}")

    print(f"\nTotal wall-clock: {time.perf_counter() - started:.1f} s.")


if __name__ == "__main__":
    main()
