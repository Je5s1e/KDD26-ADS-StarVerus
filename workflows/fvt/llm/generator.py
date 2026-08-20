"""
LLM 生成模块

提供 LLM 调用的核心功能：
- generate_for_function_n: 为单个函数生成规约
- call_actor_llm: 调用 Actor LLM
- call_planner_llm: 调用 Planner LLM
- call_repairer_llm: 调用 Repairer LLM
"""

import logging
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)
from utils.runtime_config import get_section
from llm.client import call_llm
from llm.prompts.builder import build_messages_with_template
from llm.extractors.code_extractor import (
    extract_valid_candidate,
)

def _get_repair_temperatures():
    """
    动态读取运行态 repair 温度配置，避免 import 时固化配置。
    """
    repair_cfg = get_section("repair", {}) or {}
    repair_temperature = repair_cfg.get("temperature", 1)
    planner_temperature = repair_cfg.get("planner_temperature", repair_temperature)
    repairer_temperature = repair_cfg.get("repairer_temperature", planner_temperature)
    actor_temperature = repair_cfg.get("actor_temperature", repair_temperature)
    return repair_temperature, planner_temperature, repairer_temperature, actor_temperature


def generate_for_function_n(
    function_code: str,
    context_content: str,
    model_name: str,
    prompt_template_path: str,
    n: int,
    return_prompt: bool = False,
    return_raw: bool = False,
    temperature: Optional[float] = None,
    function_name: Optional[str] = None,
    additional_replacements: Optional[Dict[str, str]] = None
) -> Any:
    """
    为单个函数生成规约（一次生成 n 个候选）。
    
    增强逻辑：
    - 对候选做有效性校验（过滤空/fence 残片）
    - 若有效候选不足 n，自动 top-up 重试补齐（最多额外 2 次）

    Args:
        function_code: 函数代码内容
        context_content: 上下文信息
        model_name: 模型名称
        prompt_template_path: prompt 模板路径
        n: 候选数量
        return_prompt: 是否同时返回 prompt 消息
        return_raw: 是否返回原始响应
        temperature: 可选温度参数
        function_name: 当前处理的函数名
        additional_replacements: 额外的占位符替换字典

    Returns:
        根据参数组合返回不同格式
    """
    try:
        context = context_content if context_content else ""

        # 构造 prompt
        prompt = build_messages_with_template(
            function_code,
            prompt_template_path,
            context,
            additional_replacements=additional_replacements
        )

        valid_candidates: List[str] = []
        raw_candidates: List[str] = []
        max_topup_retries = 2
        current_temp = temperature
        
        for retry_idx in range(max_topup_retries + 1):
            # 计算本次需要请求多少条
            need = n - len(valid_candidates)
            if need <= 0:
                break
            
            # 调用 LLM 生成
            responses = call_llm(prompt, model_name, n=need, temperature=current_temp)
            if not responses:
                break
            
            # 逐条校验并过滤
            for raw in responses:
                extracted = extract_valid_candidate(raw, function_name=function_name)
                if extracted:
                    valid_candidates.append(extracted)
                    raw_candidates.append(raw)
                    if len(valid_candidates) >= n:
                        break
            
            # 如果已满足 n 个，退出
            if len(valid_candidates) >= n:
                break
            
            # 否则继续重试，并降低 temperature 减少随机性
            if retry_idx < max_topup_retries:
                _log.info(
                    "[TOPUP] 有效候选不足（%d/%d），重试第 %d 次...",
                    len(valid_candidates),
                    n,
                    retry_idx + 1,
                )
                if current_temp is not None:
                    current_temp = current_temp * 0.8

        # 若仍不足 n，打印警告
        if len(valid_candidates) < n:
            _log.warning(
                "[WARN] 仅获得 %d/%d 个有效候选（已重试 %d 次）",
                len(valid_candidates),
                n,
                max_topup_retries,
            )

        if return_prompt and return_raw:
            return valid_candidates, prompt, raw_candidates
        if return_prompt:
            return valid_candidates, prompt
        if return_raw:
            return valid_candidates, raw_candidates
        return valid_candidates
    except Exception as e:
        _log.warning("为函数生成规约(n=%s)时失败: %s", n, e)
        if return_prompt and return_raw:
            return [], [], []
        if return_prompt:
            return [], []
        if return_raw:
            return [], []
        return []


# ==================== LLM 调用封装 ====================


def call_actor_llm(
    messages: List[Dict[str, str]],
    model_name: str,
    temperature: Optional[float] = None,
) -> Optional[str]:
    """
    调用 Actor LLM 产出补丁代码。
    
    Args:
        messages: prompt 消息列表
        model_name: 模型名称
        temperature: 可选温度参数
    
    Returns:
        修复后的代码字符串，失败返回 None
    """
    if temperature is None:
        _, _, _, actor_temperature = _get_repair_temperatures()
        temperature = actor_temperature
    
    try:
        results = call_llm(
            prompt=messages,
            model_name=model_name,
            n=1,
            temperature=temperature,
        )
        
        if results and len(results) > 0:
            return results[0]
        return None
    except Exception as e:
        _log.warning("[generator] Actor LLM call failed: %s", e)
        return None


def call_actor_llm_n(
    messages: List[Dict[str, str]],
    model_name: str,
    n: int,
    temperature: Optional[float] = None,
) -> List[str]:
    """
    调用 Actor LLM，返回 n 个补丁候选（原始响应列表）。
    
    Args:
        messages: prompt 消息列表
        model_name: 模型名称
        n: 生成数量
        temperature: 可选温度参数
    
    Returns:
        原始响应列表，失败返回空列表
    """
    if n <= 0:
        return []
    if temperature is None:
        _, _, _, actor_temperature = _get_repair_temperatures()
        temperature = actor_temperature
    
    try:
        results = call_llm(
            prompt=messages,
            model_name=model_name,
            n=n,
            temperature=temperature,
        )
        if results is None:
            return []
        return results if isinstance(results, list) else [results]
    except Exception as e:
        _log.warning("[generator] Actor LLM multi-call failed: %s", e)
        return []


def call_planner_llm(
    messages: List[Dict[str, str]],
    model_name: str,
    temperature: Optional[float] = None,
) -> Optional[str]:
    """
    调用 Planner LLM，返回原始响应文本。
    
    Args:
        messages: prompt 消息列表
        model_name: 模型名称
        temperature: 可选温度参数
    
    Returns:
        Planner 响应文本，失败返回 None
    """
    if temperature is None:
        _, planner_temperature, _, _ = _get_repair_temperatures()
        temperature = planner_temperature

    try:
        results = call_llm(
            prompt=messages,
            model_name=model_name,
            n=1,
            temperature=temperature,
        )
        if results and len(results) > 0:
            return results[0]
        return None
    except Exception as e:
        _log.warning("[generator] Planner LLM call failed: %s", e)
        return None


def call_repairer_llm(
    messages: List[Dict[str, str]],
    model_name: str,
    temperature: Optional[float] = None,
) -> Optional[str]:
    """
    调用 Repairer LLM，返回执行计划文本。
    
    Args:
        messages: prompt 消息列表
        model_name: 模型名称
        temperature: 可选温度参数
    
    Returns:
        执行计划文本，失败返回 None
    """
    if temperature is None:
        _, _, repairer_temperature, _ = _get_repair_temperatures()
        temperature = repairer_temperature
        
    try:
        results = call_llm(messages, model_name, n=1, temperature=temperature)
        if results:
            return results[0]
        return None
    except Exception as e:
        _log.warning("[generator] Repairer LLM call failed: %s", e)
        return None
