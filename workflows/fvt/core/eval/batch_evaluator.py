"""
批量评估模块

提供对多个项目的批量评估和最佳项目选择功能。
"""

import os
import shutil
import logging
from typing import Dict, List, Optional, Tuple

from core.eval.verus_runner import evaluate_project


def evaluate_projects(
    projects_dir: str,
    logger: Optional[logging.Logger] = None
) -> List[Dict]:
    """
    批量评估目录下的所有 project_X 项目
    
    Args:
        projects_dir: 包含 project_0, project_1, ... 的目录
        logger: 可选的日志记录器
    
    Returns:
        评估结果列表，按项目编号排序
    """
    results = []
    
    # 查找所有 project_X 目录
    project_dirs = []
    for name in os.listdir(projects_dir):
        if name.startswith('project_') and not name.endswith('_best'):
            full_path = os.path.join(projects_dir, name)
            if os.path.isdir(full_path):
                project_dirs.append(full_path)
    
    # 按项目编号排序
    project_dirs.sort(key=lambda x: int(os.path.basename(x).split('_')[1]))
    
    for project_path in project_dirs:
        if logger:
            logger.info(f"评估项目: {os.path.basename(project_path)}")
        
        result = evaluate_project(project_path)
        results.append(result)
        
        if logger:
            logger.info(f"  verified={result['verified_count']}, errors={result['errors_count']}, "
                       f"compilable={result['is_compilable']}, verified={result['is_verified']}")
    
    return results


def select_best_project(
    projects_dir: str,
    logger: Optional[logging.Logger] = None
) -> Tuple[Optional[str], Optional[Dict]]:
    """
    根据评估结果选择最佳项目
    
    选择策略：
    1. 优先选择 errors_count = 0 且 verified_count > 0 的项目（完全验证通过）
    2. 其次选择 errors_count 最少的项目
    3. 在 errors_count 相同的情况下，选择 verified_count 最高的项目
    4. 如有平局，选择编号最小的项目（稳定性）
    
    Args:
        projects_dir: 包含 project_0, project_1, ... 的目录
        logger: 可选的日志记录器
    
    Returns:
        (best_project_path, eval_result) 或 (None, None) 如果没有项目
    """
    results = evaluate_projects(projects_dir, logger)
    
    if not results:
        if logger:
            logger.warning(f"目录 {projects_dir} 下没有找到任何项目")
        return None, None
    
    # 排序：errors_count 升序（-1 视为最大），verified_count 降序
    def sort_key(r):
        errors = r['errors_count'] if r['errors_count'] >= 0 else float('inf')
        verified = r['verified_count'] if r['verified_count'] >= 0 else -1
        # 提取项目编号用于平局情况
        project_num = int(r['project_name'].split('_')[1])
        return (errors, -verified, project_num)
    
    results_sorted = sorted(results, key=sort_key)
    best = results_sorted[0]
    
    if logger:
        logger.info(f"========== 评估结果汇总 ==========")
        for r in results:
            status = "✓" if r['is_verified'] else "✗"
            logger.info(f"  {r['project_name']}: {status} verified={r['verified_count']}, errors={r['errors_count']}")
        logger.info(f"最佳项目: {best['project_name']} (verified={best['verified_count']}, errors={best['errors_count']})")
    
    return best['project_path'], best


def copy_best_project(
    best_project_path: str,
    output_dir: str,
    suffix: str = '_best'
) -> str:
    """
    将最佳项目复制到指定目录，添加 _best 后缀
    
    Args:
        best_project_path: 最佳项目路径
        output_dir: 输出目录
        suffix: 后缀名，默认为 '_best'
    
    Returns:
        复制后的项目路径
    """
    project_name = os.path.basename(best_project_path)
    best_output_path = os.path.join(output_dir, f"{project_name}{suffix}")
    
    if os.path.exists(best_output_path):
        shutil.rmtree(best_output_path)
    
    shutil.copytree(best_project_path, best_output_path)
    return best_output_path


def evaluate_and_select_best(
    projects_dir: str,
    logger: Optional[logging.Logger] = None
) -> Tuple[Optional[str], Optional[Dict]]:
    """
    评估目录下的所有项目并选择最佳项目，同时复制最佳项目
    
    Args:
        projects_dir: 包含 project_0, project_1, ... 的目录
        logger: 可选的日志记录器
    
    Returns:
        (best_project_copied_path, eval_result) 或 (None, None) 如果没有项目
    """
    best_path, best_result = select_best_project(projects_dir, logger)
    
    if best_path is None:
        return None, None
    
    # 复制最佳项目到同目录，添加 _best 后缀
    best_copied_path = copy_best_project(best_path, projects_dir)
    
    if logger:
        logger.info(f"已复制最佳项目到: {best_copied_path}")
    
    return best_copied_path, best_result
