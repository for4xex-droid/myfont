"""工程5。フィット誤差、極値、丸め後の自己交差、開始点。"""

from __future__ import annotations

import pytest

from engine.latin.build import build_glyph
from engine.latin.load import load_resolved
from engine.latin.outline import _missing_extrema, fit_outline

_GATES = (("modern", "H"), ("modern", "O"), ("pop", "H"), ("pop", "O"))
_CLASSIC_FIT = (("classic", "O"), ("classic", "B"))


def _area(points: list[tuple[float, float]]) -> float:
    total = 0.0
    n = len(points)
    for index in range(n):
        nxt = points[(index + 1) % n]
        total += points[index][0] * nxt[1] - nxt[0] * points[index][1]
    return 0.5 * total


@pytest.mark.parametrize(("style", "glyph"), _GATES)
def test_fit_stays_within_the_error_and_keeps_extrema(style, glyph):
    resolved = load_resolved(glyph, style)
    paths = fit_outline(build_glyph(resolved), resolved.style)
    assert paths
    assert all(_missing_extrema(path) == 0 for path in paths)


@pytest.mark.parametrize(
    ("style", "glyph", "limit"),
    (
        ("pop", "H", 16),
        ("pop", "S", 32),
        ("modern", "H", 12),
        ("modern", "O", 12),
        ("pop", "O", 12),
    ),
)
def test_on_curve_points_stay_near_the_corners_and_extrema(style, glyph, limit):
    resolved = load_resolved(glyph, style)
    paths = fit_outline(build_glyph(resolved), resolved.style)
    assert paths
    assert all(len(path.segs) <= limit for path in paths)


@pytest.mark.parametrize(("style", "glyph"), _CLASSIC_FIT)
def test_classic_round_keeps_extrema_on_curve(style, glyph):
    resolved = load_resolved(glyph, style)
    paths = fit_outline(build_glyph(resolved), resolved.style)
    assert paths
    assert all(_missing_extrema(path) == 0 for path in paths)


@pytest.mark.parametrize(("style", "glyph"), _GATES)
def test_fitted_contours_start_at_the_lowest_point_and_wind(style, glyph):
    resolved = load_resolved(glyph, style)
    paths = fit_outline(build_glyph(resolved), resolved.style)
    origins = []
    areas = []
    for path in paths:
        points = path.on_curve_points()
        lowest = min(points, key=lambda point: (point[1], point[0]))
        assert points[0] == lowest
        origins.append(lowest)
        areas.append(_area(points))
    assert origins == sorted(origins, key=lambda point: (point[1], point[0]))
    outer = max(range(len(areas)), key=lambda index: abs(areas[index]))
    assert areas[outer] > 0.0
    assert all(area < 0.0 for index, area in enumerate(areas) if index != outer)


def _near(points, axis, extreme, tol):
    if axis == 0:
        return [point for point in points if abs(point[0] - extreme) <= tol]
    return [point for point in points if abs(point[1] - extreme) <= tol]


def test_round_glyphs_keep_one_node_at_each_extremum():
    """O Q の左右、0 の天地、C の天地に、極点以外の節を溜めない。"""
    style = load_resolved("O", "modern").style
    outer = fit_outline(build_glyph(load_resolved("O", "modern")), style)[0].on_curve_points()
    assert len(outer) == 4
    q_outer = fit_outline(build_glyph(load_resolved("Q", "modern")), style)[0].on_curve_points()
    equator = [point for point in q_outer if abs(point[1] - 350.0) < 30.0]
    assert len(equator) == 2
    zero = fit_outline(build_glyph(load_resolved("zero", "modern")), style)
    inner = next(path for path in zero if _area(path.on_curve_points()) < 0.0)
    crown = inner.on_curve_points()
    assert len(_near(crown, 1, min(point[1] for point in crown), 18.0)) == 1
    assert len(_near(crown, 1, max(point[1] for point in crown), 18.0)) == 1
    pts = fit_outline(build_glyph(load_resolved("C", "modern")), style)[0].on_curve_points()
    assert len(_near(pts, 1, max(point[1] for point in pts), 12.0)) == 1
    assert len(_near(pts, 1, min(point[1] for point in pts), 12.0)) == 1


def test_s_spine_is_not_a_five_point_cluster():
    """S の背の内側に、5点が一塊にならない。"""
    path = fit_outline(build_glyph(load_resolved("S", "modern")), load_resolved("S", "modern").style)[0]
    points = path.on_curve_points()
    for point in points:
        crowd = [
            other
            for other in points
            if abs(other[0] - point[0]) < 90.0 and abs(other[1] - point[1]) < 90.0
        ]
        assert len(crowd) < 5

