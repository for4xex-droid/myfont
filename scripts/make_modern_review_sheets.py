"""モダンの全37字を、書き出した OTF から1字ずつ大きく描く。目視の確認用。

cd engine && PYTHONPATH=src .venv/bin/python ../scripts/make_modern_review_sheets.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import freetype
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine" / "src"))

from engine.latin.build import build_glyph
from engine.latin.compile import build_style, skeleton_name
from engine.latin.glyphset import glyph_name
from engine.latin.load import load_resolved
from engine.latin.outline import fit_outline
from engine.latin.sheet import _font

OUT = ROOT / "proofs" / "latin" / "_look" / "review"
CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/"
PPEM = 360
PAD = 60
NODE_SCALE = 0.5


def _render(face: freetype.Face, ch: str) -> Image.Image:
    face.load_char(ch, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
    bitmap = face.glyph.bitmap
    metrics = face.glyph.metrics
    advance = metrics.horiAdvance / 64.0
    ascender = int(face.size.ascender / 64.0)
    descender = int(-face.size.descender / 64.0)
    width = int(max(advance, bitmap.width + face.glyph.bitmap_left)) + PAD * 2
    height = ascender + descender + PAD * 2
    image = Image.new("L", (width, height), 255)
    if bitmap.width and bitmap.rows:
        ink = Image.frombytes("L", (bitmap.width, bitmap.rows), bytes(bitmap.buffer))
        ink = Image.eval(ink, lambda v: 255 - v)
        image.paste(ink, (PAD + face.glyph.bitmap_left, PAD + ascender - face.glyph.bitmap_top))
    draw = ImageDraw.Draw(image)
    baseline = PAD + ascender
    cap = PAD + ascender - int(700 * PPEM / 1000)
    for y in (baseline, cap):
        draw.line([(0, y), (width, y)], fill=200)
    return image.convert("RGB")


def _curve(path) -> list[tuple[float, float]]:
    cursor = path.start
    poly = [cursor]
    for seg in path.segs:
        if seg[0] == "L":
            cursor = (seg[1], seg[2])
            poly.append(cursor)
            continue
        p1, p2, p3 = (seg[1], seg[2]), (seg[3], seg[4]), (seg[5], seg[6])
        for step in range(1, 25):
            t = step / 24.0
            u = 1.0 - t
            poly.append(
                (
                    u**3 * cursor[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0],
                    u**3 * cursor[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1],
                )
            )
        cursor = p3
    return poly


def _nodes(ch: str) -> Image.Image:
    resolved = load_resolved(skeleton_name(ch), "modern")
    outline = build_glyph(resolved)
    paths = fit_outline(outline, resolved.style)
    width = int(outline.advance * NODE_SCALE) + PAD * 2
    height = int(1000 * NODE_SCALE) + PAD * 2
    image = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    base = PAD + int(800 * NODE_SCALE)

    def xy(x: float, y: float) -> tuple[float, float]:
        return (PAD + x * NODE_SCALE, base - y * NODE_SCALE)

    for y in (0.0, 700.0):
        draw.line([xy(-100, y), xy(outline.advance + 100, y)], fill=(210, 210, 210))
    for path in paths:
        draw.line([xy(*point) for point in _curve(path)] + [xy(*path.start)], fill=(0, 0, 0), width=1)
        for x, y in path.on_curve_points():
            cx, cy = xy(x, y)
            draw.ellipse((cx - 3, cy - 3, cx + 3, cy + 3), fill=(200, 30, 30))
    return image


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        built = build_style("modern", glyphs=tuple(CHARS), out_dir=Path(tmp))
        face = freetype.Face(str(built["otf"]))
        face.set_pixel_sizes(0, PPEM)
        label = _font(28)
        for ch in CHARS:
            filled = _render(face, ch)
            traced = _nodes(ch)
            width = filled.width + traced.width + PAD
            height = max(filled.height, traced.height) + 50
            sheet = Image.new("RGB", (width, height), (255, 255, 255))
            sheet.paste(filled, (0, 50))
            sheet.paste(traced, (filled.width + PAD, 50))
            ImageDraw.Draw(sheet).text((PAD, 10), f"modern  '{ch}'  ({glyph_name(ch)})", font=label, fill=(0, 0, 0))
            path = OUT / f"{glyph_name(ch)}.png"
            sheet.save(path)
            print(path)


if __name__ == "__main__":
    main()
