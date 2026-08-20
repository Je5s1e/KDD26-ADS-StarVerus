"""
缩进处理工具模块

提供用于处理代码缩进的工具函数，主要用于在替换函数时保持正确的缩进格式。
"""

from typing import Optional


def get_base_indent(text: str) -> str:
    """
    获取文本的基础缩进（第一行非空行的缩进）。
    
    Args:
        text: 要分析的文本
    
    Returns:
        基础缩进字符串（空格或制表符）
    
    Example:
        >>> text = "    pub fn test()\\n        body"
        >>> get_base_indent(text)
        "    "
    """
    lines = text.split('\n')
    for line in lines:
        if line.strip():  # 找到第一行非空行
            # 计算前导空白
            indent = len(line) - len(line.lstrip())
            return line[:indent]
    return ''


def get_func_base_indent(text: str) -> str:
    """
    获取函数片段的基准缩进（综合考虑签名行和函数体结构）。
    
    当函数片段以顶格 #[...] 属性行开头时，get_base_indent() 会返回 ''，
    导致 normalize_indent() 对后续已缩进的行再额外前缀一次 target_indent。
    
    此函数会综合考虑：
    1. 函数签名行（pub fn / fn / proof fn / spec fn 等）的缩进
    2. 函数体开始行（单独的 `{` 或以 `{` 开头的行）的缩进
    
    使用两者中较大的那个作为基准缩进，以处理签名行缩进被意外减少的情况。
    
    Args:
        text: 要分析的函数片段
    
    Returns:
        基础缩进字符串
    
    Example:
        >>> text = "#[verifier::external_body]\\n    pub fn foo() {}"
        >>> get_func_base_indent(text)
        "    "  # 使用签名行的缩进，而非顶格属性行的 ''
    """
    lines = text.split('\n')
    
    import re
    # 兼容 pub(crate)/unsafe/async/const 等修饰符
    fn_sig_re = re.compile(
        r'^(?:pub(?:\([^)]*\))?\s+)?'
        r'(?:(?:async|const|unsafe|extern|open|closed|broadcast|exec|proof|spec)\s+)*'
        r'fn\s+\w+\b'
    )
    
    sig_indent = None
    sig_line_idx = -1
    
    # 第一步：找到函数签名行的缩进
    for i, line in enumerate(lines):
        stripped = line.strip()
        if fn_sig_re.match(stripped):
            # 找到签名行，记录其缩进
            indent_len = len(line) - len(line.lstrip())
            sig_indent = line[:indent_len]
            sig_line_idx = i
            break
    
    if sig_indent is None:
        # 未找到签名行，使用第一行非空行的缩进
        return get_base_indent(text)
    
    # 第二步：找到函数体开始行 `{` 的缩进
    # 函数体开始行是：单独的 `{`，或者行首（去除缩进后）以 `{` 开头
    # 需要跳过 requires/ensures 子句中的内嵌 `{`（这些行通常有更深的缩进）
    brace_indent = None
    
    for i in range(sig_line_idx, len(lines)):
        line = lines[i]
        stripped = line.strip()
        
        # 跳过空行和注释行
        if not stripped or stripped.startswith('//'):
            continue
        
        # 检查是否是函数体开始的 `{`
        # 特征：行内容是单独的 `{`，或者去除缩进后以 `{` 开头且后面不紧跟字母/数字
        if stripped == '{':
            indent_len = len(line) - len(line.lstrip())
            brace_indent = line[:indent_len]
            break
        
        # 也检查函数签名末尾直接跟 `{` 的情况（如 `fn foo() {`）
        # 这种情况下，签名行的缩进就是基准缩进
        if i == sig_line_idx and '{' in stripped:
            brace_indent = sig_indent
            break
    
    # 第三步：选择基准缩进
    # 如果签名行和 `{` 行的缩进不一致，取较大的那个
    # 这是因为如果签名行缩进被错误减少了，`{` 行的缩进更可能反映真实的基准
    if brace_indent is not None and len(brace_indent) > len(sig_indent):
        return brace_indent
    
    return sig_indent


def normalize_indent(text: str, target_indent: str) -> str:
    """
    将文本的缩进标准化到目标缩进级别。
    
    保持文本内部的相对缩进关系不变，只调整基础缩进级别，使其与目标缩进一致。
    
    Args:
        text: 要调整的文本
        target_indent: 目标缩进（第一行应有的缩进）
    
    Returns:
        调整后的文本
    
    Example:
        >>> text = "    pub fn test()\\n        body"
        >>> target = "        "  # 8个空格
        >>> normalize_indent(text, target)
        "        pub fn test()\\n            body"
    """
    lines = text.split('\n')
    if not lines:
        return text
    
    # 获取源文本的基础缩进（优先使用函数签名行的缩进，避免顶格属性行导致 source_indent_len=0）
    source_indent = get_func_base_indent(text)
    source_indent_len = len(source_indent)
    
    # 调整每一行的缩进
    result_lines = []
    for line in lines:
        if not line.strip():  # 空行保持空行
            result_lines.append('')
            continue
        
        # 计算当前行相对于基础缩进的额外缩进
        current_indent_len = len(line) - len(line.lstrip())
        if current_indent_len >= source_indent_len:
            # 保留相对缩进，但调整基础缩进
            relative_indent = line[:current_indent_len][source_indent_len:]
            new_line = target_indent + relative_indent + line.lstrip()
        else:
            # 如果当前行缩进比基础缩进少（不应该发生），使用目标缩进
            new_line = target_indent + line.lstrip()
        
        result_lines.append(new_line)
    
    return '\n'.join(result_lines)


def extract_function_from_llm_output(llm_output: str, target_function_name: str = None) -> str:
    """
    从 LLM 输出中提取核心函数内容。
    
    LLM 可能会生成包含 use、verus!、impl 等额外结构的代码，
    此函数会提取其中的函数部分。
    
    注意：为了避免把"函数签名上方的文档注释(///) / 普通注释(//)"一并写回源文件，
    这里默认 **不包含** 函数签名上方的注释。因为在本项目的写回逻辑中，
    `old_func` 通常从 `pub fn` 行开始抽取（不含注释/属性），若把 LLM 输出里的注释也写回，
    就会出现"原注释保留 + 新注释插入"的重复。
    
    对于 Verus 代码，函数通常被 verus!{} 或 verus!{impl {}} 包裹，
    此函数会正确识别并提取完整的函数体。
    
    Args:
        llm_output: LLM 生成的完整输出
        target_function_name: 目标函数名（可选）。若提供，则优先提取该函数；
                              否则提取第一个找到的函数。这可避免"前置 proof fn 被误当主函数"的问题。
    
    Returns:
        提取的函数内容（保留原始缩进）
    
    Example:
        >>> output = '''use vstd::prelude::*;
        ... verus! {
        ... impl Foo {
        ...     /// Documentation
        ...     pub fn bar() {}
        ... }
        ... }'''
        >>> extract_function_from_llm_output(output)
        "    pub fn bar() {}"
    """
    import re
    
    lines = llm_output.strip().split('\n')
    
    # 查找函数定义的开始（pub fn、fn、pub proof fn 等）
    start_idx = -1
    func_idx = -1
    
    base_vis = r'(?:pub(?:\([^)]*\))?\s+)?'
    modifiers = r'(?:(?:async|const|unsafe|extern|open|closed|broadcast|exec|proof|spec)\s+)*'

    # 如果提供了目标函数名，优先精确匹配该函数
    if target_function_name:
        # 构建精确匹配目标函数名的正则
        target_pattern = re.compile(
            rf'^\s*{base_vis}{modifiers}fn\s+{re.escape(target_function_name)}\b'
        )
        for i, line in enumerate(lines):
            if target_pattern.search(line):
                func_idx = i
                start_idx = i
                
                # 向上扫描：保留函数签名紧邻的属性行
                attr_start = i
                j = i - 1
                while j >= 0:
                    prev_stripped = lines[j].strip()
                    if not prev_stripped:
                        j -= 1
                        continue
                    if prev_stripped.startswith('#['):
                        attr_start = j
                        j -= 1
                        continue
                    break
                start_idx = attr_start
                break
    
    # 如果没找到目标函数（或未提供目标名），回退到原逻辑：取第一个函数
    if func_idx == -1:
        any_fn_pattern = re.compile(rf'^\s*{base_vis}{modifiers}fn\s+\w+\b')
        for i, line in enumerate(lines):
            stripped = line.strip()
            if any_fn_pattern.match(stripped):
                func_idx = i
                # 默认只从函数签名行开始提取，避免把签名上方注释写回导致重复
                start_idx = i
                
                # 向上扫描：保留函数签名紧邻的属性行（如 #[verifier::external_body]）
                # 但跳过普通注释（// 或 ///）和空行
                attr_start = i
                j = i - 1
                while j >= 0:
                    prev_stripped = lines[j].strip()
                    # 跳过空行，继续向上查找
                    if not prev_stripped:
                        j -= 1
                        continue
                    # 如果是属性行（以 #[ 开头），则将其包含进来
                    if prev_stripped.startswith('#['):
                        attr_start = j
                        j -= 1
                        continue
                    # 遇到注释或其他内容则停止向上扫描
                    break
                start_idx = attr_start
                break
    
    if func_idx == -1:
        # 如果没找到函数定义，返回原始内容
        return llm_output

    # 获取函数定义的缩进级别
    func_def_line = lines[func_idx]
    func_indent_len = len(func_def_line) - len(func_def_line.lstrip())
    
    # 查找函数体开始的大括号
    # 需要跳过函数签名、requires、ensures 等部分，找到真正的函数体 {
    # 
    # 关键观察：函数体的 { 通常单独在一行，或者前面只有少量字符
    # 需要排除：
    # 1. requires/ensures 子句中的 ({ ... })
    # 2. 结构体初始化 Foo { ... }
    # 3. 同一行有其他关键字（let, =, return）的情况
    func_body_start_idx = -1
    
    for i in range(func_idx, len(lines)):
        line = lines[i]
        stripped = line.strip()
        
        # 跳过注释行和空行
        if not stripped or stripped.startswith('//'):
            continue
        
        # 检查是否包含 {
        if '{' not in line:
            continue

        # 检查缩进：如果缩进明显深于函数定义，说明是 requires/ensures 中的子块（如 forall）
        # 函数体的开始 { 应该与函数定义对齐（或在同一行）
        current_indent_len = len(line) - len(line.lstrip())
        if current_indent_len > func_indent_len:
            continue
            
        # 检查是否是函数体的 { (而非 requires/ensures 子句中的 {)
        # 策略：函数体的 { 通常是：
        # 1. 单独在一行: stripped == '{'
        # 2. 函数签名行末尾: fn foo() { 或 fn foo() -> T {
        # 3. 该行去掉 { 和后面的内容后，剩余部分不包含实质代码
        
        # 情况1: { 单独在一行
        if stripped == '{':
            func_body_start_idx = i
            break
        
        # 情况2: 检查 { 之前是否有其他实质内容
        before_brace = line[:line.index('{')].strip()

        # 关键：跳过 requires/ensures/recommends/decreases/invariant 子句里的 "{"
        # 例如：ensures ({ ... })，这里的 "{" 不是函数体开始
        spec_clause_prefixes = ("requires", "ensures", "recommends", "decreases", "invariant")
        if any(before_brace.startswith(p) for p in spec_clause_prefixes):
            continue
        
        # 如果 { 前面有这些模式，说明不是函数体的开始
        # 例如：let x = Foo { ...}, ({ ..., return Foo { ...}
        # 注意：使用 '({' 而不是 '(' 来避免误匹配函数签名中的括号
        skip_patterns = ['let ', '= ', 'return ', '({', 'if ', 'match ', 'while ', 'for ', 'loop ']
        should_skip = any(pattern in before_brace for pattern in skip_patterns)
        
        # 情况2a: 函数签名行末尾的 { (如 fn foo() { 或 fn foo() -> T {)
        # 判断标准：这一行是函数签名行（当前在扫描函数签名位置）
        if i == func_idx:
            # 如果是函数签名行，且有 {，且不在 skip_patterns 或 ==> / implies 后
            # 则认为是函数体开始
            if not should_skip and '==>' not in before_brace and 'implies' not in before_brace:
                func_body_start_idx = i
                break
        
        # 情况2b: 如果 { 前面是空的或只有很少的字符（比如缩进），
        # 且不包含上述模式，则认为是函数体开始
        if not should_skip and (not before_brace or len(before_brace) == 0):
            func_body_start_idx = i
            break
    
    if func_body_start_idx == -1:
        # 如果没找到函数体开始，返回从开始到结尾
        return '\n'.join(lines[start_idx:])
    
    # 从函数体开始位置匹配大括号
    # 使用更精确的大括号匹配逻辑：逐字符扫描，跳过字符串和注释
    brace_count = 0
    end_idx = -1
    in_string = False
    string_char = None
    in_line_comment = False
    
    for i in range(func_body_start_idx, len(lines)):
        line = lines[i]
        j = 0
        while j < len(line):
            char = line[j]
            
            # 处理行注释
            if not in_string and j + 1 < len(line) and line[j:j+2] == '//':
                in_line_comment = True
                break  # 跳过本行剩余部分
            
            # 处理字符串
            if char in ['"', "'"] and (j == 0 or line[j-1] != '\\'):
                if not in_string:
                    in_string = True
                    string_char = char
                elif char == string_char:
                    in_string = False
                    string_char = None
            
            # 只在非字符串、非注释中计数大括号
            if not in_string and not in_line_comment:
                if char == '{':
                    brace_count += 1
                elif char == '}':
                    brace_count -= 1
                    if brace_count == 0:
                        # 找到匹配的右大括号
                        end_idx = i
                        break
            
            j += 1
        
        # 每行结束时重置行注释标志
        in_line_comment = False
        
        if end_idx != -1:
            break
    
    if end_idx == -1:
        # 如果没找到结束位置，返回从开始到结尾
        end_idx = len(lines) - 1
    
    # 关键修复：验证 [start_idx, end_idx] 范围内是否包含了多个顶层函数
    # 如果包含了辅助函数（proof fn / spec fn），需要截断到第一个函数结束处
    #
    # 问题场景：
    # LLM 输出: "pub fn truncate(...) {...}\n\nproof fn helper(...) {...}"
    # 如果大括号匹配没有正确停止，或者 func_body_start_idx 定位错误，
    # end_idx 可能指向了辅助函数的结束位置，导致返回内容包含辅助函数。
    #
    # 修复策略：
    # 从 func_idx + 1 开始扫描，如果发现另一个顶层函数签名，
    # 将 end_idx 截断到该函数之前一行。
    
    next_fn_idx = _find_next_toplevel_function_start(lines, func_idx + 1, func_indent_len)
    if next_fn_idx != -1 and next_fn_idx <= end_idx:
        # 发现了另一个顶层函数，且在当前 end_idx 范围内
        # 需要向上找到该函数之前的有效结束位置
        
        # 从 next_fn_idx 向上扫描，跳过该函数的属性行（#[...]）和空行
        actual_end = next_fn_idx - 1
        while actual_end > start_idx:
            prev_line = lines[actual_end].strip()
            if not prev_line or prev_line.startswith('#['):
                actual_end -= 1
            else:
                break
        
        # 确保不会截断到主函数签名之前
        if actual_end > func_idx:
            end_idx = actual_end
    
    # 提取函数内容（不包括签名上方注释/属性）
    function_lines = lines[start_idx:end_idx + 1]
    return '\n'.join(function_lines)


def _find_function_body_brace_line(lines: list, fn_start_idx: int) -> tuple:
    """
    从函数签名行开始，找到真正的函数体开始的 { 所在行和列。
    
    需要跳过 requires/ensures 中的 ==> { ... }、implies { ... }、forall|...| { ... } 等块。
    函数体的 { 特征：
    - 缩进与函数签名相同或更少
    - 单独在一行，或该行不包含 ==> / implies / forall / exists
    
    Args:
        lines: 所有行
        fn_start_idx: 函数签名的行号
    
    Returns:
        (body_line_idx, body_col) 或 (-1, -1) 如果找不到
    """
    import re
    
    fn_indent = len(lines[fn_start_idx]) - len(lines[fn_start_idx].lstrip())
    
    for i in range(fn_start_idx, len(lines)):
        line = lines[i]
        stripped = line.strip()
        
        # 跳过空行和注释
        if not stripped or stripped.startswith('//'):
            continue
        
        if '{' not in line:
            continue
        
        current_indent = len(line) - len(line.lstrip())
        # 函数体 { 的缩进应该不深于函数签名太多
        if current_indent > fn_indent + 4:
            continue
        
        col = line.index('{')
        before_brace = line[:col].strip()

        # 跳过 requires/ensures/recommends/decreases/invariant 子句里的 "{"
        # 例如：ensures ({ ... })，这里的 "{" 不是函数体开始
        if _is_spec_clause_line(before_brace) or _is_spec_clause_line(stripped):
            continue
        
        # 跳过 ==> { ... } 和 implies { ... } 块
        if '==>' in before_brace or 'implies' in before_brace:
            continue
        
        # 跳过 forall|...| { 和 exists|...| { 块
        if re.search(r'\b(forall|exists)\s*\|', before_brace):
            continue
        
        # 如果是单独的 { 或行首，这是函数体开始
        if stripped == '{' or not before_brace:
            return (i, col)
        
        # 排除 let / return / = / if / match 等语句中的 {
        skip_patterns = ['let ', '= ', 'return ', '({', 'if ', 'match ', 'while ', 'for ', 'loop ']
        if any(pattern in before_brace for pattern in skip_patterns):
            continue
        
        return (i, col)
    
    return (-1, -1)


def _is_attribute_or_doc_line(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith('#[') or stripped.startswith('///')


def _rewind_attributes_and_docs(lines: list[str], start_idx: int) -> int:
    """
    回溯包含紧邻的属性/文档注释行（仅紧邻，不跨空行）。
    """
    i = start_idx
    while i > 0:
        prev = lines[i - 1].strip()
        if _is_attribute_or_doc_line(prev):
            i -= 1
            continue
        break
    return i


def _find_block_end_from_brace(lines: list[str], start_line_idx: int, start_col: int) -> int:
    """
    从已知的 '{' 位置开始，配对找到对应的 '}' 行号。
    返回结束行号，找不到返回 -1。
    """
    brace_count = 0
    started = False
    in_string = False
    string_char = None

    for i in range(start_line_idx, len(lines)):
        line = lines[i]
        j = start_col if i == start_line_idx else 0
        in_line_comment = False

        while j < len(line):
            ch = line[j]

            if not in_string and j + 1 < len(line) and line[j:j + 2] == '//':
                in_line_comment = True
                break

            if ch in ['"', "'"] and (j == 0 or line[j - 1] != '\\'):
                if not in_string:
                    in_string = True
                    string_char = ch
                elif ch == string_char:
                    in_string = False
                    string_char = None

            if not in_string and not in_line_comment:
                if ch == '{':
                    brace_count += 1
                    started = True
                elif ch == '}':
                    brace_count -= 1
                    if started and brace_count == 0:
                        return i

            j += 1

    return -1


def _find_open_brace_from_line(lines: list[str], start_idx: int) -> tuple:
    """
    从指定行开始，找到第一个 '{' 的位置（行号, 列号）。
    """
    for i in range(start_idx, len(lines)):
        line = lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith('//'):
            continue
        if '{' in line:
            return (i, line.index('{'))
    return (-1, -1)


def _remove_target_function_block_from_lines(lines: list[str], target_function_name: str) -> list[str]:
    """
    从行列表中删除目标函数块（含紧邻属性/文档注释）。
    """
    if not target_function_name:
        return lines

    import re

    fn_pattern = re.compile(
        rf'^\s*(pub\s+)?(proof\s+|spec\s+|open\s+spec\s+|closed\s+spec\s+)?fn\s+{re.escape(target_function_name)}\b'
    )
    fn_idx = -1
    for i, line in enumerate(lines):
        if fn_pattern.search(line):
            fn_idx = i
            break

    if fn_idx == -1:
        return lines

    start_idx = _rewind_attributes_and_docs(lines, fn_idx)

    body_line_idx, body_col = _find_function_body_brace_line(lines, fn_idx)
    if body_line_idx == -1:
        return lines

    end_idx = _find_block_end_from_brace(lines, body_line_idx, body_col)
    if end_idx == -1:
        return lines

    return lines[:start_idx] + lines[end_idx + 1:]


def _is_impl_signature_line(line: str) -> bool:
    import re
    return re.match(r'^\s*impl\b', line) is not None


def _impl_block_has_meaningful_content(block_lines: list[str]) -> bool:
    """
    判断 impl 块是否包含实质内容（忽略空行、括号、注释、属性、impl 头）。
    """
    import re
    for line in block_lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped in ('{', '}'):
            continue
        if stripped.startswith('//') or stripped.startswith('///') or stripped.startswith('#['):
            continue
        if re.match(r'^impl\b', stripped):
            continue
        return True
    return False


def _is_spec_clause_line(stripped: str) -> bool:
    """
    是否为 requires/ensures/recommends 等子句行（不应作为无体 spec 声明的结束行）。
    """
    sl = stripped.lstrip()
    prefixes = (
        "requires ",
        "requires(",
        "ensures ",
        "ensures(",
        "recommends ",
        "decreases ",
        "invariant ",
    )
    return any(sl.startswith(p) for p in prefixes)


def _find_semicolon_terminated_aux_fn_end(
    lines: list[str], start_idx: int, sig_line_idx: int
) -> Optional[int]:
    """
    定位无 `{` 函数体、以分号结束的顶层 spec/proof 声明的末行索引（含）。

    用于 ``spec fn foo(...) -> T;`` 等形态；若出现 `{`` 则返回 None（应交花括号路径）。
    """
    for j in range(start_idx, len(lines)):
        ln = lines[j]
        if "{" in ln:
            return None
        st = ln.strip()
        if not st or st.startswith("//"):
            continue
        if _is_spec_clause_line(st):
            continue
        if st.endswith(";"):
            chunk = "\n".join(lines[start_idx : j + 1])
            if "fn " not in chunk:
                continue
            return j
    return None


def _extract_whitelisted_blocks(lines: list[str]) -> list[str]:
    """
    从行列表中提取白名单结构（proof/spec fn 与 impl 块）。
    """
    blocks: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped or stripped.startswith('//') or stripped.startswith('```'):
            i += 1
            continue

        if _is_impl_signature_line(line):
            start_idx = _rewind_attributes_and_docs(lines, i)
            brace_line, brace_col = _find_open_brace_from_line(lines, i)
            if brace_line == -1:
                i += 1
                continue
            end_idx = _find_block_end_from_brace(lines, brace_line, brace_col)
            if end_idx == -1:
                i = brace_line + 1
                continue
            block_lines = lines[start_idx:end_idx + 1]
            if _impl_block_has_meaningful_content(block_lines):
                blocks.append('\n'.join(block_lines))
            i = end_idx + 1
            continue

        if _is_auxiliary_function_signature(line):
            start_idx = _rewind_attributes_and_docs(lines, i)
            body_line_idx, body_col = _find_function_body_brace_line(lines, i)
            if body_line_idx == -1:
                semi_end = _find_semicolon_terminated_aux_fn_end(
                    lines, start_idx, i
                )
                if semi_end is None:
                    i += 1
                    continue
                block_lines = lines[start_idx : semi_end + 1]
                blocks.append("\n".join(block_lines))
                i = semi_end + 1
                continue
            end_idx = _find_block_end_from_brace(lines, body_line_idx, body_col)
            if end_idx == -1:
                i = body_line_idx + 1
                continue
            block_lines = lines[start_idx:end_idx + 1]
            blocks.append('\n'.join(block_lines))
            i = end_idx + 1
            continue

        i += 1

    return blocks


def _extract_auxiliary_from_toplevel(llm_output: str, target_function_name: str = None) -> str:
    """
    从顶层函数场景（无 impl 块）中提取辅助函数。
    
    场景：LLM 输出是 "顶层 proof fn 辅助 + 顶层 fn 主函数 + 顶层 proof fn 辅助"
    此函数定位主函数的真正函数体起止位置，提取主函数之外的所有 proof/spec 函数定义。
    
    关键修复：
    - 正确跳过 requires/ensures 中的 ==> { ... } 块，避免误把这些当作函数体开始
    - 同时提取主函数之前和之后的 proof/spec fn
    
    Args:
        llm_output: LLM 生成的完整输出
        target_function_name: 目标主函数名（用于精确定位）
    
    Returns:
        提取的辅助函数内容，如果没有则返回空字符串
    """
    import re
    
    lines = llm_output.strip().split('\n')
    
    # 辅助函数签名的关键字模式（proof fn / spec fn / open spec fn / closed spec fn）
    aux_fn_keywords = (
        'proof fn ',
        'pub proof fn ',
        'spec fn ',
        'pub spec fn ',
        'pub open spec fn ',
        'pub closed spec fn ',
        'open spec fn ',
        'closed spec fn ',
    )
    
    # 找到主函数（目标函数）的起始位置
    main_fn_start_idx = -1
    if target_function_name:
        fn_pattern = rf'\b(pub\s+)?(proof\s+|spec\s+|open\s+spec\s+|closed\s+spec\s+)?fn\s+{re.escape(target_function_name)}\b'
        for i, line in enumerate(lines):
            if re.search(fn_pattern, line):
                main_fn_start_idx = i
                break
    
    if main_fn_start_idx == -1:
        # 没有找到目标函数，尝试找第一个非 proof/spec 的 fn
        for i, line in enumerate(lines):
            stripped = line.strip()
            # 跳过 proof fn / spec fn（这些是辅助函数，不是主函数）
            if any(stripped.startswith(kw) for kw in aux_fn_keywords):
                continue
            if stripped.startswith('pub fn ') or stripped.startswith('fn '):
                main_fn_start_idx = i
                break
    
    if main_fn_start_idx == -1:
        # 没找到主函数，返回空
        return ''
    
    # 关键修复：使用新的辅助函数定位真正的函数体 {
    body_line_idx, body_col = _find_function_body_brace_line(lines, main_fn_start_idx)
    if body_line_idx == -1:
        # 没找到函数体开始，返回空
        return ''
    
    # 从函数体 { 开始做括号配对，找到主函数结束
    brace_count = 0
    started_counting = False
    main_fn_end_idx = -1
    in_string = False
    string_char = None
    
    for i in range(body_line_idx, len(lines)):
        line = lines[i]
        j = body_col if i == body_line_idx else 0
        in_line_comment = False
        
        while j < len(line):
            char = line[j]
            
            # 处理行注释
            if not in_string and j + 1 < len(line) and line[j:j+2] == '//':
                in_line_comment = True
                break
            
            # 处理字符串
            if char in ['"', "'"] and (j == 0 or line[j-1] != '\\'):
                if not in_string:
                    in_string = True
                    string_char = char
                elif char == string_char:
                    in_string = False
                    string_char = None
            
            # 只在非字符串、非注释中计数大括号
            if not in_string and not in_line_comment:
                if char == '{':
                    brace_count += 1
                    started_counting = True
                elif char == '}':
                    brace_count -= 1
                    if started_counting and brace_count == 0:
                        main_fn_end_idx = i
                        break
            
            j += 1
        
        if main_fn_end_idx != -1:
            break
    
    if main_fn_end_idx == -1:
        # 没找到主函数结束，返回空
        return ''
    
    # 关键修复：同时提取主函数之前和之后的 proof/spec fn
    auxiliary_chunks = []
    
    # 检查是否有 verus! 包裹（用于后续裁剪）
    verus_open_idx = -1
    for i, line in enumerate(lines):
        if 'verus!' in line:
            verus_open_idx = i
            break
    
    # 辅助函数：从指定行开始提取一个完整的 proof/spec fn
    def _extract_one_aux_fn(start_line_idx: int) -> tuple:
        """
        从 start_line_idx 开始提取一个完整的 proof/spec fn。
        返回 (fn_code, end_line_idx) 或 (None, -1)。
        """
        fn_body_line, fn_body_col = _find_function_body_brace_line(lines, start_line_idx)
        if fn_body_line == -1:
            aux_start = _rewind_attributes_and_docs(lines, start_line_idx)
            semi_end = _find_semicolon_terminated_aux_fn_end(
                lines, aux_start, start_line_idx
            )
            if semi_end is None:
                return (None, -1)
            fn_code = "\n".join(lines[aux_start : semi_end + 1])
            return (fn_code, semi_end)

        bc = 0
        started = False
        end_line = -1
        in_str = False
        str_ch = None
        
        for ii in range(fn_body_line, len(lines)):
            ln = lines[ii]
            jj = fn_body_col if ii == fn_body_line else 0
            
            while jj < len(ln):
                ch = ln[jj]
                
                if not in_str and jj + 1 < len(ln) and ln[jj:jj+2] == '//':
                    break
                
                if ch in ['"', "'"] and (jj == 0 or ln[jj-1] != '\\'):
                    if not in_str:
                        in_str = True
                        str_ch = ch
                    elif ch == str_ch:
                        in_str = False
                        str_ch = None
                
                if not in_str:
                    if ch == '{':
                        bc += 1
                        started = True
                    elif ch == '}':
                        bc -= 1
                        if started and bc == 0:
                            end_line = ii
                            break
                jj += 1
            
            if end_line != -1:
                break
        
        if end_line == -1:
            return (None, -1)
        
        fn_code = '\n'.join(lines[start_line_idx:end_line + 1])
        return (fn_code, end_line)
    
    # 遍历所有行，收集主函数范围之外的 proof/spec fn
    i = 0
    while i < len(lines):
        # 跳过 verus! 开头行
        if i == verus_open_idx:
            i += 1
            continue
        
        # 跳过主函数范围内的行
        if main_fn_start_idx <= i <= main_fn_end_idx:
            i = main_fn_end_idx + 1
            continue
        
        stripped = lines[i].strip()
        
        # 检查是否是辅助函数签名
        if any(stripped.startswith(kw) for kw in aux_fn_keywords):
            fn_code, end_line = _extract_one_aux_fn(i)
            if fn_code:
                auxiliary_chunks.append(fn_code)
                i = end_line + 1
                continue
        
        i += 1
    
    if not auxiliary_chunks:
        return ''
    
    result = '\n\n'.join(auxiliary_chunks)
    return result.strip()


def extract_auxiliary_functions_from_llm_output(llm_output: str, target_function_name: str = None) -> str:
    """
    从 LLM 输出中提取辅助内容（主函数之外的结构）。
    
    规则：
    1) 先删除目标函数块（避免主函数被误判为辅助函数）
    2) 仅保留白名单结构：
       - proof/spec 函数（含 open/closed 变体）
       - impl 块
    3) 其他内容一律丢弃
    
    Args:
        llm_output: LLM 生成的完整输出
        target_function_name: 目标主函数名（用于剔除）
    
    Returns:
        提取的辅助内容，如果没有则返回空字符串
    """
    if not llm_output or not llm_output.strip():
        return ''

    lines = llm_output.strip().split('\n')
    cleaned_lines = _remove_target_function_block_from_lines(lines, target_function_name)
    blocks = _extract_whitelisted_blocks(cleaned_lines)

    if not blocks:
        return ''

    return '\n\n'.join(blocks).strip()


def _is_auxiliary_function_signature(line: str) -> bool:
    """
    检查一行是否是辅助函数签名（proof fn / spec fn）。
    
    Args:
        line: 要检查的行
    
    Returns:
        是否是辅助函数签名
    """
    stripped = line.strip()
    aux_keywords = (
        'proof fn ',
        'pub proof fn ',
        'spec fn ',
        'pub spec fn ',
        'pub open spec fn ',
        'pub closed spec fn ',
        'open spec fn ',
        'closed spec fn ',
    )
    return any(stripped.startswith(kw) for kw in aux_keywords)


def _is_use_statement_line(stripped: str) -> bool:
    """
    判断一行（已 strip）是否是 use / pub use 语句。
    """
    if not stripped or stripped.startswith('//') or stripped.startswith('/*'):
        return False
    import re
    return re.match(r'^(pub(\([^)]*\))?\s+)?use\s+.+;$', stripped) is not None


def extract_use_statements_from_llm_output(llm_output: str) -> list[str]:
    """
    从 LLM 输出中提取 use 语句（去重，保留顺序）。
    """
    if not llm_output or not llm_output.strip():
        return []

    lines = llm_output.split('\n')
    use_lines: list[str] = []
    seen = set()
    in_code_fence = False

    for line in lines:
        stripped = line.strip()

        if stripped.startswith('```'):
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            continue
        if not stripped or stripped.startswith('//') or stripped.startswith('///'):
            continue

        if _is_use_statement_line(stripped):
            if stripped not in seen:
                seen.add(stripped)
                use_lines.append(stripped)

    return use_lines


def _find_use_insertion_index(lines: list[str]) -> int:
    """
    找到 use 语句插入点：文件头注释/属性之后，且位于首个非 use 结构之前。
    """
    i = 0

    # 跳过文件头：crate 属性、模块级文档注释、普通注释、空行（含块注释）
    in_block_comment = False
    while i < len(lines):
        stripped = lines[i].strip()
        if in_block_comment:
            if '*/' in stripped:
                in_block_comment = False
            i += 1
            continue
        if stripped.startswith('/*'):
            if '*/' not in stripped:
                in_block_comment = True
            i += 1
            continue
        if (not stripped or stripped.startswith('#![') or stripped.startswith('//!') or
                stripped.startswith('//')):
            i += 1
            continue
        break

    # 扫描 use block（允许空行/注释穿插）
    found_use_block = False
    last_use_idx = -1
    in_block_comment = False
    while i < len(lines):
        stripped = lines[i].strip()
        if in_block_comment:
            if '*/' in stripped:
                in_block_comment = False
            i += 1
            continue
        if stripped.startswith('/*'):
            if '*/' not in stripped:
                in_block_comment = True
            i += 1
            continue
        if _is_use_statement_line(stripped):
            found_use_block = True
            last_use_idx = i
            i += 1
            continue
        if found_use_block and (not stripped or stripped.startswith('//')):
            i += 1
            continue
        break

    return last_use_idx + 1 if found_use_block else i


def _ensure_use_statements_in_content(content: str, use_lines: list[str]) -> str:
    """
    将 use 语句写入文件头部（幂等、只插入缺失的顶层 use）。
    """
    if not use_lines:
        return content

    had_trailing_newline = content.endswith('\n')
    lines = content.split('\n')
    existing_top_level_use = set()
    for line in lines:
        # 仅认为顶层 use（无前导缩进）
        if line.lstrip() != line:
            continue
        stripped = line.strip()
        if _is_use_statement_line(stripped):
            existing_top_level_use.add(stripped)

    to_add = [u for u in use_lines if u not in existing_top_level_use]
    if not to_add:
        return content

    insert_at = _find_use_insertion_index(lines)
    new_lines = lines[:insert_at] + to_add + lines[insert_at:]
    result = '\n'.join(new_lines)
    if had_trailing_newline and not result.endswith('\n'):
        result += '\n'
    return result


def _find_next_toplevel_function_start(lines: list, start_idx: int, base_indent_len: int) -> int:
    """
    从指定位置开始，查找下一个顶层函数定义的起始行号。
    
    顶层函数的定义：缩进 <= base_indent_len 的 fn/proof fn/spec fn 签名行。
    
    Args:
        lines: 所有行
        start_idx: 开始查找的行号
        base_indent_len: 基准缩进长度
    
    Returns:
        找到的函数起始行号，找不到返回 -1
    """
    import re
    fn_pattern = (
        r'^\s*(?:pub(?:\([^)]*\))?\s+)?'
        r'(?:(?:async|const|unsafe|extern|open|closed|broadcast|exec|proof|spec)\s+)*'
        r'fn\s+\w+'
    )
    
    for i in range(start_idx, len(lines)):
        line = lines[i]
        stripped = line.strip()
        
        # 跳过空行和注释
        if not stripped or stripped.startswith('//'):
            continue
        
        # 检查缩进
        indent_len = len(line) - len(line.lstrip())
        if indent_len > base_indent_len:
            continue
        
        # 检查是否是函数签名
        if re.match(fn_pattern, stripped):
            return i
    
    return -1


def _extract_function_name_from_code(func_code: str) -> str:
    """
    从函数代码中提取函数名。
    
    Args:
        func_code: 函数代码
    
    Returns:
        函数名，找不到返回空字符串
    """
    import re
    # 匹配 pub(crate)/unsafe 等修饰符
    fn_pattern = (
        r'\b(?:pub(?:\([^)]*\))?\s+)?'
        r'(?:(?:async|const|unsafe|extern|open|closed|broadcast|exec|proof|spec)\s+)*'
        r'fn\s+(\w+)'
    )
    match = re.search(fn_pattern, func_code)
    return match.group(1) if match else ''


def _remove_auxiliary_marker_block(content: str, func_name: str) -> str:
    """
    从文件内容中删除指定函数名的辅助函数 marker 块。
    
    Marker 格式：
    // === [SPEC_AUX_BEGIN func_name] ===
    verus! { ... }
    // === [SPEC_AUX_END func_name] ===
    
    Args:
        content: 文件内容
        func_name: 函数名
    
    Returns:
        删除 marker 块后的内容
    """
    import re
    # 匹配完整的 marker 块（包括换行符）
    pattern = rf'\n?// === \[SPEC_AUX_BEGIN {re.escape(func_name)}\] ===\n.*?// === \[SPEC_AUX_END {re.escape(func_name)}\] ===\n?'
    return re.sub(pattern, '', content, flags=re.DOTALL)


def _create_auxiliary_marker_block(func_name: str, auxiliary_funcs: str) -> str:
    """
    创建带 marker 的辅助函数块。
    
    Args:
        func_name: 函数名
        auxiliary_funcs: 辅助函数内容
    
    Returns:
        带 marker 的 verus! 块
    """
    return (
        f"// === [SPEC_AUX_BEGIN {func_name}] ===\n"
        f"verus! {{\n\n{auxiliary_funcs}\n\n}}\n"
        f"// === [SPEC_AUX_END {func_name}] ===\n"
    )


def replace_function_in_file(file_path: str, old_func: str, new_func: str):
    """
    在文件中替换函数内容，自动处理缩进对齐问题，并追加辅助函数（幂等覆盖）。
    
    此函数会：
    1. 从 LLM 输出中提取核心函数内容
    2. 获取原函数的基础缩进
    3. 调整新函数的缩进以匹配原函数
    4. 执行替换
    5. 提取辅助函数（spec/proof 函数），用 marker 块追加到文件末尾
    6. 若已存在该函数的 marker 块，先删除再追加（幂等覆盖）
    
    Args:
        file_path: 文件的完整路径
        old_func: 原函数内容
        new_func: 新函数内容（可能包含额外的结构，会自动提取核心函数和辅助函数）
    
    Returns:
        (success, written_func_code):
        - success: 是否替换成功
        - written_func_code: 实际写入磁盘的主函数代码（缩进归一化后），
          替换失败时为 None。可用于后续 check_function_clean 精确定位。

        向后兼容：旧代码若以 ``if replace_function_in_file(...)`` 使用，
        非空 tuple 仍为 truthy。
    
    Example:
        >>> ok, written = replace_function_in_file(
        ...     "src/main.rs",
        ...     "    pub fn old() {}",
        ...     "impl Foo {\\n    pub fn new() {}\\n}\\npub open spec fn helper() {}"
        ... )
        >>> ok
        True
    """
    def _remove_cfg_false_immediately_above_signature(text: str, func_start_idx: int) -> tuple[str, bool]:
        """
        若函数签名行的上一行是 `#[cfg(FALSE)]`（允许前导空白），则仅删除该行。

        只处理"紧邻签名行上一行"的情况，避免误删其它函数或模块级属性。
        """
        if func_start_idx <= 0 or func_start_idx > len(text):
            return text, False

        # func_start_idx 指向函数签名（通常是 `pub fn` 行）在 text 中的起始位置
        sig_line_start = text.rfind('\n', 0, func_start_idx) + 1  # 找不到返回 -1 + 1 = 0
        if sig_line_start <= 0:
            return text, False

        prev_line_end = sig_line_start - 1  # '\n' 的位置
        prev_line_start = text.rfind('\n', 0, prev_line_end) + 1
        prev_line = text[prev_line_start:prev_line_end]

        if prev_line.strip() != '#[cfg(FALSE)]':
            return text, False

        # 删除 prev_line 以及其后的换行符
        new_text = text[:prev_line_start] + text[sig_line_start:]
        return new_text, True

    def _remove_cfg_false_above_enclosing_impl_safe(
        text: str,
        approx_func_start_idx: int,
        target_func_name: str,
    ) -> tuple[str, bool]:
        """
        尝试删除“包裹目标函数的 impl 块头部”上的 #[cfg(FALSE)]。

        安全条件（保守）：
        1) 能定位到包裹目标函数的 impl；
        2) 该 impl 内仅包含目标函数一个顶层 fn（避免误启用同 impl 其它函数）；
        3) #[cfg(FALSE)] 必须位于 impl 头部连续属性块中（不跨空行/非属性行）。
        """
        if not text or not target_func_name:
            return text, False

        import re

        lines = text.splitlines(keepends=True)
        if not lines:
            return text, False

        fn_sig_re = re.compile(
            rf'^\s*(?:pub(?:\([^)]*\))?\s+)?'
            rf'(?:(?:async|const|unsafe|extern|open|closed|broadcast|exec|proof|spec)\s+)*'
            rf'fn\s+{re.escape(target_func_name)}\b'
        )
        any_fn_re = re.compile(
            r'^\s*(?:pub(?:\([^)]*\))?\s+)?'
            r'(?:(?:async|const|unsafe|extern|open|closed|broadcast|exec|proof|spec)\s+)*'
            r'fn\s+(\w+)\b'
        )

        # 估算目标函数所在行，并按“最近原则”定位目标函数签名行
        bounded_idx = max(0, min(approx_func_start_idx, len(text)))
        approx_line_idx = text.count('\n', 0, bounded_idx)
        target_fn_line = -1
        best_dist = 10**9
        for i, line in enumerate(lines):
            if fn_sig_re.match(line.strip()):
                dist = abs(i - approx_line_idx)
                if dist < best_dist:
                    best_dist = dist
                    target_fn_line = i
        if target_fn_line == -1:
            return text, False

        # 向上查找最近的 enclosing impl
        impl_decl_line = -1
        impl_open_line = -1
        impl_end_line = -1
        for i in range(target_fn_line, -1, -1):
            if not lines[i].lstrip().startswith('impl'):
                continue
            open_line, open_col = _find_open_brace_from_line(lines, i)
            if open_line == -1:
                continue
            end_line = _find_block_end_from_brace(lines, open_line, open_col)
            if end_line == -1:
                continue
            if open_line < target_fn_line <= end_line:
                impl_decl_line = i
                impl_open_line = open_line
                impl_end_line = end_line
                break
        if impl_decl_line == -1:
            return text, False

        # 安全条件：impl 内只允许目标函数这一个“顶层 fn”
        target_indent = len(lines[target_fn_line]) - len(lines[target_fn_line].lstrip())
        impl_indent = len(lines[impl_decl_line]) - len(lines[impl_decl_line].lstrip())
        method_names: list[str] = []
        search_from = impl_open_line + 1
        while search_from < impl_end_line:
            fn_line = _find_next_toplevel_function_start(lines, search_from, target_indent)
            if fn_line == -1 or fn_line >= impl_end_line:
                break
            indent = len(lines[fn_line]) - len(lines[fn_line].lstrip())
            if indent > impl_indent:
                m = any_fn_re.match(lines[fn_line].strip())
                if m:
                    method_names.append(m.group(1))
            search_from = fn_line + 1

        if len(method_names) != 1 or method_names[0] != target_func_name:
            return text, False

        # 在 impl 头部的连续属性块中查找并删除 #[cfg(FALSE)]
        attr_block_start = impl_decl_line
        while attr_block_start > 0 and lines[attr_block_start - 1].strip().startswith('#['):
            attr_block_start -= 1

        cfg_line_idx = -1
        for i in range(attr_block_start, impl_decl_line):
            if lines[i].strip() == '#[cfg(FALSE)]':
                cfg_line_idx = i
                break
        if cfg_line_idx == -1:
            return text, False

        del lines[cfg_line_idx]
        return ''.join(lines), True

    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()
        
        # 检查原函数是否存在
        if old_func not in content:
            print(f"警告: 在文件 {file_path} 中未找到要替换的函数")
            return False, None

        # 从原函数代码中提取函数名（用于 marker 标识）
        func_name = _extract_function_name_from_code(old_func)

        # 记录替换位置（用于只删除"该函数签名头上"的 #[cfg(FALSE)]）
        replaced_start_idx = content.find(old_func)
        
        # 从 LLM 输出中提取核心函数内容（按目标函数名提取，避免前置 proof fn 被误当主函数）
        extracted_func = extract_function_from_llm_output(new_func, target_function_name=func_name)
        # 校验：LLM 输出必须包含目标函数，否则拒绝替换（避免误替换成其它函数）
        if func_name:
            extracted_name = _extract_function_name_from_code(extracted_func)
            if not extracted_name or extracted_name != func_name:
                print(f"警告: LLM 输出未包含目标函数 {func_name}，拒绝替换")
                return False, None
        
        # 获取原函数的基础缩进
        old_indent = get_base_indent(old_func)
        
        # 将提取的函数调整到与原函数相同的缩进级别
        aligned_func = normalize_indent(extracted_func, old_indent)
        
        # 替换函数内容
        new_content = content.replace(old_func, aligned_func, 1)

        # 如果被替换函数签名头上有 `#[cfg(FALSE)]`，只删除这一处
        if replaced_start_idx != -1:
            new_content, _ = _remove_cfg_false_immediately_above_signature(new_content, replaced_start_idx)
            # 若安全条件满足，再尝试删除“包裹该函数的 impl 头部”上的 #[cfg(FALSE)]
            new_content, _ = _remove_cfg_false_above_enclosing_impl_safe(
                new_content,
                replaced_start_idx,
                func_name,
            )
        
        # 删除该函数已有的辅助函数 marker 块（幂等：重复运行不会无限追加）
        if func_name:
            new_content = _remove_auxiliary_marker_block(new_content, func_name)

        # 提取并补齐 use 语句（避免 LLM 输出包含 use 却未写回）
        use_lines = extract_use_statements_from_llm_output(new_func)
        if use_lines:
            new_content = _ensure_use_statements_in_content(new_content, use_lines)
        
        # 提取辅助函数（impl 块外 / 顶层主函数之后的 spec/proof 函数）
        auxiliary_funcs = extract_auxiliary_functions_from_llm_output(new_func, target_function_name=func_name)
        
        # 如果有辅助函数，用 marker 块追加到文件末尾
        if auxiliary_funcs.strip() and func_name:
            # 确保文件末尾有换行
            if not new_content.endswith('\n'):
                new_content += '\n'
            # 添加带 marker 的 verus! 块
            new_content += '\n' + _create_auxiliary_marker_block(func_name, auxiliary_funcs)
        elif auxiliary_funcs.strip():
            # 没有函数名时，使用原有逻辑（不带 marker，向后兼容）
            if not new_content.endswith('\n'):
                new_content += '\n'
            new_content += f"\nverus! {{\n\n{auxiliary_funcs}\n\n}}\n"
        
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(new_content)
        
        return True, aligned_func
    except Exception as e:
        print(f"替换函数失败: {e}")
        return False, None
