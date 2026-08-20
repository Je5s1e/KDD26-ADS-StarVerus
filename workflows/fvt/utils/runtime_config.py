"""
运行态配置访问层（薄封装）。

目标：
- 提供统一配置入口，避免业务模块分散依赖 file_util.load_config。
- 保留原有行为：入口可注入运行态配置覆盖，模块按需读取最新配置。
"""

from typing import Any, Dict, Optional

from utils.file_util import (
    load_config,
    set_runtime_config,
    clear_runtime_config,
    has_runtime_config,
)


def get_config() -> Dict[str, Any]:
    """
    获取当前生效配置（优先运行态覆盖）。
    """
    cfg = load_config()
    return cfg if isinstance(cfg, dict) else {}


def set_config(config: Dict[str, Any]) -> None:
    """
    设置运行态配置覆盖。
    """
    set_runtime_config(config)


def clear_config() -> None:
    """
    清空运行态配置覆盖。
    """
    clear_runtime_config()


def has_config_override() -> bool:
    """
    当前是否已设置运行态配置覆盖。
    """
    return has_runtime_config()


def get_section(name: str, default: Optional[Any] = None) -> Any:
    """
    获取一级配置节（如 generation/repair/verus/models）。
    """
    cfg = get_config()
    return cfg.get(name, default)


def get_root_dir(default: str = ".") -> str:
    """
    获取配置中的 root_dir，未配置时返回 default。
    """
    cfg = get_config()
    root_dir = cfg.get("root_dir", default) if isinstance(cfg, dict) else default
    return root_dir if isinstance(root_dir, str) and root_dir.strip() else default

