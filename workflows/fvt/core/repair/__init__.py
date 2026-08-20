"""
修复模块

提供：
- CandidateManager: 候选代码管理与选择
- RepairLoop: 修复循环执行
- RepairHistory: 历史记录管理
- perform_multistage_repair: 三阶段修复编排
- 修复辅助函数
"""

from core.repair.candidate import CandidateEval, CandidateManager, candidate_sort_key
from core.repair.loop import RepairLoop, RepairContext, RepairResult
from core.repair.history import RepairHistory, append_to_repair_history
from core.repair.orchestrator import perform_multistage_repair
from core.repair.utils import (
    rotate_dir_if_exists,
    stage_project_for_eval,
    read_verus_eval_json,
    write_verus_eval_json,
    save_repair_round_artifacts,
    save_repair_stage_artifacts,
    evaluate_repaired_in_tmp,
    check_function_clean,
)

__all__ = [
    'CandidateEval', 'CandidateManager', 'candidate_sort_key',
    'RepairLoop', 'RepairContext', 'RepairResult',
    'RepairHistory', 'append_to_repair_history',
    'perform_multistage_repair',
    # utils
    'rotate_dir_if_exists',
    'stage_project_for_eval',
    'read_verus_eval_json',
    'write_verus_eval_json',
    'save_repair_round_artifacts',
    'save_repair_stage_artifacts',
    'evaluate_repaired_in_tmp',
    'check_function_clean',
]

