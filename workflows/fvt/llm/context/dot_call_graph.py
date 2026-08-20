import re
from typing import Any, Dict, List, Optional, Set, Tuple

from utils.csv_util import normalize_impl_name

from llm.context.path_norm import csv_filename_to_module_path


def extract_dot_symbol_token(raw_node: str) -> str:
    token = raw_node.strip().split()[-1]
    return token.rstrip(".")


def parse_dot_node_key(raw_node: str) -> Optional[Tuple[str, str, str]]:
    token = extract_dot_symbol_token(raw_node)
    if "/" not in token:
        return None
    module_path, rest = token.rsplit("/", 1)
    impl_name = ""
    func_part = rest
    if "#" in rest:
        impl_name, func_part = rest.split("#", 1)
        impl_name = normalize_impl_name(impl_name)
    func_name = func_part.split("(")[0]
    if not func_name:
        return None
    return module_path, impl_name, func_name


def parse_call_graph_dot(
    dot_path: str,
) -> Tuple[
    Dict[Tuple[str, str, str], Set[Tuple[str, str, str]]],
    Dict[Tuple[str, str, str], Set[Tuple[str, str, str]]],
]:
    adjacency: Dict[Tuple[str, str, str], Set[Tuple[str, str, str]]] = {}
    reverse: Dict[Tuple[str, str, str], Set[Tuple[str, str, str]]] = {}
    edge_re = re.compile(r'"([^"]+)"\s*->\s*"([^"]+)"')
    node_re = re.compile(r'^\s*"([^"]+)"\s*\[')
    try:
        with open(dot_path, "r", encoding="utf-8") as f:
            for line in f:
                m = edge_re.search(line)
                if not m:
                    node_m = node_re.search(line)
                    if not node_m:
                        continue
                    node_raw = node_m.group(1)
                    node_key = parse_dot_node_key(node_raw)
                    if node_key is None:
                        continue
                    adjacency.setdefault(node_key, set())
                    continue
                caller_raw, callee_raw = m.group(1), m.group(2)
                caller_key = parse_dot_node_key(caller_raw)
                callee_key = parse_dot_node_key(callee_raw)
                if caller_key is None or callee_key is None:
                    continue
                adjacency.setdefault(caller_key, set()).add(callee_key)
                reverse.setdefault(callee_key, set()).add(caller_key)
    except OSError as e:
        print(f"读取 DOT {dot_path} 失败: {e}")
    return adjacency, reverse


def function_sort_fallback_key(fn: Dict[str, Any]) -> Tuple[int, str, str, int]:
    return (
        int(fn.get("weight", 0)),
        fn.get("filename", ""),
        fn.get("function_name", ""),
        int(fn.get("start_line", 0)),
    )


def strongly_connected_components(
    nodes: Set[int], adjacency: Dict[int, Set[int]]
) -> List[List[int]]:
    index = 0
    indices: Dict[int, int] = {}
    lowlink: Dict[int, int] = {}
    stack: List[int] = []
    on_stack: Set[int] = set()
    components: List[List[int]] = []

    def strongconnect(v: int) -> None:
        nonlocal index
        indices[v] = index
        lowlink[v] = index
        index += 1
        stack.append(v)
        on_stack.add(v)

        for w in adjacency.get(v, set()):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])

        if lowlink[v] == indices[v]:
            comp: List[int] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            components.append(comp)

    for node in sorted(nodes):
        if node not in indices:
            strongconnect(node)
    return components


def toposort_components_with_callee_first(
    component_nodes: Dict[int, List[int]],
    component_edges: Dict[int, Set[int]],
    functions: List[Dict[str, Any]],
) -> List[int]:
    reverse_edges: Dict[int, Set[int]] = {cid: set() for cid in component_nodes}
    indegree: Dict[int, int] = {cid: 0 for cid in component_nodes}

    for caller_comp, callees in component_edges.items():
        for callee_comp in callees:
            if callee_comp == caller_comp:
                continue
            if caller_comp not in reverse_edges[callee_comp]:
                reverse_edges[callee_comp].add(caller_comp)
                indegree[caller_comp] += 1

    def comp_priority(comp_id: int) -> Tuple[int, str, str, int]:
        sorted_nodes = sorted(
            component_nodes[comp_id],
            key=lambda idx: function_sort_fallback_key(functions[idx]),
        )
        return function_sort_fallback_key(functions[sorted_nodes[0]])

    ordered_components: List[int] = []
    zero_indegree = sorted(
        [cid for cid, deg in indegree.items() if deg == 0], key=comp_priority
    )

    while zero_indegree:
        current = zero_indegree.pop(0)
        ordered_components.append(current)
        for nxt in sorted(reverse_edges[current], key=comp_priority):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                zero_indegree.append(nxt)
        zero_indegree.sort(key=comp_priority)

    if len(ordered_components) != len(component_nodes):
        missing = [cid for cid in component_nodes if cid not in set(ordered_components)]
        missing.sort(key=comp_priority)
        ordered_components.extend(missing)
    return ordered_components


def select_target_keys(
    all_keys: Set[Tuple[str, str, str]],
    module_path: str,
    func_name: str,
    impl_name: Optional[str],
) -> Set[Tuple[str, str, str]]:
    if impl_name:
        key = (module_path, impl_name, func_name)
        if key in all_keys:
            return {key}
    keys = {k for k in all_keys if k[0] == module_path and k[2] == func_name}
    if keys:
        return keys
    return {k for k in all_keys if k[2] == func_name}


def collect_transitive_callees(
    adjacency: Dict[Tuple[str, str, str], Set[Tuple[str, str, str]]],
    start_keys: Set[Tuple[str, str, str]],
) -> Set[Tuple[str, str, str]]:
    visited: Set[Tuple[str, str, str]] = set()
    stack = list(start_keys)
    while stack:
        current = stack.pop()
        for callee in adjacency.get(current, set()):
            if callee in start_keys or callee in visited:
                continue
            visited.add(callee)
            stack.append(callee)
    return visited


def sort_functions_by_dot_order(
    functions: List[Dict[str, Any]],
    dot_path: str,
) -> List[Dict[str, Any]]:
    adjacency, reverse = parse_call_graph_dot(dot_path)
    all_keys = set(adjacency.keys()) | set(reverse.keys())
    if not all_keys:
        return sorted(functions, key=function_sort_fallback_key)

    index_to_keys: Dict[int, Set[Tuple[str, str, str]]] = {}
    key_to_indices: Dict[Tuple[str, str, str], Set[int]] = {}
    matched_indices: Set[int] = set()

    for idx, fn in enumerate(functions):
        module_path = csv_filename_to_module_path(fn.get("filename", ""))
        func_name = fn.get("function_name", "")
        impl_name = normalize_impl_name(fn.get("implementation_name", "") or "")

        candidate_keys = select_target_keys(all_keys, module_path, func_name, impl_name)
        exact_keys = {k for k in candidate_keys if k[0] == module_path and k[2] == func_name}
        final_keys = exact_keys if exact_keys else candidate_keys
        if not final_keys:
            continue

        index_to_keys[idx] = final_keys
        matched_indices.add(idx)
        for key in final_keys:
            key_to_indices.setdefault(key, set()).add(idx)

    if not matched_indices:
        return sorted(functions, key=function_sort_fallback_key)

    matched_adjacency: Dict[int, Set[int]] = {idx: set() for idx in matched_indices}
    for caller_idx, caller_keys in index_to_keys.items():
        for caller_key in caller_keys:
            for callee_key in adjacency.get(caller_key, set()):
                callee_indices = key_to_indices.get(callee_key, set())
                for callee_idx in callee_indices:
                    if callee_idx == caller_idx:
                        continue
                    matched_adjacency[caller_idx].add(callee_idx)

    components = strongly_connected_components(matched_indices, matched_adjacency)
    node_to_component: Dict[int, int] = {}
    component_nodes: Dict[int, List[int]] = {}
    for cid, comp in enumerate(components):
        component_nodes[cid] = list(comp)
        for node in comp:
            node_to_component[node] = cid

    component_edges: Dict[int, Set[int]] = {cid: set() for cid in component_nodes}
    for caller_idx, callees in matched_adjacency.items():
        caller_comp = node_to_component[caller_idx]
        for callee_idx in callees:
            callee_comp = node_to_component[callee_idx]
            if callee_comp != caller_comp:
                component_edges[caller_comp].add(callee_comp)

    ordered_components = toposort_components_with_callee_first(
        component_nodes=component_nodes,
        component_edges=component_edges,
        functions=functions,
    )

    ordered_indices: List[int] = []
    for comp_id in ordered_components:
        ordered_indices.extend(
            sorted(
                component_nodes[comp_id],
                key=lambda idx: function_sort_fallback_key(functions[idx]),
            )
        )

    unmatched_indices = [idx for idx in range(len(functions)) if idx not in matched_indices]
    unmatched_indices.sort(key=lambda idx: function_sort_fallback_key(functions[idx]))
    ordered_indices.extend(unmatched_indices)

    return [functions[idx] for idx in ordered_indices]

