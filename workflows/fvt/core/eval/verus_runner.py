"""
Verus 执行器模块

提供 Verus 命令执行和结果解析功能。
"""

import os
import re
import subprocess
from typing import Dict, Tuple, Optional

from utils.runtime_config import get_section


def _filter_warning_blocks(text: str) -> str:
    if not text or not text.strip():
        return ""
    lines = text.splitlines()
    keep_lines = []
    skipping = False
    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith("warning:"):
            skipping = True
            continue
        if skipping:
            if stripped == "":
                skipping = False
            continue
        keep_lines.append(line)
    return "\n".join(keep_lines).strip()


def _strip_assume_spec_suggestion(text: str) -> str:
    if not text or not text.strip():
        return ""
    lines = text.splitlines()
    keep_lines = []
    skip_next = False
    for line in lines:
        if "The following declaration may resolve this error" in line:
            skip_next = True
            continue
        if skip_next:
            if "assume_specification" in line:
                skip_next = False
                continue
            skip_next = False
        if "assume_specification" in line:
            # Verus 常在**同一行** primary `error:` 诊断里嵌入 `assume_specification` 说明。
            # 整行丢弃会使 parse_verus_errors 主正则匹配失败，只剩 `-->` 兜底且 message 为空。
            stripped_ln = line.lstrip()
            if stripped_ln.startswith("error:") or stripped_ln.startswith("error["):
                keep_lines.append(line)
            continue
        keep_lines.append(line)
    return "\n".join(keep_lines).strip()

def _get_verus_runtime_cfg() -> Tuple[str, int]:
    """
    动态读取运行态 verus 配置，避免 import 时固化配置。
    """
    verus_cfg = get_section("verus", {}) or {}
    verus_path = verus_cfg.get('verus_path', 'verus')
    timeout_duration = int(verus_cfg.get('timeout_duration', 120))
    return verus_path, timeout_duration


def run_project_verus(project_path: str) -> Tuple[str, str]:
    """
    对项目执行 verus xxx/src/lib.rs --crate-type=lib 命令
    
    Args:
        project_path: 项目目录路径
    
    Returns:
        (stdout, stderr) 元组
    """
    verus_path, timeout_duration = _get_verus_runtime_cfg()
    project_path = os.path.abspath(os.path.expanduser(project_path))
    lib_path = os.path.join(project_path, 'src', 'lib.rs')
    
    if not os.path.exists(lib_path):
        return "", f"Error: lib.rs not found at {lib_path}"
    
    try:
        result = subprocess.run(
            [verus_path, lib_path, '--crate-type', 'lib', '--multiple-errors', '100', '--triggers-mode', 'silent'],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_duration
        )
        return result.stdout.decode('utf-8'), result.stderr.decode('utf-8')
    except subprocess.TimeoutExpired:
        return "", f"Process timed out after {timeout_duration} seconds"
    except Exception as e:
        return "", f"Error running verus: {str(e)}"


def parse_verus_result(stdout: str, stderr: str) -> Dict:
    """
    解析 verus 输出结果
    
    Args:
        stdout: verus 标准输出
        stderr: verus 标准错误输出
    
    Returns:
        包含验证结果的字典：
        - verified_count: 验证通过的数量
        - errors_count: 错误数量
        - is_compilable: 是否可编译
        - is_verified: 是否完全验证通过
        - stdout: 原始标准输出
        - stderr: 原始标准错误输出
    """
    verified_match = re.findall(r'(\d+)\s+verified', stdout, re.IGNORECASE)
    errors_match = re.findall(r'(\d+)\s+errors?', stdout, re.IGNORECASE)
    
    verified_count = sum(int(x) for x in verified_match) if verified_match else -1
    errors_count = sum(int(x) for x in errors_match) if errors_match else -1
    
    # 判断是否可编译（有输出结果）
    is_compilable = not (verified_count == -1 and errors_count == -1)
    
    # 判断是否完全验证通过
    is_verified = (verified_count > 0 and errors_count == 0)
    
    return {
        'verified_count': verified_count,
        'errors_count': errors_count,
        'is_compilable': is_compilable,
        'is_verified': is_verified,
        'stdout': stdout,
        'stderr': stderr
    }


def evaluate_project(project_path: str) -> Dict:
    """
    评估单个项目
    
    Args:
        project_path: 项目目录路径
    
    Returns:
        评估结果字典，包含 project_path 和验证结果
    """
    project_path = os.path.abspath(os.path.expanduser(project_path))
    verus_cfg = get_section('verus', {}) or {}
    use_xtask = verus_cfg.get('use_xtask', False)
    suppress_verus_warnings = verus_cfg.get('suppress_verus_warnings', False)
    if use_xtask:
        from core.eval.xtask_runner import run_project_verus_xtask
        rustc_flags = ["-Awarnings"]
        stdout, stderr = run_project_verus_xtask(
            project_path,
            rustc_flags=rustc_flags,
        )
    else:
        stdout, stderr = run_project_verus(project_path)
    stdout = _strip_assume_spec_suggestion(stdout)
    stderr = _strip_assume_spec_suggestion(stderr)
    if suppress_verus_warnings:
        stdout = _filter_warning_blocks(stdout)
        stderr = _filter_warning_blocks(stderr)
    result = parse_verus_result(stdout, stderr)
    result['project_path'] = project_path
    result['project_name'] = os.path.basename(project_path)
    return result
