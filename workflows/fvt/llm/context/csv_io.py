import csv
import os
from typing import Any, Dict, List, Optional, Set

from llm.context.code_sanitize import strip_cfg_false
from llm.context.dot_call_graph import (
    function_sort_fallback_key,
    sort_functions_by_dot_order,
)


def _unique_preserve(items: List[str]) -> List[str]:
    seen = set()
    results = []
    for item in items:
        if not item:
            continue
        if item in seen:
            continue
        seen.add(item)
        results.append(item)
    return results


def find_target_files(csv_path: str, target_key: str) -> List[str]:
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    files: List[str] = []
    if target_key == "tracked_struct":
        for row in rows:
            item_type = row.get("item_type", "").strip()
            function_struct = row.get("function_struct", "")
            if item_type == "struct" and "tracked struct" in function_struct:
                files.append(row.get("filename", "").strip())
    elif target_key == "struct":
        for row in rows:
            item_type = row.get("item_type", "").strip()
            function_struct = row.get("function_struct", "")
            if item_type == "struct" and "struct" in function_struct:
                files.append(row.get("filename", "").strip())

    return _unique_preserve(files)


def find_target_file(csv_path: str, target_key: str) -> Optional[str]:
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    if target_key == "tracked_struct":
        for row in rows:
            item_type = row.get("item_type", "").strip()
            function_struct = row.get("function_struct", "")
            if item_type == "struct" and "tracked struct" in function_struct:
                return row.get("filename", "").strip()
    elif target_key == "struct":
        for row in rows:
            item_type = row.get("item_type", "").strip()
            function_struct = row.get("function_struct", "")
            if item_type == "struct" and "struct" in function_struct:
                return row.get("filename", "").strip()
    return None


def get_functions_to_specify(
    csv_path: str,
    dot_path: Optional[str] = None,
    function_order_mode: str = "dot_then_csv",
) -> List[Dict[str, Any]]:
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    functions = []
    for row in rows:
        weight_str = row.get("weight", "0").strip()
        try:
            weight = int(weight_str)
        except ValueError:
            continue
        if weight < 1:
            continue

        item_type = row.get("item_type", "").strip()
        if item_type != "function":
            continue

        function_struct = strip_cfg_false(row.get("function_struct", ""))
        functions.append(
            {
                "filename": row.get("filename", "").strip(),
                "function_name": row.get("function_name", "").strip(),
                "function_struct": function_struct,
                "start_line": int(row.get("start_line", 0)),
                "end_line": int(row.get("end_line", 0)),
                "weight": weight,
                "implementation_name": row.get("implementation_name", "").strip(),
                "item_type": item_type,
            }
        )

    mode = (function_order_mode or "dot_then_csv").strip().lower()
    if mode not in {"dot_then_csv", "csv_only"}:
        print(f"未知 function_order_mode={function_order_mode}，回退 dot_then_csv")
        mode = "dot_then_csv"

    if mode == "dot_then_csv":
        if dot_path is None:
            dot_path = os.path.join(
                os.path.dirname(csv_path),
                "call_graph_output",
                "call_graph_filtered.dot",
            )
        if dot_path and os.path.exists(dot_path):
            try:
                return sort_functions_by_dot_order(functions, dot_path)
            except Exception as e:
                print(f"DOT 排序失败，回退 CSV 排序: {e}")

    functions.sort(key=function_sort_fallback_key)
    return functions


def read_called_function_set(
    csv_path: str, target_filename: str, target_func_name: str
) -> Set[str]:
    called_set: Set[str] = set()
    try:
        with open(csv_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if (
                    row.get("filename", "").strip() == target_filename
                    and row.get("function_name", "").strip() == target_func_name
                ):
                    raw_called = (row.get("called_function_name") or "").strip()
                    if not raw_called:
                        raw_called = (row.get("invoked_functions") or "").strip()
                    called_set = {
                        name.strip()
                        for name in raw_called.split(",")
                        if name and name.strip()
                    }
                    called_set.discard(target_func_name)
                    called_set -= {"vec", "assert", "assume"}
                    break
    except Exception as e:
        print(f"读取 CSV {csv_path} 失败: {e}")
    return called_set

