"""
规约对齐模块

提供 LLM 规约对齐功能：
- check_contract_alignment: 规约对齐候选函数的 requires/ensures 是否符合要求
- rewrite_contract_candidate: 当规约对齐不通过时，可改 requires/ensures（必要时允许最小函数体调整）

基于 Verus 通用最佳实践进行判断。
"""

import json
import re
import os.path as osp
from typing import Dict, Any, Optional

from utils.file_util import load_content
from utils.runtime_config import get_root_dir
from llm.client import call_llm
from llm.extractors.code_extractor import extract_valid_candidate


def _get_prompt_paths() -> Dict[str, str]:
    """
    动态解析规约对齐相关路径，避免 import 时固化配置。
    """
    root_dir = get_root_dir('.')
    return {
        "contract_alignment_prompt_path": osp.join(root_dir, 'prompt', 'contract_alignment.txt'),
        "contract_alignment_rewrite_prompt_path": osp.join(root_dir, 'prompt', 'contract_alignment_rewrite.txt'),
    }


def _load_contract_alignment_prompt_template(contract_alignment_prompt_path: str) -> tuple:
    """
    加载规约对齐 prompt 模板
    
    Returns:
        (system_prompt, user_template) 元组
    """
    template_content = load_content(contract_alignment_prompt_path)
    
    # 解析 [SYSTEM] 和 [USER] 部分
    if '[SYSTEM]' in template_content and '[USER]' in template_content:
        parts = template_content.split('[USER]')
        system_part = parts[0].replace('[SYSTEM]', '').strip()
        user_part = parts[1].strip()
    else:
        # Fallback if template doesn't have markers
        system_part = "You are a Verus contract-alignment evaluator. Return JSON only: {\"pass\": true/false, \"reason\": \"explanation\"}"
        user_part = template_content
    
    return system_part, user_part


def check_contract_alignment(
    contract_alignment_model: str,
    func_name: str,
    cand_code: str,
    context: str = "",
    orig_func_code: str = "",
    temperature: float = 0,
    previous_alignment_reason: str = "",
) -> Dict[str, Any]:
    """
    规约对齐候选的规约质量
    
    Args:
        contract_alignment_model: 规约对齐使用的模型名称
        func_name: 函数名称
        cand_code: 候选函数代码
        context: 上下文信息（抽象模型、相关结构等）
        orig_func_code: 原始函数代码（无规约版本，用于对比语义）
        temperature: LLM 温度参数，默认 0
        previous_alignment_reason: 上一轮规约对齐的失败原因（非空时为再次对齐模式，定向验证修复是否有效）
    
    Returns:
        {"pass": bool, "reason": str}
    """
    prompt_paths = _get_prompt_paths()
    
    # 加载 prompt 模板
    system_prompt, user_template = _load_contract_alignment_prompt_template(
        prompt_paths["contract_alignment_prompt_path"]
    )
    
    # 构建规约对齐 prompt（替换占位符）
    user_content = user_template.replace('$CONTEXT', context if context else "No context provided.")
    user_content = user_content.replace('$CAND_CODE', cand_code)
    
    # 再次对齐模式：追加定向验证区块，要求 LLM 聚焦原始问题是否修复
    if previous_alignment_reason:
        user_content += (
            "\n\n## Re-Alignment Focus (Rewrite Verification)\n"
            "This candidate was rewritten after failing the initial contract alignment. "
            "You MUST address both points below:\n\n"
            f"**Original contract-alignment failure reason:**\n{previous_alignment_reason}\n\n"
            "**Your re-alignment task:**\n"
            "1. Verify that the specific issue described above has been **correctly fixed** in the rewritten code.\n"
            "2. Check whether the rewrite introduced **any new issues** not present before.\n"
            "3. Return `{\"pass\": true}` ONLY if BOTH hold: the original issue is fixed AND no new issues were introduced.\n"
            "4. If the original issue is not fully fixed, or a new issue was introduced, return `{\"pass\": false}` "
            "with a reason that describes what still needs to be addressed."
        )
    
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]
    
    # 调用 LLM
    try:
        responses = call_llm(messages, model_name=contract_alignment_model, n=1, temperature=temperature)
        if not responses or len(responses) == 0:
            return {"pass": False, "reason": "LLM 返回为空"}
        
        raw_response = responses[0] if isinstance(responses, list) else responses
        
        # 解析 JSON 响应
        return _parse_contract_alignment_response(raw_response)
    
    except Exception as e:
        return {"pass": False, "reason": f"规约对齐异常: {str(e)}"}


def _parse_contract_alignment_response(raw_response: str) -> Dict[str, Any]:
    """
    解析 LLM 返回的规约对齐响应
    
    Args:
        raw_response: LLM 原始响应文本
    
    Returns:
        {"pass": bool, "reason": str}
    """
    if not raw_response:
        return {"pass": False, "reason": "响应为空"}
    
    text = raw_response.strip()
    
    # 尝试直接解析 JSON
    try:
        result = json.loads(text)
        return {
            "pass": bool(result.get("pass", False)),
            "reason": str(result.get("reason", "")),
        }
    except json.JSONDecodeError:
        pass
    
    # 尝试从 Markdown 代码块中提取 JSON
    json_pattern = r'```(?:json)?\s*\n?(.*?)```'
    matches = re.findall(json_pattern, text, re.DOTALL)
    if matches:
        try:
            result = json.loads(matches[0].strip())
            return {
                "pass": bool(result.get("pass", False)),
                "reason": str(result.get("reason", "")),
            }
        except json.JSONDecodeError:
            pass
    
    # 尝试从文本中提取 JSON 对象
    json_obj_pattern = r'\{[^{}]*"pass"\s*:\s*(true|false)[^{}]*\}'
    obj_match = re.search(json_obj_pattern, text, re.IGNORECASE)
    if obj_match:
        try:
            result = json.loads(obj_match.group(0))
            return {
                "pass": bool(result.get("pass", False)),
                "reason": str(result.get("reason", "")),
            }
        except json.JSONDecodeError:
            pass
    
    # 解析失败，视为不通过
    return {"pass": False, "reason": f"无法解析规约对齐响应: {text[:200]}"}


# ==================== Contract Rewrite ====================


def _load_rewrite_prompt_template(contract_alignment_rewrite_prompt_path: str) -> tuple:
    """
    加载重写 prompt 模板
    
    Returns:
        (system_prompt, user_template) 元组
    """
    template_content = load_content(contract_alignment_rewrite_prompt_path)
    
    # 解析 [SYSTEM] 和 [USER] 部分
    if '[SYSTEM]' in template_content and '[USER]' in template_content:
        parts = template_content.split('[USER]')
        system_part = parts[0].replace('[SYSTEM]', '').strip()
        user_part = parts[1].strip()
    else:
        # Fallback if template doesn't have markers
        system_part = "You are a Verus specification rewriter. You may modify requires/ensures and, when needed, minimally adjust the function body without changing exec behavior."
        user_part = template_content
    
    return system_part, user_part


def _extract_function_body(code: str) -> Optional[str]:
    """
    从函数代码中提取函数体（大括号内的内容）。
    
    用于比较 rewrite 前后函数体是否一致（护栏检查）。
    
    Args:
        code: 函数代码
    
    Returns:
        函数体字符串（不含外层大括号），提取失败返回 None
    """
    if not code:
        return None
    
    # 找到函数体开始的 { 位置
    # 需要跳过 requires/ensures 子句中的 { （如 forall 中的闭包）
    lines = code.split('\n')
    brace_depth = 0
    body_start = -1
    body_end = -1
    
    # 先找到函数体的起始 {
    in_spec_clause = False
    pos = 0
    
    for i, line in enumerate(lines):
        stripped = line.strip()
        
        # 检测是否在 requires/ensures 子句中
        if re.match(r'^(requires|ensures)\b', stripped):
            in_spec_clause = True
        
        # 检测函数体开始：单独的 { 或在行末且不在量词内
        if '{' in line:
            # 检查是否是函数体的 {
            line_before_first_brace = line[:line.index('{')]
            
            # 如果是单独的 { 或者该行不包含 forall/exists 量词
            if stripped == '{' or (
                not re.search(r'\b(forall|exists)\s*\|', line_before_first_brace) and
                not stripped.startswith('let ') and
                not '= {' in line and
                not 'return ' in line_before_first_brace
            ):
                # 这可能是函数体的 {
                body_start = sum(len(l) + 1 for l in lines[:i]) + line.index('{')
                break
        
        pos += len(line) + 1
    
    if body_start == -1:
        return None
    
    # 从 body_start 位置开始，用大括号匹配找到函数结束
    code_from_body = code[body_start:]
    brace_depth = 0
    for i, ch in enumerate(code_from_body):
        if ch == '{':
            brace_depth += 1
        elif ch == '}':
            brace_depth -= 1
            if brace_depth == 0:
                body_end = body_start + i + 1
                break
    
    if body_end == -1:
        return None
    
    # 返回函数体内容（不含外层大括号）
    body_content = code[body_start + 1:body_end - 1]
    return body_content.strip()


def _normalize_body_for_comparison(body: str) -> str:
    """
    规范化函数体用于比较。
    
    移除空白差异，使比较更鲁棒。
    
    Args:
        body: 函数体字符串
    
    Returns:
        规范化后的字符串
    """
    if not body:
        return ""
    
    # 移除多余空白，统一换行
    lines = [line.strip() for line in body.split('\n') if line.strip()]
    return '\n'.join(lines)


def rewrite_contract_candidate(
    rewrite_model: str,
    func_name: str,
    orig_func_code: str,
    cand_code: str,
    alignment_reason: str,
    context: str = "",
    temperature: float = 0,
) -> tuple:
    """
    当规约对齐不通过时，优先修改 requires/ensures，必要时允许最小函数体调整。
    
    Args:
        rewrite_model: 重写使用的模型名称
        func_name: 函数名称
        orig_func_code: 原始函数代码（无规约版本）
        cand_code: 当前候选函数代码（需要改进）
        alignment_reason: 规约对齐失败的原因
        context: 上下文信息（抽象模型、相关结构等）
        temperature: LLM 温度参数，默认 0
    
    Returns:
        (rewritten_code, body_changed) 元组：
        - rewritten_code: 重写后的候选代码，重写失败则为 None
        - body_changed: 布尔值，表示函数体是否发生变化
    """
    prompt_paths = _get_prompt_paths()
    
    # 加载 prompt 模板
    system_prompt, user_template = _load_rewrite_prompt_template(
        prompt_paths["contract_alignment_rewrite_prompt_path"]
    )
    
    # 构建重写 prompt（替换占位符）
    user_content = user_template.replace('$CONTEXT', context if context else "No context provided.")
    user_content = user_content.replace('$CAND_CODE', cand_code)
    user_content = user_content.replace('$ALIGNMENT_REASON', alignment_reason)
    
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]
    
    # 调用 LLM
    try:
        responses = call_llm(messages, model_name=rewrite_model, n=1, temperature=temperature)
        if not responses or len(responses) == 0:
            print(f"[REWRITE] LLM 返回为空")
            return (None, False)
        
        raw_response = responses[0] if isinstance(responses, list) else responses
        
        # 提取有效候选代码
        rewritten_code = extract_valid_candidate(raw_response, function_name=func_name)
        if not rewritten_code:
            print(f"[REWRITE] 无法从响应中提取有效代码")
            return (None, False)
        
        # ========== 函数体变化检测（仅用于诊断/记录，不再拒绝） ==========
        original_body = _extract_function_body(cand_code)
        rewritten_body = _extract_function_body(rewritten_code)
        
        body_changed = False
        
        if original_body is None or rewritten_body is None:
            # 无法提取函数体，保守地接受 rewrite，标记为未知
            print(f"[REWRITE] 警告：无法提取函数体进行比较，接受重写结果")
        else:
            # 规范化后比较
            original_normalized = _normalize_body_for_comparison(original_body)
            rewritten_normalized = _normalize_body_for_comparison(rewritten_body)
            
            if original_normalized != rewritten_normalized:
                body_changed = True
                print(f"[REWRITE] 警告：函数体发生变化，仍接受 rewrite 结果")
        
        return (rewritten_code, body_changed)
    
    except Exception as e:
        print(f"[REWRITE] 重写异常: {str(e)}")
        return (None, False)
