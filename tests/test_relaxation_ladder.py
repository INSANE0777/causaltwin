import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import relaxation_ladder as rl  # noqa: E402
from sim.plant import simulate  # noqa: E402


def test_ladder_nominal_copy_is_bit_for_bit():
    _, expected, _ = simulate(400, seed=7, fault_rate=0.0, drift=False,
                              excite=True)
    assert rl.build_rows(400, 7) == expected


def test_degenerate_edge_reports_zero_not_division_error():
    rows = rl.build_rows(60, 7)
    for row in rows:
        row["compressor_duty"] = 1.0      # the clamp's saturated value
    stats = rl.edge_stats(rows)
    # A constant child has no residual, and a constant parent has no slope;
    # both are undefined associations, reported as zero rather than raising.
    assert stats[("supply_temp", "compressor_duty", 1)][3] == 0.0
    assert stats[("compressor_duty", "power_draw", 1)][3] == 0.0
    assert all(math.isfinite(r) for *_, r in stats.values())
