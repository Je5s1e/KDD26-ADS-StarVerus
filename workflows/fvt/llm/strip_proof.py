"""
StripProof 插件模块

在修复前删除函数体内的 proof { ... } 块，以便修复过程聚焦于验证逻辑而非证明细节。

功能：
- strip_proof_blocks_with_agent(): 使用 LLM 删除 proof 块（带本地安全回退）
- _strip_proof_blocks_locally(): 本地规则剥离（用于回退和验证）
"""

import re
import logging
from typing import Optional, List, Tuple

from llm.prompts.builder import build_messages_with_template
from llm.client import call_llm
from llm.extractors.code_extractor import extract_valid_candidate
from utils.indent_util import (
    _find_function_body_brace_line,
    _find_block_end_from_brace,
    _find_open_brace_from_line,
)


def strip_proof_blocks_with_agent(
    cand_code: str,
    func_name: str,
    model_name: str,
    prompt_template_path: str,
    temperature: float,
    logger: Optional[logging.Logger] = None,
) -> str:
    """
    使用 LLM Agent 删除候选代码中目标函数体内的 proof { ... } 块。
    
    安全机制：
    1. 同时计算本地期望结果（仅剥离 proof 块）
    2. 若 LLM 输出与本地结果不一致（归一化后），使用本地结果
    
    Args:
        cand_code: 候选代码（完整代码，含主函数和可能的辅助函数）
        func_name: 目标函数名
        model_name: LLM 模型名称
        prompt_template_path: 提示词模板路径
        temperature: LLM 温度
        logger: 日志记录器
    
    Returns:
        删除 proof 块后的代码（若 LLM 失败或输出异常，返回本地剥离结果）
    """
    if logger is None:
        logger = logging.getLogger(__name__)
    
    # 1. 计算本地期望结果（安全基准）
    local_stripped = _strip_proof_blocks_locally(cand_code, func_name, logger)
    
    # 2. 调用 LLM
    try:
        messages = build_messages_with_template(
            x_code=cand_code,
            prompt_template_path=prompt_template_path,
            context="",
            additional_replacements=None
        )
        
        responses = call_llm(
            prompt=messages,
            model_name=model_name,
            n=1,
            temperature=temperature,
        )
        
        if not responses or len(responses) == 0:
            logger.warning(f"[StripProof] LLM returned empty response, using local stripped version")
            return local_stripped
        
        raw_response = responses[0]
        
        # 3. 提取 LLM 输出代码
        llm_stripped = extract_valid_candidate(raw_response, function_name=func_name)
        
        if not llm_stripped:
            logger.warning(f"[StripProof] Failed to extract valid code from LLM response, using local stripped version")
            return local_stripped
        
        # 4. 安全校验：比较 LLM 输出与本地结果
        if _is_semantically_equivalent(llm_stripped, local_stripped):
            logger.info(f"[StripProof] LLM output matches local stripped version (semantically)")
            return llm_stripped
        else:
            logger.warning(
                f"[StripProof] LLM output differs from local stripped version, "
                f"using local version for safety (may have modified requires/ensures or runtime code)"
            )
            return local_stripped
    
    except Exception as e:
        logger.warning(f"[StripProof] LLM call failed: {e}, using local stripped version")
        return local_stripped


def _strip_proof_blocks_locally(
    code: str,
    func_name: str,
    logger: Optional[logging.Logger] = None,
) -> str:
    """
    本地规则剥离函数体内的 proof { ... } 块。
    
    策略：
    1. 定位目标函数体的起止位置（函数签名后的 `{` 到匹配的 `}`）
    2. 在函数体内查找所有 `proof {` 并用大括号配对删除整个 proof 块
    3. 保留函数体外的所有内容（辅助函数、requires/ensures 等）
    
    Args:
        code: 完整代码
        func_name: 目标函数名
        logger: 日志记录器
    
    Returns:
        删除 proof 块后的代码
    """
    lines = code.split('\n')
    
    # 1. 定位目标函数签名行
    func_pattern = rf'\bfn\s+{re.escape(func_name)}\b'
    func_start_idx = None
    for i, line in enumerate(lines):
        if re.search(func_pattern, line):
            func_start_idx = i
            break
    
    if func_start_idx is None:
        if logger:
            logger.warning(f"[StripProof] Cannot find function {func_name} in code, returning original")
        return code
    
    # 2. 定位函数体开始的 `{`（跳过 requires/ensures 中的块表达式）
    body_start_idx = _find_function_body_start(lines, func_start_idx)
    if body_start_idx is None:
        if logger:
            logger.warning(f"[StripProof] Cannot find function body start for {func_name}, returning original")
        return code
    
    # 3. 定位函数体结束的 `}`（大括号配对）
    body_end_idx = _find_matching_brace(lines, body_start_idx)
    if body_end_idx is None:
        if logger:
            logger.warning(f"[StripProof] Cannot find function body end for {func_name}, returning original")
        return code
    
    # 4. 在函数体内删除所有 proof { ... } 块
    modified_lines = list(lines)
    
    # 从后往前删除，避免索引偏移
    proof_blocks = _find_proof_blocks_in_range(lines, body_start_idx, body_end_idx)
    for proof_start, proof_end in reversed(proof_blocks):
        # 删除 [proof_start, proof_end] 范围的行
        del modified_lines[proof_start:proof_end + 1]
    
    if logger and len(proof_blocks) > 0:
        logger.debug(f"[StripProof] Removed {len(proof_blocks)} proof blocks locally")
    
    return '\n'.join(modified_lines)


def _find_function_body_start(lines: List[str], func_sig_idx: int) -> Optional[int]:
    """
    从函数签名行开始，查找函数体开始的 `{` 行号。
    使用 indent_util 的定位逻辑以避开 requires/ensures 中的块。
    """
    body_line_idx, body_col = _find_function_body_brace_line(lines, func_sig_idx)
    if body_line_idx == -1:
        body_line_idx, body_col = _find_open_brace_from_line(lines, func_sig_idx)
    if body_line_idx == -1:
        return None
    return body_line_idx


def _find_matching_brace(lines: List[str], open_idx: int) -> Optional[int]:
    """
    从包含 `{` 的行开始，找到匹配的 `}` 行号。
    
    Args:
        lines: 代码行列表
        open_idx: 包含开括号的行号
    
    Returns:
        匹配闭括号的行号，未找到返回 None
    """
    if open_idx < 0 or open_idx >= len(lines):
        return None
    open_col = lines[open_idx].find('{')
    if open_col == -1:
        open_idx, open_col = _find_open_brace_from_line(lines, open_idx + 1)
    if open_idx == -1:
        return None
    end_idx = _find_block_end_from_brace(lines, open_idx, open_col)
    if end_idx == -1:
        return None
    return end_idx


def _find_proof_blocks_in_range(
    lines: List[str],
    start_idx: int,
    end_idx: int
) -> List[Tuple[int, int]]:
    """
    在指定行范围内查找所有 `proof {` 块的起止行号。
    
    Args:
        lines: 代码行列表
        start_idx: 搜索起始行（含）
        end_idx: 搜索结束行（含）
    
    Returns:
        List[(proof_start_line, proof_end_line)]，按行号升序
    """
    proof_blocks = []
    i = start_idx
    
    while i <= end_idx:
        line = lines[i]
        
        # 检测 `proof` 块（排除 proof fn）
        if re.search(r'\bproof\b(?!\s*fn)', line):
            proof_end = _find_matching_brace(lines, i)
            if proof_end is not None and proof_end <= end_idx:
                proof_blocks.append((i, proof_end))
                i = proof_end + 1  # 跳过整个 proof 块
                continue
        
        i += 1
    
    return proof_blocks


def _is_semantically_equivalent(code1: str, code2: str) -> bool:
    """
    检查两段代码是否语义等价（去除空白和注释差异后比较）。
    
    Args:
        code1: 代码1
        code2: 代码2
    
    Returns:
        是否等价
    """
    norm1 = _normalize_code_for_comparison(code1)
    norm2 = _normalize_code_for_comparison(code2)
    return norm1 == norm2


def _normalize_code_for_comparison(code: str) -> str:
    """
    归一化代码用于比较：
    - 移除注释
    - 统一空白（多个空格/tab 替换为单个空格）
    - 移除行尾空白
    - 统一换行符
    """
    # 移除单行注释 //
    code = re.sub(r'//.*', '', code)
    
    # 移除多行注释 /* ... */
    code = re.sub(r'/\*.*?\*/', '', code, flags=re.DOTALL)
    
    # 统一空白：多个空白字符替换为单个空格
    code = re.sub(r'[ \t]+', ' ', code)
    
    # 移除行尾空白
    code = re.sub(r' *\n', '\n', code)
    
    # 移除空行
    lines = [line for line in code.split('\n') if line.strip()]
    
    return '\n'.join(lines)

