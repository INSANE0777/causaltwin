"""Nominal calibration for the plant's z-scored failure risk.

One nominal run fixes every channel's mean and standard deviation. The
simulator converts a reading into a z-score against that envelope, so a risk
of 0.03 means "nominal" regardless of the sensor's engineering units.

The calibration run is excited on purpose: a channel that never moves in
nominal operation would get a degenerate std and poison every z-score.
"""

from __future__ import annotations

import json
from pathlib import Path

CALIB_PATH = Path(__file__).resolve().parents[1] / "calib.json"
STD_FLOOR = 1e-6


def zscore(value: float, stats: dict[str, float]) -> float:
    """(value - mean) / std; a constant channel contributes nothing."""
    if stats["std"] == 0:
        return 0.0
    return (value - stats["mean"]) / max(stats["std"], STD_FLOOR)


def calibrate(steps: int = 300, seed: int = 11) -> dict[str, dict[str, float]]:
    """Run nominal operation once and write per-variable mean/std to calib.json."""
    # Lazy: sim.plant imports zscore from this module at import time.
    from sim.plant import HIDDEN, OBSERVED, Plant

    # Bootstrap is the one legitimate use: the first calibration runs before
    # calib.json exists. Rows match simulate(fault_rate=0.0, drift=False, excite=True).
    plant = Plant(seed=seed, drift=False, excite=True, allow_bootstrap=True)
    rows = [plant.step() for _ in range(steps)]

    stats: dict[str, dict[str, float]] = {}
    for var in OBSERVED + sorted(HIDDEN):
        values = [r[var] for r in rows]
        mean = sum(values) / len(values)
        std = (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5
        # A truly constant channel stays 0 so zscore() can ignore it.
        stats[var] = {"mean": mean, "std": 0.0 if std == 0.0 else max(std, STD_FLOOR)}

    CALIB_PATH.write_text(json.dumps(stats, indent=2), encoding="utf-8")
    return stats


if __name__ == "__main__":
    stats = calibrate()
    print(f"wrote {CALIB_PATH.name}: {len(stats)} channels")
