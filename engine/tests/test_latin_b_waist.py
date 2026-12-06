"""B の右の腰。上下の山は一本の凹みでつながり、節が固まらない。"""

from __future__ import annotations

import math

import pytest

from engine.latin.build import build_glyph
from engine.latin.load import load_resolved
from engine.latin.outline import fit_outline

_STYLES = ("modern", "classic", "chic", "pop")


def _outer_nodes(style: str) -> list[tuple[float, float]]:
    resolved = load_resolved("B", style)
    outline = build_glyph(resolved)
    paths = fit_outline(outline, resolved.style)
    outer = next(path for path, hole in zip(paths, outline.holes, strict=True) if not hole)
    return outer.on_curve_points()


@pytest.mark.parametrize("style", _STYLES)
def test_b_waist_has_no_cluster_of_nodes(style):
    nodes = _outer_nodes(style)
    right = max(x for x, _y in nodes)
    upper = max((n for n in nodes if n[1] > 400.0 and n[0] > right - 60.0), key=lambda n: n[0])
    lower = max((n for n in nodes if n[1] < 300.0 and n[0] > right - 60.0), key=lambda n: n[0])
    waist = [
        n for n in nodes if lower[1] + 1.0 < n[1] < upper[1] - 1.0 and n[0] > right - 160.0
    ]
    # 凹みの底と、その上下の曲がり目まで。
    assert len(waist) <= 3
    for index, a in enumerate(waist):
        for b in waist[index + 1 :]:
            assert math.hypot(a[0] - b[0], a[1] - b[1]) >= 30.0
