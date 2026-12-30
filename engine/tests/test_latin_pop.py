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
    # 横棒の内側の縁。Z の接合は接線の曲線なので、孤立した逆折れは残さない。
    levels = {
        "A": [0.22 * cap - bar] * 2,
        "4": [0.42 * cap + half],
        "Z": [],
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
            # 接線でつないだ接合は、連続して凹む。孤立した逆折れではない。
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


def _outer_turns(outline, limit: float):
    """外側の輪郭で、limit より鋭く逆へ折れる点。"""
    found = []
    for contour, hole in zip(outline.contours, outline.holes):
        if hole:
            continue
        ring = list(contour)
        if len(ring) > 2 and (ring[0] - ring[-1]).length() < 1e-6:
            ring = ring[:-1]
        count = len(ring)
        for index in range(count):
            before = ring[index - 1]
            point = ring[index]
            after = ring[(index + 1) % count]
            incoming = point - before
            outgoing = after - point
            if incoming.length() < 0.5 or outgoing.length() < 0.5:
                continue
            turn = math.degrees(math.atan2(incoming.cross(outgoing), incoming.dot(outgoing)))
            if turn < limit:
                found.append((round(point.x, 1), round(point.y, 1), round(turn, 1)))
    return found


@pytest.mark.parametrize("ch", "69ZG")
def test_pop_join_is_not_a_sharp_cusp(ch):
    """柄と碗、斜画と横棒、横棒の下面は、尖った折り返しで会わない。"""
    outline = build_glyph(load_resolved(glyph_name(ch), "pop"))
    assert _outer_turns(outline, -70.0) == []


def test_pop_z_bar_joins_are_not_notched():
    """Z の斜画と横棒の内側は、切り欠きに見える折れを残さない。"""
    outline = build_glyph(load_resolved("Z", "pop"))
    assert _outer_turns(outline, -40.0) == []


def _ink_ys(outline, x: float) -> list[float]:
    ys: list[float] = []
    for contour in outline.contours:
        ring = list(contour)
        for start, end in pairwise(ring + ring[:1]):
            if (start.x - x) * (end.x - x) > 0.0 or abs(end.x - start.x) < 1e-9:
                continue
            t = (x - start.x) / (end.x - start.x)
            if 0.0 <= t < 1.0:
                ys.append(start.y + (end.y - start.y) * t)
    ys.sort()
    return ys


def _aperture_gaps(outline, *, six: bool) -> list[float]:
    xs = [point.x for point in outline.contours[0]]
    gaps = []
    for x in range(int(min(xs)) + 10, int(max(xs)) - 10, 20):
        ys = _ink_ys(outline, float(x))
        if len(ys) != 6:
            continue
        gaps.append(ys[4] - ys[3] if six else ys[2] - ys[1])
    return gaps


def test_pop_six_nine_apertures_stay_open():
    """6 と 9 の柄の下のあきは、幹の半分より広く残す。"""
    resolved = load_resolved("six", "pop")
    stem = resolved.pen.stem * resolved.style.cap_height
    six = _aperture_gaps(build_glyph(resolved), six=True)
    nine = _aperture_gaps(build_glyph(load_resolved("nine", "pop")), six=False)
    assert six and nine
    assert sorted(six)[len(six) // 2] >= stem * 0.55
    assert sorted(nine)[len(nine) // 2] >= stem * 0.55


def _bar_thickness(resolved):
    return resolved.pen.stem * resolved.style.cap_height * resolved.pen.bar_ratio


def test_pop_two_base_matches_the_curve_width():
    """2 の底の横棒は、上のカーブの右端まで伸ばす。"""
    resolved = load_resolved("two", "pop")
    outline = build_glyph(resolved)
    curve_right = max(point.x for contour in outline.contours for point in contour)
    base = _runs(outline, _bar_thickness(resolved) / 2.0)[0]
    assert base[1] >= curve_right - 8.0


def test_pop_five_bar_matches_the_belly_width():
    """5 の上の横棒は、腹のカーブの右端まで伸ばす。"""
    resolved = load_resolved("five", "pop")
    outline = build_glyph(resolved)
    belly_right = max(point.x for contour in outline.contours for point in contour)
    bar = _runs(outline, resolved.style.cap_height - _bar_thickness(resolved) / 2.0)[0]
    assert bar[1] >= belly_right - 8.0


def test_pop_two_base_join_flows():
    """碗から底の横棒へ入る段差を、孤立した折れとして残さない。"""
    resolved = load_resolved("two", "pop")
    outline = build_glyph(resolved)
    bar = resolved.pen.stem * resolved.style.cap_height / 2.0 * resolved.pen.bar_ratio
    hits = []
    ring = list(outline.contours[0])
    if len(ring) > 2 and (ring[0] - ring[-1]).length() < 1e-6:
        ring = ring[:-1]
    count = len(ring)
    for index in range(count):
        point = ring[index]
        if abs(point.y - 2.0 * bar) > 8.0 or point.x > outline.advance / 2.0:
            continue
        incoming = point - ring[index - 1]
        outgoing = ring[(index + 1) % count] - point
        if incoming.length() < 0.5 or outgoing.length() < 0.5:
            continue
        turn = math.degrees(math.atan2(incoming.cross(outgoing), incoming.dot(outgoing)))
        if turn < -20.0:
            hits.append((round(point.x, 1), round(point.y, 1), round(turn, 1)))
    assert hits == []


def test_pop_four_bar_pierces_the_stem():
    """4 の横棒は縦棒を突き抜け、右へ出る。出は幹の 0.26 より広い。"""
    outline = build_glyph(load_resolved("four", "pop"))
    stem = max(_runs(outline, 80), key=lambda run: run[1] - run[0])
    bar = max(_runs(outline, 0.42 * 700), key=lambda run: run[1] - run[0])
    stem_width = load_resolved("four", "pop").pen.stem * 700
    assert bar[1] > stem[1] + stem_width * 0.26


def test_pop_four_bar_reaches_the_diagonal_left():
    """4 の横棒は斜画の左端まで届く。斜画だけが横棒の左へ残らない。"""
    outline = build_glyph(load_resolved("four", "pop"))
    bar = max(_runs(outline, 0.42 * 700), key=lambda run: run[1] - run[0])
    glyph_left = min(point.x for contour in outline.contours for point in contour)
    assert bar[0] <= glyph_left + 8.0


def test_pop_four_bar_left_does_not_outrun_the_diagonal():
    """4 の横棒の左は斜画を受ける長さに留め、斜画より大きく左へは出さない。"""
    outline = build_glyph(load_resolved("four", "pop"))
    bar = max(_runs(outline, 0.42 * 700), key=lambda run: run[1] - run[0])
    diagonal_left = min(point.x for point in outline.contours[0] if point.y > 372.0)
    assert diagonal_left <= bar[0] + 32.0


def test_pop_four_counter_is_wider_than_a_slit():
    """太い幹でも、4 の三角の穴は潰れない。"""
    resolved = load_resolved("four", "pop")
    outline = build_glyph(resolved)
    assert outline.hole_count == 1
    hole = next(contour for contour, hole in zip(outline.contours, outline.holes) if hole)
    width = max(point.x for point in hole) - min(point.x for point in hole)
    stem = resolved.pen.stem * resolved.style.cap_height
    assert width > stem * 0.7


def _hole_box(outline):
    hole = next(contour for contour, hole in zip(outline.contours, outline.holes) if hole)
    return (
        min(point.x for point in hole),
        min(point.y for point in hole),
        max(point.x for point in hole),
        max(point.y for point in hole),
    )


def test_pop_r_shares_the_p_bowl():
    """R の碗は P と同じ高さに座る。脚のために碗を下げない。"""
    bowl = _hole_box(build_glyph(load_resolved("P", "pop")))
    r_bowl = _hole_box(build_glyph(load_resolved("R", "pop")))
    assert r_bowl[1] == pytest.approx(bowl[1], abs=1.0)
    assert r_bowl[3] == pytest.approx(bowl[3], abs=1.0)


def test_pop_r_leg_joins_are_not_sharp_cusps():
    """脚は幹と碗の下面へ、尖った折り返しで入らない。"""
    outline = build_glyph(load_resolved("R", "pop"))
    assert _outer_turns(outline, -70.0) == []


def test_pop_r_leg_leaves_from_under_the_bowl():
    """R は P の碗の下から脚が出る。幹の途中まで脚を張り付けない。"""
    resolved = load_resolved("R", "pop")
    bowl = build_glyph(load_resolved("P", "pop"))
    outline = build_glyph(resolved)
    stem = resolved.pen.stem * resolved.style.cap_height
    stem_right = _runs(bowl, 100)[0][1]
    bowl_bottom = min(
        point.y for point in bowl.contours[0] if point.x > stem_right + 8
    )
    assert len(_runs(outline, bowl_bottom - stem * 0.5)) >= 2


def test_pop_r_diagonal_starts_right_of_the_stem():
    """斜めの棒は、縦の棒から少し右に離れた所から出る。"""
    resolved = load_resolved("R", "pop")
    bowl = build_glyph(load_resolved("P", "pop"))
    outline = build_glyph(resolved)
    stem = resolved.pen.stem * resolved.style.cap_height
    stem_right = _runs(bowl, 100)[0][1]
    bowl_bottom = min(
        point.y for point in bowl.contours[0] if point.x > stem_right + 8
    )
    runs = _runs(outline, bowl_bottom - 8)
    assert len(runs) >= 2
    assert runs[0][1] == pytest.approx(stem_right, abs=stem * 0.1)
    assert runs[1][0] > stem_right + 8.0


def test_pop_k_crotch_opens_within_a_stem():
    """腕と脚は、幹の右縁で会ったあと、幹1本分の高さまでに分かれる。"""
    resolved = load_resolved("K", "pop")
    outline = build_glyph(resolved)
    cap = resolved.style.cap_height
    stem = resolved.pen.stem * cap
    meet = next(stroke for stroke in resolved.skeleton.strokes if stroke.id == "arm").knots[0].y
    assert len(_runs(outline, meet * cap + stem)) == 2


def test_pop_six_nine_keep_white_under_the_round_end():
    """太い丸端の下に白を残す。"""
    six_resolved = load_resolved("six", "pop")
    nine_resolved = load_resolved("nine", "pop")
    six_outline = build_glyph(six_resolved)
    nine_outline = build_glyph(nine_resolved)
    stem = six_resolved.pen.stem * six_resolved.style.cap_height
    six_hole = next(contour for contour, hole in zip(six_outline.contours, six_outline.holes) if hole)
    nine_hole = next(contour for contour, hole in zip(nine_outline.contours, nine_outline.holes) if hole)
    six = _runs(six_outline, max(point.y for point in six_hole) + stem - 1.0)
    nine = _runs(nine_outline, min(point.y for point in nine_hole) - stem + 1.0)
    assert len(six) == 2 and six[1][0] - six[0][1] > 0.0
    assert len(nine) == 2 and nine[1][0] - nine[0][1] > 0.0


def test_pop_g_keeps_the_square_bar_ends():
    """横棒の角は丸めない。"""
    outline = build_glyph(load_resolved("G", "pop"))
    ring = list(outline.contours[0])
    if len(ring) > 2 and (ring[0] - ring[-1]).length() < 1e-6:
        ring = ring[:-1]
    squares = []
    count = len(ring)
    for index in range(count):
        incoming = ring[index] - ring[index - 1]
        outgoing = ring[(index + 1) % count] - ring[index]
        if incoming.length() < 0.5 or outgoing.length() < 0.5:
            continue
        turn = math.degrees(math.atan2(incoming.cross(outgoing), incoming.dot(outgoing)))
        if abs(abs(turn) - 90.0) < 1.0:
            squares.append(round(ring[index].y, 1))
    assert len(squares) >= 2


def test_pop_nine_matches_six_rotated():
    """ポップの 9 は、6 をキャップ中央で 180° 回したもの。"""
    six = build_glyph(load_resolved("six", "pop"))
    nine = build_glyph(load_resolved("nine", "pop"))
    ink = [point for contour in six.contours for point in contour]
    cx = (min(point.x for point in ink) + max(point.x for point in ink)) / 2.0
    cy = load_resolved("six", "pop").style.cap_height / 2.0
    spun = [
        (2.0 * cx - point.x, 2.0 * cy - point.y)
        for contour in six.contours
        for point in contour
    ]
    for contour in nine.contours:
        for point in list(contour)[::4]:
            nearest = min(math.hypot(point.x - x, point.y - y) for x, y in spun)
            assert nearest <= 1.5
