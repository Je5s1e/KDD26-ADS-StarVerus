"""
Common context extraction helpers.
"""

from typing import Optional

from llm.context.context_builder import get_context_files_with_filter, get_context_files


def build_general_context(
    project_dir: str,
    csv_path: Optional[str],
    filename: Optional[str],
    func_name: Optional[str],
) -> str:
    """
    Build general context using the existing context_builder utilities.
    """
    if not project_dir:
        return ""
    if csv_path and filename and func_name:
        return get_context_files_with_filter(project_dir, csv_path, filename, func_name)
    if filename:
        return get_context_files(project_dir, filename)
    return ""
