#!/usr/bin/env python3
"""
脚本功能：为 X_code 中的 fvt 项目的所有 exec function 添加 #[cfg(FALSE)] 属性（用于让该函数不参与编译）

使用方法：
    python add_cfg_false_annotation.py <project_name>
    
示例：
    python process/add_cfg_false_annotation.py fvt1-mem-region-init
"""

import csv
import os
import sys
from pathlib import Path


def read_csv_functions(csv_path):
    """
    读取 CSV 文件，获取所有 function 类型的项
    
    返回：列表，每个元素为 (filename, start_line, function_name)
    """
    functions = []
    
    with open(csv_path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            # 只处理 function 类型的项（排除 struct）
            if row['item_type'] == 'function':
                filename = row['filename']
                start_line = int(row['start_line'])
                function_name = row['function_name']
                implementation_name = row['implementation_name']
                
                functions.append({
                    'filename': filename,
                    'start_line': start_line,
                    'function_name': function_name,
                    'implementation_name': implementation_name
                })
    
    return functions


def get_indent_level(line):
    """获取行的缩进级别（空格数）"""
    return len(line) - len(line.lstrip())


def should_skip_cfg(function_name: str, implementation_name: str) -> bool:
    """满足特殊条件时不添加 #[cfg(FALSE)]"""
    if not function_name or not implementation_name:
        return False
    impl_lower = implementation_name.lower()
    func_lower = function_name.lower()
    return func_lower in impl_lower and "for" in impl_lower


def add_annotations_to_file(file_path, functions_in_file, logger=None):
    """
    为指定文件的函数添加 #[cfg(FALSE)] 属性
    
    参数：
        file_path: Rust 源代码文件路径
        functions_in_file: 该文件中需要添加属性的函数列表
        logger: 可选的日志记录器
    """
    def log_info(msg):
        if logger:
            logger.info(msg)
        else:
            print(msg)

    def log_debug(msg):
        if logger:
            logger.debug(msg)
        else:
            print(msg)

    # 读取文件内容
    with open(file_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    
    # 按行号从大到小排序，这样从后往前插入不会影响前面的行号
    functions_in_file.sort(key=lambda x: x['start_line'], reverse=True)
    
    # 记录已经添加过注解的行（避免重复添加）
    annotated_lines = set()
    
    for func in functions_in_file:
        start_line = func['start_line']
        function_name = func['function_name']
        implementation_name = func.get('implementation_name', '')

        if should_skip_cfg(function_name, implementation_name):
            log_debug(
                f"  跳过 {function_name}（第 {start_line} 行）："
                f"implementation_name 包含 function_name 且含 'for'"
            )
            continue
        
        # CSV 中的行号是从 1 开始的，转换为 Python 的索引（从 0 开始）
        line_idx = start_line - 1
        
        # 检查是否已经存在 #[cfg(FALSE)] 注解
        # 向上查找，看看是否已经有这个注解
        already_has_annotation = False
        check_idx = line_idx - 1
        while check_idx >= 0:
            check_line = lines[check_idx].strip()
            if check_line == '#[cfg(FALSE)]':
                already_has_annotation = True
                break
            # 如果遇到其他内容（不是空行或注释），停止查找
            if check_line and not check_line.startswith('//') and not check_line.startswith('#['):
                break
            check_idx -= 1
        
        if already_has_annotation:
            # 逐函数输出很冗长：默认记为 debug
            log_debug(f"  跳过 {function_name}（第 {start_line} 行）：已存在注解")
            continue
        
        # 获取函数定义行的缩进
        indent = get_indent_level(lines[line_idx])
        
        # 创建注解行（使用相同的缩进）
        annotation = ' ' * indent + '#[cfg(FALSE)]\n'
        
        # 在函数定义前插入注解
        lines.insert(line_idx, annotation)
        annotated_lines.add(start_line)
        # 逐函数输出很冗长：默认记为 debug
        log_debug(f"  ✓ 添加注解到 {function_name}（第 {start_line} 行）")
    
    # 写回文件
    with open(file_path, 'w', encoding='utf-8') as f:
        f.writelines(lines)
    
    return len(annotated_lines)


def add_cfg_false_to_project(project_dir: str, csv_path: str = None, logger=None) -> int:
    """
    为项目目录中的所有 exec function 添加 #[cfg(FALSE)] 属性。
    
    参数：
        project_dir: 项目目录路径
        csv_path: CSV 文件路径，默认为 project_dir/output.csv
        logger: 可选的日志记录器
    
    返回：
        成功添加注解的函数数量
    """
    def log_info(msg):
        if logger:
            logger.info(msg)
        else:
            print(msg)

    def log_debug(msg):
        if logger:
            logger.debug(msg)
        else:
            print(msg)
    
    def log_warning(msg):
        if logger:
            logger.warning(msg)
        else:
            print(f"警告：{msg}")
    
    if csv_path is None:
        csv_path = os.path.join(project_dir, 'output.csv')
    
    # 检查文件是否存在
    if not os.path.exists(csv_path):
        log_warning(f"CSV 文件不存在：{csv_path}")
        return 0
    
    if not os.path.exists(project_dir):
        log_warning(f"项目目录不存在：{project_dir}")
        return 0
    
    # 读取 CSV 文件
    functions = read_csv_functions(csv_path)
    
    # 按文件分组
    files_dict = {}
    for func in functions:
        filename = func['filename']
        if filename not in files_dict:
            files_dict[filename] = []
        files_dict[filename].append(func)
    
    # 处理每个文件
    total_added = 0
    for filename, functions_in_file in files_dict.items():
        file_path = os.path.join(project_dir, filename)
        
        if not os.path.exists(file_path):
            log_warning(f"文件不存在：{file_path}")
            continue
        
        # 每个文件一行过于冗长：改为 debug
        log_debug(f"处理文件：{filename}（{len(functions_in_file)} 个函数）")
        added = add_annotations_to_file(file_path, functions_in_file, logger=logger)
        total_added += added
    
    log_info(f"共为 {total_added} 个函数添加了 #[cfg(FALSE)] 注解")
    return total_added


def process_project(project_name):
    """
    处理指定的 fvt 项目
    
    参数：
        project_name: 项目名称，如 fvt1-mem-region-init
    """
    # 构建路径
    base_dir = Path(__file__).parent.parent
    csv_path = base_dir / 'dataset' / 'csv' / f'{project_name}.csv'
    code_dir = base_dir / 'dataset' / 'X_code' / project_name
    
    # 检查文件是否存在
    if not csv_path.exists():
        print(f"错误：CSV 文件不存在：{csv_path}")
        return False
    
    if not code_dir.exists():
        print(f"错误：代码目录不存在：{code_dir}")
        return False
    
    print(f"处理项目：{project_name}")
    print(f"CSV 文件：{csv_path}")
    print(f"代码目录：{code_dir}")
    print()
    
    # 读取 CSV 文件
    functions = read_csv_functions(csv_path)
    print(f"从 CSV 中找到 {len(functions)} 个函数")
    print()
    
    # 按文件分组
    files_dict = {}
    for func in functions:
        filename = func['filename']
        if filename not in files_dict:
            files_dict[filename] = []
        files_dict[filename].append(func)
    
    # 处理每个文件
    total_added = 0
    for filename, functions_in_file in files_dict.items():
        file_path = code_dir / filename
        
        if not file_path.exists():
            print(f"警告：文件不存在：{file_path}")
            continue
        
        print(f"处理文件：{filename}（{len(functions_in_file)} 个函数）")
        added = add_annotations_to_file(file_path, functions_in_file)
        total_added += added
        print()
    
    print(f"完成！共为 {total_added} 个函数添加了注解")
    return True


def main():
    if len(sys.argv) < 2:
        print("用法：python add_cfg_false_annotation.py <project_name>")
        print("示例：python add_cfg_false_annotation.py fvt1-mem-region-init")
        sys.exit(1)
    
    project_name = sys.argv[1]
    success = process_project(project_name)
    
    if not success:
        sys.exit(1)


if __name__ == '__main__':
    main()
