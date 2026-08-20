import os
import re
import yaml
import json
import pickle
import copy
import tiktoken
import os.path as osp
from pathlib import Path
from typing import List, Dict, Optional, Any

# 加载一个文件内容
def load_content(rs_path):
    with open(rs_path, 'r', encoding='utf-8') as file:
        content = file.read()
    return content

# 保存文件内容
def save_content(content, save_path):
    with open(save_path, 'w', encoding='utf-8') as file:
            file.write(content)

# 加载pkl文件
def load_pkl(file_path):
    with open(file_path, "rb") as f:
        data = pickle.load(f)
    return data

# 加载json文件
def load_json(file_path):
    with open(file_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data

# 根据rs文件名称获取完整路径
def get_path_by_file_name(file_name, source_dir):
    bench_list = [
        'DAFNY2VERUS-COLLECTION',
        'HumanEval-Verus',
        'MBPP-verified',
        'VeriCoding',
        'VerusBench'
    ]
    
    for bench_name in bench_list:
        if bench_name in file_name:
            return osp.join(source_dir, bench_name, file_name)
    return None

# 遍历目录下的所有 rs 文件
def check_rs_files(directory):
    directory = Path(directory)
    rs_files = [f for f in directory.iterdir() if f.is_file() and f.suffix == '.rs']
    return rs_files

# 获取给定目录下的所有一级子目录
def get_subdirs(path: str):
    return [
        os.path.join(path, name)
        for name in os.listdir(path)
        if os.path.isdir(os.path.join(path, name))
    ]

# 获取给定目录下rs文件数量
def get_rs_files_num(directory):
    return len(check_rs_files(directory))

# 遍历目录下所有 .rs 文件（递归，包括子目录）
def check_all_rs_files(directory):
    directory = Path(directory)
    rs_files = list(directory.rglob('*.rs'))
    return rs_files

# 获取给定目录下rs文件数量（递归，包括子目录）
def get_all_rs_files_num(directory):
    return len(check_all_rs_files(directory))

# 根据路径名称获取文件名
def get_file_name_by_path(file_path):
    filename = os.path.basename(file_path)
    name_without_ext = os.path.splitext(filename)[0]
    return name_without_ext

# 运行态配置覆盖：由入口在单次运行内注入，避免模块各自重复加载导致配置分裂
_RUNTIME_CONFIG_OVERRIDE: Optional[Dict[str, Any]] = None


def set_runtime_config(config: Dict[str, Any]) -> None:
    """
    设置运行态配置覆盖（深拷贝存储，避免调用方后续修改污染全局）。
    """
    global _RUNTIME_CONFIG_OVERRIDE
    if not isinstance(config, dict):
        raise TypeError("runtime config must be a dict")
    _RUNTIME_CONFIG_OVERRIDE = copy.deepcopy(config)


def clear_runtime_config() -> None:
    """清空运行态配置覆盖。"""
    global _RUNTIME_CONFIG_OVERRIDE
    _RUNTIME_CONFIG_OVERRIDE = None


def has_runtime_config() -> bool:
    """是否已设置运行态配置覆盖。"""
    return isinstance(_RUNTIME_CONFIG_OVERRIDE, dict)


# 加载yml配置文件
def load_config(path="config.yaml", prefer_runtime_override: bool = True):
    if (
        prefer_runtime_override
        and path == "config.yaml"
        and _RUNTIME_CONFIG_OVERRIDE is not None
    ):
        return copy.deepcopy(_RUNTIME_CONFIG_OVERRIDE)

    env_path = os.environ.get("STARVERUS_CONFIG")
    if path == "config.yaml" and env_path:
        path = env_path

    with open(path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    return config

# 检测未完成的任务
def check_uncomplete_tasks(exp_bench_dir, model_name, n):
    all_tasks = get_subdirs(exp_bench_dir)
    
    uncomplete_tasks = []

    for task in all_tasks:
        task_path = osp.join(task, model_name)
        for index in range(n):
            result_path = osp.join(task_path, f'result_{index}.rs')
            if not osp.exists(result_path):
                uncomplete_tasks.append(task_path)
                break
    
    return uncomplete_tasks

# 计算给定文本的 token 数
def count_tokens(text: str) -> int:
    encoding = tiktoken.get_encoding("cl100k_base")
    return len(encoding.encode(text))

# 根据文件名，在zero-shot和few-shot中查找所有的生成结果
def get_all_generation_results(file_name, zero_shot_path, few_shot_path):
    def collect_results(base_path):
        res = []
        for root, dirs, files in os.walk(base_path):
            for d in dirs:
                if d == file_name:
                    exp_path = os.path.join(root, d)
                    for x in check_all_rs_files(exp_path):
                        x_str = str(x)
                        # 排除文件名为 raw.rs 的路径
                        if os.path.basename(x_str) != "raw.rs":
                            res.append(x_str)
        return res
    return collect_results(zero_shot_path) + collect_results(few_shot_path)

# 提取代码中的前置/后置/循环不变量/decrease语句
def extract_verus_spec_expression(code: str):
    specs = []

    # 提取 requires 块
    requires_match = re.search(r'requires\s*(.*?)\s*,\s*ensures', code, re.DOTALL)
    if requires_match:
        requires_block = requires_match.group(1)
        # 按逗号拆分并去掉空白
        specs.extend([line.strip() for line in requires_block.split(',') if line.strip()])

    # 提取 ensures 块
    ensures_match = re.search(r'ensures\s*(.*?)\s*,\s*\{', code, re.DOTALL)
    if ensures_match:
        ensures_block = ensures_match.group(1)
        specs.extend([line.strip() for line in ensures_block.split(',') if line.strip()])

    # 提取 while 循环的 invariant 块
    invariants = re.findall(r'invariant\s*(.*?)\s*,\s*decreases', code, re.DOTALL)
    for inv_block in invariants:
        specs.extend([line.strip() for line in inv_block.split(',') if line.strip()])

    # 提取 decreases 块
    decreases_matches = re.findall(r'decreases\s*(.*?),?\s*\{', code, re.DOTALL)
    for dec in decreases_matches:
        dec_line = dec.strip()
        if dec_line:
            specs.append(dec_line)

    return specs

# 提取verus代码中的requires/ensures/invariant/decreases表达式
# def extract_verus_spec_statements(file_path: str) -> List[Dict]:
#     spec_keywords = ['requires', 'ensures', 'invariant', 'decreases']
#     results = []

#     with open(file_path, 'r', encoding='utf-8') as f:
#         lines = f.readlines()

#     i = 0
#     while i < len(lines):
#         line = lines[i]
#         stripped = line.strip()

#         for keyword in spec_keywords:
#             # 单行形式：keyword 后直接跟表达式
#             single_line_match = re.match(rf'^{keyword}\s+(.*)', stripped)
#             if single_line_match:
#                 content = single_line_match.group(1).rstrip(',').rstrip('{').strip()
#                 if content:
#                     for expr in content.split(','):
#                         expr_clean = expr.strip()
#                         if expr_clean:
#                             results.append({
#                                 'type': keyword,
#                                 'content': expr_clean,
#                                 'line': i + 1
#                             })
#                 break

#             # 多行形式：keyword 单独一行
#             if stripped == keyword:
#                 start_line = i + 1
#                 content_lines = []
#                 base_indent = len(line) - len(line.lstrip()) + 4  # spec 子句通常比关键字多缩进 4
#                 j = i + 1
#                 while j < len(lines):
#                     next_line = lines[j]
#                     next_stripped = next_line.strip()
#                     # 停止条件：
#                     # 1. 空行
#                     # 2. 闭括号
#                     # 3. 新的 spec 关键字
#                     # 4. 缩进不够（认为是代码行）
#                     if (not next_stripped
#                         or next_stripped.startswith('}')
#                         or any(next_stripped.startswith(k) for k in spec_keywords)
#                         or (len(next_line) - len(next_line.lstrip()) < base_indent)):
#                         break
#                     # 去掉尾部逗号和大括号
#                     cleaned = next_stripped.rstrip(',').rstrip('{').strip()
#                     if cleaned:
#                         content_lines.append(cleaned)
#                     j += 1

#                 # 拆分每条子表达式
#                 for line_content in content_lines:
#                     for expr in line_content.split(','):
#                         expr_clean = expr.strip()
#                         if expr_clean:
#                             results.append({
#                                 'type': keyword,
#                                 'content': expr_clean,
#                                 'line': start_line
#                             })

#                 i = j - 1
#                 break

#         i += 1

#     return results

import re
from typing import List, Dict

def split_top_level_comma(expr: str) -> List[str]:
    parts = []
    buf = ''
    paren_level = 0
    for c in expr:
        if c == '(':
            paren_level += 1
            buf += c
        elif c == ')':
            paren_level -= 1
            buf += c
        elif c == ',' and paren_level == 0:
            if buf.strip():
                parts.append(buf.strip())
            buf = ''
        else:
            buf += c
    if buf.strip():
        parts.append(buf.strip())
    return parts

def extract_verus_spec_statements(file_path: str) -> List[Dict]:
    spec_keywords = ['requires', 'ensures', 'invariant', 'decreases']
    results = []

    with open(file_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        for keyword in spec_keywords:
            # 单行形式
            single_line_match = re.match(rf'^{keyword}\s+(.*)', stripped)
            if single_line_match:
                content = single_line_match.group(1).rstrip(',').rstrip('{').strip()
                if content:
                    for expr in split_top_level_comma(content):
                        results.append({
                            'type': keyword,
                            'content': expr,
                            'line': i + 1  # 单行形式的行号就是当前行
                        })
                break

            # 多行形式
            if stripped == keyword:
                # j_start 用于记录内容行在源文件中的起始索引
                j_start = i + 1
                content_lines = []
                base_indent = len(line) - len(line.lstrip()) + 4  # spec 子句通常缩进多 4 空格
                j = j_start
                while j < len(lines):
                    next_line = lines[j]
                    next_stripped = next_line.strip()
                    # 停止条件：
                    # 1. 空行
                    # 2. 闭括号
                    # 3. 新的 spec 关键字
                    # 4. 缩进不够（认为是代码行）
                    if (not next_stripped
                        or next_stripped.startswith('}')
                        or any(next_stripped.startswith(k) for k in spec_keywords)
                        or (len(next_line) - len(next_line.lstrip()) < base_indent)):
                        break
                    # 去掉尾部逗号/大括号
                    cleaned = next_stripped.rstrip(',').rstrip('{').strip()
                    if cleaned:
                        content_lines.append((cleaned, j))  # 保存原始行号
                    j += 1

                # 逐行拆分顶层逗号，保留每条子表达式
                for line_content, line_idx in content_lines:
                    for expr in split_top_level_comma(line_content):
                        results.append({
                            'type': keyword,
                            'content': expr,
                            'line': line_idx + 1  # 行号从0开始，加1
                        })

                i = j - 1  # 跳过已处理的多行
                break

        i += 1

    return results
