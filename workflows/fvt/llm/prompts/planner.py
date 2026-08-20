"""
Planner 阶段 Prompt 构建模块

提供 Planner 阶段的 Prompt 组装功能，约束 LLM 输出结构化 JSON 规划结果。
"""

import os
import re
import json
import os.path as osp
from typing import Dict, List, Optional, Tuple, Any

from utils.runtime_config import get_root_dir


def _get_prompt_paths() -> Tuple[str, str]:
    """
    动态解析 planner 模板路径，避免 import 时固化配置。
    """
    root_dir = get_root_dir('.')
    repair_prompt_dir = osp.join(root_dir, 'prompt', 'repair')
    planner_template_path = osp.join(repair_prompt_dir, 'PlannerTemplate.txt')
    system_planner_prompt_path = osp.join(root_dir, 'prompt', 'system_planner_prompt.txt')
    return planner_template_path, system_planner_prompt_path


def build_planner_prompt(
    code: str,
    errors_text: str,
    error_type: str,
    context_content: str = "",
    additional_replacements: Optional[Dict[str, str]] = None,
) -> List[Dict[str, str]]:
    """
    组装 Planner prompt（约束 LLM 输出 JSON）。
    
    占位符：$CODE / $ERRORS / $ERROR_TYPE / $CONTEXT
    
    Args:
        code: 待规划的代码
        errors_text: 格式化的错误信息
        error_type: 主要错误类型
        context_content: 上下文内容（其他相关文件）
        additional_replacements: 额外的占位符替换字典
    
    Returns:
        构建好的 prompt 消息列表
    """
    planner_template_path, system_planner_prompt_path = _get_prompt_paths()

    # Planner 阶段使用独立的 system prompt，避免被通用 system_prompt 覆盖导致 JSON 约束变弱
    system_content = (
        "You are an experienced Verus/Rust verification planner. "
        "You must produce a structured JSON planner output and no code."
    )
    if osp.exists(system_planner_prompt_path):
        try:
            with open(system_planner_prompt_path, 'r', encoding='utf-8') as f:
                system_content = f.read().strip()
        except Exception:
            pass

    planner_template = (
        "You must output ONLY a JSON object with these required string fields:\n"
        "- error_type (must echo the given one)\n"
        "- summary (one-line issue summary)\n"
        "- root_cause (short tag, e.g., trigger, type, spec-mismatch, missing-lemma, syntax)\n"
        "- evidence (cite key lines/messages from ERRORS)\n"
        "- patch_plan (step-by-step plan; only modify spec/ghost/proof)\n"
        "- risk (optional warnings)\n\n"
        "GIVEN ERROR_TYPE:\n$ERROR_TYPE\n\n"
        "GIVEN ERRORS:\n$ERRORS\n\n"
        "GIVEN CODE:\n$CODE"
    )
    if osp.exists(planner_template_path):
        try:
            with open(planner_template_path, 'r', encoding='utf-8') as f:
                planner_template = f.read()
        except Exception:
            pass

    user_content = (
        planner_template
        .replace("$CODE", code)
        .replace("$ERRORS", errors_text)
        .replace("$ERROR_TYPE", error_type)
    )
    
    # 注入上下文（src/**/*.rs 等）
    if "$CONTEXT" in user_content:
        user_content = user_content.replace("$CONTEXT", context_content or "")
    else:
        # 向后兼容：模板不含 $CONTEXT 时，追加到末尾
        if context_content:
            user_content = user_content + f"\n\n[CONTEXT]\n{context_content}\n"

    # 支持额外的占位符替换
    if additional_replacements:
        for key, value in additional_replacements.items():
            if key in user_content:
                user_content = user_content.replace(key, value)

    return [
        {"role": "system", "content": system_content},
        {"role": "user", "content": user_content},
    ]


# ==================== Planner 结果解析 ====================


def parse_and_validate_planner_json(text: str) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """
    解析并校验 Planner JSON，要求至少包含关键字段。
    
    Args:
        text: LLM 返回的 Planner 文本
    
    Returns:
        (parse_ok, planner_obj) 元组
    """
    def _strip_wrapping_triple_quotes(s: str) -> str:
        s = (s or "").strip()
        if (s.startswith("'''") and s.endswith("'''") and len(s) >= 6) or (
            s.startswith('"""') and s.endswith('"""') and len(s) >= 6
        ):
            return s[3:-3].strip()
        return s

    def _extract_json_from_fenced_block(s: str) -> Optional[str]:
        # 支持 ```json ... ``` / ``` ... ```；取最长的 block
        if not s:
            return None
        pattern = r"```(?:json)?\s*\n?(.*?)```"
        matches = re.findall(pattern, s, re.DOTALL | re.IGNORECASE)
        if not matches:
            return None
        return max(matches, key=len).strip()

    def _extract_first_balanced_json(s: str) -> Optional[str]:
        """
        从混杂文本中提取第一个"括号配平"的 JSON 对象/数组子串。
        """
        if not s:
            return None

        start_idx = None
        start_ch = None
        for i, ch in enumerate(s):
            if ch == "{":
                start_idx, start_ch = i, "{"
                break
            if ch == "[":
                start_idx, start_ch = i, "["
                break
        if start_idx is None:
            return None

        stack: List[str] = [start_ch]
        in_string = False
        escape = False
        for j in range(start_idx + 1, len(s)):
            ch = s[j]
            if in_string:
                if escape:
                    escape = False
                    continue
                if ch == "\\":
                    escape = True
                    continue
                if ch == '"':
                    in_string = False
                continue

            if ch == '"':
                in_string = True
                continue

            if ch in "{[":
                stack.append(ch)
                continue

            if ch in "}]":
                if not stack:
                    return None
                open_ch = stack.pop()
                if (open_ch == "{" and ch != "}") or (open_ch == "[" and ch != "]"):
                    return None
                if not stack:
                    return s[start_idx : j + 1].strip()

        return None

    if not text:
        return False, None

    raw = text.strip()
    candidates: List[str] = []

    # 1) 先去掉外层三引号包裹
    raw2 = _strip_wrapping_triple_quotes(raw)
    candidates.append(raw2)

    # 2) 优先尝试 fenced code block
    fenced = _extract_json_from_fenced_block(raw2)
    if fenced:
        candidates.insert(0, fenced)

    # 3) 最后从混杂文本中抽取括号配平的 JSON 子串
    balanced = _extract_first_balanced_json(raw2)
    if balanced:
        candidates.append(balanced)

    obj: Optional[Dict[str, Any]] = None
    for cand in candidates:
        try:
            parsed = json.loads(cand)
            if isinstance(parsed, dict):
                obj = parsed
                break
        except Exception:
            continue

    if obj is None:
        return False, None

    # 关键字段容错：缺失则填入默认值，避免因格式问题导致流程中断
    defaults = {
        "error_type": "Unknown",
        "summary": "No summary provided",
        "root_cause": "Unknown",
        "evidence": "No evidence",
        "patch_plan": "No patch plan provided",
        "fix_order": [],
    }
    for k, v in defaults.items():
        if k not in obj or obj[k] is None:
            obj[k] = v

    return True, obj
