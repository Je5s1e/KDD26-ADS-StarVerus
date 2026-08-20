from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass
class TrackState:
    """单轨状态容器，用于保存 Stable 当前状态。"""

    code: str
    eval: Dict[str, Any]
    stdout: str
    stderr: str
    project_dir: str


@dataclass
class RepairContext:
    """修复上下文，包含修复所需的所有信息。"""

    project_dir: str
    filename: str
    func_name: str
    old_func_code: str
    csv_start_line: int
    csv_end_line: int
    per_func_tmp_root: str
    context_content: Optional[str] = None
    called_funcs_str: str = ""
    csv_path: Optional[str] = None
    attempt_tag: str = ""
    history_seed: Optional[List[Dict[str, Any]]] = None
    initial_state_title: Optional[str] = None
    contract_alignment_hint: str = ""


@dataclass
class RepairResult:
    """修复结果。"""

    reached_target: bool
    final_code: Optional[str]
    final_eval: Optional[Dict[str, Any]]
    repair_rounds: List[Dict[str, Any]]
    result_type: str

