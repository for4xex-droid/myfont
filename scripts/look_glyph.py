"""骨格を直すあいだ、1字ずつ速く見る。塗りと節点を並べる。

cd engine && PYTHONPATH=src .venv/bin/python ../scripts/look_glyph.py five three [--style modern]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine" / "src"))

from engine.latin.build import build_glyph
from engine.latin.load import load_resolved
from engine.latin.outline import fit_outline

OUT = ROOT / "proofs" / "latin" / "_look" / "iter"
SCALE = 0.6
PAD = 40


def _curve(path) -> list[tuple[float, float]]:
    cursor = path.start
    poly = [cursor]
    for seg in path.segs:
        if seg[0] == "L":
            cursor = (seg[1], seg[2])
            poly.append(cursor)
            continue
        p1, p2, p3 = (seg[1], seg[2]), (seg[3], seg[4]), (seg[5], seg[6])
        for step in range(1, 33):
            t = step / 32.0
            u = 1.0 - t
            poly.append(
                (
                    u**3 * cursor[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0],
                    u**3 * cursor[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1],
                )
            )
        cursor = p3
    return poly


def render(name: str, style: str) -> Path:
    resolved = load_resolved(name, style)
    outline = build_glyph(resolved)
    paths = fit_outline(outline, resolved.style)
    width = int(outline.advance * SCALE) + PAD * 2
    height = int(860 * SCALE) + PAD * 2
    image = Image.new("RGB", (width * 2, height), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    base = PAD + int(780 * SCALE)

    def xy(x: float, y: float, ox: float = 0.0) -> tuple[float, float]:
        return (ox + PAD + x * SCALE, base - y * SCALE)

    for ox in (0.0, float(width)):
        for y in (0.0, 700.0):
            draw.line([xy(-60, y, ox), xy(outline.advance + 60, y, ox)], fill=(210, 210, 210))
    order = sorted(zip(paths, outline.holes), key=lambda item: item[1])
    for path, hole in order:
        draw.polygon([xy(*p) for p in _curve(path)], fill=(255, 255, 255) if hole else (0, 0, 0))
    for path in paths:
        poly = [xy(*p, float(width)) for p in _curve(path)]
        draw.line(poly + poly[:1], fill=(0, 0, 0), width=1)
        for x, y in path.on_curve_points():
            cx, cy = xy(x, y, float(width))
            draw.ellipse((cx - 3, cy - 3, cx + 3, cy + 3), fill=(200, 30, 30))
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = len(list(OUT.glob(f"{style}_{name}_*.png")))
    target = OUT / f"{style}_{name}_{stamp:02d}.png"
    image.save(target)
    counts = [len(path.on_curve_points()) for path in paths]
    print(target, "contours", outline.contour_count, "holes", outline.hole_count, "on", counts)
    return target


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="+")
    parser.add_argument("--style", default="modern")
    args = parser.parse_args()
    for name in args.names:
        render(name, args.style)


if __name__ == "__main__":
    main()
