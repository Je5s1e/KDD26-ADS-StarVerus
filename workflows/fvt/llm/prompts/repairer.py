"""
Repairer 阶段 Prompt 构建模块

提供第二阶段（Repairer）的 Prompt 构建功能：
评估 Planner 输出 + 回顾历史 + 输出执行计划。
"""

import os
import json
import os.path as osp
import re
from typing import Dict, List, Optional, Any

from utils.file_util import load_content
from utils.runtime_config import get_config
from llm.history.history_format import _truncate, format_repair_history


def load_config():
    """
    向后兼容测试中的 monkeypatch 入口。
    """
    return get_config()


def _get_root_dir() -> str:
    config = load_config()
    root_dir = config.get('root_dir', '.') if isinstance(config, dict) else '.'
    return root_dir if isinstance(root_dir, str) and root_dir.strip() else '.'


def _get_repair_prompt_dir() -> str:
    return osp.join(_get_root_dir(), 'prompt', 'repair')


def _get_repairer_template_path() -> str:
    return osp.join(_get_repair_prompt_dir(), 'RepairerTemplate.txt')


def _get_system_repairer_prompt_path() -> str:
    return osp.join(_get_root_dir(), 'prompt', 'system_repairer_prompt.txt')


# ===================== 二层 Plan 解析 =====================

# L1 预算上限
L1_PLAN_MAX_CHARS = 600


def split_two_level_plan(repairer_output: str) -> tuple:
    """
    解析 Repairer 输出，拆分为二层 plan。
    
    输出格式期望：
        [L1_PLAN]
        ...
        [L2_PLAN]
        ...
        [DO_NOT]
        ...
    
    兼容回退：若无标签，则 L1 = 首行摘要（截断到 L1_PLAN_MAX_CHARS），L2 = 全文。
    
    Args:
        repairer_output: Repairer LLM 的原始输出
    
    Returns:
        (l1_plan, l2_plan, do_not)
        - l1_plan: 给 history 用的短 plan（≤ L1_PLAN_MAX_CHARS）
        - l2_plan: 给 actor 用的完整 plan（不裁剪）
        - do_not: 可选的 DO_NOT 段落（若无则空字符串）
    """
    if not repairer_output:
        return ("", "", "")
    
    text = repairer_output.strip()
    
    # 尝试解析标签
    l1_start = text.find("[L1_PLAN]")
    l2_start = text.find("[L2_PLAN]")
    donot_start = text.find("[DO_NOT]")
    
    has_l1 = l1_start >= 0
    has_l2 = l2_start >= 0
    has_donot = donot_start >= 0
    
    # 如果同时有 L1 和 L2 标签，按标签切分
    if has_l1 and has_l2:
        # 提取 L1 段落
        l1_content_start = l1_start + len("[L1_PLAN]")
        l1_end = l2_start
        l1_raw = text[l1_content_start:l1_end].strip()
        
        # 提取 L2 段落
        l2_content_start = l2_start + len("[L2_PLAN]")
        if has_donot:
            l2_end = donot_start
        else:
            l2_end = len(text)
        l2_raw = text[l2_content_start:l2_end].strip()
        
        # 提取 DO_NOT 段落
        donot_raw = ""
        if has_donot:
            donot_content_start = donot_start + len("[DO_NOT]")
            donot_raw = text[donot_content_start:].strip()
        
        # L1 做预算裁剪
        l1_plan = _truncate(l1_raw, L1_PLAN_MAX_CHARS)
        l2_plan = l2_raw  # L2 不裁剪
        
        return (l1_plan, l2_plan, donot_raw)
    
    # 兼容回退：无标签格式
    # L1 = 首 120 字符摘要，再按上限裁剪
    # L2 = 全文
    first_lines = []
    total_chars = 0
    for line in text.split('\n'):
        stripped = line.strip()
        if stripped:
            first_lines.append(stripped)
            total_chars += len(stripped) + 1
            if total_chars >= 120:
                break
    l1_fallback = ' | '.join(first_lines)
    l1_plan = _truncate(l1_fallback, L1_PLAN_MAX_CHARS)
    l2_plan = text  # 全文给 actor
    
    return (l1_plan, l2_plan, "")


def load_repair_prompt_for_type(error_type: str) -> str:
    """
    加载指定错误类型的修复提示词。
    如果不存在则退化到 Other/repair_prompt.txt。
    
    Args:
        error_type: 错误类型名称
    
    Returns:
        修复提示词文本
    """
    repair_prompt_dir = _get_repair_prompt_dir()

    # 尝试加载特定类型的 repair_prompt.txt
    specific_path = osp.join(repair_prompt_dir, error_type, 'repair_prompt.txt')
    if osp.exists(specific_path):
        try:
            with open(specific_path, 'r', encoding='utf-8') as f:
                return f.read()
        except Exception:
            pass
    
    # 退化到 Other
    other_path = osp.join(repair_prompt_dir, 'Other', 'repair_prompt.txt')
    if osp.exists(other_path):
        try:
            with open(other_path, 'r', encoding='utf-8') as f:
                return f.read()
        except Exception:
            pass
    
    # 最后退化到默认提示
    return "Your mission is to fix the error for the following verus code."


def build_repairer_prompt(
    code: str,
    errors_text: str,
    error_type: str,
    planner_obj: Optional[Dict[str, Any]],
    history: Optional[List[Dict[str, Any]]],
    context_content: str = "",
    additional_replacements: Optional[Dict[str, str]] = None,
    explore_mode: bool = False,
    stderr: str = "",
    project_dir: Optional[str] = None,
) -> List[Dict[str, str]]:
    """
    构建第二阶段（Repairer）Prompt：评估 Planner 输出 + 回顾历史 + 输出执行计划。
    
    Args:
        code: 待修复的代码
        errors_text: 格式化的错误信息
        error_type: 主要错误类型
        planner_obj: Planner 结果对象（JSON 解析后的字典）
        history: 历史修复轮次记录
        context_content: 上下文内容
        additional_replacements: 额外的占位符替换字典
        explore_mode: 是否处于探索轨模式（影响编译退化的警告措辞）
        stderr: Verus stderr
        project_dir: 项目目录
    
    Returns:
        构建好的 prompt 消息列表
    """
    system_repairer_prompt_path = _get_system_repairer_prompt_path()
    repairer_template_path = _get_repairer_template_path()

    system_content = (
        "You are a Senior Verus Verification Architect. "
        "You do not write code. You critique planner output and produce a concrete execution plan."
    )
    if osp.exists(system_repairer_prompt_path):
        try:
            with open(system_repairer_prompt_path, "r", encoding="utf-8") as f:
                system_content = f.read().strip()
        except Exception:
            pass

    # 加载模板
    template = None
    if osp.exists(repairer_template_path):
        try:
            template = load_content(repairer_template_path)
        except Exception:
            template = None
    
    if not template:
        template = (
            "Role: Architect\n"
            "ERROR_TYPE: $ERROR_TYPE\n"
            "PLANNER_JSON:\n$PLANNER_JSON\n"
            "HISTORY:\n$HISTORY\n"
            "ERRORS:\n$ERRORS\n"
            "CODE:\n$CODE\n"
            "CONTEXT:\n$CONTEXT\n"
            "Produce a concise Execution Plan (steps) with concrete edits to specs/ghost/proofs."
        )

    kb = load_repair_prompt_for_type(error_type) or ""
    planner_text = json.dumps(planner_obj, ensure_ascii=False, indent=2) if planner_obj else "Planner output missing."
    history_text = format_repair_history(history, explore_mode=explore_mode)
    
    target_func = _extract_target_function_name(code or "")
    user_content = (
        template
        .replace("$ERROR_TYPE", error_type)
        .replace("$PLANNER_JSON", planner_text)
        .replace("$HISTORY", history_text)
        .replace("$ERRORS", errors_text)
        .replace("$CODE", code)
        .replace("$CONTEXT", context_content or "")
        .replace("$TARGET_FUNC", target_func or "UNKNOWN")
    )
    
    # 若模板未包含 KB 占位符，则直接追加
    if "$KB" in user_content:
        user_content = user_content.replace("$KB", kb)
    else:
        user_content = user_content + f"\n\n[KNOWLEDGE]\n{kb}"

    # 支持额外的占位符替换
    if additional_replacements:
        for key, value in additional_replacements.items():
            if key in user_content:
                user_content = user_content.replace(key, value)

    return [
        {"role": "system", "content": system_content},
        {"role": "user", "content": user_content},
    ]


def _extract_target_function_name(code: str) -> str:
    """
    从 code 片段中提取目标函数名（优先首个 fn）。
    """
    if not code:
        return ""
    pattern = (
        r'\b(?:pub(?:\([^)]*\))?\s+)?'
        r'(?:(?:async|const|unsafe|extern|open|closed|broadcast|exec|proof|spec)\s+)*'
        r'fn\s+(\w+)\b'
    )
    match = re.search(pattern, code)
    return match.group(1) if match else ""
