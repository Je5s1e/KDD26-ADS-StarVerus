#!/usr/bin/env python3
"""
生成项目调用关系图的工具脚本

基于 scip-callgraph 工具，封装 SCIP 索引生成和调用图生成的完整流程。
支持 Verus 项目和普通 Rust 项目。

使用方法:
    python utils/generate_call_graph.py --project-path ./dataset/X_code/fvt4-into-from-raw --filter-functions-only --infer-missing-calls

"""

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional, Set

# 添加项目根目录到 Python 路径
_script_dir = Path(__file__).parent.absolute()
_project_root = _script_dir.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from utils.logger import get_logger

logger = get_logger(__name__)


def check_command_exists(cmd: str) -> bool:
    """检查命令是否存在"""
    return shutil.which(cmd) is not None


def resolve_scip_command() -> str:
    """
    解析可用的 scip 命令路径。

    优先级:
      1) PATH 中的 scip
      2) utils/scip-callgraph/target/release/scip
      3) utils/scip-callgraph/target/debug/scip
    """
    path_cmd = shutil.which("scip")
    if path_cmd:
        return path_cmd

    local_candidates = [
        _project_root / "utils" / "scip-callgraph" / "target" / "release" / "scip",
        _project_root / "utils" / "scip-callgraph" / "target" / "debug" / "scip",
    ]
    for candidate in local_candidates:
        if candidate.exists() and os.access(candidate, os.X_OK):
            return str(candidate)

    checked_paths = "\n".join(f"  - {p}" for p in local_candidates)
    raise RuntimeError(
        "未找到 scip 命令。\n"
        f"已检查:\n  - PATH: {shutil.which('scip')}\n{checked_paths}\n"
        "说明: utils/scip-callgraph 目录本身不是 scip CLI。\n"
        "可安装 SCIP CLI（示例）:\n"
        "  cargo install scip-cli --root /data/wd/env/verus-analyzer\n"
        "并将 /data/wd/env/verus-analyzer/bin 加入 PATH。"
    )


def find_scip_callgraph_dir() -> Path:
    """查找 scip-callgraph 目录"""
    # 获取当前脚本所在目录
    script_dir = Path(__file__).parent.absolute()
    candidates = [
        script_dir / "scip-callgraph",
        script_dir / "scip-callgraph-main",
    ]

    for scip_dir in candidates:
        if scip_dir.exists():
            return scip_dir

    raise FileNotFoundError(
        "未找到 scip-callgraph 目录:\n"
        + "\n".join(f"  - {p}" for p in candidates)
        + "\n请确保 utils/scip-callgraph/ 目录存在"
    )


def generate_scip_index(
    project_path: Path,
    use_rust_analyzer: bool = False,
    use_cached: bool = False,
) -> Path:
    """
    生成 SCIP 索引文件
    
    Args:
        project_path: 项目路径
        use_rust_analyzer: 是否使用 rust-analyzer（默认使用 verus-analyzer）
        use_cached: 是否使用已存在的 index.scip（如果存在）
    
    Returns:
        SCIP 索引文件路径（index.scip）
    """
    project_path = Path(project_path).absolute()
    if not project_path.exists():
        raise FileNotFoundError(f"项目路径不存在: {project_path}")
    
    index_scip = project_path / "index.scip"
    
    # 如果使用缓存且文件存在，直接返回
    if use_cached and index_scip.exists():
        logger.info(f"使用已存在的 SCIP 索引: {index_scip}")
        return index_scip
    
    # 选择分析器
    if use_rust_analyzer:
        analyzer_cmd = "rust-analyzer"
        if not check_command_exists(analyzer_cmd):
            raise RuntimeError(
                f"未找到 {analyzer_cmd}，请先安装 rust-analyzer\n"
                "安装方法: https://rust-analyzer.github.io/book/installation.html"
            )
    else:
        analyzer_cmd = "verus-analyzer"
        if not check_command_exists(analyzer_cmd):
            raise RuntimeError(
                f"未找到 {analyzer_cmd}，请先安装 verus-analyzer\n"
                "安装方法: https://github.com/verus-lang/verus-analyzer"
            )
    
    logger.info(f"使用 {analyzer_cmd} 生成 SCIP 索引...")
    logger.info(f"项目路径: {project_path}")
    
    # 生成 SCIP 索引
    try:
        subprocess.run(
            [analyzer_cmd, "scip", "."],
            cwd=project_path,
            check=True,
            capture_output=True,
            text=True,
        )
        logger.info(f"SCIP 索引已生成: {index_scip}")
    except subprocess.CalledProcessError as e:
        raise RuntimeError(
            f"生成 SCIP 索引失败:\n"
            f"命令: {analyzer_cmd} scip .\n"
            f"错误: {e.stderr}"
        )
    
    if not index_scip.exists():
        raise RuntimeError(f"SCIP 索引文件未生成: {index_scip}")
    
    return index_scip


def convert_scip_to_json(index_scip: Path) -> Path:
    """
    将 SCIP 二进制格式转换为 JSON
    
    Args:
        index_scip: SCIP 索引文件路径
    
    Returns:
        JSON 文件路径
    """
    scip_cmd = resolve_scip_command()
    
    index_json = index_scip.parent / "index_scip.json"
    
    logger.info(f"转换 SCIP 为 JSON: {index_json}")
    
    try:
        with open(index_json, "w") as f:
            result = subprocess.run(
                [scip_cmd, "print", "--json", str(index_scip)],
                stdout=f,
                stderr=subprocess.PIPE,
                check=True,
                text=True,
            )
        logger.info(f"JSON 文件已生成: {index_json}")
    except subprocess.CalledProcessError as e:
        error_msg = e.stderr if e.stderr else "未知错误"
        raise RuntimeError(
            f"转换 SCIP 为 JSON 失败:\n"
            f"命令: {scip_cmd} print --json {index_scip}\n"
            f"错误: {error_msg}"
        )
    
    return index_json


def generate_call_graph(
    index_json: Path,
    output_dir: Optional[Path] = None,
    scip_callgraph_dir: Optional[Path] = None,
    infer_missing_calls: bool = False,
) -> dict:
    """
    使用 scip-callgraph 生成调用图
    
    Args:
        index_json: SCIP JSON 文件路径
        output_dir: 输出目录（默认在项目目录）
        scip_callgraph_dir: scip-callgraph 目录路径
    
    Returns:
        生成的文件路径字典
    """
    if scip_callgraph_dir is None:
        scip_callgraph_dir = find_scip_callgraph_dir()
    
    if output_dir is None:
        output_dir = index_json.parent
    else:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
    
    logger.info(f"使用 scip-callgraph 生成调用图...")
    logger.info(f"输入: {index_json}")
    logger.info(f"输出目录: {output_dir}")
    
    # 检查 scip-callgraph 是否已构建
    cargo_bin = shutil.which("cargo")
    if not cargo_bin:
        raise RuntimeError("未找到 cargo 命令，请先安装 Rust")
    cargo_target_dir_env = os.environ.get("CARGO_TARGET_DIR")
    if cargo_target_dir_env:
        cargo_target_dir = Path(cargo_target_dir_env)
        if not cargo_target_dir.is_absolute():
            cargo_target_dir = (scip_callgraph_dir / cargo_target_dir).resolve()
    else:
        cargo_target_dir = scip_callgraph_dir / "target"
    logger.info(f"cargo target 目录: {cargo_target_dir}")

    def is_binary_runnable(path: Path) -> bool:
        """快速检查二进制是否可在当前系统执行（用于识别架构不匹配）。"""
        if not path.exists():
            return False
        try:
            subprocess.run(
                [str(path), "--help"],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except OSError as e:
            logger.warning(f"二进制不可执行: {path} ({e})")
            return False
    
    # 构建调用图生成工具
    bin_name = "generate_call_graph_dot"
    logger.info(f"构建 {bin_name}...")
    
    try:
        # 先尝试构建
        subprocess.run(
            ["cargo", "build", "--release", "--bin", bin_name],
            cwd=scip_callgraph_dir,
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as e:
        logger.warning(f"构建失败，尝试使用 debug 版本: {e.stderr}")
        # 如果 release 构建失败，尝试 debug
        subprocess.run(
            ["cargo", "build", "--bin", bin_name],
            cwd=scip_callgraph_dir,
            check=True,
            capture_output=True,
            text=True,
        )
        bin_path = cargo_target_dir / "debug" / bin_name
    else:
        bin_path = cargo_target_dir / "release" / bin_name
    
    if not bin_path.exists():
        raise RuntimeError(f"构建失败，未找到二进制文件: {bin_path}")

    # 处理跨平台缓存产物（例如仓库里遗留的 macOS Mach-O 二进制）
    if not is_binary_runnable(bin_path):
        logger.warning("检测到二进制不可执行，尝试清理旧产物并重建...")
        try:
            bin_path.unlink(missing_ok=True)
        except OSError as e:
            logger.warning(f"删除旧二进制失败: {e}")

        try:
            subprocess.run(
                ["cargo", "build", "--release", "--bin", bin_name],
                cwd=scip_callgraph_dir,
                check=True,
                capture_output=True,
                text=True,
            )
            bin_path = cargo_target_dir / "release" / bin_name
        except subprocess.CalledProcessError as e:
            logger.warning(f"重建 release 失败，尝试 debug: {e.stderr}")
            subprocess.run(
                ["cargo", "build", "--bin", bin_name],
                cwd=scip_callgraph_dir,
                check=True,
                capture_output=True,
                text=True,
            )
            bin_path = cargo_target_dir / "debug" / bin_name

        if not is_binary_runnable(bin_path):
            raise RuntimeError(
                f"{bin_name} 构建后仍不可执行: {bin_path}\n"
                "请检查 Rust 工具链与目标架构是否匹配，或删除 utils/scip-callgraph/target 后重试。"
            )
    
    # 运行调用图生成工具
    logger.info(f"运行 {bin_name}...")
    
    # 指定输出 DOT 文件路径
    output_dot = output_dir / "call_graph.dot"
    
    try:
        cmd = [str(bin_path), str(index_json), str(output_dot)]
        if infer_missing_calls:
            cmd.append("--infer-missing-calls")
        result = subprocess.run(
            cmd,
            cwd=output_dir,
            check=True,
            capture_output=True,
            text=True,
        )
        logger.info(f"调用图生成完成")
        if result.stdout:
            logger.debug(f"输出: {result.stdout}")
    except subprocess.CalledProcessError as e:
        error_msg = e.stderr if e.stderr else "未知错误"
        raise RuntimeError(
            f"生成调用图失败:\n"
            f"命令: {bin_path} {index_json} {output_dot}\n"
            f"错误: {error_msg}"
        )
    
    # 仅保留 DOT 输出
    output_files = {
        "dot": output_dir / "call_graph.dot",
    }
    
    generated = {}
    for name, path in output_files.items():
        if path.exists():
            generated[name] = path
            logger.info(f"  ✓ {name.upper()}: {path}")
    
    # 清理无用的 SVG/PNG（若工具生成了）
    for ext in ("svg", "png"):
        extra_path = output_dir / f"call_graph.{ext}"
        if extra_path.exists():
            try:
                extra_path.unlink()
                logger.info(f"已移除: {extra_path}")
            except OSError as e:
                logger.warning(f"无法删除 {extra_path}: {e}")

    if not generated:
        logger.warning("未找到任何生成的文件")

    return generated


def filter_dot_file(
    input_dot: Path,
    output_dot: Optional[Path] = None,
    project_root: Optional[Path] = None,
    exec_only: bool = True,
) -> Path:
    """
    过滤 DOT 文件，只保留项目内的 exec fn 调用关系
    
    Args:
        input_dot: 输入的 DOT 文件路径
        output_dot: 输出的 DOT 文件路径（如果为 None，则覆盖原文件）
        project_root: 项目根目录（用于过滤项目内子图）
        exec_only: 是否只保留 exec fn（排除 proof/spec）
    
    Returns:
        输出 DOT 文件路径
    """
    if output_dot is None:
        output_dot = input_dot

    if project_root is None:
        project_root = input_dot.parent
    project_root = project_root.resolve()
    project_prefix = f"file://{project_root.as_posix()}"
    
    logger.info("过滤 DOT 文件，只保留项目内 exec fn 调用关系...")
    logger.info(f"输入: {input_dot}")
    logger.info(f"输出: {output_dot}")
    logger.info(f"项目根目录: {project_root}")
    logger.info(f"仅保留 exec fn: {exec_only}")
    
    with open(input_dot, 'r', encoding='utf-8') as f:
        content = f.read()

    def extract_attr(attrs: str, key: str) -> str:
        match = re.search(rf'{key}\s*=\s*"([^"]*)"', attrs)
        return match.group(1) if match else ""

    def is_exec_fn(text: str) -> bool:
        if not exec_only:
            return True
        lower = text.lower()
        if re.search(r"\bproof\s+fn\b", lower):
            return False
        if re.search(r"\bopen\s+spec\s+fn\b", lower):
            return False
        if re.search(r"\bclosed\s+spec\s+fn\b", lower):
            return False
        if re.search(r"\bspec\s+fn\b", lower):
            return False
        return True

    def is_function_node(node_id: str, attrs: str) -> bool:
        label_text = extract_attr(attrs, "label")
        tooltip_text = extract_attr(attrs, "tooltip")
        combined = f"{label_text} {tooltip_text}".strip()
        if not combined:
            return False
        # 过滤 __ 开头的内部/外部符号（如 __kernel_start/__kernel_end）
        if label_text.startswith("__"):
            return False
        if "/__" in node_id:
            return False
        if not re.search(r"\bfn\b", combined):
            return False
        return is_exec_fn(combined)

    label_pattern = r'label\s*=\s*"([^"]+)"'
    # 允许属性中出现 ']'（如 tooltip 里有类型 `[(T,)]`），避免截断
    node_pattern = r'"([^"]+)"\s*\[(.*)\]'
    edge_pattern = r'"([^"]+)"\s*->\s*"([^"]+)"'

    lines = content.split('\n')
    header_lines: list[str] = []
    subgraph_blocks: list[list[str]] = []
    edge_lines: list[str] = []
    graph_end_line = "}"

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("subgraph"):
            block_lines = [line]
            i += 1
            while i < len(lines):
                block_lines.append(lines[i])
                if lines[i].strip() == "}":
                    i += 1
                    break
                i += 1
            subgraph_blocks.append(block_lines)
            continue
        if stripped == "}":
            graph_end_line = line
            i += 1
            continue
        if "->" in stripped:
            edge_lines.append(line)
        else:
            header_lines.append(line)
        i += 1

    kept_nodes: Set[str] = set()
    kept_subgraph_lines: list[str] = []

    for block in subgraph_blocks:
        label = None
        for line in block:
            label_match = re.search(label_pattern, line)
            if label_match:
                label = label_match.group(1)
                break
        if not label or project_prefix not in label:
            continue

        block_lines = [block[0]]
        subgraph_has_nodes = False
        end_line = None

        for line in block[1:]:
            stripped = line.strip()
            if stripped == "}":
                end_line = line
                continue
            if (stripped.startswith("label =") or
                stripped.startswith("style=") or
                stripped.startswith("color=") or
                stripped.startswith("fontname=")):
                block_lines.append(line)
                continue
            node_match = re.search(node_pattern, line)
            if node_match:
                node_id = node_match.group(1)
                node_attrs = node_match.group(2)
                if is_function_node(node_id, node_attrs):
                    block_lines.append(line)
                    kept_nodes.add(node_id)
                    subgraph_has_nodes = True
                continue

        if subgraph_has_nodes:
            if end_line is None:
                end_line = "  }"
            block_lines.append(end_line)
            kept_subgraph_lines.extend(block_lines)

    kept_edges: list[str] = []
    for line in edge_lines:
        edge_match = re.search(edge_pattern, line)
        if edge_match:
            source = edge_match.group(1)
            target = edge_match.group(2)
            if source in kept_nodes and target in kept_nodes:
                kept_edges.append(line)

    logger.info(f"保留节点数: {len(kept_nodes)}")
    logger.info(f"保留边数: {len(kept_edges)}")

    output_lines: list[str] = []
    output_lines.extend(header_lines)
    if kept_subgraph_lines:
        if output_lines and output_lines[-1].strip() != "":
            output_lines.append("")
        output_lines.extend(kept_subgraph_lines)
    if kept_edges:
        output_lines.append("")
        output_lines.extend(kept_edges)
    output_lines.append(graph_end_line)

    filtered_content = '\n'.join(output_lines)
    with open(output_dot, 'w', encoding='utf-8') as f:
        f.write(filtered_content)
    
    logger.info("过滤完成")
    
    return output_dot


def main():
    parser = argparse.ArgumentParser(
        description="生成项目调用关系图（基于 SCIP 和 scip-callgraph）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 为 Verus 项目生成调用图
  python utils/generate_call_graph.py --project-path dataset/project_0
  
  # 为普通 Rust 项目生成调用图
  python utils/generate_call_graph.py --project-path /path/to/rust-project --use-rust-analyzer
  
  # 指定输出目录
  python utils/generate_call_graph.py --project-path dataset/project_0 --output-dir ./graphs
  
  # 使用已存在的 SCIP 索引（跳过生成步骤）
  python utils/generate_call_graph.py --project-path dataset/project_0 --use-cached-scip
        """,
    )
    
    parser.add_argument(
        "--project-path",
        required=True,
        type=Path,
        help="项目路径（包含 Cargo.toml 的目录）",
    )
    
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="输出目录（默认在项目目录下）",
    )
    
    parser.add_argument(
        "--use-rust-analyzer",
        action="store_true",
        help="使用 rust-analyzer 而不是 verus-analyzer（适用于普通 Rust 项目）",
    )
    
    parser.add_argument(
        "--use-cached-scip",
        action="store_true",
        help="使用已存在的 index.scip（如果存在），跳过生成步骤",
    )
    
    parser.add_argument(
        "--skip-json",
        action="store_true",
        help="跳过 JSON 转换步骤（直接使用已存在的 index_scip.json）",
    )
    
    parser.add_argument(
        "--filter-functions-only",
        action="store_true",
        help="过滤 DOT 文件，只保留函数调用关系（移除枚举、字段、常量等）",
    )

    parser.add_argument(
        "--infer-missing-calls",
        action="store_true",
        help="从函数体补全缺失调用边（默认关闭）",
    )
    
    args = parser.parse_args()

    # 记录需要清理的临时文件
    files_to_cleanup = []
    
    try:
        # 步骤 1: 生成 SCIP 索引
        if not args.skip_json:
            index_scip = generate_scip_index(
                args.project_path,
                use_rust_analyzer=args.use_rust_analyzer,
                use_cached=args.use_cached_scip,
            )
            
            # 步骤 2: 转换为 JSON
            index_json = convert_scip_to_json(index_scip)
        else:
            index_json = args.project_path / "index_scip.json"
            if not index_json.exists():
                raise FileNotFoundError(
                    f"未找到 JSON 文件: {index_json}\n"
                    "请先运行生成步骤，或移除 --skip-json 选项"
                )
            logger.info(f"使用已存在的 JSON 文件: {index_json}")

        # 统一输出目录：默认放在项目目录下的 call_graph_output/
        output_dir = args.output_dir
        if output_dir is None:
            output_dir = index_json.parent / "call_graph_output"
        else:
            output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        # 将基础元数据文件放入输出目录（便于归档）
        try:
            # 复制 index.scip（如果存在）
            if not args.skip_json:
                index_scip = args.project_path / "index.scip"
                if index_scip.exists():
                    shutil.copy2(index_scip, output_dir / index_scip.name)
                    logger.info(f"已复制: {index_scip} -> {output_dir / index_scip.name}")
                    # 如果不是使用缓存的，标记为需要清理
                    if not args.use_cached_scip:
                        files_to_cleanup.append(index_scip)
            
            # 复制 index_scip.json
            if index_json.exists():
                shutil.copy2(index_json, output_dir / index_json.name)
                logger.info(f"已复制: {index_json} -> {output_dir / index_json.name}")
                # 如果不是跳过 JSON 的，标记为需要清理
                if not args.skip_json:
                    files_to_cleanup.append(index_json)
        except OSError as e:
            logger.warning(f"复制元数据文件失败: {e}")
        
        # 步骤 3: 生成调用图
        generated_files = generate_call_graph(
            index_json,
            output_dir=output_dir,
            infer_missing_calls=args.infer_missing_calls,
        )
        
        # 步骤 4: 可选过滤（只保留函数调用关系）
        if args.filter_functions_only and "dot" in generated_files:
            logger.info("\n" + "-" * 60)
            logger.info("应用函数过滤...")
            logger.info("-" * 60)
            
            original_dot = generated_files["dot"]
            # 过滤后的文件保存为新的文件名，避免覆盖原文件
            filtered_dot = original_dot.parent / "call_graph_filtered.dot"
            filtered_dot = filter_dot_file(
                original_dot,
                filtered_dot,
                project_root=args.project_path,
                exec_only=True,
            )
            
            # 更新 generated_files 中的 dot 文件路径
            generated_files["dot"] = filtered_dot
            
        logger.info("\n" + "=" * 60)
        logger.info("调用图生成完成！")
        logger.info("=" * 60)
        logger.info(f"生成的文件:")
        for name, path in generated_files.items():
            logger.info(f"  {name.upper()}: {path}")
        
        # 清理项目目录下的临时文件和目录
        if files_to_cleanup:
            logger.info("\n清理临时文件...")
            for temp_file in files_to_cleanup:
                try:
                    if temp_file.exists():
                        temp_file.unlink()
                        logger.info(f"已删除: {temp_file}")
                except OSError as e:
                    logger.warning(f"删除临时文件失败 {temp_file}: {e}")
        
        # 删除 target 目录
        target_dir = args.project_path / "target"
        if target_dir.exists() and target_dir.is_dir():
            try:
                logger.info(f"\n删除 target 目录: {target_dir}")
                shutil.rmtree(target_dir)
                logger.info(f"已删除: {target_dir}")
            except OSError as e:
                logger.warning(f"删除 target 目录失败 {target_dir}: {e}")
        
    except (FileNotFoundError, RuntimeError) as e:
        logger.error(f"错误: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        logger.warning("\n用户中断")
        sys.exit(1)
    except Exception as e:
        logger.exception(f"未预期的错误: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
