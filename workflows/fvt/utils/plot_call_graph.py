import argparse
from collections import defaultdict
from typing import Dict, List, Optional, Set, Tuple

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

#python process/plot_call_graph.py --csv xx.csv --output call_graph.png --show-weight-in-label --fig-width 18 --fig-height 12

def normalize_path(value: str) -> str:
    return value.replace("\\", "/")


def parse_exist_in_field(value: str) -> List[str]:
    if pd.isna(value):
        return []
    parts = [item.strip() for item in str(value).split(",")]
    return [item for item in parts if item]


def parse_exclude_names(raw_value: Optional[str]) -> Set[str]:
    if not raw_value:
        return set()
    names = [item.strip() for item in raw_value.split(",")]
    return {name for name in names if name}


def filter_dataframe(
    df: pd.DataFrame,
    excluded_function_names: Set[str],
) -> pd.DataFrame:
    if excluded_function_names:
        filtered_df = df[~df["function_name"].isin(excluded_function_names)].copy()
    else:
        filtered_df = df.copy()

    if filtered_df.empty:
        raise ValueError("过滤后没有函数可用，请调整 --exclude-function-names 参数。")

    valid_ids = set(filtered_df["function_unique_id"])
    filtered_df["_exist_in_list"] = filtered_df["_exist_in_list"].apply(
        lambda lst: [item for item in lst if item in valid_ids]
    )
    return filtered_df


def format_label(row: pd.Series, weight: int, show_weight: bool) -> str:
    label = str(row["function_unique_id"])
    if show_weight:
        return f"{label}\n(w={weight})"
    return label


def compute_layer_positions(nodes: List[str], weights: Dict[str, int]) -> Dict[str, Tuple[float, float]]:
    if not nodes:
        return {}

    layers: Dict[int, List[str]] = defaultdict(list)
    for node in nodes:
        w = weights.get(node, 0)
        layers[w].append(node)

    positions: Dict[str, Tuple[float, float]] = {}
    for weight in sorted(layers.keys()):
        layer_nodes = sorted(layers[weight])
        count = len(layer_nodes)
        if count == 1:
            xs = [0.0]
        else:
            xs = np.linspace(-(count - 1), count - 1, count)
        for node, x in zip(layer_nodes, xs):
            positions[node] = (x, weight)
    return positions


def build_graph(
    df: pd.DataFrame,
    target_filename: Optional[str],
    include_external_callers: bool,
) -> Tuple[List[str], List[Tuple[str, str]], Set[str]]:
    id_to_row = {row["function_unique_id"]: row for _, row in df.iterrows()}
    if target_filename:
        normalized_target = normalize_path(target_filename)
        focus_ids = {
            fn_id
            for fn_id, row in id_to_row.items()
            if normalize_path(row["filename"]) == normalized_target
        }
    else:
        focus_ids = set(id_to_row.keys())

    edges: List[Tuple[str, str]] = []
    nodes: Set[str] = set()
    for fn_id in focus_ids:
        row = id_to_row.get(fn_id)
        if row is None:
            continue
        callers = row["_exist_in_list"]
        if not callers:
            nodes.add(fn_id)
            continue
        for caller in callers:
            if not include_external_callers and caller not in focus_ids:
                continue
            if caller not in id_to_row:
                continue
            nodes.add(fn_id)
            nodes.add(caller)
            edges.append((caller, fn_id))

    # Add standalone focus functions with no callers.
    nodes.update(focus_ids)
    ordered_nodes = sorted(nodes)
    return ordered_nodes, edges, focus_ids


def compute_weights(nodes: List[str], edges: List[Tuple[str, str]]) -> Dict[str, int]:
    outgoing: Dict[str, Set[str]] = defaultdict(set)
    for src, dst in edges:
        outgoing[src].add(dst)
    for node in nodes:
        outgoing.setdefault(node, set())

    memo: Dict[str, int] = {}
    visiting: Set[str] = set()

    def dfs(node: str) -> int:
        if node in memo:
            return memo[node]
        if node in visiting:
            # Cycle detected; treat as leaf to avoid infinite recursion.
            memo[node] = 0
            return 0
        visiting.add(node)
        children = outgoing[node]
        if not children:
            value = 0
        else:
            value = max(dfs(child) for child in children) + 1
        visiting.remove(node)
        memo[node] = value
        return value

    for node in nodes:
        dfs(node)

    return memo


def draw_graph(
    nodes: List[str],
    edges: List[Tuple[str, str]],
    focus_ids: Set[str],
    id_to_row: Dict[str, pd.Series],
    weights: Dict[str, int],
    output_path: str,
    dpi: int,
    show_weight_in_label: bool,
    fig_width: float,
    fig_height: float,
) -> None:
    if not nodes:
        raise ValueError("没有可绘制的节点。请确认筛选条件。")

    positions = compute_layer_positions(nodes, weights)

    fig, ax = plt.subplots(figsize=(fig_width, fig_height))
    for node in nodes:
        x, y = positions[node]
        row = id_to_row[node]
        color = "#1f77b4" if node in focus_ids else "#aaaaaa"
        ax.scatter(x, y, s=400, color=color, edgecolor="black", zorder=3)
        ax.text(
            x,
            y,
            format_label(row, weights.get(node, 0), show_weight_in_label),
            ha="center",
            va="center",
            fontsize=8,
            zorder=4,
        )

    for src, dst in edges:
        x0, y0 = positions[src]
        x1, y1 = positions[dst]
        ax.annotate(
            "",
            xy=(x1, y1),
            xytext=(x0, y0),
            arrowprops=dict(arrowstyle="->", color="#444444", lw=1),
            zorder=2,
        )

    ax.set_axis_off()
    ax.set_title("Call Graph", fontsize=14)
    plt.tight_layout()
    plt.savefig(output_path, dpi=dpi)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="根据 exist_in 字段绘制函数调用关系图"
    )
    parser.add_argument(
        "--csv",
        required=True,
        help="由 rust_parser_with_llm_summarization 生成的 CSV 路径",
    )
    parser.add_argument(
        "--filename",
        help="仅绘制指定文件（相对路径）的函数调用关系，例如 src/memory_region.rs",
    )
    parser.add_argument(
        "--output",
        default="call_graph.png",
        help="输出图片路径，默认为 call_graph.png",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=200,
        help="保存图片时使用的 DPI，默认 200",
    )
    parser.add_argument(
        "--exclude-external-callers",
        action="store_true",
        help="仅保留目标文件内的调用者节点，默认包含跨文件调用者",
    )
    parser.add_argument(
        "--show-weight-in-label",
        action="store_true",
        help="在节点标签中额外展示权重值",
    )
    parser.add_argument(
        "--export-weights",
        help="将 function_unique_id 与权重导出到指定 CSV",
    )
    parser.add_argument(
        "--exclude-function-names",
        default="inv,relate",
        help="逗号分隔的函数名列表，这些函数将从图中排除，默认 inv,relate",
    )
    parser.add_argument(
        "--fig-width",
        type=float,
        default=14.0,
        help="图像宽度（英寸），默认 14",
    )
    parser.add_argument(
        "--fig-height",
        type=float,
        default=10.0,
        help="图像高度（英寸），默认 10",
    )
    args = parser.parse_args()

    df = pd.read_csv(args.csv)
    if "exist_in" not in df.columns or "function_unique_id" not in df.columns:
        raise ValueError("CSV 缺少必要的 exist_in 或 function_unique_id 列。")

    df["_exist_in_list"] = df["exist_in"].apply(parse_exist_in_field)
    excluded_names = parse_exclude_names(args.exclude_function_names)
    df = filter_dataframe(df, excluded_names)
    id_to_row = {row["function_unique_id"]: row for _, row in df.iterrows()}

    include_external_callers = not args.exclude_external_callers

    nodes, edges, focus_ids = build_graph(
        df,
        args.filename,
        include_external_callers,
    )

    weights = compute_weights(nodes, edges)

    draw_graph(
        nodes,
        edges,
        focus_ids,
        id_to_row,
        weights,
        args.output,
        args.dpi,
        args.show_weight_in_label,
        args.fig_width,
        args.fig_height,
    )
    print(f"调用关系图已保存到 {args.output}")

    sorted_nodes = sorted(nodes, key=lambda n: weights.get(n, 0))
    print("函数权重（叶子权重=0，向上递增）:")
    for node in sorted_nodes:
        print(f"  {node}: {weights.get(node, 0)}")

    if args.export_weights:
        weight_df = pd.DataFrame(
            [{"function_unique_id": node, "weight": weights.get(node, 0)} for node in id_to_row]
        )
        weight_df.to_csv(args.export_weights, index=False)
        print(f"权重已写入 {args.export_weights}")


if __name__ == "__main__":
    main()

