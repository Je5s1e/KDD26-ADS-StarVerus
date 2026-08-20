import hashlib
import re


def safe_fs_name(name: str, max_len: int = 80) -> str:
    """将任意字符串转换为相对安全的文件/目录名片段。"""
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._-")
    if not s:
        s = "item"
    return s[:max_len]


def build_function_artifact_tag(
    *,
    func_name: str,
    filename: str,
    start_line: int = 0,
    end_line: int = 0,
    max_len: int = 140,
) -> str:
    """
    构造临时目录用的短标识：``func_<函数名>__<8位hex>``。

    - 人眼可读：固定前缀 ``func_`` + 函数名片段
    - 稳定唯一：hash 仍摄入 ``filename``、``start_line``、``end_line``，
      同名不同文件的函数不会碰撞。

    ``max_len`` 仅约束函数名片段长度（总路径仍较短）。
    """
    try:
        sl = int(start_line or 0)
    except (TypeError, ValueError):
        sl = 0
    try:
        el = int(end_line or 0)
    except (TypeError, ValueError):
        el = 0

    fn = str(func_name or "").strip() or "unknown"
    path = str(filename or "").replace("\\", "/")
    location_raw = f"{fn}\0{path}:{sl}:{el}"
    digest = hashlib.sha1(location_raw.encode("utf-8")).hexdigest()[:8]

    # 为目录名留出 ``func_`` 与 ``__{digest}``，其余给函数名
    prefix = "func_"
    suffix = f"__{digest}"
    name_budget = max(8, int(max_len) - len(prefix) - len(suffix))
    func_hint = safe_fs_name(fn, max_len=name_budget)
    return f"{prefix}{func_hint}{suffix}"


def should_apply_strip_proof(strip_proof_enabled: bool, is_verified: bool) -> bool:
    """判断是否触发 StripProof（仅看是否启用与是否已验证）。"""
    return strip_proof_enabled and (not is_verified)


def should_apply_param_invocation_fix(param_fix_enabled: bool) -> bool:
    """判断是否触发参数顺序标准化预处理。"""
    return param_fix_enabled
