"""折れ線輪郭を cubic にフィットし、直線スナップと開始点を固定する。"""

from __future__ import annotations

import math

from pathops import Path, simplify

from engine.curve_fit import (
    ContourPath,
    _densify,
    _fit_cubic,
    _open_ring,
    _polyline_extrema,
    _straight_ends,
    detect_corners,
    fit_closed_contour,
    fit_crown_pinned_contour,
    fit_pinned_contour,
    hausdorff_path_to_polyline,
)
from engine.join_solver import count_contours
from engine.latin.build import GlyphOutline
from engine.latin.fair import fair_contour
from engine.latin.style import Style


def _signed_area(points: list[tuple[float, float]]) -> float:
    area = 0.0
    n = len(points)
    for i in range(n):
        j = (i + 1) % n
        area += points[i][0] * points[j][1] - points[j][0] * points[i][1]
    return 0.5 * area


def _rotate_start(path: ContourPath) -> ContourPath:
    points = path.on_curve_points()
    if len(points) < 2 or len(path.segs) != len(points):
        return path
    index = min(range(len(points)), key=lambda i: (points[i][1], points[i][0]))
    if index == 0:
        return path
    return ContourPath(start=points[index], segs=path.segs[index:] + path.segs[:index])


def _near_axis(dx: float, dy: float, tol_deg: float) -> str | None:
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return None
    angle = abs(math.degrees(math.atan2(dy, dx))) % 180.0
    if angle > 90.0:
        angle = 180.0 - angle
    if angle <= tol_deg:
        return "h"
    if abs(90.0 - angle) <= tol_deg:
        return "v"
    return None


def _flat_enough(
    start: tuple[float, float], seg: tuple, end: tuple[float, float]
) -> bool:
    """曲線でも、制御点が弦から 1 ユニット以内なら直線とみなす。"""
    if seg[0] == "L":
        return True
    chord_x = end[0] - start[0]
    chord_y = end[1] - start[1]
    length = math.hypot(chord_x, chord_y) or 1.0
    for cx, cy in ((seg[1], seg[2]), (seg[3], seg[4])):
        cross = abs((cx - start[0]) * chord_y - (cy - start[1]) * chord_x) / length
        if cross > 1.0:
            return False
    return True


def _snap(path: ContourPath, tol_deg: float) -> ContourPath:
    """すでに直線の区間だけ、軸から tol 度以内なら水平または垂直にする。"""
    points = path.on_curve_points()
    if len(points) < 2 or len(path.segs) != len(points):
        return path
    snapped = [points[0]]
    segs: list[tuple] = []
    for i, seg in enumerate(path.segs):
        start = snapped[-1]
        end = points[(i + 1) % len(points)]
        kind = _near_axis(end[0] - start[0], end[1] - start[1], tol_deg)
        if kind is not None and _flat_enough(start, seg, end):
            if kind == "h":
                end = (end[0], start[1])
            else:
                end = (start[0], end[1])
            segs.append(("L", end[0], end[1]))
        elif seg[0] == "L":
            segs.append(("L", end[0], end[1]))
        else:
            segs.append(("C", seg[1], seg[2], seg[3], seg[4], end[0], end[1]))
        snapped.append(end)
    return ContourPath(start=snapped[0], segs=segs)


def _round(path: ContourPath) -> ContourPath:
    def r(x: float, y: float) -> tuple[float, float]:
        return (float(round(x)), float(round(y)))

    return path.transform(r)


def _orient(path: ContourPath, *, hole: bool) -> ContourPath:
    area = _signed_area(path.on_curve_points())
    # Y 上向き。外形は反時計回り（正）、穴は時計回り（負）。
    if hole and area > 0.0:
        return path.reversed()
    if not hole and area < 0.0:
        return path.reversed()
    return path


_KAPPA = 4.0 * (math.sqrt(2.0) - 1.0) / 3.0


def _exact_ellipse(points: list[tuple[float, float]], *, hole: bool) -> ContourPath | None:
    """軸にそろった楕円なら、極を節にした4本の cubic で書く。当て直しより 1 桁正確。"""
    if len(points) < 16:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    rx, ry = (max(xs) - min(xs)) / 2.0, (max(ys) - min(ys)) / 2.0
    if rx < 1.0 or ry < 1.0:
        return None
    for x, y in points:
        if abs(math.hypot((x - cx) / rx, (y - cy) / ry) - 1.0) * min(rx, ry) > 0.05:
            return None
    kx, ky = _KAPPA * rx, _KAPPA * ry
    bottom = (cx, cy - ry)
    path = ContourPath(
        start=bottom,
        segs=[
            ("C", cx + kx, cy - ry, cx + rx, cy - ky, cx + rx, cy),
            ("C", cx + rx, cy + ky, cx + kx, cy + ry, cx, cy + ry),
            ("C", cx - kx, cy + ry, cx - rx, cy + ky, cx - rx, cy),
            ("C", cx - rx, cy - ky, cx - kx, cy - ry, bottom[0], bottom[1]),
        ],
    )
    return _orient(_rotate_start(_round(path)), hole=hole)


def _lerp(
    a: tuple[float, float], b: tuple[float, float], t: float
) -> tuple[float, float]:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def _split_cubic(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    t: float,
) -> tuple[tuple, tuple]:
    a = _lerp(p0, p1, t)
    b = _lerp(p1, p2, t)
    c = _lerp(p2, p3, t)
    d = _lerp(a, b, t)
    e = _lerp(b, c, t)
    f = _lerp(d, e, t)
    return (p0, a, d, f), (f, e, c, p3)


def _axis_roots(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    axis: int,
) -> list[float]:
    """導関数（二次）の根。端に十分近いものは、端の点が極値とみなす。"""
    a0, a1, a2, a3 = p0[axis], p1[axis], p2[axis], p3[axis]
    quad_a = -a0 + 3.0 * a1 - 3.0 * a2 + a3
    quad_b = 2.0 * a0 - 4.0 * a1 + 2.0 * a2
    quad_c = a1 - a0
    roots: list[float] = []
    if abs(quad_a) < 1e-8:
        if abs(quad_b) > 1e-8:
            roots.append(-quad_c / quad_b)
    else:
        disc = quad_b * quad_b - 4.0 * quad_a * quad_c
        if disc >= 0.0:
            root = math.sqrt(disc)
            roots.append((-quad_b + root) / (2.0 * quad_a))
            roots.append((-quad_b - root) / (2.0 * quad_a))
    return [t for t in roots if 1e-3 < t < 1.0 - 1e-3]


def _near(point: tuple[float, float], ring: list[tuple[float, float]]) -> float:
    best = float("inf")
    n = len(ring)
    for index in range(n):
        start, end = ring[index], ring[(index + 1) % n]
        dx, dy = end[0] - start[0], end[1] - start[1]
        length = dx * dx + dy * dy
        t = (
            0.0
            if length < 1e-12
            else max(
                0.0,
                min(
                    1.0,
                    ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length,
                ),
            )
        )
        qx, qy = start[0] + dx * t, start[1] + dy * t
        best = min(best, math.hypot(point[0] - qx, point[1] - qy))
    return best


def _shorter_chain(
    ring: list[tuple[float, float]],
    start: tuple[float, float],
    end: tuple[float, float],
) -> list[tuple[float, float]]:
    def index_of(point: tuple[float, float]) -> int:
        return min(
            range(len(ring)),
            key=lambda i: math.hypot(ring[i][0] - point[0], ring[i][1] - point[1]),
        )

    i0, i1 = index_of(start), index_of(end)
    chains: list[list[int]] = []
    for begin, stop in ((i0, i1), (i1, i0)):
        chain = [begin]
        index = begin
        while index != stop and len(chain) <= len(ring):
            index = (index + 1) % len(ring)
            chain.append(index)
        chains.append(chain)
    chosen = min(chains, key=len)
    if chosen[0] != i0:
        chosen = list(reversed(chosen))
    return [ring[index] for index in chosen]


def _point_line_dist(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> float:
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    if length < 1e-12:
        return math.hypot(point[0] - start[0], point[1] - start[1])
    return abs((point[0] - start[0]) * dy - (point[1] - start[1]) * dx) / length


def _thin_chain(
    chain: list[tuple[float, float]],
    limit: float,
) -> list[tuple[float, float]]:
    """弦から limit 以内の点を落とし、誤差を保ったまま節点を減らす。"""
    if len(chain) <= 2:
        return chain
    index = max(
        range(1, len(chain) - 1),
        key=lambda i: _point_line_dist(chain[i], chain[0], chain[-1]),
    )
    if _point_line_dist(chain[index], chain[0], chain[-1]) <= limit:
        return [chain[0], chain[-1]]
    left = _thin_chain(chain[: index + 1], limit)
    right = _thin_chain(chain[index:], limit)
    return left[:-1] + right


def _repair_strays(
    path: ContourPath, points: list[tuple[float, float]], limit: float
) -> ContourPath:
    """折れ線から limit より離れる cubic は、誤差以内まで間引いた折れ線に戻す。"""
    ring = points[:-1] if len(points) > 1 and points[0] == points[-1] else list(points)
    if len(ring) < 3:
        return path
    segs: list[tuple] = []
    cur = path.start
    for seg in path.segs:
        end = (
            (float(seg[1]), float(seg[2]))
            if seg[0] == "L"
            else (float(seg[5]), float(seg[6]))
        )
        stray = False
        if seg[0] == "C":
            p1 = (float(seg[1]), float(seg[2]))
            p2 = (float(seg[3]), float(seg[4]))
            stray = any(
                _near(_cubic_at(cur, p1, p2, end, t / 8.0), ring) > limit
                for t in range(1, 8)
            )
        if stray:
            for point in _thin_chain(_shorter_chain(ring, cur, end), limit)[1:]:
                segs.append(("L", point[0], point[1]))
            if not segs or (segs[-1][1], segs[-1][2]) != end:
                segs.append(("L", end[0], end[1]))
        else:
            segs.append(seg)
        cur = end
    return ContourPath(start=path.start, segs=segs)


def _flatten_true_lines(
    path: ContourPath, points: list[tuple[float, float]], tol: float = 1.0
) -> ContourPath:
    """元の折れ線が弦から tol 以内なら、膨らんだ cubic を直線に戻す。"""
    ring = points[:-1] if len(points) > 1 and points[0] == points[-1] else list(points)
    if len(ring) < 3:
        return path

    def index_of(point: tuple[float, float]) -> int:
        return min(
            range(len(ring)),
            key=lambda i: math.hypot(ring[i][0] - point[0], ring[i][1] - point[1]),
        )

    def straight(start: tuple[float, float], end: tuple[float, float]) -> bool:
        i0, i1 = index_of(start), index_of(end)
        if i0 == i1:
            return False
        chains = []
        for a, b in ((i0, i1), (i1, i0)):
            chain = [a]
            index = a
            while index != b and len(chain) <= len(ring):
                index = (index + 1) % len(ring)
                chain.append(index)
            chains.append(chain)
        chain = min(chains, key=len)
        if len(chain) < 2:
            return False
        chord_x, chord_y = end[0] - start[0], end[1] - start[1]
        length = math.hypot(chord_x, chord_y) or 1.0
        for index in chain:
            px, py = ring[index]
            cross = abs((px - start[0]) * chord_y - (py - start[1]) * chord_x) / length
            if cross > tol:
                return False
        return True

    def end_of(seg: tuple) -> tuple[float, float]:
        if seg[0] == "L":
            return (float(seg[1]), float(seg[2]))
        return (float(seg[5]), float(seg[6]))

    def heading(start: tuple[float, float], seg: tuple, *, at_end: bool) -> float | None:
        if seg[0] == "L":
            points = [start, end_of(seg)]
        else:
            points = [
                start,
                (float(seg[1]), float(seg[2])),
                (float(seg[3]), float(seg[4])),
                end_of(seg),
            ]
        if at_end:
            points = points[::-1]
        for other in points[1:]:
            dx, dy = other[0] - points[0][0], other[1] - points[0][1]
            if math.hypot(dx, dy) > 1e-6:
                angle = math.atan2(dy, dx)
                return angle + math.pi if at_end else angle
        return None

    def turn(a: float | None, b: float | None) -> float:
        if a is None or b is None:
            return 0.0
        return abs(math.degrees(math.atan2(math.sin(b - a), math.cos(b - a))))

    def keeps_joins(index: int, start: tuple[float, float], line: tuple) -> bool:
        """なめらかだった継ぎ目を、直線に替えて角にしない。隣は元の区間で見る（直線化が連鎖しない）。"""
        seg = path.segs[index]
        prev_seg = path.segs[index - 1]
        next_seg = path.segs[(index + 1) % len(path.segs)]
        incoming = heading(starts[index - 1], prev_seg, at_end=True)
        outgoing = heading(end_of(seg), next_seg, at_end=False)
        for before, after in (
            (
                turn(incoming, heading(start, seg, at_end=False)),
                turn(incoming, heading(start, line, at_end=False)),
            ),
            (
                turn(heading(start, seg, at_end=True), outgoing),
                turn(heading(start, line, at_end=True), outgoing),
            ),
        ):
            if before < 1.0 and after > 1.5:
                return False
        return True

    starts = [path.start] + [end_of(seg) for seg in path.segs[:-1]]
    segs: list[tuple] = []
    cur = path.start
    for index, seg in enumerate(path.segs):
        end = end_of(seg)
        line = ("L", end[0], end[1])
        if seg[0] == "C" and straight(cur, end) and keeps_joins(index, cur, line):
            segs.append(line)
        else:
            segs.append(seg)
        cur = end
    return ContourPath(start=path.start, segs=segs)


def _insert_extrema(path: ContourPath) -> ContourPath:
    """各 cubic の x・y 極値にオンカーブ点を置く。曲線の形は変えない。"""
    segs: list[tuple] = []
    cur = path.start
    for seg in path.segs:
        if seg[0] == "L":
            end = (float(seg[1]), float(seg[2]))
            segs.append(("L", end[0], end[1]))
            cur = end
            continue
        p1 = (float(seg[1]), float(seg[2]))
        p2 = (float(seg[3]), float(seg[4]))
        p3 = (float(seg[5]), float(seg[6]))
        roots = []
        for axis in (0, 1):
            for root in _axis_roots(cur, p1, p2, p3, axis):
                point = _cubic_at(cur, p1, p2, p3, root)
                if min(abs(point[axis] - cur[axis]), abs(point[axis] - p3[axis])) > 1.0:
                    roots.append(root)
        roots = sorted(set(roots))
        piece = (cur, p1, p2, p3)
        prev = 0.0
        for root in roots:
            local = (root - prev) / (1.0 - prev)
            if not 0.0 < local < 1.0:
                continue
            left, piece = _split_cubic(*piece, local)
            segs.append(
                (
                    "C",
                    left[1][0],
                    left[1][1],
                    left[2][0],
                    left[2][1],
                    left[3][0],
                    left[3][1],
                )
            )
            prev = root
        segs.append(
            (
                "C",
                piece[1][0],
                piece[1][1],
                piece[2][0],
                piece[2][1],
                piece[3][0],
                piece[3][1],
            )
        )
        cur = p3
    return ContourPath(start=path.start, segs=segs)


def _skia(path: ContourPath) -> Path:
    skia = Path()
    skia.moveTo(*path.start)
    for seg in path.segs:
        if seg[0] == "L":
            skia.lineTo(float(seg[1]), float(seg[2]))
        else:
            skia.cubicTo(
                float(seg[1]),
                float(seg[2]),
                float(seg[3]),
                float(seg[4]),
                float(seg[5]),
                float(seg[6]),
            )
    skia.close()
    return skia


def _cubic_at(p0, p1, p2, p3, t: float) -> tuple[float, float]:
    u = 1.0 - t
    return (
        u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
        u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
    )


def _missing_extrema(path: ContourPath) -> int:
    """丸め後に、端から 1 ユニットより離れた極値が残っていれば数える。"""
    cur = path.start
    missing = 0
    for seg in path.segs:
        if seg[0] != "C":
            cur = (float(seg[1]), float(seg[2]))
            continue
        p1 = (float(seg[1]), float(seg[2]))
        p2 = (float(seg[3]), float(seg[4]))
        p3 = (float(seg[5]), float(seg[6]))
        for axis in (0, 1):
            for root in _axis_roots(cur, p1, p2, p3, axis):
                point = _cubic_at(cur, p1, p2, p3, root)
                if min(abs(point[axis] - cur[axis]), abs(point[axis] - p3[axis])) > 1.0:
                    missing += 1
        cur = p3
    return missing


def _post(
    path: ContourPath,
    points: list[tuple[float, float]],
    curve: dict,
    *,
    hole: bool,
    line_tol: float = 1.0,
) -> ContourPath:
    path = _repair_strays(path, points, float(curve["max_error"]))
    path = _flatten_true_lines(path, points, line_tol)
    path = _round(_rotate_start(_insert_extrema(_snap(path, 0.5))))
    # 整数への丸めで、端から 1 単位をわずかに超える極値が生まれる。もう一度入れて丸める。
    path = _round(_insert_extrema(path))
    return _orient(_rotate_start(path), hole=hole)


def _reject(
    path: ContourPath, points: list[tuple[float, float]], limit: float, glyph: str
) -> str | None:
    error = hausdorff_path_to_polyline(path, points)
    if error > limit:
        return f"{glyph}: fit error {error:.3f} > {limit:.3f}"
    skia = _skia(path)
    simplified = simplify(skia, fix_winding=True)
    if count_contours(skia) != count_contours(simplified):
        return f"{glyph}: self-intersection after rounding"
    if _missing_extrema(path) > 0:
        return f"{glyph}: extrema are not on-curve points"
    return None


def _faired_crown(
    points: list[tuple[float, float]],
    curve: dict,
    *,
    hole: bool,
    line_tol: float,
    limit: float,
    glyph: str,
) -> ContourPath | None:
    """天地の極値を節にした当て直し。通常の整形が極値を曲線から外したときだけ使う。"""
    raw = fit_crown_pinned_contour(
        points,
        max_error_upm=float(curve["max_error"]),
        corner_deg=float(curve["corner_deg"]),
    )
    if raw is None:
        return None
    path = _post(raw, points, curve, hole=hole, line_tol=line_tol)
    if _reject(path, points, limit, glyph) is not None:
        return None
    faired = fair_contour(path, points)
    if _reject(faired, points, limit, glyph) is not None:
        return None
    return faired


def _line_gap(chain: list[tuple[float, float]]) -> float:
    """折れ線が、端を結ぶ直線からどれだけ離れるか。"""
    if len(chain) < 3:
        return 0.0
    ax, ay = chain[0]
    bx, by = chain[-1]
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 < 1e-12:
        return 0.0
    worst = 0.0
    for px, py in chain[1:-1]:
        t = ((px - ax) * dx + (py - ay) * dy) / length2
        t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
        worst = max(worst, math.hypot(px - (ax + t * dx), py - (ay + t * dy)))
    return worst


def _round_pt(point: tuple[float, float]) -> tuple[float, float]:
    return (float(round(point[0])), float(round(point[1])))


def _span_error(chain: list[tuple[float, float]], seg: tuple) -> float:
    return hausdorff_path_to_polyline(
        ContourPath(start=_round_pt(chain[0]), segs=[seg]), chain
    )


def _as_cubic(chain: list[tuple[float, float]]) -> tuple | None:
    """区間を一本の三次曲線にする。節は整数で、丸めたあとの誤差で選ぶ。"""
    if len(chain) < 2:
        return None
    start, end = _round_pt(chain[0]), _round_pt(chain[-1])
    if len(chain) < 3:
        return ("L", end[0], end[1])
    work = [start, *chain[1:-1], end]
    source = _densify(work) if len(work) > 3 else work
    cubic = _fit_cubic(source, reparam_iters=12)
    if cubic is None:
        return None
    _p0, p1, p2, _p3 = cubic
    return (
        "C",
        float(round(p1[0])),
        float(round(p1[1])),
        float(round(p2[0])),
        float(round(p2[1])),
        end[0],
        end[1],
    )


def _fit_span(chain: list[tuple[float, float]], max_error: float, depth: int = 0) -> list[tuple]:
    """角と極値のあいだを、誤差以内でいちばん少ない曲線に分ける。

    誤差の山で何度も割ると、極値のそばに節が溜まる。
    一本で足りないときは、区間を横断して誤差が小さい分け方を採る。
    """
    if len(chain) < 2:
        return []
    end = _round_pt(chain[-1])
    if len(chain) == 2 or _line_gap(chain) <= max_error * 0.5:
        return [("L", end[0], end[1])]
    cubic = _as_cubic(chain)
    if cubic is not None and _span_error(chain, cubic) <= max_error:
        return [cubic]
    if depth >= 4 or len(chain) < 8:
        return [("L", end[0], end[1])] if cubic is None else [cubic]
    best_at: int | None = None
    best_err = 1e9
    mid_at: int | None = None
    mid_dist = 1e9
    step = max(1, (len(chain) - 5) // 8)
    center = len(chain) / 2.0
    for index in range(3, len(chain) - 3, step):
        left, right = chain[: index + 1], chain[index:]
        left_seg, right_seg = _as_cubic(left), _as_cubic(right)
        if left_seg is None or right_seg is None:
            continue
        err = max(_span_error(left, left_seg), _span_error(right, right_seg))
        if err < best_err:
            best_err = err
            best_at = index
        if err <= max_error and abs(index - center) < mid_dist:
            mid_dist = abs(index - center)
            mid_at = index
    if mid_at is not None:
        best_at = mid_at
        left, right = chain[: mid_at + 1], chain[mid_at:]
        best_err = max(
            _span_error(left, _as_cubic(left)), _span_error(right, _as_cubic(right))
        )
    single = _span_error(chain, cubic) if cubic is not None else 1e9
    if best_at is None or best_err >= single - 1e-6:
        # 割っても誤差が減らない曲線は、そのまま一本にする。
        return [cubic] if cubic is not None else [("L", end[0], end[1])]
    if best_err <= max_error:
        left_seg = _as_cubic(chain[: best_at + 1])
        right_seg = _as_cubic(chain[best_at:])
        if left_seg is not None and right_seg is not None:
            return [left_seg, right_seg]
    return _fit_span(chain[: best_at + 1], max_error, depth + 1) + _fit_span(
        chain[best_at:], max_error, depth + 1
    )


def _economical_contour(
    points: list[tuple[float, float]],
    curve: dict,
    *,
    hole: bool,
    line_tol: float,
) -> ContourPath | None:
    """角と極値と、長い直線の端だけを節にして当てる。"""
    pts = _open_ring(points)
    if len(pts) < 4:
        return None
    corner = float(curve["corner_deg"])
    max_error = float(curve["max_error"])
    pins = sorted(
        set(detect_corners(pts, angle_deg=corner, min_sep_upm=10.0))
        | set(_polyline_extrema(pts))
        | set(_straight_ends(pts))
    )
    if len(pins) < 3:
        return None
    segs: list[tuple] = []
    for index, start_at in enumerate(pins):
        end_at = pins[(index + 1) % len(pins)]
        if end_at > start_at:
            chain = pts[start_at : end_at + 1]
        else:
            chain = pts[start_at:] + pts[: end_at + 1]
        segs.extend(_fit_span(chain, max_error))
    if not segs:
        return None
    path = _post(
        ContourPath(start=_round_pt(pts[pins[0]]), segs=segs),
        pts,
        curve,
        hole=hole,
        line_tol=line_tol,
    )
    # 角の欠落や自己交差だけをここで落とす。誤差の採否は呼び出し側が、
    # 今の当てはめより悪くならない範囲で決める。
    path = _drop_flat_line_joints(path)
    if _reject(path, pts, float(curve["max_error"]) + 0.75, "") is not None:
        return None
    return path


def _drop_flat_line_joints(path: ContourPath, min_turn: float = 1.0) -> ContourPath:
    """直線どうしの、1° 未満の折れを一つの直線にまとめる。"""
    points = path.on_curve_points()
    if len(points) < 4 or len(path.segs) != len(points):
        return path
    kinds = [seg[0] for seg in path.segs]
    drop: set[int] = set()
    count = len(points)
    for index in range(count):
        if kinds[index - 1] != "L" or kinds[index] != "L":
            continue
        before, point, after = points[index - 1], points[index], points[(index + 1) % count]
        v1x, v1y = point[0] - before[0], point[1] - before[1]
        v2x, v2y = after[0] - point[0], after[1] - point[1]
        turn = abs(math.degrees(math.atan2(v1x * v2y - v1y * v2x, v1x * v2x + v1y * v2y)))
        if turn < min_turn:
            drop.add(index)
    if not drop:
        return path
    kept = [index for index in range(count) if index not in drop]
    if len(kept) < 3:
        return path
    start = points[kept[0]]
    segs: list[tuple] = []
    for left, right in zip(kept, kept[1:] + kept[:1], strict=True):
        end = points[right]
        if right == (left + 1) % count and kinds[left] == "C":
            segs.append(path.segs[left])
        else:
            segs.append(("L", end[0], end[1]))
    return ContourPath(start=start, segs=segs)


def _curvature_jump(path: ContourPath) -> float:
    """隣り合う折れの曲率の差の最大。当て直しが膝を作ったら、採らない。"""
    pts = path.sample(n_per_seg=6)
    count = len(pts)
    if count < 8:
        return 0.0
    rates: list[float] = []
    for index in range(count):
        ax, ay = pts[index - 1]
        bx, by = pts[index]
        cx, cy = pts[(index + 1) % count]
        v1x, v1y = bx - ax, by - ay
        v2x, v2y = cx - bx, cy - by
        left = math.hypot(v1x, v1y)
        right = math.hypot(v2x, v2y)
        if left < 1e-6 or right < 1e-6:
            rates.append(0.0)
            continue
        turn = math.atan2(v1x * v2y - v1y * v2x, v1x * v2x + v1y * v2y)
        rates.append(turn / ((left + right) / 2.0))
    return max(abs(rates[index] - rates[index - 1]) for index in range(count))


def _round_contacts(ring: list[tuple[float, float]], corner_deg: float) -> set[int]:
    """長い直線から丸い端へ接線で移る点。分割された斜線も一本として測る。"""
    n = len(ring)
    headings = [
        math.atan2(y - py, x - px)
        for (px, py), (x, y) in zip(ring, ring[1:] + ring[:1], strict=True)
    ]
    turns = [
        math.degrees(math.remainder(angle - headings[i - 1], math.tau))
        for i, angle in enumerate(headings)
    ]
    flat_deg = 0.01  # 斜線の座標の丸めだけを吸収し、緩い曲線は直線にしない。
    contacts = set()
    for i, turn in enumerate(turns):
        if not flat_deg < abs(turn) < corner_deg:
            continue
        for direction in (-1, 1):
            # 円弧の最初の弦は接線から半刻みだけ傾く。等間隔の弧の途中は除く。
            following = turns[(i + direction) % n]
            if turn * following <= 0 or not 1.25 * abs(turn) < abs(following) < corner_deg:
                continue
            end = (i - direction) % n
            while abs(turns[end]) <= flat_deg:
                end = (end - direction) % n
            if math.dist(ring[i], ring[end]) >= 20.0:
                contacts.add(i)
    return contacts


def _crowded_corners(
    ring: list[tuple[float, float]], corner_deg: float, min_sep: float = 10.0
) -> set[int]:
    """近い角として落とした角。段の両端は、強い方の一つにまとめない。"""
    count = len(ring)
    if count < 3:
        return set()
    found: set[int] = set()
    for index in range(count):
        ax = ring[index][0] - ring[index - 1][0]
        ay = ring[index][1] - ring[index - 1][1]
        nxt = ring[(index + 1) % count]
        bx, by = nxt[0] - ring[index][0], nxt[1] - ring[index][1]
        left, right = math.hypot(ax, ay), math.hypot(bx, by)
        if left < 1e-9 or right < 1e-9:
            found.add(index)
            continue
        dot = max(-1.0, min(1.0, (ax * bx + ay * by) / (left * right)))
        if math.degrees(math.acos(dot)) > corner_deg:
            found.add(index)
    kept = set(detect_corners(ring, angle_deg=corner_deg, min_sep_upm=min_sep))
    return found - kept


def _anchor_budget(
    points: list[tuple[float, float]], corner_deg: float, cap: int, *, pop: bool = False
) -> int:
    ring = points
    if len(ring) > 1 and ring[0] == ring[-1]:
        ring = ring[:-1]
    pins = set(detect_corners(ring, angle_deg=corner_deg, min_sep_upm=10.0))
    pins.update(_polyline_extrema(ring))
    ordered = sorted(pins)
    bends = 0
    for index, start_at in enumerate(ordered):
        end_at = ordered[(index + 1) % len(ordered)]
        if end_at > start_at:
            chain = ring[start_at : end_at + 1]
        else:
            chain = ring[start_at:] + ring[: end_at + 1]
        bends += _inflections(chain)
    if pop:
        # 変曲点を数える区間は変えず、角・極値と重なる接点は一度だけ数える。
        # 10 UPM 以内にある段の両端も、強い方の一つの角にはまとめない。
        pins.update(_round_contacts(ring, corner_deg))
        pins.update(_crowded_corners(ring, corner_deg))
    return max(cap, len(pins) + bends)


def _inflections(chain: list[tuple[float, float]], min_run_deg: float = 1.0) -> int:
    """開いた折れ線の中で、曲がる向きが入れ替わる回数。

    向きごとの曲がりの和が min_run_deg に届かない揺れは数えない。
    """
    runs: list[float] = []
    for index in range(1, len(chain) - 1):
        ax, ay = chain[index - 1]
        bx, by = chain[index]
        cx, cy = chain[index + 1]
        v1x, v1y = bx - ax, by - ay
        v2x, v2y = cx - bx, cy - by
        turn = math.degrees(math.atan2(v1x * v2y - v1y * v2x, v1x * v2x + v1y * v2y))
        if abs(turn) < 1e-6:
            continue
        if runs and (runs[-1] > 0.0) == (turn > 0.0):
            runs[-1] += turn
        else:
            runs.append(turn)
    signs: list[bool] = []
    for run in runs:
        if abs(run) < min_run_deg:
            continue
        positive = run > 0.0
        if not signs or signs[-1] != positive:
            signs.append(positive)
    return max(0, len(signs) - 1)


def _directed_span(
    ring: list[tuple[float, float]], start: tuple[float, float], end: tuple[float, float]
) -> list[tuple[float, float]] | None:
    """始点から終点へ、短い方の元の点列を返す。"""

    def nearest(point: tuple[float, float]) -> int:
        return min(
            range(len(ring)),
            key=lambda index: (ring[index][0] - point[0]) ** 2 + (ring[index][1] - point[1]) ** 2,
        )

    left, right = nearest(start), nearest(end)
    if left == right or len(ring) < 2:
        return None
    forward = ring[left : right + 1] if right >= left else ring[left:] + ring[: right + 1]
    backward = ring[right : left + 1] if left >= right else ring[right:] + ring[: left + 1]
    return forward if len(forward) <= len(backward) else list(reversed(backward))


def _best_integer_controls(
    start: tuple[float, float],
    seg: tuple,
    chain: list[tuple[float, float]],
    *,
    radius: int = 3,
) -> tuple | None:
    """丸めた制御点の近くで、区間の最大誤差が最小になる整数の制御点を探す。"""
    import numpy as np

    if len(chain) > 500 or seg[0] != "C":
        return None
    base = np.array([seg[1], seg[2], seg[3], seg[4]], dtype=float)
    steps = np.arange(-radius, radius + 1, dtype=float)
    grid = np.stack(np.meshgrid(steps, steps, steps, steps, indexing="ij"), axis=-1).reshape(-1, 4)
    deltas = base + grid
    p0 = np.array(start, dtype=float)
    p3 = np.array((seg[5], seg[6]), dtype=float)
    p1 = deltas[:, 0:2]
    p2 = deltas[:, 2:4]
    samples = 24
    t = np.linspace(0.0, 1.0, samples)
    u = 1.0 - t
    curve = (
        (u**3)[:, None] * p0
        + (3 * u * u * t)[:, None] * p1[:, None, :]
        + (3 * u * t * t)[:, None] * p2[:, None, :]
        + (t**3)[:, None] * p3
    )
    source = np.asarray(chain, dtype=float)

    def point_to_segments(points: np.ndarray, begin: np.ndarray, finish: np.ndarray) -> np.ndarray:
        edge = finish - begin
        length2 = np.sum(edge * edge, axis=-1)
        length2 = np.where(length2 < 1e-20, 1.0, length2)
        ratio = np.clip(np.sum((points - begin) * edge, axis=-1) / length2, 0.0, 1.0)
        return np.linalg.norm(points - (begin + ratio[..., None] * edge), axis=-1)

    begin, finish = source[:-1], source[1:]
    to_source = point_to_segments(curve[:, :, None, :], begin[None, None, :, :], finish[None, None, :, :])
    to_source = to_source.min(axis=2).max(axis=1)
    to_curve = point_to_segments(
        source[None, None, :, :], curve[:, :-1, None, :], curve[:, 1:, None, :]
    )
    to_curve = to_curve.min(axis=1).max(axis=1)
    errors = np.maximum(to_source, to_curve)
    pick = int(errors.argmin())
    chosen = deltas[pick]
    return (
        "C",
        float(chosen[0]),
        float(chosen[1]),
        float(chosen[2]),
        float(chosen[3]),
        float(seg[5]),
        float(seg[6]),
    )


def _settle_cubic_controls(
    path: ContourPath,
    points: list[tuple[float, float]],
    max_error: float,
    glyph: str,
) -> ContourPath:
    """一様な線で、丸めが 0.6 を超える曲線の制御点を、近くの整数へ移す。"""
    if hausdorff_path_to_polyline(path, points) <= max_error:
        return path
    if all(seg[0] != "C" for seg in path.segs):
        return path
    ring = _open_ring(points)
    segs = list(path.segs)
    current = path.start
    changed = False
    for index, seg in enumerate(segs):
        end = (float(seg[-2]), float(seg[-1]))
        if seg[0] != "C":
            current = end
            continue
        chain = _directed_span(ring, current, end)
        if chain is None:
            current = end
            continue
        local = _span_error(chain, seg)
        if not max_error < local <= max_error + 0.5:
            current = end
            continue
        candidate = _best_integer_controls(current, seg, chain)
        if candidate is not None and _span_error(chain, candidate) <= max_error:
            segs[index] = candidate
            changed = True
        current = end
    if not changed:
        return path
    trial = ContourPath(start=path.start, segs=segs)
    if (
        hausdorff_path_to_polyline(trial, points) <= max_error
        and _reject(trial, points, max_error + 0.75, glyph) is None
    ):
        return trial
    return path


def _line_path(nodes: list[tuple[float, float]]) -> ContourPath:
    return ContourPath(
        start=nodes[0],
        segs=[("L", px, py) for px, py in nodes[1:] + nodes[:1]],
    )


def _axis_edges(nodes: list[tuple[float, float]]) -> list[tuple[int, int, float, float]]:
    """軸に沿った辺。(始点, 終点, 辺の向き x, 辺の向き y)。向きは長さ 1。"""
    count = len(nodes)
    edges = []
    for index in range(count):
        nxt = (index + 1) % count
        ax, ay = nodes[index]
        bx, by = nodes[nxt]
        dx, dy = bx - ax, by - ay
        if abs(dx) <= 1e-6 and abs(dy) > 1e-6:
            edges.append((index, nxt, 0.0, 1.0 if dy > 0.0 else -1.0))
        elif abs(dy) <= 1e-6 and abs(dx) > 1e-6:
            edges.append((index, nxt, 1.0 if dx > 0.0 else -1.0, 0.0))
    return edges


def _nudge_line_nodes(
    path: ContourPath, points: list[tuple[float, float]], max_error: float, glyph: str
) -> ContourPath:
    """直線だけの輪郭で、丸めが 0.6 を超える角を 1 単位動かす。

    一つの角を動かすほか、軸に沿った辺は垂直方向への平行移動と、両端を 1 単位伸ばす
    移動を試す。一つの辺だけでは誤差が下がらないときは、二つの辺を同時に動かす。
    """
    error = hausdorff_path_to_polyline(path, points)
    if error <= max_error or any(seg[0] != "L" for seg in path.segs):
        return path
    limit = max_error + 0.75

    def accept(nodes: list[tuple[float, float]]) -> tuple[float, ContourPath] | None:
        if any(left == right for left, right in zip(nodes, nodes[1:] + nodes[:1], strict=True)):
            return None
        # 0.5° 以内の線は軸へ吸着する。片端だけ動かすと、その吸着に逆らう斜めが残る。
        count = len(nodes)
        for index in range(count):
            x, y = nodes[index]
            nx, ny = nodes[(index + 1) % count]
            dx, dy = abs(nx - x), abs(ny - y)
            if dx and dy and math.degrees(math.atan2(min(dx, dy), max(dx, dy))) <= 0.5:
                return None
        trial = _line_path(nodes)
        trial_error = hausdorff_path_to_polyline(trial, points)
        if trial_error >= error - 1e-9 or _reject(trial, points, limit, glyph) is not None:
            return None
        return trial_error, trial

    current = path
    for _ in range(len(path.on_curve_points())):
        if error <= max_error:
            break
        nodes = current.on_curve_points()
        best: tuple[float, ContourPath] | None = None
        for index, (x, y) in enumerate(nodes):
            for dx, dy in ((1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)):
                moved = nodes[:]
                moved[index] = (x + dx, y + dy)
                scored = accept(moved)
                if scored is not None and (best is None or scored[0] < best[0]):
                    best = scored
        shifts: list[tuple[int, int, float, float]] = []
        for index, nxt, ux, uy in _axis_edges(nodes):
            ax, ay = nodes[index]
            bx, by = nodes[nxt]
            for sx, sy in ((-uy, ux), (uy, -ux)):
                moved = nodes[:]
                moved[index] = (ax + sx, ay + sy)
                moved[nxt] = (bx + sx, by + sy)
                shifts.append((index, nxt, sx, sy))
                scored = accept(moved)
                if scored is not None and (best is None or scored[0] < best[0]):
                    best = scored
            moved = nodes[:]
            moved[index] = (ax - ux, ay - uy)
            moved[nxt] = (bx + ux, by + uy)
            scored = accept(moved)
            if scored is not None and (best is None or scored[0] < best[0]):
                best = scored
        if best is None or best[0] > max_error:
            for left in range(len(shifts)):
                for right in range(left + 1, len(shifts)):
                    moved = nodes[:]
                    for index, nxt, sx, sy in (shifts[left], shifts[right]):
                        moved[index] = (moved[index][0] + sx, moved[index][1] + sy)
                        moved[nxt] = (moved[nxt][0] + sx, moved[nxt][1] + sy)
                    scored = accept(moved)
                    if scored is not None and (best is None or scored[0] < best[0]):
                        best = scored
        if best is None:
            break
        error, current = best
    return current


def _chain_through(
    ring: list[tuple[float, float]],
    start: tuple[float, float],
    mid: tuple[float, float],
    end: tuple[float, float],
) -> list[tuple[float, float]] | None:
    """始点から終点へ、途中の点を通る方の元の点列。端は今の節のままにする。"""
    if len(ring) < 2:
        return None

    def nearest(point: tuple[float, float]) -> int:
        return min(
            range(len(ring)),
            key=lambda index: (ring[index][0] - point[0]) ** 2 + (ring[index][1] - point[1]) ** 2,
        )

    left, middle, right = nearest(start), nearest(mid), nearest(end)
    if left == right:
        return None

    def walk(step: int) -> list[int]:
        chain = [left]
        index = left
        while index != right and len(chain) <= len(ring):
            index = (index + step) % len(ring)
            chain.append(index)
        return chain

    forward, backward = walk(1), walk(-1)
    if middle in forward and middle in backward:
        chosen = forward if len(forward) <= len(backward) else backward
    elif middle in forward:
        chosen = forward
    elif middle in backward:
        chosen = backward
    else:
        return None
    body = [ring[index] for index in chosen]
    body[0] = start
    body[-1] = end
    return body


def _fit_contact_pins(
    points: list[tuple[float, float]],
    curve: dict,
    *,
    hole: bool,
    line_tol: float,
) -> ContourPath | None:
    """角と極値と、直線から丸への接点だけを節にする。

    長い直線の端を全部節にすると、接点を数えた予算を超える。
    一つの区間が誤差を超える輪郭は、ここでは当てない。
    """
    ring = _open_ring(points)
    if len(ring) < 4:
        return None
    corner = float(curve["corner_deg"])
    max_error = float(curve["max_error"])
    pins = set(detect_corners(ring, angle_deg=corner, min_sep_upm=10.0))
    pins.update(_polyline_extrema(ring))
    pins.update(_round_contacts(ring, corner))
    if len(pins) < 3:
        return None
    ordered = sorted(pins)
    segs: list[tuple] = []
    for index, start_at in enumerate(ordered):
        end_at = ordered[(index + 1) % len(ordered)]
        chain = ring[start_at : end_at + 1] if end_at > start_at else ring[start_at:] + ring[: end_at + 1]
        end = _round_pt(chain[-1])
        if len(chain) < 3 or _line_gap(chain) <= max_error * 0.5:
            segs.append(("L", end[0], end[1]))
            continue
        cubic = _as_cubic(chain)
        if cubic is None or _span_error(chain, cubic) > max_error:
            return None
        segs.append(cubic)
    path = _post(
        ContourPath(start=_round_pt(ring[ordered[0]]), segs=segs),
        points,
        curve,
        hole=hole,
        line_tol=line_tol,
    )
    if _reject(path, points, max_error, "") is not None:
        return None
    return path


def _drop_one_node(
    path: ContourPath,
    points: list[tuple[float, float]],
    curve: dict,
    *,
    hole: bool,
    line_tol: float,
    glyph: str,
) -> ContourPath | None:
    """隣り合う2区間が誤差以内の1本になる節を、一つだけ落とす。"""
    nodes = path.on_curve_points()
    segs = list(path.segs)
    count = len(nodes)
    if count < 4 or len(segs) != count:
        return None
    ring = _open_ring(points)
    max_error = float(curve["max_error"])
    best: tuple[int, float, ContourPath] | None = None
    for index in range(count):
        start = nodes[(index - 1) % count]
        end = nodes[(index + 1) % count]
        if math.hypot(end[0] - start[0], end[1] - start[1]) < 1e-6:
            continue
        chain = _chain_through(ring, start, nodes[index], end)
        if chain is None or len(chain) < 2:
            continue
        if _line_gap(chain) <= max_error * 0.5:
            seg: tuple = ("L", float(end[0]), float(end[1]))
        else:
            fitted = _as_cubic(chain)
            if fitted is None or _span_error(chain, fitted) > max_error:
                continue
            if fitted[0] == "L":
                seg = ("L", float(end[0]), float(end[1]))
            else:
                seg = (
                    "C",
                    fitted[1],
                    fitted[2],
                    fitted[3],
                    fitted[4],
                    float(end[0]),
                    float(end[1]),
                )
        if index == 0:
            trial = ContourPath(start=nodes[1], segs=segs[1:-1] + [seg])
        else:
            trial = ContourPath(start=path.start, segs=segs[: index - 1] + [seg] + segs[index + 1 :])
        if len(trial.segs) < 3:
            continue
        posted = _post(trial, points, curve, hole=hole, line_tol=line_tol)
        error = hausdorff_path_to_polyline(posted, points)
        posted_nodes = len(posted.on_curve_points())
        if (
            posted_nodes < count
            and error <= max_error
            and _reject(posted, points, max_error, glyph) is None
        ):
            cand = (posted_nodes, error, posted)
            if best is None or cand[0] < best[0] or (cand[0] == best[0] and cand[1] < best[1]):
                best = cand
    return None if best is None else best[2]


def _cubic_error(
    start: tuple[float, float],
    controls: tuple[float, float, float, float],
    end: tuple[float, float],
    chain: list[tuple[float, float]],
) -> float:
    path = ContourPath(
        start=start,
        segs=[("C", controls[0], controls[1], controls[2], controls[3], end[0], end[1])],
    )
    return hausdorff_path_to_polyline(path, chain)


def _nelder(
    score,
    start: list[float],
    step: float,
    iters: int,
) -> list[float]:
    simplex = [list(start)]
    for axis in range(len(start)):
        point = list(start)
        point[axis] += step
        simplex.append(point)
    values = [score(point) for point in simplex]
    for _ in range(iters):
        order = sorted(range(len(simplex)), key=lambda index: values[index])
        simplex = [simplex[index] for index in order]
        values = [values[index] for index in order]
        center = [sum(point[axis] for point in simplex[:-1]) / (len(simplex) - 1) for axis in range(len(start))]
        reflected = [2 * center[axis] - simplex[-1][axis] for axis in range(len(start))]
        reflected_score = score(reflected)
        if reflected_score < values[0]:
            expanded = [3 * center[axis] - 2 * simplex[-1][axis] for axis in range(len(start))]
            expanded_score = score(expanded)
            simplex[-1], values[-1] = (
                (expanded, expanded_score) if expanded_score < reflected_score else (reflected, reflected_score)
            )
        elif reflected_score < values[-2]:
            simplex[-1], values[-1] = reflected, reflected_score
        else:
            shrunk = [(center[axis] + simplex[-1][axis]) / 2 for axis in range(len(start))]
            shrunk_score = score(shrunk)
            if shrunk_score < values[-1]:
                simplex[-1], values[-1] = shrunk, shrunk_score
            else:
                simplex = [simplex[0]] + [
                    [(point[axis] + simplex[0][axis]) / 2 for axis in range(len(start))]
                    for point in simplex[1:]
                ]
                values = [values[0]] + [score(point) for point in simplex[1:]]
    best = min(range(len(simplex)), key=lambda index: values[index])
    return simplex[best]


def _minimax_cubic(
    chain: list[tuple[float, float]],
    start: tuple[float, float],
    end: tuple[float, float],
    max_error: float,
) -> tuple[float, float, float, float] | None:
    """端を固定し、区間の最大誤差が最小になる三次曲線。収まらなければ None。"""
    if len(chain) < 3:
        return None
    cubic = _fit_cubic(chain, reparam_iters=6)
    if cubic is None:
        return None
    controls = [cubic[1][0], cubic[1][1], cubic[2][0], cubic[2][1]]

    def score(point: list[float]) -> float:
        return _cubic_error(start, (point[0], point[1], point[2], point[3]), end, chain)

    for step in (16.0, 6.0, 2.0, 0.6):
        controls = _nelder(score, controls, step, 80)
    rounded = [float(round(value)) for value in controls]
    best = (score(rounded), rounded)
    if best[0] > max_error:
        for dx0 in (-1.0, 0.0, 1.0):
            for dy0 in (-1.0, 0.0, 1.0):
                for dx1 in (-1.0, 0.0, 1.0):
                    for dy1 in (-1.0, 0.0, 1.0):
                        trial = [rounded[0] + dx0, rounded[1] + dy0, rounded[2] + dx1, rounded[3] + dy1]
                        error = score(trial)
                        if error < best[0]:
                            best = (error, trial)
    if best[0] > max_error:
        return None
    chosen = best[1]
    return chosen[0], chosen[1], chosen[2], chosen[3]


def _strong_minimax_cubic(
    chain: list[tuple[float, float]],
    start: tuple[float, float],
    end: tuple[float, float],
    max_error: float,
    *,
    thorough: bool = False,
) -> tuple[float, float, float, float] | None:
    """最小二乗の谷を避けて、区間の最大誤差が最小になる三次曲線。"""
    if len(chain) < 3:
        return None
    cubic = _fit_cubic(chain, reparam_iters=12)
    if cubic is None:
        return None
    seed = [cubic[1][0], cubic[1][1], cubic[2][0], cubic[2][1]]

    def score(point: list[float]) -> float:
        return _cubic_error(start, (point[0], point[1], point[2], point[3]), end, chain)

    def refine(start_at: list[float]) -> list[float]:
        controls = list(start_at)
        for step in (20.0, 8.0, 3.0, 1.0, 0.4, 0.2):
            controls = _nelder(score, controls, step, 200)
        return controls

    def integer_best(controls: list[float]) -> tuple[float, list[float]]:
        rounded = [float(round(value)) for value in controls]
        best = (score(rounded), rounded)
        if best[0] <= max_error:
            return best
        # 丸めのあと 1 単位では届かない谷がある。2 単位まで見る。
        for radius in (1, 2):
            base = list(best[1])
            for dx0 in range(-radius, radius + 1):
                for dy0 in range(-radius, radius + 1):
                    for dx1 in range(-radius, radius + 1):
                        for dy1 in range(-radius, radius + 1):
                            trial = [
                                base[0] + dx0,
                                base[1] + dy0,
                                base[2] + dx1,
                                base[3] + dy1,
                            ]
                            error = score(trial)
                            if error < best[0]:
                                best = (error, trial)
            if best[0] <= max_error:
                return best
        return best

    best = integer_best(refine(seed))
    if thorough and best[0] > max_error:
        # 最小二乗の近くだけでは、誤差 1.8 付近の谷に残る区間がある。
        for dx in (-30.0, 0.0, 30.0):
            for dy in (-30.0, 0.0, 30.0):
                if dx == 0.0 and dy == 0.0:
                    continue
                for start_at in (
                    [seed[0] + dx, seed[1] + dy, seed[2] - dx, seed[3] - dy],
                    [seed[0] + dx, seed[1], seed[2], seed[3] + dy],
                ):
                    candidate = integer_best(refine(start_at))
                    if candidate[0] < best[0]:
                        best = candidate
                    if best[0] <= max_error:
                        chosen = best[1]
                        return chosen[0], chosen[1], chosen[2], chosen[3]
    if best[0] > max_error:
        return None
    chosen = best[1]
    return chosen[0], chosen[1], chosen[2], chosen[3]


def _cheap_span_error(chain: list[tuple[float, float]], max_error: float) -> float:
    if len(chain) < 3 or _line_gap(chain) <= max_error * 0.5:
        return 0.0
    cubic = _as_cubic(chain)
    if cubic is None:
        return 1e9
    return _span_error(chain, cubic)


def _cheap_span(
    chain: list[tuple[float, float]], max_error: float
) -> list[tuple] | None:
    """区間を、最小二乗のまま誤差以内の直線か一本の三次曲線にする。"""
    end = _round_pt(chain[-1])
    if len(chain) < 3 or _line_gap(chain) <= max_error * 0.5:
        return [("L", end[0], end[1])]
    cubic = _as_cubic(chain)
    if cubic is None or _span_error(chain, cubic) > max_error:
        return None
    return [cubic]


def _span_curve(
    chain: list[tuple[float, float]], max_error: float, *, thorough: bool = False
) -> list[tuple] | None:
    """区間を、誤差以内の直線か一本の三次曲線にする。"""
    end = _round_pt(chain[-1])
    if len(chain) < 3 or _line_gap(chain) <= max_error * 0.5:
        return [("L", end[0], end[1])]
    cubic = _as_cubic(chain)
    if cubic is not None and _span_error(chain, cubic) <= max_error:
        return [cubic]
    start = _round_pt(chain[0])
    controls = _strong_minimax_cubic(chain, start, end, max_error, thorough=thorough)
    if controls is None:
        return None
    return [("C", controls[0], controls[1], controls[2], controls[3], end[0], end[1])]


def _split_span_once(
    chain: list[tuple[float, float]], max_error: float
) -> list[tuple] | None:
    """一本で足りない区間を、一度だけ割る。"""
    ranked = sorted(
        (
            max(
                _cheap_span_error(chain[: cut + 1], max_error),
                _cheap_span_error(chain[cut:], max_error),
            ),
            cut,
        )
        for cut in range(3, len(chain) - 3)
    )
    for cheap, cut in ranked:
        if cheap > max_error:
            break
        left = _cheap_span(chain[: cut + 1], max_error)
        right = _cheap_span(chain[cut:], max_error)
        if left is None or right is None:
            continue
        return left + right
    return None


def _fit_minimax_pins(
    points: list[tuple[float, float]],
    curve: dict,
    *,
    hole: bool,
    line_tol: float,
    budget: int,
    glyph: str,
) -> ContourPath | None:
    """予算に数えた角・極値・接点を節にし、足りない区間だけ割る。"""
    ring = _open_ring(points)
    if len(ring) < 4:
        return None
    corner = float(curve["corner_deg"])
    max_error = float(curve["max_error"])
    pins = set(detect_corners(ring, angle_deg=corner, min_sep_upm=10.0))
    pins.update(_polyline_extrema(ring))
    pins.update(_round_contacts(ring, corner))
    pins.update(_crowded_corners(ring, corner))
    if len(pins) < 3 or len(pins) > budget:
        return None
    ordered = sorted(pins)
    spans: list[list[tuple[float, float]]] = []
    fitted_spans: list[list[tuple] | None] = []
    for index, start_at in enumerate(ordered):
        end_at = ordered[(index + 1) % len(ordered)]
        chain = ring[start_at : end_at + 1] if end_at > start_at else ring[start_at:] + ring[: end_at + 1]
        spans.append(chain)
        fitted = _span_curve(chain, max_error)
        if fitted is None:
            fitted = _split_span_once(chain, max_error)
        fitted_spans.append(fitted)
    if any(fitted is None for fitted in fitted_spans):
        return None

    def assemble(parts: list[list[tuple]]) -> ContourPath | None:
        segs = [seg for part in parts for seg in part]
        path = _post(
            ContourPath(start=_round_pt(ring[ordered[0]]), segs=segs),
            points,
            curve,
            hole=hole,
            line_tol=line_tol,
        )
        if len(path.on_curve_points()) > budget:
            return None
        if hausdorff_path_to_polyline(path, points) > max_error:
            return None
        if _reject(path, points, max_error, glyph) is not None:
            return None
        return path

    path = assemble([fitted for fitted in fitted_spans if fitted is not None])
    if path is not None:
        return path
    # 割ると予算を超える区間だけ、別の初期値から一本に当て直す。
    # 誤差の大きい区間から戻す。近い区間は、一本にできないことが多い。
    retry = []
    for index, chain in enumerate(spans):
        current = fitted_spans[index]
        if current is None or len(current) < 2:
            continue
        start, end = _round_pt(chain[0]), _round_pt(chain[-1])
        fitted = _fit_cubic(chain, reparam_iters=12)
        if fitted is None:
            seed_error = 1e9
        else:
            seed = [fitted[1][0], fitted[1][1], fitted[2][0], fitted[2][1]]

            def score(point: list[float], start=start, end=end, chain=chain) -> float:
                return _cubic_error(start, (point[0], point[1], point[2], point[3]), end, chain)

            controls = list(seed)
            for step in (20.0, 8.0, 3.0, 1.0, 0.4, 0.2):
                controls = _nelder(score, controls, step, 200)
            seed_error = score([float(round(value)) for value in controls])
        retry.append((seed_error, index, chain))
    retry.sort(reverse=True)
    changed = False
    for _seed_error, index, chain in retry:
        thorough = _span_curve(chain, max_error, thorough=True)
        if thorough is None:
            continue
        fitted_spans[index] = thorough
        changed = True
        path = assemble([fitted for fitted in fitted_spans if fitted is not None])
        if path is not None:
            return path
    if not changed:
        return None
    return assemble([fitted for fitted in fitted_spans if fitted is not None])


def _drop_one_minimax(
    path: ContourPath,
    points: list[tuple[float, float]],
    curve: dict,
    *,
    hole: bool,
    line_tol: float,
    glyph: str,
) -> ContourPath | None:
    """隣り合う2区間を、最大誤差の小さい1本にできる節を一つ落とす。"""
    nodes = path.on_curve_points()
    segs = list(path.segs)
    count = len(nodes)
    if count < 4 or len(segs) != count:
        return None
    ring = _open_ring(points)
    max_error = float(curve["max_error"])
    best: tuple[int, float, ContourPath] | None = None
    for index in range(count):
        start = nodes[(index - 1) % count]
        end = nodes[(index + 1) % count]
        if math.hypot(end[0] - start[0], end[1] - start[1]) < 1e-6:
            continue
        chain = _chain_through(ring, start, nodes[index], end)
        if chain is None or len(chain) < 2:
            continue
        if _line_gap(chain) <= max_error * 0.5:
            seg: tuple = ("L", float(end[0]), float(end[1]))
        else:
            controls = _minimax_cubic(chain, start, end, max_error)
            if controls is None:
                continue
            seg = ("C", controls[0], controls[1], controls[2], controls[3], float(end[0]), float(end[1]))
        if index == 0:
            trial = ContourPath(start=nodes[1], segs=segs[1:-1] + [seg])
        else:
            trial = ContourPath(start=path.start, segs=segs[: index - 1] + [seg] + segs[index + 1 :])
        if len(trial.segs) < 3:
            continue
        posted = _post(trial, points, curve, hole=hole, line_tol=line_tol)
        error = hausdorff_path_to_polyline(posted, points)
        posted_nodes = len(posted.on_curve_points())
        if (
            posted_nodes < count
            and error <= max_error
            and _reject(posted, points, max_error, glyph) is None
        ):
            cand = (posted_nodes, error, posted)
            if best is None or cand[0] < best[0] or (cand[0] == best[0] and cand[1] < best[1]):
                best = cand
    return None if best is None else best[2]


def _shed_minimax(
    path: ContourPath,
    points: list[tuple[float, float]],
    curve: dict,
    *,
    hole: bool,
    line_tol: float,
    budget: int,
    glyph: str,
) -> ContourPath | None:
    """予算に収まるまで、最大誤差を小さくした曲線で節を落とす。"""
    current = path
    for _ in range(8):
        if len(current.on_curve_points()) <= budget:
            break
        dropped = _drop_one_minimax(
            current, points, curve, hole=hole, line_tol=line_tol, glyph=glyph
        )
        if dropped is None or len(dropped.on_curve_points()) >= len(current.on_curve_points()):
            return None
        current = dropped
    if len(current.on_curve_points()) > budget:
        return None
    max_error = float(curve["max_error"])
    if hausdorff_path_to_polyline(current, points) > max_error:
        return None
    if _reject(current, points, max_error, glyph) is not None:
        return None
    return current


def _shed_nodes(
    path: ContourPath,
    points: list[tuple[float, float]],
    curve: dict,
    *,
    hole: bool,
    line_tol: float,
    budget: int,
    glyph: str,
) -> ContourPath | None:
    """予算に収まるまで、誤差 0.6 以内で節を落とす。収まらなければ採らない。"""
    current = path
    best: ContourPath | None = None
    for _ in range(8):
        before = len(current.on_curve_points())
        if before <= budget:
            best = current
            break
        dropped = _drop_one_node(
            current, points, curve, hole=hole, line_tol=line_tol, glyph=glyph
        )
        if dropped is None or len(dropped.on_curve_points()) >= before:
            break
        current = dropped
        best = current
    if best is None or len(best.on_curve_points()) > budget:
        return None
    max_error = float(curve["max_error"])
    if hausdorff_path_to_polyline(best, points) > max_error:
        return None
    if _reject(best, points, max_error, glyph) is not None:
        return None
    return best


def _fit_in_source_order(
    outline: GlyphOutline, style: Style
) -> list[tuple[tuple[float, float], ContourPath]]:
    """様式の誤差上限でフィットする。極値を入れ、丸め後に誤差と自己交差を見る。

    角と極値を固定したフィットと、従来のフィットを比べ、オンカーブ点が少ない方を採る。
    整形が極値を外した開いた腕は、天地の極値を節に取り直す。
    """
    curve = style.curve
    limit = float(curve["max_error"]) + 0.75
    # 後処理をかける字は、ゆるい曲線を直線にしない（弦から 1.0 では 41 UPM の弦で曲率 0.005 まで直線になる）。
    line_tol = 0.25 if outline.fair else 1.0
    fitted: list[tuple[tuple[float, float], ContourPath]] = []
    for contour, hole in zip(outline.contours, outline.holes):
        points = [(p.x, p.y) for p in contour]
        ellipse = _exact_ellipse(points, hole=hole)
        if ellipse is not None and _reject(ellipse, points, limit, outline.glyph) is None:
            origin = min(ellipse.on_curve_points(), key=lambda p: (p[1], p[0]))
            fitted.append((origin, ellipse))
            continue
        primary, _meta = fit_closed_contour(
            points,
            max_error_upm=float(curve["max_error"]),
            corner_deg=float(curve["corner_deg"]),
            max_anchors=int(curve["max_anchors_per_contour"]),
        )
        pinned = fit_pinned_contour(
            points,
            max_error_upm=float(curve["max_error"]),
            corner_deg=float(curve["corner_deg"]),
        )
        chosen: ContourPath | None = None
        reason = f"{outline.glyph}: fit failed"
        for candidate in (primary, pinned):
            if candidate is None:
                continue
            path = _post(candidate, points, curve, hole=hole, line_tol=line_tol)
            rejection = _reject(path, points, limit, outline.glyph)
            if rejection is not None:
                reason = rejection
                continue
            if chosen is None or len(path.segs) < len(chosen.segs):
                chosen = path
        if chosen is None:
            raise ValueError(reason)
        budget = _anchor_budget(
            points, float(curve["corner_deg"]), int(curve["max_anchors_per_contour"]),
            pop=style.name == "pop",
        )
        if len(chosen.on_curve_points()) > budget:
            tight = fit_pinned_contour(
                points,
                max_error_upm=float(curve["max_error"]),
                corner_deg=float(curve["corner_deg"]),
                reparam_iters=12,
            )
            if tight is not None:
                refit = _post(tight, points, curve, hole=hole, line_tol=line_tol)
                error = hausdorff_path_to_polyline(refit, points)
                if (
                    error <= float(curve["max_error"])
                    and len(refit.on_curve_points()) <= budget
                    and _reject(refit, points, limit, outline.glyph) is None
                ):
                    chosen = refit
        spare = _economical_contour(points, curve, hole=hole, line_tol=line_tol)
        if spare is not None:
            spare_err = hausdorff_path_to_polyline(spare, points)
            chosen_err = hausdorff_path_to_polyline(chosen, points)
            # 誤差 0.6 以内の方を採るのは、今の当てはめより節が少なく誤差も小さいとき（一様な線の様式だけ。
            # nib の様式の当てはめは、凍結した G-SEP の距離が余裕なく乗っているので替えない）。
            # または予算に収まり、今の当てはめが予算を超えたか、誤差が 0.85 を超えたとき。
            within = spare_err <= float(curve["max_error"]) + 1e-6
            spare_nodes = len(spare.on_curve_points())
            too_coarse = chosen_err > float(curve["max_error"]) + 0.25
            fewer_and_closer = (
                style.pen.type == "mono"
                and spare_nodes < len(chosen.on_curve_points())
                and spare_err <= chosen_err
            )
            if within and (
                fewer_and_closer
                or (spare_nodes <= budget and (len(chosen.on_curve_points()) > budget or too_coarse))
            ):
                chosen = spare
        # 節点数が同じだと上の比較は動かない。一様な線で、今の当てはめが
        # 誤差か予算を外しているときだけ、両方を満たす候補へ替える。
        max_error = float(curve["max_error"])
        if style.pen.type == "mono" and (
            hausdorff_path_to_polyline(chosen, points) > max_error
            or len(chosen.on_curve_points()) > budget
        ):
            options = [chosen]
            if style.name == "pop":
                # 直線の端を節に足すと予算を超える。接点だけで収まる輪郭と、
                # 誤差 0.6 以内で節を落とせる輪郭だけを候補に足す。
                contacted = _fit_contact_pins(points, curve, hole=hole, line_tol=line_tol)
                if contacted is not None:
                    options.append(contacted)
                pinned = _fit_minimax_pins(
                    points,
                    curve,
                    hole=hole,
                    line_tol=line_tol,
                    budget=budget,
                    glyph=outline.glyph,
                )
                if pinned is not None:
                    options.append(pinned)
                shed = _shed_nodes(
                    chosen,
                    points,
                    curve,
                    hole=hole,
                    line_tol=line_tol,
                    budget=budget,
                    glyph=outline.glyph,
                )
                if shed is not None:
                    options.append(shed)
                base = shed if shed is not None else chosen
                if pinned is None and len(base.on_curve_points()) > budget:
                    # 最小二乗では落ちない節も、最大誤差を小さくした曲線なら一本にできる。
                    tightened = _shed_minimax(
                        base,
                        points,
                        curve,
                        hole=hole,
                        line_tol=line_tol,
                        budget=budget,
                        glyph=outline.glyph,
                    )
                    if tightened is not None:
                        options.append(tightened)
            tight = fit_pinned_contour(
                points,
                max_error_upm=max_error,
                corner_deg=float(curve["corner_deg"]),
                reparam_iters=12,
            )
            if tight is not None:
                options.append(_post(tight, points, curve, hole=hole, line_tol=line_tol))
            if spare is not None:
                options.append(spare)
            legal = []
            for path in options:
                nodes = len(path.on_curve_points())
                if nodes <= budget:
                    path = _settle_cubic_controls(path, points, max_error, outline.glyph)
                error = hausdorff_path_to_polyline(path, points)
                nodes = len(path.on_curve_points())
                if (
                    error <= max_error
                    and nodes <= budget
                    and _reject(path, points, limit, outline.glyph) is None
                ):
                    legal.append((nodes, error, path))
            if legal:
                chosen = min(legal, key=lambda item: (item[0], item[1]))[2]
        if outline.fair:
            faired = fair_contour(chosen, points)
            if _reject(faired, points, limit, outline.glyph) is None:
                chosen = faired
            else:
                rescued = _faired_crown(
                    points,
                    curve,
                    hole=hole,
                    line_tol=line_tol,
                    limit=limit,
                    glyph=outline.glyph,
                )
                if rescued is not None:
                    chosen = rescued
        if style.pen.type == "mono":
            chosen = _nudge_line_nodes(chosen, points, max_error, outline.glyph)
        origin = min(chosen.on_curve_points(), key=lambda p: (p[1], p[0]))
        fitted.append((origin, chosen))
    return fitted


def fit_outline(outline: GlyphOutline, style: Style) -> tuple[ContourPath, ...]:
    """書き出し用の輪郭を、開始点の y、x の順に返す。"""
    fitted = _fit_in_source_order(outline, style)
    fitted.sort(key=lambda item: (item[0][1], item[0][0]))
    return tuple(path for _origin, path in fitted)


def fit_violations(outline: GlyphOutline, style: Style) -> list[str]:
    """凍結前の診断。並べ替え前の各輪郭を、丸めの猶予なしで元の点列と照合する。"""
    curve = style.curve
    limit = float(curve["max_error"])
    fitted = _fit_in_source_order(outline, style)
    failures = []
    for index, (contour, (_, path)) in enumerate(zip(outline.contours, fitted, strict=True)):
        points = [(point.x, point.y) for point in contour]
        budget = _anchor_budget(
            points, float(curve["corner_deg"]), int(curve["max_anchors_per_contour"]),
            pop=style.name == "pop",
        )
        error = hausdorff_path_to_polyline(path, points)
        nodes = len(path.on_curve_points())
        label = f"{outline.glyph}[{index}]"
        if error > limit:
            failures.append(f"{label}: error {error:.5f} > {limit} UPM")
        if nodes > budget:
            failures.append(f"{label}: nodes {nodes} > {budget}")
    return failures
