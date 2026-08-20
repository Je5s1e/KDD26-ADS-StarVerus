"""
Verus 错误解析模块

提供 Verus 错误信息的解析、分类和格式化功能。
"""

import re
import os.path as osp
from enum import Enum
from collections import defaultdict, OrderedDict
from typing import Dict, List, Tuple, Optional, Any


# ==================== Verus 错误类型定义 ====================

class VerusErrorType(Enum):
    """Verus 错误类型枚举，按优先级排序"""
    UnresolvedImport = 1
    CantFindValue = 2
    ExpectedCurlyBraces = 3

    # 子类化的高频编译阻塞错误（应优先处理）
    ExecInSpecContext = 4
    OldSyntaxMisuse = 5
    TrackedViewMismatch = 6

    MismatchedType = 7
    TypeAnnotationNeeded = 8
    IncompatibleTypes = 9

    BadQuantifierSyntax = 10
    # rustc E0642：trait / extern 无体方法参数不能用 pattern（如 Tracked(x): Tracked<T>）
    PatternInTraitMethod = 11
    UnexpectedToken = 12
    ExpectedComma = 13

    # 逻辑验证错误
    PreCondFail = 14
    PostCondFail = 15
    InvFailEnd = 16
    InvFailFront = 17
    AssertFail = 18
    ArithmeticFlow = 19

    # 证明与推理问题
    TriggerInferenceFail = 20
    UnknownProver = 21

    Other = 999


# 错误类型关键字映射（枚举版本）
VERUS_ERROR_TYPES = {
    # 高频子类错误
    "cannot call exec function in spec context": VerusErrorType.ExecInSpecContext,
    "is exec-mode, cannot be used in ghost/spec context": VerusErrorType.ExecInSpecContext,
    "only a variable binding is allowed as the argument to old": VerusErrorType.OldSyntaxMisuse,
    "in requires, use old(self)": VerusErrorType.OldSyntaxMisuse,

    # 类型相关错误
    "expected &tracked": VerusErrorType.TrackedViewMismatch,
    "mismatched types": VerusErrorType.MismatchedType,
    "type annotations needed": VerusErrorType.TypeAnnotationNeeded,
    "incompatible types": VerusErrorType.IncompatibleTypes,

    # 作用域导入/导出错误
    "cannot find value": VerusErrorType.CantFindValue,
    "unresolved import": VerusErrorType.UnresolvedImport,

    # 逻辑验证错误
    "invariant not satisfied before loop": VerusErrorType.InvFailFront,
    "invariant not satisfied at end of loop body": VerusErrorType.InvFailEnd,
    "precondition not satisfied": VerusErrorType.PreCondFail,
    "postcondition not satisfied": VerusErrorType.PostCondFail,
    "assertion failed": VerusErrorType.AssertFail,
    "possible arithmetic underflow/overflow": VerusErrorType.ArithmeticFlow,

    # 语法结构错误
    "expected curly braces": VerusErrorType.ExpectedCurlyBraces,
    "expected `,`": VerusErrorType.ExpectedComma,
    "patterns aren't allowed in methods without bodies": VerusErrorType.PatternInTraitMethod,
    "unexpected token": VerusErrorType.UnexpectedToken,
    "forall, choose, and exists do not allow parentheses": VerusErrorType.BadQuantifierSyntax,

    # 证明与推理问题
    "Could not automatically infer triggers": VerusErrorType.TriggerInferenceFail,
    "unknown prover": VerusErrorType.UnknownProver,
}

# 错误类型关键字映射（字符串版本，用于解析）
ERROR_TYPE_KEYWORDS = {
    "cannot call exec function in spec context": "ExecInSpecContext",
    "is exec-mode, cannot be used in ghost/spec context": "ExecInSpecContext",
    "only a variable binding is allowed as the argument to old": "OldSyntaxMisuse",
    "in requires, use old(self)": "OldSyntaxMisuse",
    "expected `&tracked<": "TrackedViewMismatch",
    "mismatched types": "MismatchedType",
    "type annotations needed": "TypeAnnotationNeeded",
    "incompatible types": "IncompatibleTypes",
    "cannot find value": "CantFindValue",
    "unresolved import": "UnresolvedImport",
    "invariant not satisfied before loop": "InvFailFront",
    "invariant not satisfied at end of loop body": "InvFailEnd",
    "precondition not satisfied": "PreCondFail",
    "postcondition not satisfied": "PostCondFail",
    "assertion failed": "AssertFail",
    "possible arithmetic underflow/overflow": "ArithmeticFlow",
    "expected curly braces": "ExpectedCurlyBraces",
    "expected `,`": "ExpectedComma",
    "patterns aren't allowed in methods without bodies": "PatternInTraitMethod",
    "unexpected token": "UnexpectedToken",
    "forall, choose, and exists do not allow parentheses": "BadQuantifierSyntax",
    "Could not automatically infer triggers": "TriggerInferenceFail",
    "unknown prover": "UnknownProver",
}

# ==================== 错误子类二次识别（细分） ====================

_EXEC_IN_SPEC_HINTS = [
    "cannot call exec function in spec context",
    "cannot call function",
    "with mode exec",
    "is exec-mode, cannot be used in ghost/spec context",
    "in ghost context",
    "in spec context",
]

_EXEC_HELPER_HINTS = [
    "pnt_add(",
    "mut_pnt_add(",
    ".add(",
]

_SPEC_GHOST_CONTEXT_HINTS = [
    "ensures",
    "requires",
    "proof {",
    "by {",
    "let tracked",
    "invariant",
    "ghost",
]

_OLD_SYNTAX_HINTS = [
    "only a variable binding is allowed as the argument to old",
    "in requires, use old(self)",
    "old(self) to refer to pre-state",
]


def _contains_any(text: str, keywords: List[str]) -> bool:
    return any(k in text for k in keywords)


def _is_exec_in_spec_context(text: str) -> bool:
    if _contains_any(text, _EXEC_IN_SPEC_HINTS):
        return True
    if _contains_any(text, _EXEC_HELPER_HINTS) and _contains_any(text, _SPEC_GHOST_CONTEXT_HINTS):
        return True
    return False


def _is_old_syntax_misuse(text: str) -> bool:
    if _contains_any(text, _OLD_SYNTAX_HINTS):
        return True
    # 常见误用：old(self.cursor) / old(*self) / old(&self) / old(state@)
    if re.search(r"old\s*\(\s*(?:\*|&|[^)]*\.)", text):
        return True
    return False


def _is_tracked_view_mismatch(text: str) -> bool:
    if "tracked<" not in text or "expected" not in text or "found" not in text:
        return False
    if "expected `&tracked<" in text and "found `&tracked<" not in text:
        return True
    if "expected `tracked<" in text and "found `tracked<" not in text:
        return True
    if "expected `&tracked<" in text and ("found `&vm" in text or "found `&mem" in text):
        return True
    return False


def _refine_error_subtype(
    base_error_type: str,
    message: str,
    code_block: str,
) -> Optional[str]:
    """
    在粗分类（base_error_type）基础上做子类识别，返回更具体的 error_type。
    """
    text = f"{message or ''}\n{code_block or ''}".lower()

    if _is_old_syntax_misuse(text):
        return "OldSyntaxMisuse"
    if _is_exec_in_spec_context(text):
        return "ExecInSpecContext"
    if base_error_type in {"MismatchedType", "IncompatibleTypes", "Other"} and _is_tracked_view_mismatch(text):
        return "TrackedViewMismatch"
    return None


def parse_verus_errors(output: str) -> List[Dict[str, Any]]:
    """
    解析 verus 报错信息，提取结构化错误列表。
    
    Args:
        output: verus 输出（stdout + stderr）
    
    Returns:
        错误列表，每个错误包含：
        - error_type: 路由类型（优先使用子类）
        - base_error_type: 粗分类类型
        - error_subtype: 子类（未命中则为 None）
        - message, file_path, line, column, code
    """
    errors = []

    # 捕获 error + location
    header_pattern = re.compile(
        r'(error(?:\[[^\]]+\])?:[^\n]+)\n\s*-->\s*(.+?):(\d+):(\d+)',
        re.MULTILINE
    )

    # 捕获代码箭头行（带 | 和 --^）
    code_block_pattern = re.compile(
        r'^\s*\|\n(?:(?:\s*\d+\s*\|.*\n)|(?:\s*\|\s*.*\n))+',
        re.MULTILINE
    )

    pos = 0
    while True:
        header_match = header_pattern.search(output, pos)
        if not header_match:
            break

        error_type_msg = header_match.group(1).strip()
        file_path = header_match.group(2).strip()
        line = int(header_match.group(3))
        column = int(header_match.group(4))
        pos = header_match.end()

        # 尝试匹配紧跟在 header 后的代码块
        code_match = code_block_pattern.search(output, pos)
        code_block = ""
        message_detail = ""
        if code_match and code_match.start() <= pos + 5:  # 放宽匹配
            code_block = code_match.group().rstrip()
            pos = code_match.end()

            # 去掉前导 | 并作为 message_detail
            lines = code_block.split("\n")
            message_lines = [l[1:] if l.startswith("|") else l for l in lines if l.strip()]
            message_detail = "\n".join(message_lines)

        # 拆分 header 中原始 error type 和第一行 msg
        if ": " in error_type_msg:
            original_type, first_msg = error_type_msg.split(": ", 1)
        else:
            original_type = error_type_msg
            first_msg = ""

        # message = header msg + 详细信息
        message = first_msg
        if message_detail:
            message += "\n" + message_detail

        # 根据 message 内容匹配 base_error_type（粗分类）
        base_error_type = "Other"  # 默认
        for keyword, vtype in ERROR_TYPE_KEYWORDS.items():
            if keyword.lower() in message.lower():
                base_error_type = vtype
                break

        # 子类化细分（若命中则作为路由类型）
        error_subtype = _refine_error_subtype(base_error_type, message, code_block)
        routed_error_type = error_subtype or base_error_type

        errors.append({
            "error_type": routed_error_type,
            "base_error_type": base_error_type,
            "error_subtype": error_subtype,
            "message": message.strip(),
            "file_path": file_path,
            "line": line,
            "column": column,
            "code": code_block,
        })

    # rustc/Verus 有时先打印 `--> file:line:col` 与代码片段，再在末尾出现 `error:`，
    # 与主模式要求的「error 行在前」不一致；主模式未命中时必须回退解析，否则
    # check_function_clean 会误判为「无结构化错误」。
    if not errors:
        seen = set()
        for m in re.finditer(r"-->\s*(.+):(\d+):(\d+)", output):
            file_path = m.group(1).strip()
            line = int(m.group(2))
            column = int(m.group(3))
            key = (file_path, line, column)
            if key in seen:
                continue
            seen.add(key)
            errors.append({
                "error_type": "Other",
                "base_error_type": "Other",
                "error_subtype": None,
                "message": "",
                "file_path": file_path,
                "line": line,
                "column": column,
                "code": "",
            })

    return errors


def group_errors_by_type(errors: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """
    对 parse_verus_errors 的输出按照 error_type 分组。
    
    Args:
        errors: 错误列表
    
    Returns:
        按类型分组的错误字典
    """
    grouped = defaultdict(list)
    for err in errors:
        grouped[err['error_type']].append(err)
    return dict(grouped)


def get_error_priority(error_type: str) -> int:
    """
    获取错误类型的优先级
    
    Args:
        error_type: 错误类型名称
    
    Returns:
        优先级值（越小越优先）
    """
    if error_type in VerusErrorType.__members__:
        return VerusErrorType[error_type].value
    return VerusErrorType.Other.value


def sort_grouped_errors_by_priority(grouped_errors: Dict[str, List[Dict]]) -> OrderedDict:
    """
    对 group_errors_by_type 的输出按照优先级排序。
    
    Args:
        grouped_errors: 按类型分组的错误字典
    
    Returns:
        按优先级排序的有序字典
    """
    # 按优先级排序 key
    sorted_keys = sorted(grouped_errors.keys(), key=get_error_priority)

    # 构造新的有序字典
    sorted_grouped = OrderedDict()
    for k in sorted_keys:
        sorted_grouped[k] = grouped_errors[k]

    return sorted_grouped


def _normalize_path(p: str) -> str:
    """规范化路径（统一使用 /）"""
    return (p or "").replace("\\", "/")


def _matches_target_file(file_path: str, target: str) -> bool:
    """
    检查文件路径是否匹配目标文件
    
    Args:
        file_path: 错误中的文件路径
        target: 目标文件路径
    
    Returns:
        是否匹配
    """
    fp = _normalize_path(file_path)
    tf = _normalize_path(target)
    if not tf:
        return False
    # 若 target 给的是相对路径（如 src/foo.rs），优先按末尾匹配；否则按 basename 匹配
    if "/" in tf:
        return fp.endswith(tf) or fp.endswith("/" + tf)
    return fp.endswith("/" + tf) or fp.endswith(tf)


def _in_range(line_no: int, start_line: Optional[int], end_line: Optional[int]) -> bool:
    """
    检查行号是否在范围内
    
    Args:
        line_no: 行号
        start_line: 起始行（可选）
        end_line: 结束行（可选）
    
    Returns:
        是否在范围内
    """
    if line_no is None:
        return False
    if start_line is not None and start_line > 0 and line_no < start_line:
        return False
    if end_line is not None and end_line > 0 and line_no > end_line:
        return False
    return True


def _in_any_range(line_no: int, ranges: Optional[List[Tuple[int, int]]]) -> bool:
    """
    检查行号是否命中任意一个范围（用于附加范围，如 SPEC_AUX）。

    Args:
        line_no: 行号
        ranges: 范围列表 [(start, end), ...]

    Returns:
        是否命中任一范围
    """
    if line_no is None or not ranges:
        return False
    for item in ranges:
        if not item or len(item) != 2:
            continue
        start, end = item
        if _in_range(line_no, start, end):
            return True
    return False


def _display_file_path(p: str) -> str:
    """
    用于提示词展示的文件路径：避免输出临时目录的绝对路径。
    优先展示 'src/xxx.rs'（若存在），否则仅展示 basename。
    
    Args:
        p: 文件路径
    
    Returns:
        展示用的路径
    """
    s = _normalize_path(p)
    if not s:
        return ""
    marker = "/src/"
    if marker in s:
        return "src/" + s.split(marker, 1)[1]
    # 有些 verus 输出可能直接是相对路径或仅文件名
    return osp.basename(s)


def _format_errors_for_type(
    error_type: str,
    errors: List[Dict],
    filtered_note: str = ""
) -> Tuple[str, List[Dict], str]:
    """
    按指定类型格式化错误文本。
    
    Args:
        error_type: 错误类型
        errors: 错误列表
        filtered_note: 过滤说明
    
    Returns:
        (error_type, errors, formatted_text)
    """
    formatted_lines = [f"Error type: {error_type}"]
    if filtered_note:
        formatted_lines.append(filtered_note.rstrip("\n"))

    for i, err in enumerate(errors, 1):
        formatted_lines.append(f"\n--- Error {i} ---")
        if err.get("file_path"):
            shown = _display_file_path(err.get("file_path", ""))
            if shown:
                formatted_lines.append(f"File: {shown}")
        line_no = err.get('line', '?')
        col_no = err.get('column', '?')
        formatted_lines.append(f"Line {line_no}, Column {col_no}")
        formatted_lines.append(f"Message: {err.get('message', '')}")
        if err.get('code'):
            formatted_lines.append(f"Code:\n{err.get('code')}")

    formatted_text = "\n".join(formatted_lines)
    return error_type, errors, formatted_text


def extract_priority_errors(
    stdout: str,
    stderr: str,
    max_errors_per_type: int = 5,
    target_file: Optional[str] = None,
    start_line: Optional[int] = None,
    end_line: Optional[int] = None,
    aux_ranges: Optional[List[Tuple[int, int]]] = None,
    force_error_type: Optional[str] = None,
) -> Tuple[str, List[Dict], str]:
    """
    从 verus 输出中抽取并分组错误，返回优先级最高的一类错误。
    
    Args:
        stdout: verus 标准输出
        stderr: verus 标准错误输出
        max_errors_per_type: 每类错误最多返回的数量
        target_file: 目标文件路径（用于过滤）
        start_line: 起始行号（用于过滤）
        end_line: 结束行号（用于过滤）
        aux_ranges: 附加范围列表（如 SPEC_AUX marker 行段）
        force_error_type: 若指定，则强制提取该类型（若不存在则回退默认逻辑）
    
    Returns:
        (error_type, errors_list, formatted_errors_text)
        - error_type: 优先级最高的错误类型名称（字符串）
        - errors_list: 该类型的错误列表
        - formatted_errors_text: 格式化后的错误文本（用于填充 prompt）
    """
    combined_output = stdout + "\n" + stderr
    
    # 解析错误
    errors_all = parse_verus_errors(combined_output)
    
    if not errors_all:
        # 解析失败，返回原始输出的截断版本
        truncated = combined_output[:3000] if len(combined_output) > 3000 else combined_output
        return "Other", [], truncated

    # 若提供了目标文件/函数范围，则尽量只选取"落在该函数内"的错误，避免修错对象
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
            # 回退到全局错误，但标注一下，避免 LLM 过度依赖行号定位
            filtered_note = (
                f"NOTE: No errors found within current function/SPEC_AUX range "
                f"(file={target_file}, start_line={start_line}, end_line={end_line}, aux_ranges={aux_ranges or []}). "
                f"Showing top global errors instead.\n"
            )
    
    # 分组并排序
    grouped = group_errors_by_type(errors)

    # 若强制指定类型，则尝试取该类型
    if force_error_type:
        if force_error_type in grouped:
            forced_errors = grouped[force_error_type][:max_errors_per_type]
            return _format_errors_for_type(force_error_type, forced_errors, filtered_note)
        # 若不存在，继续走默认逻辑

    sorted_grouped = sort_grouped_errors_by_priority(grouped)
    
    if not sorted_grouped:
        truncated = combined_output[:3000] if len(combined_output) > 3000 else combined_output
        return "Other", [], truncated

    # 获取优先级最高的类型
    top_error_type = next(iter(sorted_grouped.keys()))
    top_errors = sorted_grouped[top_error_type][:max_errors_per_type]

    return _format_errors_for_type(top_error_type, top_errors, filtered_note)


def extract_errors_for_planner(
    stdout: str,
    stderr: str,
    target_file: Optional[str] = None,
    start_line: Optional[int] = None,
    end_line: Optional[int] = None,
    aux_ranges: Optional[List[Tuple[int, int]]] = None,
    top_k_types: int = 6,
    max_per_type: int = 3,
    max_chars: int = 8000,
    include_code_for_primary: bool = False,
) -> str:
    """
    生成用于 Planner 阶段提示词的多类型错误摘要。

    - 覆盖按优先级排序的前 top_k_types 个错误类型。
    - 每个类型最多展示 max_per_type 条代表性错误。
    - 输出结构化 Markdown，方便 LLM 阅读并感知"因果/触发"关系。
    - 超过 max_chars 时做硬截断（保留头部与已生成内容）。
    
    Args:
        stdout: verus 标准输出
        stderr: verus 标准错误输出
        target_file: 目标文件路径
        start_line: 起始行号
        end_line: 结束行号
        aux_ranges: 附加范围列表（如 SPEC_AUX marker 行段）
        top_k_types: 最多展示的错误类型数量
        max_per_type: 每类型最多展示的错误数量
        max_chars: 最大字符数
        include_code_for_primary: 是否为主要错误类型包含代码片段
    
    Returns:
        格式化后的错误摘要文本
    """
    combined_output = stdout + "\n" + stderr
    errors_all = parse_verus_errors(combined_output)

    if not errors_all:
        header = "### Raw Verus Output (parsing failed)\n"
        truncated = combined_output[:max_chars] if len(combined_output) > max_chars else combined_output
        return header + truncated

    def _maybe_truncate(msg: str, limit: int = 400) -> str:
        return msg if len(msg) <= limit else (msg[:limit] + " ...[truncated]")

    # 若提供了目标文件/函数范围，则优先使用"落在范围内"的错误
    errors = errors_all
    filtered_note = ""
    target_scope_hit = False
    target_scope_hit_by_aux = False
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
                if in_aux and not in_main:
                    target_scope_hit_by_aux = True
        if filtered:
            errors = filtered
            target_scope_hit = True
        else:
            filtered_note = (
                f"> **NOTE**: No errors found within current function/SPEC_AUX range "
                f"(file=`{target_file}`, start_line={start_line}, end_line={end_line}, aux_ranges={aux_ranges or []}). "
                f"Showing top global errors instead."
            )

    grouped = group_errors_by_type(errors)
    sorted_grouped = sort_grouped_errors_by_priority(grouped)
    if not sorted_grouped:
        header = "### Raw Verus Output (no structured errors after filtering)\n"
        truncated = combined_output[:max_chars] if len(combined_output) > max_chars else combined_output
        return header + truncated

    sorted_types = list(sorted_grouped.keys())
    if not sorted_types:
        header = "### Raw Verus Output (no error types)\n"
        truncated = combined_output[:max_chars] if len(combined_output) > max_chars else combined_output
        return header + truncated

    selected_types = sorted_types[: max(1, top_k_types or 1)]
    primary_error_type = selected_types[0]

    lines: List[str] = []

    # 1) 总体统计摘要
    total_errs = sum(len(errs) for errs in grouped.values())
    lines.append("### Error Statistics")
    lines.append(f"- **Total Errors**: {total_errs}")
    lines.append(f"- **Error Types Found**: {', '.join(sorted_types)}")
    lines.append(f"- **Primary Observed Type (heuristic)**: {primary_error_type}")
    if target_scope_hit:
        scope_desc = f"`{target_file}` lines {start_line}-{end_line}"
        if target_scope_hit_by_aux:
            scope_desc += " + SPEC_AUX marker ranges"
        lines.append(f"- **Scope**: Using errors within {scope_desc}")
    if filtered_note:
        lines.append(filtered_note)
    lines.append("")  # 空行

    # 2) 详细错误列表（结构化 Markdown）
    for t_idx, etype in enumerate(selected_types):
        errs = sorted_grouped.get(etype, [])
        if not errs:
            continue

        showing = min(len(errs), max_per_type if max_per_type and max_per_type > 0 else len(errs))
        lines.append(f"#### {t_idx + 1}. Type: **{etype}** (count={len(errs)}, showing={showing})")

        for i, err in enumerate(errs[:showing]):
            file_str = _display_file_path(err.get("file_path", ""))
            line_no = err.get("line", "?")
            col_no = err.get("column", "?")

            rel_info = ""
            try:
                if start_line is not None and start_line > 0 and isinstance(line_no, int) and _in_range(line_no, start_line, end_line):
                    rel_line = line_no - start_line + 1
                    rel_info = f" (rel: L{rel_line})"
            except Exception:
                rel_info = ""

            loc_str = f"`{file_str}:{line_no}:{col_no}`{rel_info}"
            msg = _maybe_truncate(err.get("message", ""), limit=500).replace("\n", " ")

            lines.append(f"- **Example {i + 1}**: {loc_str}")
            lines.append(f"  - **Message**: {msg}")

            if include_code_for_primary and t_idx == 0 and i == 0 and err.get("code"):
                code_snippet = err.get("code").strip()
                if code_snippet:
                    lines.append("  - **Code Context:**")
                    lines.append("    ```rust")
                    lines.append(f"    {code_snippet}")
                    lines.append("    ```")

        lines.append("")  # 类型间空行

    formatted_text = "\n".join(lines)

    # 硬截断保护
    if len(formatted_text) > max_chars:
        formatted_text = formatted_text[:max_chars] + "\n\n... [Output Truncated] ..."

    return formatted_text
