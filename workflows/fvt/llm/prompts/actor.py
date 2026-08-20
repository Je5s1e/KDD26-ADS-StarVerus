"""
Actor 阶段 Prompt 构建模块

提供第三阶段（Actor）的 Prompt 构建功能：
基于执行计划产出补丁代码。
"""

import os.path as osp
from typing import Dict, List, Optional

from utils.file_util import load_content
from utils.runtime_config import get_root_dir


def _get_prompt_paths():
    """
    动态解析 actor 模板路径，避免 import 时固化配置。
    """
    root_dir = get_root_dir('.')
    repair_prompt_dir = osp.join(root_dir, 'prompt', 'repair')
    actor_template_path = osp.join(repair_prompt_dir, 'ActorTemplate.txt')
    system_actor_prompt_path = osp.join(root_dir, 'prompt', 'system_actor_prompt.txt')
    return actor_template_path, system_actor_prompt_path


def build_actor_prompt(
    code: str,
    errors_text: str,
    execution_plan: str,
    additional_replacements: Optional[Dict[str, str]] = None,
) -> List[Dict[str, str]]:
    """
    构建第三阶段（Actor）Prompt：基于执行计划产出补丁。
    
    Args:
        code: 待修复的代码
        errors_text: 格式化的错误信息
        execution_plan: 执行计划（来自 repairer 阶段）
    
    Returns:
        构建好的 prompt 消息列表
    """
    actor_template_path, system_actor_prompt_path = _get_prompt_paths()

    system_content = (
        "You are an expert Verus/Rust Actor. "
        "Follow the Execution Plan strictly and produce the fixed code."
    )
    if osp.exists(system_actor_prompt_path):
        try:
            with open(system_actor_prompt_path, "r", encoding="utf-8") as f:
                system_content = f.read().strip()
        except Exception:
            pass
    
    # 加载模板
    template = None
    if osp.exists(actor_template_path):
        try:
            template = load_content(actor_template_path)
        except Exception:
            template = None
    
    if not template:
        template = (
            "Plan:\n$PLAN\n\nErrors:\n$ERRORS\n\nCode:\n$CODE\n"
            "Modify specs/ghost/proofs only unless the plan says otherwise. Output code only."
        )

    user_content = (
        template
        .replace("$PLAN", execution_plan)
        .replace("$ERRORS", errors_text)
        .replace("$CODE", code)
    )

    if additional_replacements:
        for key, value in additional_replacements.items():
            if key in user_content:
                user_content = user_content.replace(key, value)
    return [
        {"role": "system", "content": system_content},
        {"role": "user", "content": user_content},
    ]
