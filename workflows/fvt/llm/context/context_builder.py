"""
上下文构建兼容门面。

核心实现已拆分到:
- llm/context/csv_io.py
- llm/context/dot_call_graph.py
- llm/context/function_trim.py
- llm/context/code_sanitize.py
- llm/context/path_norm.py
- llm/context/context_assembler.py
"""

from typing import Any, Dict, List, Optional, Set

from llm.context.context_assembler import (
    get_context_files,
    get_context_files_with_filter,
)
from llm.context.csv_io import (
    find_target_file,
    find_target_files,
    get_functions_to_specify,
    read_called_function_set,
)

__all__ = [
    "find_target_file",
    "find_target_files",
    "get_context_files",
    "get_context_files_with_filter",
    "get_functions_to_specify",
    "read_called_function_set",
]


# 保留类型注解引用，避免旧调用方静态分析告警。
_TypeHintsOnly = (Any, Dict, List, Optional, Set)

