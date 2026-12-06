"""モダンのライニング数字 1–9。0 と他の様式には足さない。"""

from __future__ import annotations

import math
import tempfile
from itertools import pairwise
from pathlib import Path

import pytest

from engine.curve_fit import _polyline_extrema, detect_corners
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
_HOLES = {"1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "6": 1, "7": 0, "8": 2, "9": 1}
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
    for name in ("classic", "chic", "pop"):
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


@pytest.mark.parametrize("ch", tuple(_NAMES))
def test_digit_has_no_reverse_bend_or_spare_node(ch):
    resolved = _resolved(ch)
    outline = build_glyph(resolved)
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
        # 2° を少し超えて角の角度未満の逆折れは白鳥の首。角の角度以上は角で、残してよい。
        corner = float(resolved.style.curve["corner_deg"])
        mild = []
        count = len(ring)
        for index, turn in enumerate(_turns(ring)):
            if not (2.0 < abs(turn) < corner and turn * sign < 0.0):
                continue
            prev = ring[index - 1]
            point = ring[index]
            nxt = ring[(index + 1) % count]
            # 2 UPM 未満の辺は、弧の標本が作る折れ。見える裂け目ではない。
            if min((point - prev).length(), (nxt - point).length()) < 2.0:
                continue
            mild.append(turn)
        assert mild == []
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


def test_two_diagonal_is_one_straight_stem():
    """斜画の両縁は、基線の腕から弧まで、折れも段も無い一本の直線。太さは幹。"""
    paths = _fitted("2")
    points = [point for path in paths for point in path.on_curve_points()]
    # 腕の天と弧のあいだに、斜画の途中の節が無い。
    between = [
        point for point in points if 140.0 < point[1] < 330.0 and point[0] > 220.0
    ]
    assert between == []
    # 腕の天で斜画が始まる二つの点と、弧に当たる点。二本の直線のあいだの幅。
    tops = sorted(
        (point for point in points if 70.0 < point[1] < 100.0),
        key=lambda point: point[0],
    )
    assert len(tops) >= 4
    inner0, outer0 = tops[1], tops[-2]
    above = [point for point in points if point[1] > 350.0 and point[0] > 250.0]
    outer1 = min(
        above, key=lambda point: math.hypot(point[0] - outer0[0], point[1] - outer0[1])
    )
    run = math.hypot(outer1[0] - outer0[0], outer1[1] - outer0[1])
    assert run > 50.0
    cross = abs(
        (inner0[0] - outer0[0]) * (outer1[1] - outer0[1])
        - (inner0[1] - outer0[1]) * (outer1[0] - outer0[0])
    )
    assert cross / run == pytest.approx(91.0, abs=2.0)


def _filled(ring, x: float, y: float) -> bool:
    inside = False
    count = len(ring)
    for index, start in enumerate(ring):
        end = ring[(index + 1) % count]
        if (start.y > y) == (end.y > y) or abs(end.y - start.y) < 1e-12:
            continue
        cross = start.x + (y - start.y) / (end.y - start.y) * (end.x - start.x)
        if x < cross:
            inside = not inside
    return inside


def _diagonal_miters(ring):
    """斜画の長い縁が弧に当たる点。斜辺は下の腕へ向かい、端は弧側。"""
    count = len(ring)
    found = []
    for index, point in enumerate(ring):
        if not 250.0 < point.y < 620.0:
            continue
        prev = ring[index - 1]
        nxt = ring[(index + 1) % count]
        v1x, v1y = point.x - prev.x, point.y - prev.y
        v2x, v2y = nxt.x - point.x, nxt.y - point.y
        inbound, outbound = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
        if inbound < 1e-6 or outbound < 1e-6:
            continue
        down_in = inbound >= 120.0 and prev.y < point.y - 40.0
        down_out = outbound >= 120.0 and nxt.y < point.y - 40.0
        if not down_in and not down_out:
            continue
        turn = math.degrees(math.atan2(v1x * v2y - v1y * v2x, v1x * v2x + v1y * v2y))
        found.append((index, turn, down_in))
    return found


def _miter_gap(ring, index: int) -> float:
    """斜辺と弧が一つの点で会わなければ、そのあいだの距離。"""
    count = len(ring)
    point = ring[index]
    gap = 0.0
    for step in (1, -1):
        mid = ring[(index + step) % count]
        far = ring[(index + 2 * step) % count]
        near = math.hypot(mid.x - point.x, mid.y - point.y)
        span = math.hypot(far.x - mid.x, far.y - mid.y)
        if near < 1e-6 or near > 80.0 or span < 1e-6:
            continue
        v1x, v1y = mid.x - point.x, mid.y - point.y
        v2x, v2y = far.x - mid.x, far.y - mid.y
        turn = abs(
            math.degrees(math.atan2(v1x * v2y - v1y * v2x, v1x * v2x + v1y * v2y))
        )
        if turn > 70.0:
            gap = max(gap, math.hypot(far.x - point.x, far.y - point.y))
    return gap


def _miter_probe(ring, index: int) -> tuple[float, float]:
    """留めのすぐ内側。輪郭が反時計回りなら進行方向の左。"""
    count = len(ring)
    point = ring[index]
    prev = ring[index - 1]
    nxt = ring[(index + 1) % count]
    ix, iy = point.x - prev.x, point.y - prev.y
    ox, oy = nxt.x - point.x, nxt.y - point.y
    il, ol = math.hypot(ix, iy), math.hypot(ox, oy)
    ix, iy, ox, oy = ix / il, iy / il, ox / ol, oy / ol
    area = sum(
        ring[i].x * ring[(i + 1) % count].y - ring[(i + 1) % count].x * ring[i].y
        for i in range(count)
    )
    side = 1.0 if area > 0.0 else -1.0
    nx = (-iy + -oy) * side
    ny = (ix + ox) * side
    length = math.hypot(nx, ny) or 1.0
    return point.x + nx / length * 3.0, point.y + ny / length * 3.0


def test_two_diagonal_meets_the_arc_at_a_miter():
    """斜画と弧は一本の画の角で留まる。両縁の折れは 30° 以上で、あいだに白の三角は無い。"""
    outline = _built("2")
    assert outline.contour_count == 1
    ring = _ring(outline.contours[0])
    miters = _diagonal_miters(ring)
    assert len(miters) == 2
    corner = float(_resolved("2").style.curve["corner_deg"])
    for index, turn, _down in miters:
        assert abs(turn) >= corner
        assert _miter_gap(ring, index) <= 0.5
        probe = _miter_probe(ring, index)
        assert _filled(ring, *probe)


def test_four_junction_has_no_gap():
    """斜画と横棒と幹の内縁は一点で会い、その高さの水平断面に隙間が無い。"""
    outline = _built("4")
    assert outline.contour_count == 1
    assert outline.hole_count == 0
    points = [point for path in _fitted("4") for point in path.on_curve_points()]
    stem_left = min(point[0] for point in points if point[1] <= 1.0)
    # 横棒の天は幹の左縁まで届く。届かないと、斜画とのあいだに白が残る。
    arm_top = [
        point
        for point in points
        if 0.42 * _CAP + 20.0 < point[1] < 0.42 * _CAP + 60.0
        and point[0] < stem_left + 5.0
    ]
    assert arm_top
    assert max(point[0] for point in arm_top) == pytest.approx(stem_left, abs=1.0)
    runs = _runs(outline, 0.42 * _CAP)
    assert len(runs) == 1


def test_five_outer_left_is_one_vertical():
    """横棒の左端と幹の外縁は同じ垂直線。途中で横に段が無い。"""
    points = [point for path in _fitted("5") for point in path.on_curve_points()]
    cap_points = [point for point in points if point[1] >= _CAP - 1.0]
    assert cap_points
    left = min(point[0] for point in cap_points)
    # キャップから碗が右へ曲がるまで、左のオンカーブ点は同じ x。横へ段を踏まない。
    edge = [point for point in points if point[1] >= 250.0 and point[0] <= left + 2.0]
    assert len(edge) >= 2
    assert max(point[0] for point in edge) - min(point[0] for point in edge) <= 1.0
    jog = [
        point
        for point in points
        if abs(point[1] - min(item[1] for item in edge)) <= 2.0
        and point[0] <= left + 20.0
    ]
    assert max(point[0] for point in jog) - min(point[0] for point in jog) <= 1.0


def test_three_pinches_at_the_waist():
    outline = _built("3")

    def right(y: float) -> float:
        runs = _runs(outline, y)
        assert runs
        return max(run[1] for run in runs)

    assert right(0.70 * _CAP) > right(0.50 * _CAP) + 12.0
    assert right(0.30 * _CAP) > right(0.50 * _CAP) + 12.0


def test_four_arm_is_not_the_bar_height():
    outline = _built("4")
    assert outline.hole_count == 0
    ys = [point.y for contour in outline.contours for point in contour]
    assert max(ys) == pytest.approx(_CAP, abs=1.0)
    assert min(ys) == pytest.approx(0.0, abs=1.0)
    # 左では斜画がキャップ側にあり、この高さにある墨は横棒だけ。
    left = min(point.x for contour in outline.contours for point in contour)
    probe = left + 55.0
    band = [
        y
        for y in range(180, 460)
        if any(a <= probe <= b for a, b in _runs(outline, float(y)))
    ]
    assert band
    assert (min(band) + max(band)) / 2.0 == pytest.approx(0.42 * _CAP, abs=4.0)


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


def test_eight_bowls_have_the_same_width():
    outline = _built("8")

    def span(y: float) -> float:
        runs = _runs(outline, y)
        return max(run[1] for run in runs) - min(run[0] for run in runs)

    assert span(0.75 * _CAP) == pytest.approx(span(0.25 * _CAP), abs=4.0)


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
