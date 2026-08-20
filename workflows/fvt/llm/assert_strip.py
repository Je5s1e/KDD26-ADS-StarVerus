"""
AssertStrip 插件

在修复轮次耗尽后，删除目标函数体内的 assert 断言，并按需增强循环不变量。
"""

import logging
from typing import Optional, List, Dict, Tuple

from llm.prompts.builder import build_messages_with_template
from llm.client import call_llm
from llm.extractors.code_extractor import extract_valid_candidate


def apply_assert_strip(
    cand_code: str,
    func_name: str,
    model_name: str,
    prompt_template_path: str,
    temperature: float,
    logger: Optional[logging.Logger] = None,
) -> Tuple[str, Optional[str], List[Dict[str, str]]]:
    """
    使用 LLM 对候选代码进行 assert_strip 预处理。
    
    Returns:
        (stripped_code, raw_response, messages)
        若 LLM 输出不可用，则回退原始代码。
    """
    if logger is None:
        logger = logging.getLogger(__name__)
    
    messages = build_messages_with_template(
        x_code=cand_code,
        prompt_template_path=prompt_template_path,
        context="",
        additional_replacements=None,
    )
    try:
        responses = call_llm(
            prompt=messages,
            model_name=model_name,
            n=1,
            temperature=temperature,
        )
        if not responses:
            logger.warning("[AssertStrip] LLM returned empty response, using original code")
            return cand_code, None, messages
        
        raw_response = responses[0]
        stripped_code = extract_valid_candidate(raw_response, function_name=func_name)
        if not stripped_code:
            logger.warning("[AssertStrip] Failed to extract valid code, using original code")
            return cand_code, raw_response, messages
        return stripped_code, raw_response, messages
    except Exception as e:
        logger.warning(f"[AssertStrip] LLM processing failed: {e}, using original code")
        return cand_code, None, messages
