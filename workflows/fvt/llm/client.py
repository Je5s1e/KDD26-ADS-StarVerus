"""
LLM 客户端模块

提供 LLM API 调用封装：
- base_call_llm: 底层 OpenAI 兼容 API 调用
- call_llm: 根据配置调用 LLM
"""

import logging
import time
import openai
import httpx

from utils.runtime_config import get_config, get_section

_log = logging.getLogger(__name__)


def _get_generation_runtime_cfg():
    """
    动态读取运行态 generation 配置，避免 import 时固化导致配置分裂。
    """
    gen_cfg = get_section("generation", {}) or {}
    return {
        "max_retries": int(gen_cfg.get("max_retries", 3)),
        "retry_delay": int(gen_cfg.get("retry_delay", 2)),
        "llm_timeout": int(gen_cfg.get("llm_timeout", 120)),
        "chat_max_tokens": int(gen_cfg.get("chat_max_tokens", 4096)),
        "thinking_max_tokens": int(gen_cfg.get("thinking_max_tokens", 8192)),
    }


def base_call_llm(
    api_key: str,
    base_url: str,
    model_name: str,
    prompt: list,
    max_tokens: int,
    n: int,
    temperature: float = None,
    enable_thinking: bool = None,
):
    """
    底层 LLM 调用封装
    
    Args:
        api_key: API 密钥
        base_url: API 基础 URL
        model_name: 模型名称
        prompt: 消息列表
        max_tokens: 最大 token 数
        n: 生成数量
        temperature: 采样温度
    
    Returns:
        生成的文本列表
    """
    runtime_cfg = _get_generation_runtime_cfg()
    max_retries = runtime_cfg["max_retries"]
    retry_delay = runtime_cfg["retry_delay"]
    llm_timeout = runtime_cfg["llm_timeout"]

    # 创建 client，设置超时（连接5秒，读取 llm_timeout 秒）
    client = openai.Client(
        api_key=api_key, 
        base_url=base_url,
        timeout=httpx.Timeout(llm_timeout, connect=5.0),
    )

    for attempt in range(max_retries):
        start_time = time.time()
        try:
            # 构建参数字典
            kwargs = dict(
                model=model_name,
                messages=prompt,
                max_tokens=max_tokens,
                n=n,
            )
            # 若指定 temperature 则加入 kwargs
            if temperature is not None:
                kwargs["temperature"] = temperature
            # 兼容支持 enable_thinking 的 OpenAI 兼容网关（如 GLM-5）
            if enable_thinking is not None:
                kwargs["extra_body"] = {"enable_thinking": enable_thinking}

            # 与实验主日志对齐：走 logging，便于时间戳与文件落盘一致
            _log.info(
                "[LLM] 正在请求 %s，n=%s，超时=%ss，请稍候...",
                model_name,
                n,
                llm_timeout,
            )

            # 发送请求
            response = client.chat.completions.create(**kwargs)

            # 响应后处理
            elapsed = time.time() - start_time
            _log.info("[LLM] 请求完成，耗时 %.1fs", elapsed)
            return [x.message.content for x in response.choices]

        except Exception as e:
            elapsed = time.time() - start_time
            _log.warning(
                "[LLM] 第 %d/%d 次调用失败，耗时 %.1fs: %s",
                attempt + 1,
                max_retries,
                elapsed,
                e,
            )
            if attempt < max_retries - 1:
                wait_time = retry_delay * (2 ** attempt)
                _log.info("[LLM] 等待 %.1fs 后重试...", wait_time)
                time.sleep(wait_time)
            else:
                raise


def call_llm(
    prompt: list,
    model_name: str,
    n: int,
    temperature: float = None,
):
    """
    根据配置调用 LLM
    
    Args:
        prompt: 消息列表
        model_name: 模型名称（配置中的 key）
        n: 生成数量
        temperature: 采样温度
    
    Returns:
        生成的文本列表
    """
    config = get_config()
    model_cfg = config['models'][model_name]
    runtime_cfg = _get_generation_runtime_cfg()
    max_n = model_cfg['max_n']
    # 优先使用 enable_thinking（官方参数），并兼容历史 is_thinking 配置
    enable_thinking = model_cfg.get('enable_thinking', model_cfg.get('is_thinking', False))
    max_tokens = runtime_cfg["thinking_max_tokens"] if enable_thinking else runtime_cfg["chat_max_tokens"]

    if max_n < n:
        remaining = n
        all_results = []
        while remaining > 0:
            batch_n = min(remaining, max_n)

            batch_results = base_call_llm(
                api_key=model_cfg['api_key'],
                base_url=model_cfg['base_url'],
                model_name=model_cfg['model_name'],
                prompt=prompt,
                max_tokens=max_tokens,
                n=batch_n,
                temperature=temperature,
                enable_thinking=enable_thinking,
            )

            if isinstance(batch_results, list):
                all_results.extend(batch_results)
            else:
                all_results.append(batch_results)
            remaining -= batch_n
        return all_results

    return base_call_llm(
        api_key=model_cfg['api_key'],
        base_url=model_cfg['base_url'],
        model_name=model_cfg['model_name'],
        prompt=prompt,
        max_tokens=max_tokens,
        n=n,
        temperature=temperature,
        enable_thinking=enable_thinking,
    )
