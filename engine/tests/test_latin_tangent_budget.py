import math

import pytest

from engine.latin.build import build_glyph
from engine.latin.load import load_resolved
from engine.latin.outline import _anchor_budget, _round_contacts


@pytest.mark.parametrize("glyph, expected", [("H", 16), ("X", 20), ("I", 12)])
def test_pop_counts_round_contacts_once_even_on_subdivided_stems(glyph, expected):
    contour = build_glyph(load_resolved(glyph, "pop")).contours[0]
    ring = [(p.x, p.y) for p in contour]
    assert _anchor_budget(ring, 30, 12) == 12
    for points in (ring, ring[::-1], ring[3:] + ring[:4]):
        assert _anchor_budget(points, 30, 12, pop=True) == expected


def test_pop_four_counts_both_steps_of_the_bar():
    outline = build_glyph(load_resolved("four", "pop"))
    ring = [(point.x, point.y) for point in outline.contours[0]]
    ys = [point.y for point in outline.contours[0]]
    assert any(abs(y - 371.0) < 1.0 for y in ys)
    assert any(abs(y - 217.0) < 1.0 for y in ys)
    assert _anchor_budget(ring, 30, 12, pop=True) == 12


def test_long_chords_of_a_circle_are_not_straight_stems():
    ring = [
        (300 * math.cos(i * math.pi / 16), 300 * math.sin(i * math.pi / 16))
        for i in range(32)
    ]
    assert _anchor_budget(ring, 30, 12, pop=True) == 12


def test_shallow_bend_is_not_a_subdivided_stem():
    ring = [(x, 0.0001 * x**2) for x in range(-30, 1, 5)]
    ring.extend([(5, 0.02), (10, 0.1), (10, 50), (-30, 50)])
    assert 6 not in _round_contacts(ring, 30)
