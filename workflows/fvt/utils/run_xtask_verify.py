#!/usr/bin/env python3
"""
使用 xtask_runner 运行 Verus，并判断是否验证通过。
"""

import argparse
import os
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(_ROOT)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core.eval.xtask_runner import run_project_verus_xtask
from core.eval.verus_runner import parse_verus_result


def _filter_warnings(text: str) -> str:
    if not text or not text.strip():
        return ""
    lines = text.splitlines()
    keep_lines = []
    skipping = False
    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith("warning:"):
            skipping = True
            continue
        if skipping:
            if stripped == "":
                skipping = False
            continue
        keep_lines.append(line)
    return "\n".join(keep_lines).strip()


def main() -> int:
    default_project = os.path.join(
        _REPO_ROOT, "dataset", "Y", "fvt10-pt-cursor-navigation"
    )
    parser = argparse.ArgumentParser(
        description="使用 xtask_runner 验证 Verus 项目"
    )
    parser.add_argument(
        "project",
        nargs="?",
        default=default_project,
        help="项目路径（默认：dataset/Y/fvt10-pt-cursor-navigation）",
    )
    parser.add_argument(
        "--structured",
        action="store_true",
        help="输出结构化结果（默认输出 Verus 原始日志）",
    )
    parser.add_argument(
        "--suppress-warnings",
        action="store_true",
        help="通过 rustc 参数抑制 Rust 警告输出",
    )
    parser.add_argument(
        "--errors-only",
        action="store_true",
        help="仅隐藏 warning 信息（保留 verified/error 结果）",
    )
    parser.add_argument(
        "--hide-warnings",
        action="store_true",
        help="隐藏 warning 信息（保留 verified/error 结果）",
    )
    parser.add_argument(
        "--hide-compile",
        action="store_true",
        help="隐藏 xtask compile 阶段的输出",
    )
    args = parser.parse_args()

    project = os.path.abspath(args.project)
    rustc_flags = ["-Awarnings"] if args.suppress_warnings else None
    stdout, stderr = run_project_verus_xtask(
        project,
        rustc_flags=rustc_flags,
        include_compile_logs=not args.hide_compile,
    )
    result = parse_verus_result(stdout, stderr)

    if args.structured:
        print(result)
    else:
        out_text = stdout.strip()
        err_text = stderr.strip()
        if args.errors_only or args.hide_warnings:
            out_text = _filter_warnings(out_text)
            err_text = _filter_warnings(err_text)
        if out_text:
            print(out_text)
        if err_text:
            print(err_text, file=sys.stderr)

    return 0 if result.get("is_verified") else 1


if __name__ == "__main__":
    raise SystemExit(main())
