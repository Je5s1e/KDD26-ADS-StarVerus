"""
通用 Prompt 模板构建模块

提供模板解析与占位符替换。
"""

from typing import Dict, List, Optional

from utils.file_util import load_content


def build_messages_with_template(
    x_code: str,
    prompt_template_path: str,
    context: str = "",
    additional_replacements: Optional[Dict[str, str]] = None
) -> List[Dict[str, str]]:
    """
    使用指定的 prompt 模板构建消息。
    
    Args:
        x_code: 源代码内容
        prompt_template_path: prompt 模板文件路径，格式见下方说明
        context: 上下文信息（其他相关文件的内容）
        additional_replacements: 额外的占位符替换字典 { "$KEY": "VALUE" }
    
    Returns:
        构建好的消息列表
    
    Note:
        模板格式：
        - 第一行为 [SYSTEM]，后面跟 system prompt 内容
        - 然后是 [USER]，后面跟 user prompt 内容
        - user prompt 中可使用以下占位符：
          - $CODE: 会被替换为 x_code（目标文件内容）
          - $CONTEXT: 会被替换为 context（上下文信息）
          - 自定义的 additional_replacements 中的键
        - 如果模板中没有 $CODE 占位符，则直接拼接代码到末尾
        
        示例模板：
        ```
        [SYSTEM]
        You are a Verus expert.
        [USER]
        请为以下代码生成规约：
        $CODE
        ```
    """
    template_content = load_content(prompt_template_path)
    
    # 解析 [SYSTEM] 和 [USER] 部分
    if '[SYSTEM]' in template_content and '[USER]' in template_content:
        parts = template_content.split('[USER]')
        system_part = parts[0].replace('[SYSTEM]', '').strip()
        user_part = parts[1].strip()
    else:
        # 向后兼容：如果没有标记，整个模板作为 user prompt，使用默认 system prompt
        system_part = "You are an experienced formal language programmer. You are very familiar with Verus, which is a tool for verifying the correctness of code written in Rust."
        user_part = template_content
    
    # 支持 $CONTEXT 占位符替换
    if '$CONTEXT' in user_part:
        user_part = user_part.replace('$CONTEXT', context)

    # 支持额外的占位符替换
    if additional_replacements:
        for key, value in additional_replacements.items():
            if key in user_part:
                user_part = user_part.replace(key, value)

    # 支持 $CODE 占位符替换
    if '$CODE' in user_part:
        user_prompt = user_part.replace('$CODE', x_code)
    else:
        user_prompt = user_part + f"{x_code}\n"
    
    return [
        {"role": "system", "content": system_part},
        {"role": "user", "content": user_prompt},
    ]
