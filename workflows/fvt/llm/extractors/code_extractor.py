"""
代码提取模块

从 LLM 响应中提取代码块，支持：
- Markdown fence 格式 (```code```)
- Verus/Rust 代码块
- 函数定义提取与校验
"""

import re
from typing import Optional


def extract_code_block(text: str) -> str:
    """
    从 LLM 响应中提取代码块。
    支持 ```code``` 格式，如果没有代码块则返回整个文本。
    
    Args:
        text: LLM 响应文本
    
    Returns:
        提取后的代码内容
    """
    if not text:
        return ""

    # 优先提取"最长"的 fenced code block，避免 LLM 返回多个 block 时取到很短/无关的那个
    # 允许 ```rust / ```verus / ``` 等形式
    pattern = r"```(?:[A-Za-z0-9_-]+)?\s*\n?(.*?)```"
    matches = re.findall(pattern, text, re.DOTALL)
    if matches:
        return max(matches, key=len).strip()

    # 无 fenced block：直接返回整体
    return text.strip()


def _select_best_fenced_block(
    fenced_matches: list,
    function_name: Optional[str],
) -> str:
    """从多个 fenced code block 中选出最佳候选。

    优先级（从高到低）：
    1. 包含目标函数签名 **且** 包含 ensures 的块 → 取其中最长
    2. 包含目标函数签名的块 → 取其中最长
    3. 回退到最长块（兼容无函数名的场景）
    """
    if not fenced_matches:
        return ""

    def _has_fn(block: str) -> bool:
        if not function_name:
            return False
        pat = rf'\b(pub\s+)?(proof\s+|spec\s+|open\s+spec\s+|closed\s+spec\s+)?fn\s+{re.escape(function_name)}\b'
        return bool(re.search(pat, block))

    def _has_ensures(block: str) -> bool:
        return bool(re.search(r'\bensures\b', block))

    tier1 = [b for b in fenced_matches if _has_fn(b) and _has_ensures(b)]
    if tier1:
        return max(tier1, key=len).strip()

    tier2 = [b for b in fenced_matches if _has_fn(b)]
    if tier2:
        return max(tier2, key=len).strip()

    return max(fenced_matches, key=len).strip()


def extract_valid_candidate(
    raw_response: str,
    function_name: Optional[str] = None,
    min_length: int = 30
) -> Optional[str]:
    """
    从 LLM raw response 中提取并校验候选函数。
    
    处理流程：
    1. 清理 Markdown fence（包括不闭合的 fence）
    2. 用 indent_util 抽取主函数定义做结构校验
    3. 校验有效性（非空、不含 fence 残片、包含目标函数签名、ensures 正确）
    4. 返回完整代码（主函数 + 辅助 proof/spec 函数），由写回函数分离
    
    Args:
        raw_response: LLM 原始响应
        function_name: 目标函数名（用于校验签名）
        min_length: 候选最小字符长度
    
    Returns:
        有效的完整代码（含主函数和可能的辅助函数），无效返回 None
    """
    if not raw_response or not raw_response.strip():
        return None
    
    # 1) 先尝试从 fenced block 提取（闭合的 fence）
    cleaned = raw_response.strip()
    fenced_pattern = r"```(?:[A-Za-z0-9_-]+)?\s*\n?(.*?)```"
    fenced_matches = re.findall(fenced_pattern, cleaned, re.DOTALL)
    if fenced_matches:
        cleaned = _select_best_fenced_block(fenced_matches, function_name)
    else:
        # 2) 如果没有闭合 fence，尝试去掉开头的不闭合 fence 行（如 ```impl {）
        lines = cleaned.split('\n')
        if lines and lines[0].strip().startswith('```'):
            cleaned = '\n'.join(lines[1:]).strip()
    
    if not cleaned or len(cleaned) < min_length:
        return None
    
    # 3) cleaned 本身不能包含 fence 残片
    if '```' in cleaned:
        return None
    
    # 4) 用 indent_util 从整段输出抽取主函数定义（仅用于结构校验）
    # 关键修复：传入 function_name 作为 target_function_name，避免前置 proof fn 被误当主函数
    try:
        from utils.indent_util import extract_function_from_llm_output
        extracted_main = extract_function_from_llm_output(cleaned, target_function_name=function_name)
    except Exception:
        extracted_main = cleaned
    
    if not extracted_main or len(extracted_main) < min_length:
        return None
    
    # 5) 校验有效性（针对主函数）
    # 5.1) 若指定了 function_name，主函数必须包含目标函数签名
    if function_name:
        # 允许 pub fn、fn、proof fn、spec fn 等前缀
        fn_pattern = rf'\b(pub\s+)?(proof\s+|spec\s+|open\s+spec\s+|closed\s+spec\s+)?fn\s+{re.escape(function_name)}\b'
        if not re.search(fn_pattern, extracted_main):
            return None
    
    # 5.2) 验证 Verus 函数结构（针对目标函数）
    # - ensures 不能放在函数体之后
    # - 且对目标函数（function_name）必须显式包含 ensures（不能省略）
    if not validate_verus_function_structure(extracted_main, target_function_name=function_name):
        return None
    
    # 6) 返回完整代码（包含主函数和可能的辅助 proof/spec 函数）
    # 写回函数 replace_function_in_file() 会负责分离主函数与辅助函数
    return cleaned


def extract_code_from_response(response: str) -> str:
    """
    从 LLM 响应中提取代码块。
    如果有 ```rust 或 ``` 包裹，则提取其中内容；否则返回原始响应。
    
    这是 extract_code_block 的别名，用于修复阶段的代码提取。
    
    Args:
        response: LLM 响应文本
    
    Returns:
        提取后的代码
    """
    if not response:
        return response
    
    # 尝试匹配 ```rust ... ``` 或 ``` ... ```
    pattern = r'```(?:rust|verus)?\s*\n?(.*?)```'
    matches = re.findall(pattern, response, re.DOTALL)
    
    if matches:
        # 返回最长的匹配（通常是主要代码块）
        return max(matches, key=len).strip()
    
    return response.strip()


def validate_function_signature(code: str, func_name: str) -> bool:
    """
    校验代码是否包含目标函数签名
    
    Args:
        code: 代码内容
        func_name: 目标函数名
    
    Returns:
        是否包含目标函数签名
    """
    # 允许 pub fn、fn、proof fn、spec fn 等前缀
    fn_pattern = rf'\b(pub\s+)?(proof\s+|spec\s+|open\s+spec\s+|closed\s+spec\s+)?fn\s+{re.escape(func_name)}\b'
    return bool(re.search(fn_pattern, code))


def contains_fence_fragments(code: str) -> bool:
    """
    检查代码是否包含 Markdown fence 残片
    
    Args:
        code: 代码内容
    
    Returns:
        是否包含 fence 残片
    """
    return '```' in code


def validate_verus_function_structure(code: str, target_function_name: Optional[str] = None) -> bool:
    """
    验证 Verus 函数的结构是否正确。
    
    检测常见的 LLM 生成错误：
    1) ensures 被错误地放在函数体 { } 之后
    2) （对目标函数）ensures 被省略
    正确顺序应为：fn ... requires ... ensures ... { 函数体 }
    
    Args:
        code: 函数代码
        target_function_name: 若提供，则强制要求该目标函数在函数体 { 之前显式出现 ensures
    
    Returns:
        True 表示结构正确，False 表示结构错误
    """
    if not code:
        return False
    
    # 找到目标函数签名的位置（优先精确到 target_function_name；否则取第一个 fn）
    if target_function_name:
        fn_pattern = rf'\b(pub\s+)?(proof\s+|spec\s+|open\s+spec\s+|closed\s+spec\s+)?fn\s+{re.escape(target_function_name)}\b'
    else:
        fn_pattern = r'\b(pub\s+)?(proof\s+|spec\s+|open\s+spec\s+|closed\s+spec\s+)?fn\s+\w+'
    fn_match = re.search(fn_pattern, code)
    if not fn_match:
        return True  # 没有匹配到函数签名，跳过验证
    
    fn_start = fn_match.start()
    code_after_fn = code[fn_start:]
    
    # 找到第一个顶层 { 的位置（函数体开始）
    # 需要跳过字符串和注释中的 {
    brace_pos = _find_function_body_start(code_after_fn)
    if brace_pos == -1:
        # 没有函数体 → 可能是 trait 方法声明（分号结尾），如 `fn foo() -> Self;`
        # 此时仍要求 ensures 存在（骨架生成不允许省略 ensures）
        if target_function_name:
            if not re.search(r'\bensures\b', code_after_fn):
                return False
        return True
    
    # 检查 ensures 是否出现在函数体 { 之后
    # 正确的结构：ensures 应该在 { 之前
    code_before_brace = code_after_fn[:brace_pos]
    code_after_brace = code_after_fn[brace_pos:]
    
    # 1) 对目标函数：ensures 不能被省略
    if target_function_name:
        if not re.search(r'\bensures\b', code_before_brace):
            return False
    
    # 检查 ensures 关键字是否错误地出现在 { 之后
    # 使用正则确保匹配的是独立的 ensures 关键字
    ensures_after_brace = re.search(r'\}\s*\n\s*ensures\b', code_after_brace)
    if ensures_after_brace:
        return False  # ensures 在 } 之后，结构错误
    
    return True


def _find_function_body_start(code: str) -> int:
    """
    找到函数体开始的 { 位置。
    
    需要跳过：
    - requires/ensures 子句中的 { （如 forall 中的闭包）
    - 字符串中的 {
    - 注释中的 {
    
    函数体的 { 特征：
    - 缩进与函数签名相同或更少
    - 单独在一行，或者前面只有空白
    
    Args:
        code: 从函数签名开始的代码
    
    Returns:
        函数体 { 的位置，找不到返回 -1
    """
    lines = code.split('\n')
    
    # 获取函数签名行的缩进
    first_line = lines[0] if lines else ''
    fn_indent = len(first_line) - len(first_line.lstrip())
    
    pos = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        current_indent = len(line) - len(line.lstrip())
        
        # 跳过空行和注释
        if not stripped or stripped.startswith('//'):
            pos += len(line) + 1  # +1 for newline
            continue
        
        # 函数体的 { 应该：
        # 1. 缩进不深于函数签名（或与签名同行）
        # 2. 是该行的主要内容（单独的 { 或在行末）
        if '{' in line and current_indent <= fn_indent + 4:  # 允许一级缩进容差
            # 检查是否是函数体的 {（而非 requires/ensures 子句中的）
            # 函数体 { 通常是：单独的 { 或者该行不包含 requires/ensures/forall
            line_before_brace = line[:line.index('{')]
            
            # 如果该行包含 forall、exists 等量词，这不是函数体开始
            if re.search(r'\b(forall|exists)\s*\|', line_before_brace):
                pos += len(line) + 1
                continue
            
            # 如果是单独的 { 或者行首（去除缩进后）以 { 开头
            if stripped == '{' or (not line_before_brace.strip()):
                return pos + line.index('{')
            
            # 检查 { 之前是否有实质代码（排除 let、return 等语句中的 {）
            skip_keywords = ['let ', '= ', 'return ', '(', 'forall', 'exists']
            if not any(kw in line_before_brace for kw in skip_keywords):
                return pos + line.index('{')
        
        pos += len(line) + 1
    
    return -1
