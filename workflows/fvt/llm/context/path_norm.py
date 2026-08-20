def normalize_rel_module_path(rel_path: str) -> str:
    """
    将相对路径规范化为 DOT 节点使用的 module_path 格式。
    """
    if rel_path.endswith(".rs"):
        rel_path = rel_path[:-3]
    return rel_path.replace("\\", "/")


def csv_filename_to_module_path(filename: str) -> str:
    """
    将 CSV 中的 filename 规范化为 DOT 模块路径（去掉 src/ 前缀与 .rs）。
    """
    rel = filename.strip().replace("\\", "/")
    if rel.startswith("src/"):
        rel = rel[4:]
    return normalize_rel_module_path(rel)

