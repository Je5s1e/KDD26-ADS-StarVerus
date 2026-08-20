"""
评估模块

提供：
- Verus 执行与结果解析
- 错误解析与分类
- 最优选择策略
- 批量评估与最佳选择
- 代码范围定位
"""

from core.eval.verus_runner import (
    run_project_verus,
    parse_verus_result,
    evaluate_project,
)
from core.eval.xtask_runner import run_project_verus_xtask
from core.eval.error_parser import (
    VerusErrorType,
    VERUS_ERROR_TYPES,
    parse_verus_errors,
    group_errors_by_type,
    sort_grouped_errors_by_priority,
    extract_priority_errors,
    extract_errors_for_planner,
)
from core.eval.selector import (
    summarize_eval,
    is_target_reached,
    has_repair_progress,
    select_best_compilable_attempt,
    compare_evals,
)
from core.eval.batch_evaluator import (
    evaluate_projects,
    select_best_project,
    copy_best_project,
    evaluate_and_select_best,
)
from core.eval.range import (
    compute_function_range_in_project,
)

__all__ = [
    # verus_runner
    'run_project_verus',
    'parse_verus_result',
    'evaluate_project',
    'run_project_verus_xtask',
    # error_parser
    'VerusErrorType',
    'VERUS_ERROR_TYPES',
    'parse_verus_errors',
    'group_errors_by_type',
    'sort_grouped_errors_by_priority',
    'extract_priority_errors',
    'extract_errors_for_planner',
    # selector
    'summarize_eval',
    'is_target_reached',
    'has_repair_progress',
    'select_best_compilable_attempt',
    'compare_evals',
    # batch_evaluator
    'evaluate_projects',
    'select_best_project',
    'copy_best_project',
    'evaluate_and_select_best',
    # range
    'compute_function_range_in_project',
]

