"""
Planner fallback：按优先级选择最高错误类型（跳过 Planner LLM）。
"""

from typing import List, Dict, Tuple, Optional

from core.eval.error_parser import (
    parse_verus_errors,
    group_errors_by_type,
    sort_grouped_errors_by_priority,
    _format_errors_for_type,
    _matches_target_file,
    _in_range,
    _in_any_range,
)

DEFAULT_PRIORITY = [
    "UnresolvedImport",
    "CantFindValue",
    "ExpectedCurlyBraces",
    "ExecInSpecContext",
    "OldSyntaxMisuse",
    "TrackedViewMismatch",
    "MismatchedType",
    "TypeAnnotationNeeded",
    "IncompatibleTypes",
    "BadQuantifierSyntax",
    "PatternInTraitMethod",
    "UnexpectedToken",
    "ExpectedComma",
    "PreCondFail",
    "PostCondFail",
    "InvFailEnd",
    "InvFailFront",
    "AssertFail",
    "ArithmeticFlow",
    "TriggerInferenceFail",
    "UnknownProver",
    "Other",
]


def select_priority_error(
    stdout: str,
    stderr: str,
    target_file: Optional[str],
    start_line: Optional[int],
    end_line: Optional[int],
    aux_ranges: Optional[List[Tuple[int, int]]],
    priority_list: List[str],
    unknown_as_other: bool = True,
    max_errors_per_type: int = 5,
) -> Tuple[str, List[Dict], str]:
    """
    从 Verus 输出中按优先级选择错误类型，并返回格式化错误文本。

    Args:
        stdout/stderr: Verus 输出
        target_file: 目标文件（用于范围过滤）
        start_line/end_line: 目标函数范围
        aux_ranges: 附加范围列表（如 SPEC_AUX marker 行段）
        priority_list: 错误类型优先级列表（越靠前优先级越高）
        unknown_as_other: 未知类型是否视为 Other
        max_errors_per_type: 每类最多返回的错误条数

    Returns:
        (error_type, errors, formatted_text)
    """
    combined_output = (stdout or "") + "\n" + (stderr or "")
    errors_all = parse_verus_errors(combined_output)
    if not errors_all:
        truncated = combined_output[:3000] if len(combined_output) > 3000 else combined_output
        return "Other", [], truncated

    errors = errors_all
    filtered_note = ""
    if target_file:
        filtered = []
        for e in errors_all:
            if not _matches_target_file(e.get("file_path", ""), target_file):
                continue
            try:
                line_no = int(e.get("line", -1))
            except Exception:
                line_no = -1
            in_main = _in_range(line_no, start_line, end_line)
            in_aux = _in_any_range(line_no, aux_ranges)
            if in_main or in_aux:
                filtered.append(e)
        if filtered:
            errors = filtered
        else:
            filtered_note = (
                f"NOTE: No errors found within current function/SPEC_AUX range "
                f"(file={target_file}, start_line={start_line}, end_line={end_line}, aux_ranges={aux_ranges or []}). "
                f"Showing top global errors instead."
            )

    effective_priority = priority_list or DEFAULT_PRIORITY

    if unknown_as_other:
        priority_set = set(effective_priority)
        for e in errors:
            if e.get("error_type") not in priority_set:
                e["error_type"] = "Other"

    grouped = group_errors_by_type(errors)
    chosen_type = None
    if effective_priority:
        for et in effective_priority:
            if et in grouped and grouped[et]:
                chosen_type = et
                break

    if not chosen_type:
        sorted_grouped = sort_grouped_errors_by_priority(grouped)
        if sorted_grouped:
            chosen_type = next(iter(sorted_grouped.keys()))
        else:
            chosen_type = "Other"

    chosen_errors = grouped.get(chosen_type, [])[:max_errors_per_type]
    return _format_errors_for_type(chosen_type, chosen_errors, filtered_note)
