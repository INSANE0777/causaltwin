"""Nominal calibration for the plant's z-scored failure risk.

One nominal run fixes every channel's mean and standard deviation. The
simulator converts a reading into a z-score against that envelope, so a risk
of 0.03 means "nominal" regardless of the sensor's engineering units.

The calibration run is excited on purpose: a channel that never moves in
nominal operation would get a degenerate std and poison every z-score.

Two passes, because one is not enough. The plant's risk intercept is derived
from the input channels' statistics, so a plant that starts without a
calibration file runs at a bootstrap intercept. Recording `failure_risk`
there would ship a distribution no production run ever sees. The first pass
fixes only the input channels (supply_temp, pressure are independent of the
intercept), publishes them, and the second pass then runs at the production
operating point and records everything.
"""

from __future__ import annotations

import json
from pathlib import Path

CALIB_PATH = Path(__file__).resolve().parents[1] / "calib.json"
STD_FLOOR = 1e-6


def zscore(value: float, stats: dict[str, float]) -> float:
    """(value - mean) / std; a constant channel contributes nothing.

    The std floor here only matters for a hand-edited calib.json: calibrate()
    already floors recorded stds at STD_FLOOR, so a true 0 < std < 1e-6 cannot
    come out of it.
    """
    if stats["std"] == 0:
        return 0.0
    return (value - stats["mean"]) / max(stats["std"], STD_FLOOR)


def _stats(rows: list[dict[str, float]], variables: list[str]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for var in variables:
        values = [r[var] for r in rows]
        mean = sum(values) / len(values)
        std = (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5
        # A truly constant channel stays 0 so zscore() can ignore it.
        out[var] = {"mean": mean, "std": 0.0 if std == 0.0 else max(std, STD_FLOOR)}
    return out


def _write(stats: dict[str, dict[str, float]]) -> None:
    CALIB_PATH.write_text(json.dumps(stats, indent=2), encoding="utf-8")


def calibrate(steps: int = 300, seed: int = 11) -> dict[str, dict[str, float]]:
    """Run nominal operation twice and write per-variable mean/std to calib.json."""
    # Lazy: sim.plant imports zscore from this module at import time.
    from sim.plant import HIDDEN, OBSERVED, Plant

    variables = OBSERVED + sorted(HIDDEN)

    # Pass 1: bootstrap, so calibration works before calib.json exists.
    first = Plant(seed=seed, drift=False, excite=True, allow_bootstrap=True)
    _write(_stats([first.step() for _ in range(steps)], variables))

    # Pass 2: same seed and settings, but now running at the real intercept.
    second = Plant(seed=seed, drift=False, excite=True)
    final = _stats([second.step() for _ in range(steps)], variables)
    _write(final)
    return final


if __name__ == "__main__":
    stats = calibrate()
    print(f"wrote {CALIB_PATH.name}: {len(stats)} channels")
