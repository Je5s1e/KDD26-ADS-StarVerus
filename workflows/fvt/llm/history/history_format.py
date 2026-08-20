"""
修复历史格式化模块

提供修复历史的分层摘要与裁剪策略，供 Repairer 阶段引用。
"""

import json
from typing import Dict, List, Optional, Any

# History 基础字符预算（动态扩容：每轮 +200，上限 5000）
HISTORY_BASE_CHARS = 2000
HISTORY_PER_ROUND_CHARS = 200
HISTORY_MAX_CHARS_CAP = 5000


def _truncate(s: str, max_len: int) -> str:
    """截断字符串"""
    return s if len(s) <= max_len else s[:max_len] + "...(truncated)..."


def _extract_plan_summary(plan: str, max_len: int = 80) -> str:
    """从执行计划中提取首行摘要"""
    if not plan:
        return ""
    first_line = plan.strip().split('\n')[0]
    return first_line[:max_len] if len(first_line) <= max_len else first_line[:max_len] + "..."


def format_repair_history(
    history: Optional[List[Dict[str, Any]]],
    explore_mode: bool = False,
) -> str:
    """
    将历史修复轮次格式化为分层文本：趋势摘要 + 失败/回归检测 +
    连续错误策略提示 + 已尝试方向 + 分层详情。
    
    改进点：
    1. 趋势摘要：errors/verified 变化趋势
    2. 失败模式检测：同一 error_type 多次出现时警告，并提示编译回归
    3. 连续错误强制策略：特定错误类型达到阈值给出 action 提示
    4. 已尝试方向汇总：优先使用 execution_plan_l1（压缩版计划）
    5. 分层展示：最近 3 轮详细（含计划与结果），早期轮次简略
    6. 总字符预算裁剪：控制 token 消耗
    
    Args:
        history: 历史修复轮次列表
        explore_mode: 当前是否处于探索轨模式（影响编译退化的警告措辞）
    
    Returns:
        格式化后的文本
    """
    if not history:
        return "No previous repair history."
    
    lines: List[str] = []
    n = len(history)
    
    # ========== 1. 趋势摘要 ==========
    first_eval = history[0].get("eval") or {}
    last_eval = history[-1].get("eval") or {}
    first_errors = first_eval.get("errors_count", -1)
    last_errors = last_eval.get("errors_count", -1)
    first_verified = first_eval.get("verified_count", -1)
    last_verified = last_eval.get("verified_count", -1)
    
    trend_parts = []
    if first_errors >= 0 and last_errors >= 0:
        if last_errors < first_errors:
            trend_parts.append(f"errors: {first_errors} → {last_errors} (↓ improving)")
        elif last_errors > first_errors:
            trend_parts.append(f"errors: {first_errors} → {last_errors} (↑ REGRESSING)")
        else:
            trend_parts.append(f"errors: {last_errors} (no change)")
    if first_verified >= 0 and last_verified >= 0:
        if last_verified > first_verified:
            trend_parts.append(f"verified: {first_verified} → {last_verified} (↑ improving)")
        elif last_verified < first_verified:
            trend_parts.append(f"verified: {first_verified} → {last_verified} (↓ REGRESSING)")
    
    if trend_parts:
        lines.append(f"[TREND] {'; '.join(trend_parts)}")
        lines.append("")
    
    # ========== 2. 失败模式检测 ==========
    # regression 轮用 actual_error_type（真实 Verus 输出），非 regression 轮用 error_type（输入）
    def _effective_error_type(item: Dict[str, Any]) -> str:
        if item.get("compilation_regression", False):
            return item.get("actual_error_type") or item.get("error_type", "Other")
        return item.get("actual_error_type") or item.get("error_type", "Other")

    error_type_counts: Dict[str, int] = {}
    regression_rounds: List[int] = []
    for item in history:
        et = _effective_error_type(item)
        error_type_counts[et] = error_type_counts.get(et, 0) + 1
        if item.get("compilation_regression", False):
            regression_rounds.append(item.get("round", 0))
    
    repeated_errors = [f"{et}({cnt}x)" for et, cnt in error_type_counts.items() if cnt >= 3]
    if repeated_errors:
        lines.append(f"[WARNING] Repeated failure: {', '.join(repeated_errors)}. Consider a different approach.")
    if regression_rounds:
        lines.append(f"[WARNING] Compilation regressions in rounds: {regression_rounds}. AVOID those approaches.")
    if repeated_errors or regression_rounds:
        lines.append("")

    # ========== 2.5 连续错误类型强制策略 ==========
    def _get_consecutive_error_streak() -> tuple:
        if not history:
            return ("", 0)
        last_error = _effective_error_type(history[-1])
        streak = 0
        for item in reversed(history):
            if _effective_error_type(item) == last_error:
                streak += 1
            else:
                break
        return (last_error, streak)

    strategy_hints = {
        "AssertFail": "STOP adding assert-only patches. Strengthen loop invariants or change proof structure.",
        "InvFailEnd": "Move loop-derived facts into the invariant (prefix/coverage/len relations). Avoid per-iteration asserts.",
        "PreCondFail": "Prove callee requires via loop invariants or local proof blocks. Do NOT weaken requires.",
        "InvFailFront": "Fix initialization to satisfy invariant before loop starts. Consider stronger preconditions.",
        "PostCondFail": "Strengthen invariants or use ghost snapshots to prove ensures. Avoid assert-only fixes.",
    }
    streak_thresholds = {
        "AssertFail": 2,
        "InvFailEnd": 2,
        "PreCondFail": 3,
        "InvFailFront": 3,
        "PostCondFail": 3,
    }
    streak_err, streak_len = _get_consecutive_error_streak()
    threshold = streak_thresholds.get(streak_err, 3)
    if streak_len >= threshold:
        hint = strategy_hints.get(
            streak_err,
            "Change strategy instead of repeating the same local patch.",
        )
        lines.append("[FORCE_STRATEGY]")
        lines.append(f"- consecutive_error: {streak_err} x{streak_len}")
        lines.append(f"- action: {hint}")
        lines.append("")
    
    # ========== 2.7 震荡检测：在几种错误间反复切换 ==========
    _OSCILLATION_WINDOW = 4
    if n >= _OSCILLATION_WINDOW:
        recent_types = [_effective_error_type(h) for h in history[-_OSCILLATION_WINDOW:]]
        distinct = set(recent_types)
        all_same = len(distinct) == 1
        if not all_same and len(distinct) <= 3:
            all_regression = all(
                h.get("compilation_regression", False)
                for h in history[-_OSCILLATION_WINDOW:]
            )
            sorted_types = sorted(distinct)
            lines.append("[OSCILLATION_WARNING]")
            lines.append(
                f"- Last {_OSCILLATION_WINDOW} rounds cycle between: "
                f"{', '.join(sorted_types)}"
            )
            if all_regression:
                lines.append(
                    "- All attempts broke compilation. "
                    "MANDATORY: Completely abandon the current proof strategy."
                )
            else:
                lines.append(
                    "- Stuck oscillating between error types. "
                    "Try a fundamentally different approach."
                )
            lines.append("")

    # ========== 3. 已尝试方向汇总（优先使用 L1 plan） ==========
    tried_approaches = []
    for item in history:
        # 优先使用 execution_plan_l1，否则回退到 execution_plan
        plan = item.get("execution_plan_l1") or item.get("execution_plan")
        if plan:
            summary = _extract_plan_summary(plan, 80)
            has_regression = item.get("compilation_regression", False)
            result_tag = "✗" if "No Progress" in item.get("result", "") or has_regression else "→"
            tried_approaches.append(f"R{item.get('round', '?')} {result_tag} {summary}")
    
    if tried_approaches and n >= 2:
        lines.append("[PREVIOUSLY TRIED]")
        # 最多显示最近 5 个
        for approach in tried_approaches[-5:]:
            lines.append(f"  {approach}")
        lines.append("")
    
    # ========== 4. 分层展示：最近 2 轮详细，早期轮次简略 ==========
    lines.append("[HISTORY]")
    
    for i, item in enumerate(history):
        is_recent = (i >= n - 3)  # 最近 3 轮展示详细信息
        rnd = item.get("round", "?")
        res = item.get("result", "unknown")
        err = item.get("error_type", "")
        eval_summary = item.get("eval") or {}
        err_cnt = eval_summary.get("errors_count")
        ver_cnt = eval_summary.get("verified_count")
        is_compilable = eval_summary.get("is_compilable", None)
        was_explore = item.get("explore_mode", False)
        has_regression = item.get("compilation_regression", False)
        
        actual_err = item.get("actual_error_type", "")

        # 基础信息行 + outcome 摘要
        line_header = f"- Round {rnd}: {res}"
        if was_explore:
            line_header += " [EXPLORE]"
        if has_regression:
            reg_label = f" [REGRESSION: {actual_err}]" if actual_err else " [REGRESSION]"
            line_header += reg_label
        
        # 极短 outcome：errors/verified/compilable
        outcome_parts = []
        if err_cnt is not None:
            outcome_parts.append(f"err={err_cnt}")
        if ver_cnt is not None:
            outcome_parts.append(f"ver={ver_cnt}")
        if is_compilable is not None:
            outcome_parts.append(f"comp={'Y' if is_compilable else 'N'}")
        if outcome_parts:
            line_header += f" | Outcome: {', '.join(outcome_parts)}"
        
        lines.append(line_header)
        
        # 仅最近轮次展示详细信息
        if is_recent:
            if has_regression:
                if explore_mode:
                    lines.append("  → PRIMARY GOAL: Restore compilation first.")
                else:
                    lines.append("  → WARNING: This approach broke compilation. AVOID repeating.")
                regression_errors = item.get("regression_errors")
                if regression_errors:
                    lines.append("  → COMPILER ERROR:")
                    for re_msg in regression_errors:
                        lines.append(f"    {_truncate(re_msg, 180)}")
                failed_snippet = item.get("failed_code_snippet")
                if failed_snippet:
                    lines.append(f"  → FAILED CODE: `{_truncate(failed_snippet.replace(chr(10), ' | '), 150)}`")
            
            # 优先使用 L1 plan
            exec_plan = item.get("execution_plan_l1") or item.get("execution_plan")
            if exec_plan:
                # L1 已经是短的了（≤600 chars），但这里再做安全裁剪
                max_len = 500 if i == n - 1 else 300
                plan_label = "FAILED PLAN" if has_regression else "Plan"
                lines.append(f"  {plan_label}: {_truncate(str(exec_plan), max_len)}")
            
            # Planner 摘要（精简版）
            diag = item.get("planner_json")
            if diag:
                # 只取 fix_order 和 root_cause_error_type
                diag_summary = {}
                if isinstance(diag, dict):
                    if "fix_order" in diag:
                        diag_summary["fix_order"] = diag["fix_order"]
                    if "root_cause_error_type" in diag:
                        diag_summary["root"] = diag["root_cause_error_type"]
                if diag_summary:
                    lines.append(f"  planner: {_truncate(json.dumps(diag_summary, ensure_ascii=False), 100)}")
    
    # ========== 5. 总字符预算裁剪（动态扩容） ==========
    max_chars = min(HISTORY_BASE_CHARS + n * HISTORY_PER_ROUND_CHARS, HISTORY_MAX_CHARS_CAP)
    result = "\n".join(lines)
    if len(result) > max_chars:
        result = "...(earlier rounds truncated)...\n" + result[-(max_chars - 40):]
    
    return result


_format_history = format_repair_history
