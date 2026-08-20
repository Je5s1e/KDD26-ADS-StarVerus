import re
from typing import List, Optional, Tuple

from utils.csv_util import extract_functions, normalize_impl_name
from utils.indent_util import (
    _find_block_end_from_brace,
    _find_function_body_brace_line,
    _find_open_brace_from_line,
)


def resolve_impl_name_from_source(
    file_path: str,
    target_func_name: str,
    target_start_line: Optional[int],
) -> Optional[str]:
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except OSError:
        return None
    functions = extract_functions(content, file_path)
    matches = [fn for fn in functions if fn.get("function_name") == target_func_name]
    if target_start_line is not None:
        for fn in matches:
            if fn.get("start_line") == target_start_line:
                return normalize_impl_name(fn.get("implementation_name", ""))
    if len(matches) == 1:
        return normalize_impl_name(matches[0].get("implementation_name", ""))
    return None


def _find_body_brace_pos(lines: List[str]) -> Optional[Tuple[int, int]]:
    fn_sig_re = re.compile(r"\bfn\s+\w+")
    fn_start_idx = None
    for i, line in enumerate(lines):
        if line.strip().startswith("//"):
            continue
        if fn_sig_re.search(line):
            fn_start_idx = i
            break
    if fn_start_idx is None:
        return None
    body_line_idx, body_col = _find_function_body_brace_line(lines, fn_start_idx)
    if body_line_idx == -1:
        body_line_idx, body_col = _find_open_brace_from_line(lines, fn_start_idx)
    if body_line_idx == -1:
        return None
    return body_line_idx, body_col


def _find_body_start_line(lines: List[str]) -> Optional[int]:
    brace_pos = _find_body_brace_pos(lines)
    if not brace_pos:
        return None
    return brace_pos[0]


def _find_body_end_line(lines: List[str]) -> Optional[int]:
    brace_pos = _find_body_brace_pos(lines)
    if not brace_pos:
        return None
    end_idx = _find_block_end_from_brace(lines, brace_pos[0], brace_pos[1])
    if end_idx == -1:
        return None
    return end_idx


def build_signature_only(function_struct: str) -> str:
    lines = function_struct.splitlines()
    if not lines:
        return function_struct
    body_start = _find_body_start_line(lines)
    body_end = _find_body_end_line(lines)
    if body_start is None or body_end is None:
        return function_struct
    if body_start == body_end:
        return function_struct
    header = lines[: body_start + 1]
    closing = lines[body_end]
    return "\n".join(header + [closing])


def _extract_callsite_snippet(
    function_struct: str,
    target_func_name: str,
    window: int,
) -> Optional[str]:
    lines = function_struct.splitlines()
    if not lines:
        return None
    body_start = _find_body_start_line(lines)
    body_end = _find_body_end_line(lines)
    if body_start is None or body_end is None or body_end <= body_start:
        return None
    call_re = re.compile(
        rf"(?<!\w)(?:[A-Za-z_]\w*::|[A-Za-z_]\w*\.)?{re.escape(target_func_name)}\s*\("
    )
    call_lines: List[int] = []
    for idx in range(body_start + 1, body_end):
        line = lines[idx]
        stripped = line.strip()
        if stripped.startswith("//") or stripped.startswith("///"):
            continue
        if call_re.search(line):
            call_lines.append(idx)
    if not call_lines:
        return None
    keep_ranges: List[Tuple[int, int]] = []
    for idx in call_lines:
        start = max(body_start + 1, idx - window)
        end = min(body_end - 1, idx + window)
        keep_ranges.append((start, end))
    keep_ranges.sort()
    merged: List[Tuple[int, int]] = []
    for start, end in keep_ranges:
        if not merged or start > merged[-1][1] + 1:
            merged.append((start, end))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
    snippet_lines: List[str] = []
    for start, end in merged:
        snippet_lines.extend(lines[start : end + 1])
    return "\n".join(snippet_lines).rstrip()


def build_caller_snippet_function(
    function_struct: str,
    target_func_name: str,
    window: int,
) -> str:
    lines = function_struct.splitlines()
    if not lines:
        return function_struct
    body_start = _find_body_start_line(lines)
    body_end = _find_body_end_line(lines)
    if body_start is None or body_end is None or body_end <= body_start:
        return build_signature_only(function_struct)
    snippet = _extract_callsite_snippet(function_struct, target_func_name, window)
    if not snippet:
        return build_signature_only(function_struct)
    header = lines[: body_start + 1]
    closing = lines[body_end]
    snippet_lines = snippet.splitlines()
    return "\n".join(header + snippet_lines + [closing])

