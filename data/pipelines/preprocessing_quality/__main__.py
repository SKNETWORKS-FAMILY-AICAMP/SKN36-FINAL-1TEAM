"""Command-line entry point; all input and output paths are explicit."""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from . import QualityConfig, QualityError, build, verify


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FastMoss 제외 오프라인 품질 보완·검증")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("build", "verify"):
        sub = commands.add_parser(command)
        sub.add_argument("--baseline-dir", type=Path, required=True)
        sub.add_argument("--supplement-dir", type=Path, required=True)
        sub.add_argument("--output-dir", type=Path, required=True)
        sub.add_argument("--papers-manifest", type=Path)
        if command == "build":
            sub.add_argument("--chunk-chars", type=int, default=1200)
            sub.add_argument("--overlap-chars", type=int, default=150)
    args = parser.parse_args(argv)
    try:
        config = QualityConfig(
            baseline=args.baseline_dir,
            supplement=args.supplement_dir,
            output=args.output_dir,
            papers_manifest=args.papers_manifest,
            chunk_chars=getattr(args, "chunk_chars", 1200),
            overlap_chars=getattr(args, "overlap_chars", 150),
        )
        result = build(config) if args.command == "build" else verify(config)
    except (QualityError, OSError, ET.ParseError, json.JSONDecodeError) as error:
        print(f"품질 보완 오류: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
