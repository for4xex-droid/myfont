"""工程7。パイロットでなく、モダンの組見本に使う全字を検査する。"""

import math

import pytest
from fontTools.ttLib import TTFont
from PIL import Image

from engine.geometry import Vec2
from engine.latin import outline as fitting
from engine.latin import proof
from engine.latin.build import GlyphOutline, build_glyph
from engine.latin.compile import build_style, outline_gap
from engine.latin.gate import (
    metric_violations,
    overshoot_violations,
    side_gaps,
    stem_set_violations,
)
from engine.latin.glyphset import REQUIRED_CHARS, glyph_name
from engine.latin.load import load_resolved
from engine.latin.outline import _missing_extrema, _signed_area, fit_outline

INK = tuple(ch for ch in REQUIRED_CHARS if not ch.isspace())


def test_full_proof_covers_every_ink_glyph():
    assert set("".join(proof.FULL_LINES)) == set(INK)
    assert "MNWK" in proof.FULL_LINES


def test_long_label_leaves_space_before_the_sample(monkeypatch):
    sample = Image.new("RGB", (120, 48), "black")
    monkeypatch.setattr(proof, "render_line", lambda *_: sample)
    text = "ABCDEFGHIJKLMN"
    sheet = proof.render_contact({"modern": None}, (48,), lines=(text,))
    end = 8 + proof._font(18).getbbox(f"モダン {text}  48px")[2]
    assert sheet.width - sample.width >= end + 12


@pytest.fixture(scope="module")
def outlines():
    result = {}
    for ch in INK:
        resolved = load_resolved(glyph_name(ch), "modern")
        result[ch] = resolved, build_glyph(resolved)
    return result


@pytest.mark.parametrize("ch", INK)
def test_modern_geometry(outlines, ch):
    resolved, outline = outlines[ch]
    assert outline.glyph == ch
    assert resolved.skeleton.unicode == ord(ch)
    assert outline.contour_count == resolved.skeleton.expect_contours
    assert outline.hole_count == resolved.skeleton.expect_holes
    assert outline.advance > 0
    assert min(side_gaps(outline)) >= 0
    assert overshoot_violations(outline, resolved) == []
    assert metric_violations(outline, resolved.style) == []


def test_modern_stems_as_one_set(outlines):
    assert stem_set_violations({ch: o for ch, (_, o) in outlines.items()}) == []


@pytest.mark.parametrize("ch", ("O", "Q", "U", "3", "5", "6", "9"))
def test_closer_fit_is_kept_when_the_node_count_matches(ch):
    """節点数が同じときも、誤差 0.6 以内の当てはめを採る。"""
    resolved = load_resolved(glyph_name(ch), "modern")
    assert fitting.fit_violations(build_glyph(resolved), resolved.style) == []


def test_spine_inflections_count_toward_the_node_budget():
    """S の背の変曲点は節になる。予算は角と極値に変曲点を足して数える。"""
    resolved = load_resolved("S", "modern")
    outline = build_glyph(resolved)
    ring = [(p.x, p.y) for p in outline.contours[0]]
    assert fitting._anchor_budget(ring, 30, 12) == 14
    assert fitting._anchor_budget(list(reversed(ring)), 30, 12) == 14
    assert fitting.fit_violations(outline, resolved.style) == []


def test_small_wobble_does_not_add_nodes():
    # 左へ曲がる途中の 0.57° の逆振れは、変曲点を二つ増やさない。
    chain = [(0, 0), (10, 0), (20, 1), (30, 1.9), (40, 4)]
    assert fitting._inflections(chain) == 0


def test_a_plain_arc_has_no_inflection():
    ring = [(math.cos(t / 40 * math.pi), math.sin(t / 40 * math.pi)) for t in range(41)]
    assert fitting._inflections([(100 * x, 100 * y) for x, y in ring]) == 0


def test_integer_controls_hold_the_diagonal_within_the_limit():
    """丸めた制御点が 0.6 を超えるときは、近くの整数で誤差が収まる方を採る。"""
    resolved = load_resolved(glyph_name("2"), "modern")
    assert fitting.fit_violations(build_glyph(resolved), resolved.style) == []


@pytest.mark.parametrize("ch", ("V", "W", "4"))
def test_line_corner_moves_one_unit_to_cover_the_source(ch):
    """直線の角は、元の点列から 0.6 を超えるとき 1 単位だけ動かす。"""
    resolved = load_resolved(glyph_name(ch), "modern")
    assert fitting.fit_violations(build_glyph(resolved), resolved.style) == []


def test_fit_audit_measures_rounding_against_the_original_limit():
    style = load_resolved("H", "modern").style

    def square(offset):
        ring = tuple(
            Vec2(x + offset, y + offset)
            for x, y in ((0, 0), (100, 0), (100, 100), (0, 100))
        )
        return GlyphOutline("box", 120, (ring,), (False,))

    assert fitting.fit_violations(square(0), style) == []
    # 頂点 (0.5, 0.5) は、直線の角を 1 単位動かしても 0.6 に入らない。丸めの猶予で隠さない。
    apex = GlyphOutline(
        "box",
        120,
        ((Vec2(0.5, 0.5), Vec2(80, 0.5), Vec2(40, 70)),),
        (False,),
    )
    errors = fitting.fit_violations(apex, style)
    assert len(errors) == 1 and "error" in errors[0]


@pytest.fixture(scope="module")
def compiled(tmp_path_factory):
    return build_style("modern", glyphs=INK, out_dir=tmp_path_factory.mktemp("modern"))


@pytest.mark.parametrize("kind", ("otf", "ttf"))
def test_proof_font_maps_every_ink_glyph(compiled, kind):
    with TTFont(compiled[kind]) as font:
        cmap = font.getBestCmap()
        assert {code for code in cmap if not chr(code).isspace()} == set(map(ord, INK))
        assert all(cmap[ord(ch)] == glyph_name(ch) for ch in INK)


@pytest.mark.parametrize("ch", INK)
def test_modern_fitted_and_compiled(outlines, compiled, ch):
    resolved, outline = outlines[ch]
    paths = fit_outline(outline, resolved.style)
    assert len(paths) == outline.contour_count
    origins = []
    areas = []
    for path in paths:
        assert _missing_extrema(path) == 0
        points = path.on_curve_points()
        assert path.start == min(points, key=lambda p: (p[1], p[0]))
        origins.append((path.start[1], path.start[0]))
        areas.append(_signed_area(points))
        for (x, y), segment in zip(points, path.segs, strict=True):
            if segment[0] != "L":
                continue
            dx, dy = abs(segment[1] - x), abs(segment[2] - y)
            if dx and dy:
                assert math.degrees(math.atan2(min(dx, dy), max(dx, dy))) > 0.5
    assert origins == sorted(origins)
    outer = max(range(len(areas)), key=lambda i: abs(areas[i]))
    assert areas[outer] > 0
    assert all(area < 0 for i, area in enumerate(areas) if i != outer)
    for kind in ("otf", "ttf"):
        worst, mean = outline_gap(paths, compiled[kind], glyph_name(ch))
        assert worst <= 1.0, (kind, worst)
        assert 0.0 <= mean <= 0.3, (kind, mean)
