"""モダンのライニング数字 1–9。0 と他の様式には足さない。"""

from __future__ import annotations

import math
import tempfile
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import pytest

from engine.curve_fit import _polyline_extrema, detect_corners
from engine.geometry import Vec2
from engine.latin.build import build_glyph
from engine.latin.compile import build_style, skeleton_name
from engine.latin.gate import overshoot_violations
from engine.latin.load import load_resolved, load_style, styles_dir
from engine.latin.outline import fit_outline

_CAP = 700.0
_NAMES = {
    "1": "one",
    "2": "two",
    "3": "three",
    "4": "four",
    "5": "five",
    "6": "six",
    "7": "seven",
    "8": "eight",
    "9": "nine",
}
_HOLES = {"1": 0, "2": 0, "3": 0, "4": 1, "5": 0, "6": 1, "7": 0, "8": 2, "9": 1}
_FLOOR = 2500.0


def _ring(contour):
    pts = list(contour)
    if len(pts) > 1 and (pts[0] - pts[-1]).length() < 1e-6:
        return pts[:-1]
    return pts


def _built(ch: str):
    return build_glyph(load_resolved(_NAMES[ch], "modern"))


def _resolved(ch: str):
    return load_resolved(_NAMES[ch], "modern")


def _runs(outline, y: float) -> list[tuple[float, float]]:
    xs: list[float] = []
    for contour in outline.contours:
        ring = list(contour)
        for start, end in pairwise(ring + ring[:1]):
            if (start.y - y) * (end.y - y) > 0.0 or abs(end.y - start.y) < 1e-9:
                continue
            t = (y - start.y) / (end.y - start.y)
            if 0.0 <= t < 1.0:
                xs.append(start.x + (end.x - start.x) * t)
    xs.sort()
    return [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2)]


def _turns(pts) -> list[float]:
    found = []
    count = len(pts)
    for index, point in enumerate(pts):
        prev = pts[index - 1]
        nxt = pts[(index + 1) % count]
        v1x, v1y = point.x - prev.x, point.y - prev.y
        v2x, v2y = nxt.x - point.x, nxt.y - point.y
        found.append(
            math.degrees(math.atan2(v1x * v2y - v1y * v2x, v1x * v2x + v1y * v2y))
        )
    return found


def _area(points) -> float:
    ring = list(points)
    signed = 0.0
    for start, end in pairwise(ring + ring[:1]):
        signed += start.x * end.y - end.x * start.y
    return abs(signed) / 2.0


def _line_line_turns(path) -> list[float]:
    if len(path.segs) < 2:
        return []
    ends = []
    cursor = path.start
    for seg in path.segs:
        cursor = (seg[1], seg[2]) if seg[0] == "L" else (seg[5], seg[6])
        ends.append(cursor)
    found = []
    for index, seg in enumerate(path.segs):
        if path.segs[index - 1][0] != "L" or seg[0] != "L":
            continue
        before = ends[index - 2]
        point = ends[index - 1]
        after = ends[index]
        v1x, v1y = point[0] - before[0], point[1] - before[1]
        v2x, v2y = after[0] - point[0], after[1] - point[1]
        found.append(
            abs(math.degrees(math.atan2(v1x * v2y - v1y * v2x, v1x * v2x + v1y * v2y)))
        )
    return found


def test_digit_requests_use_the_glyphset_name():
    """'1' も 'one' も同じ骨格。'0' は zero のまま。"""
    assert skeleton_name("0") == "zero"
    assert skeleton_name("1") == "one"
    assert skeleton_name("one") == "one"
    assert skeleton_name("9") == "nine"
    assert skeleton_name("H") == "H"


def test_other_styles_do_not_define_the_new_digits():
    """クラシックとシックにはまだ入れない。ポップの幅は暫定で入っている。"""
    for name in ("classic", "chic"):
        style = load_style(styles_dir() / f"{name}.yaml")
        for ch in _NAMES:
            assert ch not in style.proportions


@pytest.mark.parametrize("ch", tuple(_NAMES))
def test_digit_is_one_piece_with_the_right_holes(ch):
    resolved = _resolved(ch)
    outline = build_glyph(resolved)
    assert resolved.skeleton.glyph == ch
    assert resolved.skeleton.unicode == 0x30 + int(ch)
    assert outline.contour_count == 1 + _HOLES[ch]
    assert outline.hole_count == _HOLES[ch]
    assert outline.advance > 0
    assert overshoot_violations(outline, resolved) == []
    assert (
        max(point.y for contour in outline.contours for point in contour) <= _CAP + 14.0
    )
    assert min(point.y for contour in outline.contours for point in contour) >= -14.0


def _two_base_edge(resolved, outline):
    """2 の土台の左上から斜画の左縁との交点まで。合成前の二画から求める。"""
    body, base = resolved.skeleton.strokes

    def alone(stroke):
        skeleton = replace(resolved.skeleton, strokes=(stroke,))
        return build_glyph(replace(resolved, skeleton=skeleton))

    arm = alone(base).contours[0]
    top = max(p.y for p in arm)
    left = min(p.x for p in arm)
    curve = alone(body)
    # 各画を単独で組むと墨の左端が揃う。右端の肩を基準に斜画の位置を戻す。
    dx = max(p.x for p in outline.contours[0]) - max(p.x for p in curve.contours[0])
    x = _runs(curve, top)[0][0] + dx
    return Vec2(left, top), Vec2(x, top)


def _reverse_bends(outline, resolved):
    base = _two_base_edge(resolved, outline) if outline.glyph == "2" else None
    mild = []
    for contour in outline.contours:
        ring = _ring(contour)
        sign = (
            1.0
            if sum(
                ring[i].x * ring[(i + 1) % len(ring)].y
                - ring[(i + 1) % len(ring)].x * ring[i].y
                for i in range(len(ring))
            )
            > 0.0
            else -1.0
        )
        # 2° から 70°。1° 前後は弧の標本（C も同じ）。天井は corner の 30° ではなく、以前の 70°。
        count = len(ring)
        for index, turn in enumerate(_turns(ring)):
            if not (2.0 < abs(turn) < 70.0 and turn * sign < 0.0):
                continue
            prev = ring[index - 1]
            point = ring[index]
            nxt = ring[(index + 1) % count]
            # 2 UPM 未満の辺は、弧の標本が作る折れ。見える裂け目ではない。
            if min((point - prev).length(), (nxt - point).length()) < 2.0:
                continue
            # 合成時の浮動小数点誤差だけ許し、交点と土台の左上が隣接するときだけ除く。
            if (
                base is not None
                and (point - base[1]).length() < 1e-3
                and min((p - base[0]).length() for p in (prev, nxt)) < 1e-3
            ):
                continue
            mild.append(turn)
    return mild


def test_long_level_edge_does_not_hide_a_reverse_bend():
    """同じ画の途中に入れた凹みは、長い水平辺の隣でも検出する。"""
    resolved = _resolved("2")
    ring = tuple(
        Vec2(x, y) for x, y in ((0, 0), (150, 0), (150, 100), (90, 60), (0, 60))
    )
    outline = replace(build_glyph(resolved), contours=(ring,))
    assert _reverse_bends(outline, resolved) == pytest.approx(
        [-math.degrees(math.atan2(40, 60))]
    )


@pytest.mark.parametrize("ch", tuple(_NAMES))
def test_digit_has_no_reverse_bend_or_spare_node(ch):
    resolved = _resolved(ch)
    outline = build_glyph(resolved)
    assert _reverse_bends(outline, resolved) == []
    for path in fit_outline(outline, resolved.style):
        assert all(turn >= 1.0 for turn in _line_line_turns(path))


@pytest.mark.parametrize("ch", tuple(_NAMES))
def test_digit_meets_the_on_curve_budget(ch):
    resolved = _resolved(ch)
    outline = build_glyph(resolved)
    corner = float(resolved.style.curve["corner_deg"])
    for contour, path in zip(
        outline.contours, fit_outline(outline, resolved.style), strict=True
    ):
        points = [(point.x, point.y) for point in _ring(contour)]
        pins = set(detect_corners(points, angle_deg=corner, min_sep_upm=10.0))
        pins.update(_polyline_extrema(points))
        assert len(path.on_curve_points()) <= max(12, len(pins))


def test_one_has_a_flag_and_no_spike_above_the_cap():
    outline = _built("1")
    ys = [point.y for contour in outline.contours for point in contour]
    assert max(ys) == pytest.approx(_CAP, abs=1.0)
    assert min(ys) == pytest.approx(0.0, abs=1.0)
    stem = max(_runs(outline, _CAP * 0.5), key=lambda run: run[0])
    leftmost = min(point.x for contour in outline.contours for point in contour)
    assert stem[0] - leftmost >= 40.0
    # 旗は上半分にだけあり、下にはセリフが無い。
    assert len(_runs(outline, _CAP * 0.15)) == 1
    flag = next(
        stroke for stroke in _resolved("1").skeleton.strokes if stroke.id == "flag"
    )
    width = _resolved("1").style.proportions["1"] * _CAP
    dx = (flag.knots[-1].x - flag.knots[0].x) * width
    dy = (flag.knots[-1].y - flag.knots[0].y) * _CAP
    assert math.hypot(dx, dy) == pytest.approx(0.35 * _CAP, abs=20.0)


def _fitted(ch: str):
    resolved = _resolved(ch)
    return fit_outline(_built(ch), resolved.style)


def test_one_flag_stays_left_of_the_stem_and_drops():
    """旗は幹の天から左下だけ。幹の右縁より右に墨は無く、先はキャップより 120 以上低い。"""
    outline = _built("1")
    stem = max(_runs(outline, _CAP * 0.55), key=lambda run: run[1])
    right_edge = stem[1]
    ink = [point for contour in outline.contours for point in contour]
    assert max(point.x for point in ink) <= right_edge + 0.5
    # 幹の右縁はキャップまで垂直。
    for y in (0.75, 0.9, 0.98):
        here = max(_runs(outline, _CAP * y), key=lambda run: run[1])
        assert here[1] == pytest.approx(right_edge, abs=0.5)
    left_end = min(ink, key=lambda point: point.x)
    assert left_end.y <= _CAP - 120.0
    assert max(point.y for point in ink) <= _CAP + 0.5


def test_two_descends_smoothly_to_the_left_of_the_base():
    """右肩から滑らかに左下へ降り、底の横画の左寄りに入る。右肩に折れ角は無い。"""
    outline = _built("2")
    assert outline.contour_count == 1
    ink = [point for contour in outline.contours for point in contour]
    shoulder = max((point for point in ink if point.y > 0.62 * _CAP), key=lambda point: point.x)
    mid = max(
        (point for point in ink if 0.22 * _CAP < point.y < 0.42 * _CAP),
        key=lambda point: point.x,
    )
    assert mid.x < shoulder.x - 40.0
    left = min(point.x for point in ink)
    right = max(point.x for point in ink)
    near_base = [point for point in ink if 30.0 < point.y < 110.0]
    assert near_base
    assert min(point.x for point in near_base) < left + 0.45 * (right - left)
    outer = _ring(outline.contours[0])
    count = len(outer)
    for index, point in enumerate(outer):
        if point.y < 0.55 * _CAP or point.x < shoulder.x - 80.0:
            continue
        prev, nxt = outer[index - 1], outer[(index + 1) % count]
        turn = abs(_turns([prev, point, nxt])[1])
        assert turn < 45.0


def test_four_closes_a_triangle():
    """縦画の天から斜線が左下へ走り、横画の左端と三角形の穴を作る。横画は縦画より右へ出る。"""
    outline = _built("4")
    assert outline.contour_count == 2
    assert outline.hole_count == 1
    hole = _ring(next(contour for contour, flag in zip(outline.contours, outline.holes) if flag))
    top = max(hole, key=lambda point: point.y)
    left = min(hole, key=lambda point: point.x)
    assert top.y > 0.72 * _CAP
    assert top.x > left.x + 40.0
    ys = [point.y for contour in outline.contours for point in contour]
    assert max(ys) == pytest.approx(_CAP, abs=1.5)
    assert min(ys) == pytest.approx(0.0, abs=1.5)
    stem = max(_runs(outline, _CAP * 0.15), key=lambda run: run[0])
    bar = max(_runs(outline, 0.42 * _CAP), key=lambda run: run[1] - run[0])
    assert bar[1] > stem[1] + 4.0


def test_five_stem_stops_and_the_belly_flares():
    """短い縦画はキャップの 0.55 前後で止まり、そこから腹が右へ張る。"""
    outline = _built("5")
    assert outline.hole_count == 0
    cap_run = max(_runs(outline, 0.9 * _CAP), key=lambda run: run[1] - run[0])
    left = cap_run[0]
    ink = [point for contour in outline.contours for point in contour]
    edge = [point.y for point in ink if point.x <= left + 6.0]
    assert edge
    assert 0.42 * _CAP < min(edge) < 0.70 * _CAP
    belly = min(run[0] for run in _runs(outline, 0.32 * _CAP))
    assert belly > left + 25.0


def test_five_belly_turns_back_to_the_left():
    """腹は右で丸まり、底を回って左下の開いた端で終わる。四分円で止めない。"""
    outline = _built("5")
    ink = [point for contour in outline.contours for point in contour]
    left = min(point.x for point in ink)
    right = max(point.x for point in ink)
    low = _runs(outline, 0.15 * _CAP)
    assert len(low) == 2
    assert low[0][0] < left + 0.25 * (right - left)
    right_side = max(run[1] for run in _runs(outline, 0.32 * _CAP))
    assert right_side > right - 2.0


def test_three_pinches_at_the_waist():
    """右の背は上下の弧が合った一本で、内側を縦の直線で塞がない。"""
    outline = _built("3")
    assert outline.contour_count == 1
    assert outline.hole_count == 0
    assert len(_runs(outline, 0.62 * _CAP)) == 1
    assert len(_runs(outline, 0.38 * _CAP)) == 1
    assert len(_runs(outline, 0.50 * _CAP)) == 1

    def right(y: float) -> float:
        runs = _runs(outline, y)
        assert runs
        return max(run[1] for run in runs)

    assert right(0.70 * _CAP) > right(0.50 * _CAP) + 12.0
    assert right(0.30 * _CAP) > right(0.50 * _CAP) + 12.0


def test_three_arm_reaches_about_two_fifths_of_the_width():
    """中央の腕は左へ伸び、先は字幅のおよそ 35–45%。縦の塞ぎは無い。"""
    outline = _built("3")
    assert outline.hole_count == 0
    ink = [point for contour, flag in zip(outline.contours, outline.holes) if not flag for point in contour]
    left = min(point.x for point in ink)
    right = max(point.x for point in ink)
    runs = _runs(outline, 0.50 * _CAP)
    assert len(runs) == 1
    tip = (runs[0][0] - left) / (right - left)
    assert 0.35 <= tip <= 0.45




def test_seven_has_no_crossbar_and_stays_on_the_metrics():
    outline = _built("7")
    ys = [point.y for contour in outline.contours for point in contour]
    assert max(ys) == pytest.approx(_CAP, abs=1.0)
    assert min(ys) == pytest.approx(0.0, abs=1.0)
    assert len(_runs(outline, _CAP * 0.5)) == 1


def test_six_and_nine_holes_sit_on_opposite_sides():
    six = _built("6")
    nine = _built("9")
    eight = _built("8")

    def center(outline):
        hole = _ring(
            next(
                contour
                for contour, flag in zip(outline.contours, outline.holes)
                if flag
            )
        )
        return (
            sum(point.x for point in hole) / len(hole),
            sum(point.y for point in hole) / len(hole),
            _area(hole),
        )

    _sx, sy, sa = center(six)
    _nx, ny, na = center(nine)
    assert sa > _FLOOR
    assert na > _FLOOR
    assert sy < _CAP * 0.5 - 40.0
    assert ny > _CAP * 0.5 + 40.0
    holes = [
        _ring(contour) for contour, flag in zip(eight.contours, eight.holes) if flag
    ]
    assert len(holes) == 2
    areas = [_area(hole) for hole in holes]
    assert min(areas) > _FLOOR
    centers = [sum(point.y for point in hole) / len(hole) for hole in holes]
    assert min(centers) < _CAP * 0.5 - 20.0
    assert max(centers) > _CAP * 0.5 + 20.0


def test_eight_shares_one_waist_and_a_smaller_upper_bowl():
    """腰は横画1本。上の碗は下より少し小さい。"""
    outline = _built("8")
    assert outline.hole_count == 2
    holes = [_ring(contour) for contour, flag in zip(outline.contours, outline.holes) if flag]

    def width(hole) -> float:
        xs = [point.x for point in hole]
        return max(xs) - min(xs)

    upper = max(holes, key=lambda hole: sum(point.y for point in hole))
    lower = min(holes, key=lambda hole: sum(point.y for point in hole))
    assert width(lower) * 0.85 < width(upper) < width(lower) - 8.0
    stem = _resolved("8").style.pen.stem * _CAP
    gap = min(point.y for point in upper) - max(point.y for point in lower)
    assert gap == pytest.approx(stem, abs=10.0)


def test_nine_outline_matches_six_rotated():
    """9 の輪郭は、6 をキャップ中央で 180° 回したもの。

    当てはめたオンカーブ点は、同じ曲線の上でも肩の位置が最大 21 ずれる。
    ここでは輪郭そのものを比べる。
    """
    six = _built("6")
    nine = _built("9")
    ink = [point for contour in six.contours for point in contour]
    cx = (min(point.x for point in ink) + max(point.x for point in ink)) / 2.0
    cy = _CAP / 2.0
    spun = [
        (2.0 * cx - point.x, 2.0 * cy - point.y)
        for contour in six.contours
        for point in contour
    ]
    for contour in nine.contours:
        for point in list(contour)[::4]:
            nearest = min(math.hypot(point.x - x, point.y - y) for x, y in spun)
            assert nearest <= 1.5


@pytest.fixture(scope="module")
def compiled():
    root = Path(tempfile.mkdtemp())
    return build_style("modern", glyphs=tuple(_NAMES), out_dir=root)


@pytest.mark.parametrize("ch", tuple(_NAMES))
def test_shipped_ttf_stays_on_the_design(compiled, ch):
    resolved = _resolved(ch)
    design = fit_outline(build_glyph(resolved), resolved.style)
    from engine.latin.compile import outline_gap

    worst, mean = outline_gap(design, compiled["ttf"], _NAMES[ch])
    assert worst <= 1.0
    assert 0.0 <= mean <= 0.3


def test_one_by_either_name_compiles():
    root = Path(tempfile.mkdtemp())
    built = build_style("modern", glyphs=("one",), out_dir=root)
    from fontTools.ttLib import TTFont

    font = TTFont(built["ttf"])
    assert "one" in font.getGlyphOrder()
