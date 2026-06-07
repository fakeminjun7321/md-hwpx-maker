from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    load_dotenv = None

from .ai import cleanup_with_ai
from .renderer import render_hwpx


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Markdown을 깨지지 않는 HWPX로 변환합니다.")
    parser.add_argument("input_md", type=Path, help="입력 Markdown 파일")
    parser.add_argument("-o", "--output", type=Path, help="출력 .hwpx 경로")
    parser.add_argument(
        "--ai",
        choices=["render", "ollama", "anthropic"],
        default="render",
        help="render=원문 그대로 변환, ollama=로컬 AI 정리, anthropic=API 정리",
    )
    parser.add_argument("--model", default="", help="AI 모델명")
    parser.add_argument("--instruction", default="", help="AI에게 줄 추가 지시")
    parser.add_argument("--font", default="Malgun Gothic", help="HWPX 글꼴")
    parser.add_argument("--title", default="", help="문서 제목 강제 지정")
    return parser


def main(argv: list[str] | None = None) -> int:
    if load_dotenv is not None:
        load_dotenv()

    args = build_parser().parse_args(argv)
    if not args.input_md.exists():
        print(f"입력 파일이 없습니다: {args.input_md}", file=sys.stderr)
        return 2

    markdown = args.input_md.read_text(encoding="utf-8")
    output = args.output or args.input_md.with_suffix(".hwpx")

    try:
        result = cleanup_with_ai(
            markdown,
            provider=args.ai,
            filename=args.input_md.name,
            instruction=args.instruction,
            model=args.model,
        )
        final_title = args.title or result.title
        render_hwpx(result.markdown, output, title=final_title, font_face=args.font)
    except Exception as exc:
        print(f"실패: {exc}", file=sys.stderr)
        return 1

    print(f"완료: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
