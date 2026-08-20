"""
日志配置模块 (logger)

提供统一的日志配置功能：
- setup_logger: 配置 logger 实例
- silence_noisy_loggers: 静音第三方库日志
- get_logger: 获取 logger 实例

支持：
- 终端输出（INFO 级别）
- 文件输出（DEBUG 级别）
- 自动禁用第三方库的噪音日志

原文件名: logger_util.py
"""

import logging
from typing import Optional, List


# 默认需要静音的第三方库 logger
NOISY_LOGGERS = [
    "httpx",
    "httpcore",
    "httpcore.connection",
    "httpcore.http11",
    "httpcore.proxy",
    "openai",
    "openai._base_client",
]


def setup_logger(
    log_file_path: str,
    name: Optional[str] = None,
    console_level: int = logging.INFO,
    file_level: int = logging.DEBUG,
    log_format: Optional[str] = None,
    noisy_loggers: Optional[List[str]] = None,
) -> logging.Logger:
    """
    配置并返回一个 logger 实例。

    Args:
        log_file_path: 日志文件路径
        name: logger 名称，默认为 None（使用调用模块的 __name__）
        console_level: 终端日志级别，默认 INFO
        file_level: 文件日志级别，默认 DEBUG
        log_format: 日志格式，默认使用标准格式
        noisy_loggers: 需要静音的第三方库 logger 列表，默认使用 NOISY_LOGGERS

    Returns:
        配置好的 logger 实例
    """
    if log_format is None:
        log_format = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"

    if noisy_loggers is None:
        noisy_loggers = NOISY_LOGGERS

    # 配置 root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)

    # 清理旧 handler，避免重复输出
    for h in list(root_logger.handlers):
        root_logger.removeHandler(h)

    formatter = logging.Formatter(log_format)

    # 终端 handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(console_level)
    console_handler.setFormatter(formatter)

    # 文件 handler
    file_handler = logging.FileHandler(log_file_path, encoding="utf-8")
    file_handler.setLevel(file_level)
    file_handler.setFormatter(formatter)

    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

    # 降低第三方库日志级别，避免刷屏
    silence_noisy_loggers(noisy_loggers)

    return logging.getLogger(name)


def silence_noisy_loggers(
    logger_names: Optional[List[str]] = None,
    level: int = logging.WARNING,
) -> None:
    """
    静音指定的 logger（设为 WARNING 级别）。

    Args:
        logger_names: 要静音的 logger 名称列表，默认使用 NOISY_LOGGERS
        level: 设置的日志级别，默认 WARNING
    """
    if logger_names is None:
        logger_names = NOISY_LOGGERS

    for logger_name in logger_names:
        logging.getLogger(logger_name).setLevel(level)


def get_logger(name: Optional[str] = None) -> logging.Logger:
    """
    获取一个 logger 实例（简单包装 logging.getLogger）。

    Args:
        name: logger 名称

    Returns:
        logger 实例
    """
    return logging.getLogger(name)

