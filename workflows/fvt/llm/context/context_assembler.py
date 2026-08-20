import os
from typing import List, Optional, Set, Tuple

from utils.csv_util import extract_functions, normalize_impl_name

from llm.context.code_sanitize import (
    compress_blank_lines,
    strip_cfg_false_and_doc_comments,
    strip_empty_impl_blocks,
    strip_empty_verus_blocks,
)
from llm.context.dot_call_graph import (
    collect_transitive_callees,
    parse_call_graph_dot,
    select_target_keys,
)
from llm.context.function_trim import (
    build_caller_snippet_function,
    build_signature_only,
    resolve_impl_name_from_source,
)
from llm.context.path_norm import normalize_rel_module_path


def get_context_files(project_path: str, exclude_file: str) -> str:
    src_dir = os.path.join(project_path, "src")
    if not os.path.exists(src_dir):
        return ""

    if exclude_file.startswith("src/") or exclude_file.startswith("src\\"):
        exclude_relative = exclude_file[4:]
    else:
        exclude_relative = exclude_file

    context_parts = []
    for root, _, files in os.walk(src_dir):
        rel_root = os.path.relpath(root, src_dir)
        for filename in sorted(files):
            if not filename.endswith(".rs"):
                continue
            if rel_root == ".":
                rel_path = filename
            else:
                rel_path = os.path.join(rel_root, filename)
            if rel_path == exclude_relative:
                continue
            if filename == "lib.rs":
                continue

            file_path = os.path.join(root, filename)
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    content = f.read()
                content = strip_empty_impl_blocks(content)
                content = strip_empty_verus_blocks(content)
                context_parts.append(f"// File: src/{rel_path}\n{content}")
            except Exception as e:
                print(f"读取文件 {file_path} 失败: {e}")

    return "\n\n".join(context_parts)


def get_context_files_with_filter(
    project_path: str,
    csv_path: Optional[str],
    target_filename: str,
    target_func_name: str,
    target_start_line: Optional[int] = None,
    dot_path: Optional[str] = None,
) -> str:
    src_dir = os.path.join(project_path, "src")
    if not os.path.exists(src_dir):
        return ""
    target_rel = target_filename[4:] if target_filename.startswith("src/") else target_filename

    callee_keys: Set[Tuple[str, str, str]] = set()
    caller_keys: Set[Tuple[str, str, str]] = set()
    target_keys: Set[Tuple[str, str, str]] = set()
    used_dot = False
    callsite_window = 3

    if dot_path is None:
        dot_path = os.path.join(project_path, "call_graph_output", "call_graph_filtered.dot")
    target_impl_name = ""
    if dot_path and os.path.exists(dot_path):
        adjacency, reverse = parse_call_graph_dot(dot_path)
        all_keys = set(adjacency.keys()) | set(reverse.keys())
        module_path = normalize_rel_module_path(target_rel)
        target_file_path = os.path.join(project_path, target_filename)
        impl_name = resolve_impl_name_from_source(
            target_file_path, target_func_name, target_start_line
        )
        target_impl_name = normalize_impl_name(impl_name or "")
        target_keys = select_target_keys(all_keys, module_path, target_func_name, impl_name)
        if target_keys:
            used_dot = True
            callee_keys = collect_transitive_callees(adjacency, target_keys)
            for key in target_keys:
                caller_keys.update(reverse.get(key, set()))
            caller_keys -= target_keys

    context_parts = []
    for root, _, files in os.walk(src_dir):
        rel_root = os.path.relpath(root, src_dir)
        for filename in sorted(files):
            if not filename.endswith(".rs"):
                continue
            if filename == "lib.rs":
                continue
            if rel_root == ".":
                rel_path = filename
            else:
                rel_path = os.path.join(rel_root, filename)

            file_path = os.path.join(root, filename)
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    content = f.read()
            except Exception as e:
                print(f"读取文件 {file_path} 失败: {e}")
                continue

            functions = extract_functions(content, file_path)
            edits: List[Tuple[int, int, str]] = []
            for fn in functions:
                fn_name = fn.get("function_name", "")
                if not fn_name:
                    continue
                start_idx = fn.get("start_index")
                end_idx = fn.get("end_index")
                if start_idx is None or end_idx is None:
                    continue

                replacement = ""
                if used_dot:
                    module_path = normalize_rel_module_path(rel_path)
                    impl_name = normalize_impl_name(fn.get("implementation_name", "") or "")
                    key = (module_path, impl_name, fn_name)
                    is_target_fn = (
                        rel_path == target_rel
                        and fn_name == target_func_name
                        and (not target_impl_name or impl_name == target_impl_name)
                    )
                    if is_target_fn or key in target_keys:
                        continue
                    if key in caller_keys:
                        replacement = build_caller_snippet_function(
                            fn.get("function_struct", ""),
                            target_func_name,
                            callsite_window,
                        )
                    elif key in callee_keys:
                        replacement = build_signature_only(fn.get("function_struct", ""))
                    else:
                        replacement = ""
                    edits.append((start_idx, end_idx, replacement))

            if edits:
                edits.sort(key=lambda x: x[0], reverse=True)
                for start_idx, end_idx, replacement in edits:
                    content = content[:start_idx] + replacement + content[end_idx:]

            content = strip_cfg_false_and_doc_comments(content)
            content = strip_empty_impl_blocks(content)
            content = strip_empty_verus_blocks(content)
            content = compress_blank_lines(content)

            context_parts.append(f"// File: src/{rel_path}\n{content}")

    return "\n\n".join(context_parts)

