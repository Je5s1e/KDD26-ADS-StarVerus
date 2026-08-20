"""
Verus 单文件执行与解析工具 (verus_single_file)

提供对单个 .rs 文件的 verus 执行和结果解析功能：
- run_code: 执行 verus 命令
- auto_run_code: 自动检测是否有 main 函数
- parse_verus_output: 解析验证结果
- is_verus_compilable: 检查是否可编译
- is_verus_verified: 检查是否完全验证通过
- extract_verus_errors: 提取错误类型统计

注意：此模块用于单文件执行，项目级执行请使用 core.eval.verus_runner

原文件名: verus_util.py
"""

import os
import re
import sys
import subprocess
from collections import Counter
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.runtime_config import get_section


def _get_verus_runtime_cfg():
    verus_cfg = get_section("verus", {}) or {}
    return (
        verus_cfg.get("verus_path", "verus"),
        int(verus_cfg.get("timeout_duration", 120)),
    )

# 对 rs 文件执行 verus 指令
def run_code(file_path, with_main=True):
    verus_path, timeout_duration = _get_verus_runtime_cfg()
    try:
        if with_main:
            result = subprocess.run(
                [verus_path, file_path, '--multiple-errors', '100', '--triggers-mode', 'silent'],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout_duration
            )
        else:
            result = subprocess.run(
                [verus_path, file_path, '--multiple-errors', '100', '--triggers-mode', 'silent', '--crate-type', 'lib'],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout_duration
            )
        return result.stdout.decode('utf-8'), result.stderr.decode('utf-8')
    except subprocess.TimeoutExpired:
        return "", "Process timed out after {} seconds".format(timeout_duration)

def auto_run_code(file_path):
    with open(file_path, 'r', encoding='utf-8') as file:
        content = file.read()

    if 'fn main' in content:
        return run_code(file_path, True)
    else:
        return run_code(file_path, False)

# 解析 verus 的输出信息：成功验证数量和错误数量
def parse_verus_output(file_path, auto_check=False):
    if auto_check:
        stdout, e = auto_run_code(file_path)
    else:
        stdout, e = run_code(file_path)

    verified_match = re.findall(r'(\d+)\s+verified', stdout, re.IGNORECASE)
    errors_match = re.findall(r'(\d+)\s+errors?', stdout, re.IGNORECASE)

    verified_count = sum(int(x) for x in verified_match) if verified_match else -1
    errors_count = sum(int(x) for x in errors_match) if errors_match else -1
    return verified_count, errors_count

# 判断 rs 是否能通过编译
def is_verus_compilable(file_path, auto_check=False):
    verified_count, errors_count = parse_verus_output(file_path, auto_check)
    return not (verified_count == -1 and errors_count == -1)

# 判断 rs 是否能通过验证
def is_verus_verified(file_path, auto_check=False):
    verified_count, errors_count = parse_verus_output(file_path, auto_check)
    return (verified_count > 0 and errors_count == 0)

# 检测 verus 报错类型
def extract_verus_errors(file_path):
    o, e = run_code(file_path)

    # 匹配以 error 开头的行，但排除 "error: aborting due" 开头的行
    pattern = re.compile(r"^error(?!: aborting due).*", re.MULTILINE)
    matches = pattern.findall(e)
    error_counts = Counter(m.strip() for m in matches)
    
    return dict(error_counts)
