"""
修复历史记录管理模块

提供修复过程中的历史记录追踪和持久化功能。
"""

import os
import os.path as osp
from typing import Optional, List, Dict, Any
import logging


def clip_text(text: Optional[str], limit: int = 10000) -> str:
    """截断文本到指定长度"""
    if not text:
        return ""
    return text if len(text) <= limit else text[:limit] + "\n...(truncated)..."


def append_to_repair_history(
    per_func_tmp_root: str,
    text: str,
    logger: Optional[logging.Logger] = None
) -> None:
    """
    追加写入当前函数候选的修复历史文件
    
    Args:
        per_func_tmp_root: 函数级临时目录
        text: 要追加的文本
        logger: 可选的日志记录器
    """
    history_file = osp.join(per_func_tmp_root, "repair_history.md")
    try:
        with open(history_file, "a", encoding="utf-8") as f:
            f.write(text)
            if not text.endswith("\n"):
                f.write("\n")
    except Exception as e:
        if logger:
            logger.warning(f"[WARN] 写入修复历史失败: {e}")


def _extract_failed_code_snippet(
    code: str,
    first_error: Dict[str, Any],
    context_lines: int = 1,
    max_chars: int = 200,
) -> str:
    """从修复代码中提取导致编译失败的关键行（报错行 ± context_lines）。"""
    if not code or not isinstance(first_error, dict):
        return ""
    err_line = first_error.get("line")
    if not err_line or not isinstance(err_line, int):
        return ""
    lines = code.splitlines()
    idx = err_line - 1
    if idx < 0 or idx >= len(lines):
        return ""
    start = max(0, idx - context_lines)
    end = min(len(lines), idx + context_lines + 1)
    snippet = "\n".join(lines[start:end])
    if len(snippet) > max_chars:
        snippet = snippet[:max_chars] + "..."
    return snippet


class RepairHistory:
    """
    修复历史记录器
    
    用于追踪单个候选的修复过程，包括：
    - 初始状态记录
    - 每轮修复的 Planner 输出、计划、结果
    - 编译退化警告
    """
    
    def __init__(
        self,
        per_func_tmp_root: str,
        cand_idx: int,
        logger: Optional[logging.Logger] = None,
        seed_rounds: Optional[List[Dict[str, Any]]] = None,
    ):
        """
        Args:
            per_func_tmp_root: 函数级临时目录
            cand_idx: 候选索引
            logger: 可选的日志记录器
        """
        self.per_func_tmp_root = per_func_tmp_root
        self.cand_idx = cand_idx
        self.logger = logger
        self.rounds: List[Dict[str, Any]] = list(seed_rounds) if seed_rounds else []
    
    def record_initial_state(
        self,
        eval_summary: Dict[str, Any],
        code: str,
        stdout: Optional[str] = None,
        stderr: Optional[str] = None,
        title: Optional[str] = None,
    ) -> None:
        """
        记录初始状态
        
        Args:
            eval_summary: 初始评估摘要
            code: 初始代码
            stdout: Verus 标准输出
            stderr: Verus 标准错误
        """
        init_eval_summary = (
            f"errors={eval_summary.get('errors_count')}, "
            f"verified={eval_summary.get('verified_count')}, "
            f"compilable={eval_summary.get('is_compilable')}, "
            f"is_verified={eval_summary.get('is_verified')}"
        )
        
        stdout_snippet = clip_text(stdout, 2000) if stdout else ""
        stderr_snippet = clip_text(stderr, 2000) if stderr else ""
        
        header = title or f"Candidate {self.cand_idx} Initial State"
        history_text = (
            f"# {header}\n\n"
            f"- Initial Eval: {init_eval_summary}\n\n"
            "## stdout snippet\n\n"
            "```\n"
            f"{stdout_snippet}\n"
            "```\n\n"
            "## stderr snippet\n\n"
            "```\n"
            f"{stderr_snippet}\n"
            "```\n\n"
            "## Code\n\n"
            "```\n"
            f"{code}\n"
            "```\n\n"
        )
        
        append_to_repair_history(self.per_func_tmp_root, history_text, self.logger)
    
    def record_round(
        self,
        round_no: int,
        error_type: str,
        formatted_errors: Optional[str],
        planner_text: Optional[str],
        planner_parse_ok: bool,
        repaired_code: Optional[str],
        new_eval: Optional[Dict[str, Any]],
        result: str,
        tmp_dir: Optional[str] = None,
        verus_errors_after: Optional[List[Dict]] = None,
        explore_mode: bool = False,
        attempt_id: Optional[str] = None,
        mode: Optional[str] = None,
        execution_plan: Optional[str] = None,
        execution_plan_l1: Optional[str] = None,
        compilation_regression: bool = False,
        planner_json: Optional[Dict[str, Any]] = None,
        do_not: Optional[str] = None,
        planner_skipped: bool = False,
        planner_skip_reason: Optional[str] = None,
    ) -> None:
        """
        记录一轮修复
        
        Args:
            round_no: 轮次（从 1 开始）
            error_type: 触发的错误类型
            formatted_errors: 格式化的错误信息
            planner_text: Planner 文本
            planner_parse_ok: Planner JSON 是否解析成功
            repaired_code: 修复后的代码
            new_eval: 新的评估结果
            result: 结果描述
            tmp_dir: 临时目录路径
            verus_errors_after: 修复后的 Verus 错误列表
            explore_mode: 是否处于探索轨模式
            execution_plan: Repairer 阶段输出的执行计划（L2，完整版，给调试/产物用）
            execution_plan_l1: Repairer 阶段输出的压缩计划（L1，给 history 用，≤600 chars）
            compilation_regression: 是否发生编译退化
            planner_json: Planner 对象（解析后的 dict，用于 history 展示精简版）
        """
        import json
        
        round_log = {
            "round": round_no,
            "error_type": error_type,
            "planner_parse_ok": planner_parse_ok,
            "result": result,
            "explore_mode": explore_mode,
            "compilation_regression": compilation_regression,
        }
        if attempt_id:
            round_log["attempt_id"] = attempt_id
        if mode:
            round_log["mode"] = mode
        
        if new_eval:
            round_log["eval"] = new_eval
        
        # 记录 execution_plan_l1（优先，给 _format_history 用）
        if execution_plan_l1:
            round_log["execution_plan_l1"] = execution_plan_l1
        
        # 同时保留完整 execution_plan（截断到 1000 字符，向后兼容）
        if execution_plan:
            round_log["execution_plan"] = clip_text(execution_plan, 1000)
        
        # 记录 Planner 对象（精简版，只保留关键字段）
        if planner_json and isinstance(planner_json, dict):
            compact_diag = {}
            if "fix_order" in planner_json:
                compact_diag["fix_order"] = planner_json["fix_order"]
            if "root_cause_error_type" in planner_json:
                compact_diag["root"] = planner_json["root_cause_error_type"]
            if compact_diag:
                round_log["planner_json"] = compact_diag
        
        # 记录 Repairer [DO_NOT] 段落，跨轮累积负面知识
        if do_not and do_not.strip():
            round_log["do_not"] = clip_text(do_not.strip(), 300)
        if planner_skipped:
            round_log["planner_skipped"] = True
            if planner_skip_reason:
                round_log["planner_skip_reason"] = planner_skip_reason

        # 从 verus_errors_after 提取实际输出错误类型，用于失败模式/震荡检测
        if verus_errors_after:
            for err in verus_errors_after:
                if isinstance(err, dict) and err.get("error_type"):
                    round_log["actual_error_type"] = err["error_type"]
                    break

        # 编译退化时，把实际 Verus 错误存入 round_log，
        # 供 format_repair_history 展示给 LLM，避免 LLM 反复犯同样的编译错误
        if compilation_regression and verus_errors_after:
            regression_msgs = []
            for err in verus_errors_after[:3]:
                msg = err.get("message", "") if isinstance(err, dict) else str(err)
                if msg:
                    regression_msgs.append(msg[:200])
            if regression_msgs:
                round_log["regression_errors"] = regression_msgs

            # 提取失败代码的报错行片段，帮 LLM 精确避开导致编译失败的代码
            if repaired_code:
                snippet = _extract_failed_code_snippet(
                    repaired_code, verus_errors_after[0]
                )
                if snippet:
                    round_log["failed_code_snippet"] = snippet
        
        self.rounds.append(round_log)
        
        # 构建历史文本（Markdown）
        header = attempt_id or f"Round {round_no}"
        history_lines = [
            f"## {header}",
            f"- mode: {mode or 'N/A'}",
            f"- result: {result}",
            f"- error_type: {error_type}",
            f"- planner_parse_ok: {planner_parse_ok}",
            f"- planner_skipped: {planner_skipped}",
            f"- planner_skip_reason: {planner_skip_reason or 'N/A'}",
            f"- tmp_dir: {tmp_dir or 'N/A'}",
            "",
            "### Planner Text",
            "```",
            f"{clip_text(planner_text)}",
            "```",
            "",
            "### Formatted Errors (sent to LLM)",
            "```",
            f"{clip_text(formatted_errors)}",
            "```",
            "",
        ]

        if execution_plan:
            history_lines.extend([
                "### Execution Plan",
                "```",
                f"{execution_plan}",
                "```",
                "",
            ])

        if repaired_code is not None:
            history_lines.extend([
                "### Repaired Code",
                "```",
                f"{repaired_code}",
                "```",
                "",
            ])

        if new_eval:
            history_lines.extend([
                "### Eval Summary",
                f"- errors: {new_eval.get('errors_count')}",
                f"- verified: {new_eval.get('verified_count')}",
                f"- compilable: {new_eval.get('is_compilable')}",
                f"- is_verified: {new_eval.get('is_verified')}",
                "",
            ])

        if verus_errors_after:
            history_lines.extend([
                "### Verus Errors (global, NOT sent to LLM)",
                "```",
                clip_text(json.dumps(verus_errors_after, ensure_ascii=False, indent=2)),
                "```",
                "",
            ])

        history_text = "\n".join(history_lines) + "\n"
        
        append_to_repair_history(self.per_func_tmp_root, history_text, self.logger)
    
    def get_rounds(self) -> List[Dict[str, Any]]:
        """获取所有轮次记录"""
        return self.rounds
