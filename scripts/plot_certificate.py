r"""Plot the certificate audit: bound vs realised exceedance, and the control.
Reads the raw `scripts/audit_certificate.py` output and writes a dependency-free
SVG.  The left panel is the check the certificate makes: each point is one
state at one tau, x = the reported `p_upper`, y = the fresh-validation estimate
of `p_a = P(L > tau)`.  A valid one-sided bound sits on or below the diagonal;
the horizontal line is `alpha = 0.05`.  The right panel is the negative control:
the old `p95 <= tau` rule counted as a certificate on the same states and the
same validation sample; it must produce false certificates where the model is
optimistic.

Usage:
    .\.venv\Scripts\python.exe scripts\plot_certificate.py
    .\.venv\Scripts\python.exe scripts\plot_certificate.py --json docs/certification.json --out docs/certification-sweep.svg
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
TAUS = ("0.30", "0.25", "0.20", "0.18", "0.15")


def _json_key(tau: str) -> str:
    return str(float(tau))

COLORS = {
    "0.30": "#d9a441",
    "0.25": "#8fb59a",
    "0.20": "#6f9fb5",
    "0.18": "#c9875f",
    "0.15": "#98a09a",
}
W, H = 1040, 560


def _key(chosen: list) -> str:
    return str(tuple((str(k), float(v)) for k, v in sorted(chosen)))


def _points(data: dict) -> list[tuple[float, float, str]]:
    points: list[tuple[float, float, str]] = []
    for row in data["per_seed"]:
        for tau in TAUS:
            new = row["new"].get(_json_key(tau))
            if not new or new.get("chosen") is None or new.get("p_upper") is None:
                continue
            p_a = row["validation"][_key(new["chosen"])].get(_json_key(tau))
            if p_a is None:
                continue
            points.append((float(new["p_upper"]), float(p_a), tau))
    return points


def _sx(value: float, lo: float, hi: float, left: float, width: float) -> float:
    return left + (value - lo) / (hi - lo) * width


def _sy(value: float, lo: float, hi: float, top: float, height: float) -> float:
    return top + height - (value - lo) / (hi - lo) * height


def render(data: dict) -> str:
    points = _points(data)
    ceiling = max([0.06] + [x for x, _, _ in points] + [y for _, y, _ in points])
    # Keep the axes readable: round up to the next 0.01.
    ceiling = (int(ceiling * 100) + 1) / 100.0

    left, top, width, height = 70, 70, 470, 400
    x0, x1 = 0.0, ceiling
    y0, y1 = 0.0, ceiling
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" font-family="ui-monospace, Consolas, monospace">',
        '<rect width="100%" height="100%" fill="#0f1211"/>',
        f'<text x="{left}" y="32" fill="#ece7db" font-size="17">'
        'Twin certificate vs fresh validation</text>',
        f'<text x="{left}" y="52" fill="#98a09a" font-size="11">'
        f'{data["n_seeds"]} independent states x 5 ceilings · '
        f'{data["validation_n"]} validation rollouts per certified action</text>',
    ]

    # --- left panel: p_upper vs p_a --------------------------------------
    parts += [
        f'<rect x="{left}" y="{top}" width="{width}" height="{height}" '
        'fill="#151918" stroke="#3a443e"/>',
    ]
    for i in range(7):
        value = ceiling * i / 6
        x = _sx(value, x0, x1, left, width)
        y = _sy(value, y0, y1, top, height)
        parts += [
            f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{top + height}" '
            'stroke="#222a26"/>',
            f'<line x1="{left}" y1="{y:.1f}" x2="{left + width}" y2="{y:.1f}" '
            'stroke="#222a26"/>',
            f'<text x="{x:.1f}" y="{top + height + 18}" fill="#5f6963" '
            f'font-size="10" text-anchor="middle">{value:.2f}</text>',
            f'<text x="{left - 8}" y="{y + 3:.1f}" fill="#5f6963" '
            f'font-size="10" text-anchor="end">{value:.2f}</text>',
        ]
    # diagonal y = x and alpha line
    parts += [
        f'<line x1="{_sx(x0, x0, x1, left, width):.1f}" '
        f'y1="{_sy(y0, y0, y1, top, height):.1f}" '
        f'x2="{_sx(x1, x0, x1, left, width):.1f}" '
        f'y2="{_sy(y1, y0, y1, top, height):.1f}" '
        'stroke="#98a09a" stroke-width="1" stroke-dasharray="5 4"/>',
        f'<line x1="{left}" y1="{_sy(0.05, y0, y1, top, height):.1f}" '
        f'x2="{left + width}" y2="{_sy(0.05, y0, y1, top, height):.1f}" '
        'stroke="#8fb59a" stroke-width="1" stroke-dasharray="2 4"/>',
        f'<text x="{left + width - 4}" y="{_sy(0.05, y0, y1, top, height) - 6:.1f}" '
        'fill="#8fb59a" font-size="10" text-anchor="end">alpha 0.05</text>',
    ]
    for p_upper, p_a, tau in points:
        cx = _sx(p_upper, x0, x1, left, width)
        cy = _sy(p_a, y0, y1, top, height)
        parts.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.4" '
            f'fill="{COLORS[tau]}" fill-opacity="0.78"/>')
    parts += [
        f'<text x="{left + width / 2:.1f}" y="{top + height + 40}" '
        'fill="#98a09a" font-size="11" text-anchor="middle">'
        'reported p_upper (Clopper-Pearson, Holm)</text>',
        f'<text x="20" y="{top + height / 2:.1f}" fill="#98a09a" font-size="11" '
        f'transform="rotate(-90 20 {top + height / 2:.1f})" text-anchor="middle">'
        'realised p_a (fresh validation)</text>',
    ]
    # legend
    lx, ly = left + 12, top + 12
    for tau in TAUS:
        parts += [
            f'<circle cx="{lx}" cy="{ly}" r="3.4" fill="{COLORS[tau]}"/>',
            f'<text x="{lx + 10}" y="{ly + 3}" fill="#98a09a" font-size="10">'
            f'tau {tau}</text>',
        ]
        ly += 15

    # --- right panel: negative control -----------------------------------
    bx, by, bw, bh = 635, 70, 360, 400
    parts += [
        f'<text x="{bx}" y="32" fill="#ece7db" font-size="15">'
        'Negative control: false certificates / 20</text>',
        f'<text x="{bx}" y="52" fill="#98a09a" font-size="11">'
        'same states, same fresh validation sample</text>',
        f'<rect x="{bx}" y="{by}" width="{bw}" height="{bh}" '
        'fill="#151918" stroke="#3a443e"/>',
    ]
    for i in range(6):
        value = 20 * i / 5
        y = _sy(value, 0, 20, by, bh)
        parts += [
            f'<line x1="{bx}" y1="{y:.1f}" x2="{bx + bw}" y2="{y:.1f}" '
            'stroke="#222a26"/>',
            f'<text x="{bx - 8}" y="{y + 3:.1f}" fill="#5f6963" font-size="10" '
            f'text-anchor="end">{value:.0f}</text>',
        ]
    group = bw / len(TAUS)
    for i, tau in enumerate(TAUS):
        new = data["table"][_json_key(tau)]["new"]["false_chosen"]
        old = data["table"][_json_key(tau)]["p95"]["false_chosen"]
        gx = bx + i * group + group * 0.12
        bar_w = group * 0.34
        for value, color, offset in ((new, "#8fb59a", 0.0),
                                     (old, "#f0604a", bar_w + 2)):
            h = value / 20.0 * bh
            parts.append(
                f'<rect x="{gx + offset:.1f}" y="{by + bh - h:.1f}" '
                f'width="{bar_w:.1f}" height="{h:.1f}" fill="{color}" '
                'fill-opacity="0.85"/>')
            if value:
                parts.append(
                    f'<text x="{gx + offset + bar_w / 2:.1f}" '
                    f'y="{by + bh - h - 5:.1f}" fill="{color}" font-size="10" '
                    f'text-anchor="middle">{value}</text>')
        parts.append(
            f'<text x="{bx + i * group + group / 2:.1f}" '
            f'y="{by + bh + 18}" fill="#5f6963" font-size="10" '
            f'text-anchor="middle">{tau}</text>')
    parts += [
        f'<text x="{bx + bw / 2:.1f}" y="{by + bh + 40}" fill="#98a09a" '
        'font-size="11" text-anchor="middle">tau</text>',
        f'<rect x="{bx}" y="{by + bh + 54}" width="10" height="10" fill="#8fb59a"/>',
        f'<text x="{bx + 16}" y="{by + bh + 63}" fill="#98a09a" font-size="10">'
        'twin certificate</text>',
        f'<rect x="{bx + 130}" y="{by + bh + 54}" width="10" height="10" fill="#f0604a"/>',
        f'<text x="{bx + 146}" y="{by + bh + 63}" fill="#98a09a" font-size="10">'
        'old model p95</text>',
    ]
    parts += [
        f'<text x="{bx}" y="{by + bh + 92}" fill="#98a09a" font-size="10">'
        f'tau 0.30: 0/20 false both rules - the model is conservative there.</text>',
        f'<text x="{bx}" y="{by + bh + 108}" fill="#98a09a" font-size="10">'
        'tau 0.25/0.20/0.18: the old rule fails, the twin does not.</text>',
    ]
    parts.append('</svg>')
    return "\n".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", default=str(ROOT / "docs" / "certification.json"))
    parser.add_argument("--out", default=str(ROOT / "docs" / "certification-sweep.svg"))
    args = parser.parse_args()
    data = json.loads(Path(args.json).read_text(encoding="utf-8"))
    points = _points(data)
    covered = sum(1 for p_upper, p_a, _ in points if p_upper >= p_a)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(data), encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size} bytes); "
          f"{covered}/{len(points)} bounds cover the validation estimate")


if __name__ == "__main__":
    main()
