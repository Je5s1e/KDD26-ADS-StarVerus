"""
代码范围定位工具

用于在"当前项目目录的源码文件"中动态定位某段函数代码的起止行号（1-based）。
主要服务于 repair 阶段：将 Verus 的文件级行号映射到函数内相对行号，并做错误过滤。
"""

from __future__ import annotations

import os.path as osp
import re
from typing import Optional, Tuple


def _normalize_whitespace(text: str) -> str:
    """
    轻量归一化：去除行尾空白、统一换行符、合并连续空格。
    用于弱匹配 func_code。
    """
    # 统一换行符
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # 去除行尾空白
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    # 合并连续空格（但保留换行）
    text = re.sub(r"[ \t]+", " ", text)
    return text


def _find_function_body_brace(content: str, after_pos: int) -> Optional[int]:
    """
    从 after_pos 开始，找到 Verus 函数的**函数体开括号** `{` 的位置。
    
    Verus 函数结构：
        fn name(...) -> ...
            requires
                forall|...| ... ==> { ... },
                ...
            ensures
                ...
        {
            // 函数体
        }
    
    策略：
    1. 跳过 requires/ensures 规范块中的 `{ }`（它们通常出现在 `==> {` 之后）
    2. 函数体的 `{` 通常是"行首"或紧跟 `)` / 返回类型之后
    3. 用括号深度追踪跳过规范块内的嵌套 `{}`
    """
    i = after_pos
    length = len(content)
    
    # 追踪我们是否在 requires/ensures 规范区域内
    # 规范区域内的 `{` 需要配对跳过
    spec_brace_depth = 0
    
    while i < length:
        c = content[i]
        
        if c == "{":
            if spec_brace_depth > 0:
                # 在规范块内部，增加深度
                spec_brace_depth += 1
            else:
                # 检查这个 `{` 是否是规范块内的（前面有 `==>`）
                # 往回找本行内容
                line_start = content.rfind("\n", 0, i) + 1
                line_before_brace = content[line_start:i]
                
                # 如果本行包含 `==>` 或 `by`（Verus proof block trigger），
                # 说明这是规范/证明表达式内的块，不是函数体
                if "==>" in line_before_brace or re.search(r"\bby\s*$", line_before_brace.strip()):
                    spec_brace_depth = 1
                else:
                    # 额外检查：如果这个 `{` 前面是 `implies` 或控制流关键字，也是规范块/表达式块
                    # 注意：函数体开始的 `{` 前面不应该有这些控制流关键字
                    if re.search(r"\b(implies|if|match|while|for|loop)\b", line_before_brace):
                        spec_brace_depth = 1
                    else:
                        # 这应该是函数体的 `{`
                        return i
        elif c == "}":
            if spec_brace_depth > 0:
                spec_brace_depth -= 1
        
        i += 1
    
    return None


def _is_bodyless_declaration(content: str, match_end: int) -> bool:
    """
    判断一个 fn 匹配是否是无体方法声明（以 `;` 结尾，没有 `{` 函数体）。
    从 match_end 开始扫描，跳过参数列表和返回类型，看第一个终结符是 `;` 还是 `{`。
    需要同时追踪 () 和 [] 的深度，因为 Rust 数组类型如 `[u8; 8]` 内含 `;`。
    """
    paren_depth = 0
    bracket_depth = 0
    i = match_end
    length = len(content)
    while i < length:
        c = content[i]
        if c == '(':
            paren_depth += 1
        elif c == ')':
            paren_depth -= 1
        elif c == '[':
            bracket_depth += 1
        elif c == ']':
            bracket_depth -= 1
        elif paren_depth == 0 and bracket_depth == 0:
            if c == ';':
                return True
            if c == '{':
                return False
            if c == '\n':
                rest = content[i + 1:].lstrip()
                if rest and rest[0] == 'f' and re.match(r'fn\b', rest):
                    return True
        i += 1
    return True


def _resolve_fn_match(content: str, m: re.Match) -> Tuple[Optional[int], Optional[int]]:
    """
    给定一个 fn 正则匹配，计算其 (start_line, end_line)。
    对无体方法返回 (start_line, start_line)。
    """
    start_line = content[:m.start()].count("\n") + 1

    if _is_bodyless_declaration(content, m.end()):
        return start_line, start_line

    brace_start = _find_function_body_brace(content, m.end())
    if brace_start is None:
        return start_line, None

    depth = 0
    end_idx = None
    for i in range(brace_start, len(content)):
        c = content[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                end_idx = i
                break

    if end_idx is None:
        return start_line, None

    end_line = content[:end_idx].count("\n") + 1
    return start_line, end_line


def compute_function_range_in_project(
    project_dir: str,
    filename: str,
    func_code: str,
    func_name: Optional[str] = None,
    hint_start_line: Optional[int] = None,
) -> Tuple[Optional[int], Optional[int]]:
    """
    基于"当前项目目录中的源码文件内容"，动态定位某个函数的起止行号（1-based）。

    说明：
    - Verus 报错行号是文件级的、与被评估的临时项目源码一致；而 CSV 里的 start/end 会在插入/替换后漂移。
    - 优先用 func_code 做精确定位（因为该轮评估里我们就是把它写入文件的）；
      失败则退化为按 fn 名定位起点、再用大括号配对估算终点。

    hint_start_line:
        CSV 中记录的原始 start_line（1-based），用于同名函数消歧。
        当文件中存在多个同名 fn 时，选择行号最接近 hint 的那个。
    """
    if not project_dir or not filename:
        return None, None

    file_path = osp.join(project_dir, filename)
    if not osp.exists(file_path):
        return None, None

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception:
        return None, None

    # 1) 优先精确匹配：直接找函数代码片段在文件中的位置
    if func_code:
        idx = content.find(func_code)
        if idx != -1:
            start_line = content[:idx].count("\n") + 1
            end_line = start_line + func_code.count("\n")
            return start_line, end_line
        
        # 1.5) 弱匹配：归一化空白后再尝试
        normalized_content = _normalize_whitespace(content)
        normalized_func_code = _normalize_whitespace(func_code)
        if normalized_func_code:
            idx = normalized_content.find(normalized_func_code)
            if idx != -1:
                start_line = normalized_content[:idx].count("\n") + 1
                end_line = start_line + normalized_func_code.count("\n")
                return start_line, end_line

    # 2) 退化：按函数名定位起点，再用大括号配对估算终点
    if func_name:
        base_vis = r'(?:pub(?:\([^)]*\))?\s+)?'
        modifiers = r'(?:(?:async|const|unsafe|extern|open|closed|broadcast|exec|proof|spec)\s+)*'
        pattern = rf"(?m)^\s*{base_vis}{modifiers}fn\s+{re.escape(func_name)}\b"

        matches = list(re.finditer(pattern, content))
        if not matches:
            return None, None

        if len(matches) == 1:
            return _resolve_fn_match(content, matches[0])

        # 多个同名函数：用 hint_start_line 消歧
        candidates = []
        for m in matches:
            sl, el = _resolve_fn_match(content, m)
            candidates.append((m, sl, el))

        if hint_start_line is not None and hint_start_line > 0:
            best = min(candidates, key=lambda t: abs((t[1] or 0) - hint_start_line))
            return best[1], best[2]

        # 无 hint：优先选有函数体的匹配（跳过 trait 无体声明）
        with_body = [c for c in candidates if c[2] is not None and c[2] != c[1]]
        if with_body:
            return with_body[0][1], with_body[0][2]

        return candidates[0][1], candidates[0][2]

    return None, None
