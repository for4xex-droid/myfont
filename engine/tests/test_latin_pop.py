"""工程8。ポップも、収録する墨のある字をすべて組む。"""

import math
from itertools import pairwise

import pytest

from engine.latin.build import build_glyph
from engine.latin.gate import overshoot_violations
from engine.latin.glyphset import REQUIRED_CHARS, glyph_name
from engine.latin.load import load_resolved
from engine.latin.outline import fit_violations

INK = tuple(ch for ch in REQUIRED_CHARS if not ch.isspace())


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
    return [(xs[index], xs[index + 1]) for index in range(0, len(xs) - 1, 2)]


def _radius(resolved) -> float:
    return resolved.style.metrics["apex_round"] * resolved.style.pen.stem * resolved.style.cap_height


def _circle_chord(radius: float, dy: float) -> float:
    return 2.0 * math.sqrt(2.0 * radius * dy - dy * dy)


@pytest.mark.parametrize("ch", INK)
def test_pop_ink_sits_on_the_style_bands(ch):
    """丸い端も、様式が許す縦の帯の中に収まる。"""
    resolved = load_resolved(glyph_name(ch), "pop")
    assert overshoot_violations(build_glyph(resolved), resolved) == []


@pytest.mark.parametrize("ch", INK)
def test_pop_builds_every_ink_glyph(ch):
    """幅が決まっている字と同じように、輪郭の数と字幅が骨格どおりになる。"""
    resolved = load_resolved(glyph_name(ch), "pop")
    outline = build_glyph(resolved)
    assert outline.contour_count == resolved.skeleton.expect_contours
    assert outline.hole_count == resolved.skeleton.expect_holes
    assert outline.advance > 0


def test_pop_a_top_is_the_style_circle():
    """天の丸い先端は、V の先端と同じ円を上下に反転する。"""
    resolved = load_resolved("A", "pop")
    outline = build_glyph(resolved)
    cap = resolved.style.cap_height
    peak = cap + resolved.style.overshoot["apex"] * cap
    radius = _radius(resolved)
    ymax = max(point.y for contour in outline.contours for point in contour)
    assert ymax == pytest.approx(peak, abs=1.0)
    dy = 20.0
    runs = _runs(outline, ymax - dy)
    assert len(runs) == 1
    assert runs[0][1] - runs[0][0] == pytest.approx(_circle_chord(radius, dy), abs=1.5)


def test_pop_m_valley_is_the_style_circle():
    resolved = load_resolved("M", "pop")
    outline = build_glyph(resolved)
    radius = _radius(resolved)
    tip = -resolved.style.overshoot["apex"] * resolved.style.cap_height
    ymin = min(point.y for contour in outline.contours for point in contour)
    assert ymin == pytest.approx(tip, abs=1.0)
    dy = 2.0
    runs = _runs(outline, ymin + dy)
    assert len(runs) == 1
    assert runs[0][1] - runs[0][0] == pytest.approx(_circle_chord(radius, dy), abs=1.5)


def test_pop_m_tops_are_the_style_circle():
    resolved = load_resolved("M", "pop")
    outline = build_glyph(resolved)
    cap = resolved.style.cap_height
    peak = cap + resolved.style.overshoot["apex"] * cap
    radius = _radius(resolved)
    ymax = max(point.y for contour in outline.contours for point in contour)
    assert ymax == pytest.approx(peak, abs=1.0)
    dy = 2.0
    runs = _runs(outline, ymax - dy)
    assert len(runs) == 2
    for run in runs:
        assert run[1] - run[0] == pytest.approx(_circle_chord(radius, dy), abs=1.5)


def test_pop_n_tips_are_the_style_circle():
    resolved = load_resolved("N", "pop")
    outline = build_glyph(resolved)
    cap = resolved.style.cap_height
    radius = _radius(resolved)
    peak = cap + resolved.style.overshoot["apex"] * cap
    tip = -resolved.style.overshoot["apex"] * cap
    ys = [point.y for contour in outline.contours for point in contour]
    assert max(ys) == pytest.approx(peak, abs=1.0)
    assert min(ys) == pytest.approx(tip, abs=1.0)
    dy = 2.0
    for y in (max(ys) - dy, min(ys) + dy):
        runs = _runs(outline, y)
        assert len(runs) == 1
        assert runs[0][1] - runs[0][0] == pytest.approx(_circle_chord(radius, dy), abs=1.5)


def test_pop_m_feet_are_stem_circles():
    """幹の足は、ポップの他の字と同じ半円。直角の切り口にはしない。"""
    resolved = load_resolved("M", "pop")
    outline = build_glyph(resolved)
    half = resolved.style.pen.stem * resolved.style.cap_height / 2.0
    runs = _runs(outline, 2.0)
    assert len(runs) == 3
    want = _circle_chord(half, 2.0)
    assert runs[0][1] - runs[0][0] == pytest.approx(want, abs=1.5)
    assert runs[2][1] - runs[2][0] == pytest.approx(want, abs=1.5)


def test_pop_n_feet_are_stem_circles():
    resolved = load_resolved("N", "pop")
    outline = build_glyph(resolved)
    cap = resolved.style.cap_height
    half = resolved.style.pen.stem * cap / 2.0
    want = _circle_chord(half, 2.0)
    low = _runs(outline, 2.0)
    high = _runs(outline, cap - 2.0)
    assert len(low) == 2
    assert len(high) == 2
    assert low[0][1] - low[0][0] == pytest.approx(want, abs=1.5)
    assert high[1][1] - high[1][0] == pytest.approx(want, abs=1.5)


def test_pop_w_legs_share_one_thickness():
    """四本の脚は同じ傾きなので、同じ高さの幅も揃う。"""
    outline = build_glyph(load_resolved("W", "pop"))
    runs = _runs(outline, 350.0)
    assert len(runs) == 4
    widths = [run[1] - run[0] for run in runs]
    assert max(widths) - min(widths) < 8.0


def test_pop_w_outer_feet_keep_their_round_tops():
    outline = build_glyph(load_resolved("W", "pop"))
    assert sum(abs(p.y - 700) < 1e-4 for p in outline.contours[0]) == 2


@pytest.mark.parametrize("ch", INK)
def test_pop_no_isolated_reverse_bend(ch):
    """横棒との交点と連続した腰の曲がりを、孤立した逆折れと区別する。"""
    resolved = load_resolved(glyph_name(ch), "pop")
    outline = build_glyph(resolved)
    cap = resolved.style.cap_height
    half = resolved.pen.stem * cap / 2
    bar = half * resolved.pen.bar_ratio
    # 横棒の内側の縁。Z は丸い端の弦が交わるので標本のずれを含む。
    levels = {
        "A": [0.22 * cap - bar] * 2,
        "2": [2 * bar],
        "4": [0.42 * cap + half],
        "Z": [2 * bar, cap - 2 * bar],
    }
    hits = []
    for contour in outline.contours:
        ring = list(contour)
        if ring[0] == ring[-1]:
            ring.pop()
        winding = math.copysign(1, sum(a.cross(b) for a, b in pairwise(ring + ring[:1])))
        edges = [b - a for a, b in pairwise(ring + ring[:1])]
        turns = [winding * math.degrees(math.atan2(edges[i-1].cross(e), edges[i-1].dot(e)))
                 for i, e in enumerate(edges)]
        for i, turn in enumerate(turns):
            if not -70 < turn < -2 or min(edges[i-1].length(), edges[i].length()) < 2:
                continue
            if ch == "B" and -3.1 < turn and ring[i].x > outline.advance * 0.8:
                # 承認済みの右腰。接続点から連続して凹む区間だけを区別する。
                if any(
                    all(turns[(i + step * j) % len(turns)] < 0 for j in range(1, 4))
                    for step in (-1, 1)
                ):
                    continue
            hits.append(ring[i].y)
    expected = levels.get(ch, [])
    assert sorted(hits) == pytest.approx(expected, abs=0.2)


@pytest.mark.parametrize("ch", "1457")
def test_pop_joined_top_has_no_notch(ch):
    resolved = load_resolved(glyph_name(ch), "pop")
    outline = build_glyph(resolved)
    for depth in (0.5, 2, 10, 20, 40):
        assert len(_runs(outline, resolved.style.cap_height - depth)) == 1


def test_pop_k_both_diagonals_reach_the_bands():
    resolved = load_resolved("K", "pop")
    outline = build_glyph(resolved)
    right = [p.y for p in outline.contours[0] if p.x > outline.advance / 2]
    assert min(right) == pytest.approx(0, abs=1)
    assert max(right) == pytest.approx(resolved.style.cap_height, abs=1)


def test_pop_five_stem_flows_into_belly():
    outline = build_glyph(load_resolved("five", "pop"))
    assert not _reverse_bends(outline, 329, band=30)


@pytest.mark.parametrize("ch", "A69")
def test_pop_diagonal_and_hooks_fit(ch):
    resolved = load_resolved(glyph_name(ch), "pop")
    assert fit_violations(build_glyph(resolved), resolved.style) == []


def test_pop_four_fits_inside_the_node_budget():
    resolved = load_resolved("four", "pop")
    assert fit_violations(build_glyph(resolved), resolved.style) == []


def test_pop_s_fits_inside_the_node_budget():
    """誤差 0.6 はそのまま、一本の曲線で足りる節だけを落とす。"""
    resolved = load_resolved("S", "pop")
    assert fit_violations(build_glyph(resolved), resolved.style) == []


@pytest.mark.parametrize("ch", "CGK")
def test_pop_cgk_fits_inside_the_node_budget(ch):
    """誤差 0.6 と下限 12 はそのまま、一本で足りる区間は割らない。"""
    resolved = load_resolved(glyph_name(ch), "pop")
    assert fit_violations(build_glyph(resolved), resolved.style) == []


@pytest.mark.parametrize("ch", "R35")
def test_pop_spare_nodes_fit_inside_the_budget(ch):
    """誤差 0.6 と下限 12 はそのまま、要らない節だけを落とす。"""
    resolved = load_resolved(glyph_name(ch), "pop")
    assert fit_violations(build_glyph(resolved), resolved.style) == []


def test_pop_hook_and_belly_openings():
    # J の折り返しと 5 の横棒の下に、24 px でも 1 px 分の白を残す。
    hook = _runs(build_glyph(load_resolved("J", "pop")), 165)
    assert len(hook) == 2 and hook[1][0] - hook[0][1] >= 1000 / 24
    five = build_glyph(load_resolved("five", "pop"))
    assert len(_runs(five, 510)) == 1
    assert _runs(five, 510)[0][1] < five.advance / 2


def _reverse_bends(outline, y: float, band: float = 80.0, limit: float = 2.0):
    """y の近くで、輪郭が limit 度より鋭く逆へ折れる点。"""
    found = []
    for contour in outline.contours:
        ring = list(contour)
        if len(ring) > 2 and (ring[0] - ring[-1]).length() < 1e-6:
            ring = ring[:-1]
        count = len(ring)
        for index in range(count):
            point = ring[index]
            if abs(point.y - y) > band:
                continue
            before = ring[index - 1]
            after = ring[(index + 1) % count]
            incoming = point - before
            outgoing = after - point
            if incoming.length() < 0.5 or outgoing.length() < 0.5:
                continue
            turn = math.degrees(math.atan2(incoming.cross(outgoing), incoming.dot(outgoing)))
            if -140.0 < turn < -limit:
                found.append((round(point.x, 1), round(point.y, 1), round(turn, 1)))
    return found


@pytest.mark.parametrize("ch", ("M", "N", "W"))
def test_pop_round_cap_meets_the_diagonal(ch):
    """丸い先端と斜画は接する。赤道で角にしない。"""
    resolved = load_resolved(ch, "pop")
    outline = build_glyph(resolved)
    cap = resolved.style.cap_height
    radius = _radius(resolved)
    over = resolved.style.overshoot["apex"] * cap
    for center_y in (-over + radius, cap + over - radius):
        assert _reverse_bends(outline, center_y) == []


def test_pop_w_peak_is_the_style_circle():
    resolved = load_resolved("W", "pop")
    outline = build_glyph(resolved)
    cap = resolved.style.cap_height
    peak = cap + resolved.style.overshoot["apex"] * cap
    radius = _radius(resolved)
    ymax = max(point.y for contour in outline.contours for point in contour)
    assert ymax == pytest.approx(peak, abs=1.0)
    dy = 2.0
    runs = _runs(outline, ymax - dy)
    assert len(runs) == 1
    assert runs[0][1] - runs[0][0] == pytest.approx(_circle_chord(radius, dy), abs=1.5)
