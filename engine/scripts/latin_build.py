#!/usr/bin/env python3
"""内部用にパイロット6字を OTF と TTF にする。引き渡し用ではない。"""

from __future__ import annotations

import argparse
import json

from engine.latin.build import build_glyph
from engine.latin.compile import BUILD_DIR, build_style, skeleton_name
from engine.latin.glyphset import REQUIRED_CHARS
from engine.latin.load import load_resolved
from engine.latin.measure import measure_otf
from engine.latin.outline import fit_violations


def check_fit(styles: list[str], names: list[str]) -> int:
    """フォントを生成せず、指定字の違反だけを報告する。"""
    glyphs = names or [ch for ch in REQUIRED_CHARS if not ch.isspace()]
    failed = 0
    for style in styles:
        for name in glyphs:
            try:
                resolved = load_resolved(skeleton_name(name), style)
                errors = fit_violations(build_glyph(resolved), resolved.style)
            except ValueError as exc:
                errors = [f"{name}: {exc}"]
            if errors:
                failed += 1
                for error in errors:
                    print(f"{style} {error}")
    print(f"fit: {failed}/{len(styles) * len(glyphs)} failed")
    return int(failed > 0)


def main() -> None:
    parser = argparse.ArgumentParser(description="ラテン書体の内部ビルド（version 0.001）")
    parser.add_argument("--style", action="append", dest="styles")
    parser.add_argument(
        "--check-fit", nargs="*", metavar="GLYPH",
        help="丸め後の誤差と節点数を検査（省略時はモダン全37字、例: --check-fit 2 S）",
    )
    args = parser.parse_args()
    if args.check_fit is not None:
        raise SystemExit(check_fit(args.styles or ["modern"], args.check_fit))
    styles = args.styles or ["modern", "classic", "chic", "pop"]
    report = {}
    for name in styles:
        paths = build_style(name)
        metrics = measure_otf(paths["otf"])
        report[name] = {"otf": str(paths["otf"]), "ttf": str(paths["ttf"]), **metrics}
        print(name, paths["otf"])
    out = BUILD_DIR / "separation.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
