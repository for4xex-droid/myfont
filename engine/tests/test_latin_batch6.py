"""モダンの Q。他の様式には足さない。"""

from __future__ import annotations

import math
import tempfile
from itertools import pairwise
from pathlib import Path

import pytest

from engine.curve_fit import (
    _polyline_extrema,
    detect_corners,
)
from engine.latin.build import build_glyph
from engine.latin.compile import build_style, outline_gap
from engine.latin.gate import overshoot_violations
from engine.latin.load import load_resolved, load_style, styles_dir
from engine.latin.outline import fit_outline


def _ring(contour):
    pts = list(contour)
    if len(pts) > 1 and (pts[0] - pts[-1]).length() < 1e-6:
        return pts[:-1]
    return pts


def _outer(outline):
    return _ring(
        next(
            contour
            for contour, hole in zip(outline.contours, outline.holes)
            if not hole
        )
    )


def _hole(outline):
    return _ring(
        next(contour for contour, hole in zip(outline.contours, outline.holes) if hole)
    )


def _hausdorff(left, right) -> float:
    def directed(source, target) -> float:
        worst = 0.0
        for point in source:
            nearest = min(
                math.hypot(point.x - other.x, point.y - other.y) for other in target
            )
            worst = max(worst, nearest)
        return worst

    return max(directed(left, right), directed(right, left))


def _distance_to(points, target) -> float:
    worst = 0.0
    for point in points:
        nearest = min(
            math.hypot(point.x - other.x, point.y - other.y) for other in target
        )
        worst = max(worst, nearest)
    return worst


def test_other_styles_do_not_define_q():
    """クラシックとシックにはまだ入れない。ポップの幅は暫定で入っている。"""
    for name in ("classic", "chic"):
        style = load_style(styles_dir() / f"{name}.yaml")
        assert "Q" not in style.proportions


def test_q_hole_matches_o_and_the_outer_edge_away_from_the_tail():
    q = build_glyph(load_resolved("Q", "modern"))
    o = build_glyph(load_resolved("O", "modern"))
    assert q.contour_count == 2
    assert q.hole_count == 1
    assert _hausdorff(_hole(q), _hole(o)) <= 1.0
    # 尾の出ている右下以外は、O の外縁の上。
    away = [point for point in _outer(q) if point.x < 560.0 or point.y > 220.0]
    assert away
    assert _distance_to(away, _outer(o)) <= 1.0


def test_q_tail_is_a_flat_stem_outside_the_counter():
    resolved = load_resolved("Q", "modern")
    outline = build_glyph(resolved)
    outer = _outer(outline)
    hole = _hole(outline)
    stem = resolved.style.pen.stem * resolved.style.cap_height
    ymin = min(point.y for point in outer)
    assert ymin > resolved.style.vertical["descender"]
    assert ymin < -resolved.style.overshoot["round"] * resolved.style.cap_height
    tip = min(range(len(outer)), key=lambda index: outer[index].y)

    def _to_corner(index: int, step: int):
        count = len(outer)
        here = index
        direction = None
        for _ in range(count):
            nxt = (here + step) % count
            edge = outer[nxt] - outer[here]
            if edge.length() < 1e-6:
                break
            unit = edge.normalized()
            if direction is not None and unit.dot(direction) < 0.995:
                break
            direction = unit
            here = nxt
        return outer[here]

    ends = (_to_corner(tip, 1), _to_corner(tip, -1))
    span = min((end - outer[tip] for end in ends), key=lambda edge: edge.length())
    side = max((end - outer[tip] for end in ends), key=lambda edge: edge.length())
    assert span.length() == pytest.approx(stem, abs=2.0)
    cosine = abs(span.x * side.x + span.y * side.y) / (span.length() * side.length())
    assert cosine < 0.05
    # 尾の先は穴の外。穴そのものは O と同じなので、中を横切っていない。
    tip = min(outer, key=lambda point: point.y)
    crossings = 0
    for start, end in pairwise(hole + hole[:1]):
        if (start.y > tip.y) == (end.y > tip.y):
            continue
        x = start.x + (end.x - start.x) * (tip.y - start.y) / (end.y - start.y)
        if x > tip.x:
            crossings += 1
    assert crossings % 2 == 0


def test_q_overshoot_stays_round_on_the_bowl():
    resolved = load_resolved("Q", "modern")
    outline = build_glyph(resolved)
    assert overshoot_violations(outline, resolved) == []
    cap = resolved.style.cap_height
    limit = resolved.style.overshoot["round"] * cap
    assert max(point.y for point in _outer(outline)) == pytest.approx(
        cap + limit, abs=1.0
    )


def test_q_meets_the_on_curve_budget():
    resolved = load_resolved("Q", "modern")
    outline = build_glyph(resolved)
    paths = fit_outline(outline, resolved.style)
    corner = float(resolved.style.curve["corner_deg"])
    for contour, path in zip(outline.contours, paths, strict=True):
        points = [(point.x, point.y) for point in _ring(contour)]
        pins = set(detect_corners(points, angle_deg=corner, min_sep_upm=10.0))
        pins.update(_polyline_extrema(points))
        assert len(path.on_curve_points()) <= max(12, len(pins))


@pytest.fixture(scope="module")
def compiled():
    root = Path(tempfile.mkdtemp())
    return build_style("modern", glyphs=("Q",), out_dir=root)


def test_shipped_ttf_stays_on_the_design(compiled):
    resolved = load_resolved("Q", "modern")
    design = fit_outline(build_glyph(resolved), resolved.style)
    worst, mean = outline_gap(design, compiled["ttf"], "Q")
    assert worst <= 1.0
    assert 0.0 <= mean <= 0.3
