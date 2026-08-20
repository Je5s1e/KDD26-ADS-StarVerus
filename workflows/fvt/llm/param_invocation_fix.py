"""
参数顺序标准化插件

使用 LLM 规范化可交换谓词的调用顺序，避免触发器不一致导致验证失败。
"""

import logging
from typing import Optional

from llm.prompts.builder import build_messages_with_template
from llm.client import call_llm
from llm.extractors.code_extractor import extract_valid_candidate


def apply_param_invocation_fix(
    cand_code: str,
    func_name: str,
    model_name: str,
    prompt_template_path: str,
    temperature: float,
    errors_text: str = "",
    context: str = "",
    max_error_chars: int = 3000,
    max_context_chars: int = 9000,
    logger: Optional[logging.Logger] = None,
) -> str:
    """
    使用 LLM 对候选代码进行参数顺序标准化预处理。
    若 LLM 输出不可用，则回退原始代码。
    """
    if logger is None:
        logger = logging.getLogger(__name__)

    try:
        errors_payload = (errors_text or "").strip()
        if max_error_chars > 0 and len(errors_payload) > max_error_chars:
            errors_payload = errors_payload[:max_error_chars] + "...(truncated)..."
        context_payload = (context or "").strip()
        if max_context_chars > 0 and len(context_payload) > max_context_chars:
            context_payload = context_payload[:max_context_chars] + "...(truncated)..."

        messages = build_messages_with_template(
            x_code=cand_code,
            prompt_template_path=prompt_template_path,
            context=context_payload,
            additional_replacements={"$ERRORS": errors_payload},
        )
        responses = call_llm(
            prompt=messages,
            model_name=model_name,
            n=1,
            temperature=temperature,
        )
        if not responses:
            logger.warning("[ParamInvokeFix] LLM returned empty response, using original code")
            return cand_code

        raw_response = responses[0]
        fixed_code = extract_valid_candidate(raw_response, function_name=func_name)
        if not fixed_code:
            logger.warning("[ParamInvokeFix] Failed to extract valid code, using original code")
            return cand_code
        return fixed_code
    except Exception as e:
        logger.warning(f"[ParamInvokeFix] LLM processing failed: {e}, using original code")
        return cand_code
