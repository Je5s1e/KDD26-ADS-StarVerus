"""
评估结果选择策略模块

提供评估结果的辅助函数和最优选择策略。
"""

from typing import Dict, List, Optional, Any


def summarize_eval(result: Dict[str, Any]) -> Dict[str, Any]:
    """
    从评估结果中抽取关键字段，保持与现有字段一致。
    
    Args:
        result: evaluate_project 返回的完整结果
    
    Returns:
        包含 errors_count/verified_count/is_compilable/is_verified 的字典
    """
    return {
        "errors_count": result.get("errors_count", -1),
        "verified_count": result.get("verified_count", -1),
        "is_compilable": result.get("is_compilable", False),
        "is_verified": result.get("is_verified", False),
    }


def is_target_reached(eval_summary: Dict[str, Any]) -> bool:
    """
    判断是否达标（可编译且 errors=0）。
    
    Args:
        eval_summary: 评估摘要
    
    Returns:
        是否达标
    """
    return (
        eval_summary.get("is_compilable", False) and 
        eval_summary.get("errors_count", -1) == 0
    )


def has_repair_progress(
    prev_eval: Dict[str, Any],
    new_eval: Dict[str, Any],
    best_verified_so_far: int,
) -> bool:
    """
    判断修复是否有进展。
    
    进展条件：
    1. 从不可编译到可编译
    2. 可编译且 errors 下降
    3. 可编译且 errors 相同但 verified 上升（超过历史最优）
    
    Args:
        prev_eval: 上一轮评估结果
        new_eval: 本轮评估结果
        best_verified_so_far: 历史最优 verified 数量
    
    Returns:
        是否有进展
    """
    prev_compilable = prev_eval.get("is_compilable", False)
    prev_errors = prev_eval.get("errors_count", -1)
    
    new_compilable = new_eval.get("is_compilable", False)
    new_errors = new_eval.get("errors_count", -1)
    new_verified = new_eval.get("verified_count", -1)
    
    # 从不可编译到可编译
    if not prev_compilable and new_compilable:
        return True
    
    # 可编译且 errors 下降
    if new_compilable and prev_errors > 0 and new_errors >= 0 and new_errors < prev_errors:
        return True
    
    # 可编译且 errors 相同但 verified 上升
    if new_compilable and new_errors == prev_errors and new_verified > best_verified_so_far:
        return True
    
    return False


def select_best_compilable_attempt(all_attempts: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    从所有尝试中选择最优可编译版本。
    
    排序规则：verified 降序、errors 升序；同质量时选最后插入（最新结果）。
    
    Args:
        all_attempts: 所有尝试记录列表，每项包含 {"source", "code", "eval"}
    
    Returns:
        最优可编译版本，若无可编译版本返回 None
    """
    # 带插入位置编号，用于同质量时偏好最后插入的候选
    compilable_attempts = [
        (pos, a) for pos, a in enumerate(all_attempts) if a["eval"].get("is_compilable", False)
    ]
    
    if not compilable_attempts:
        return None
    
    # 按 verified 降序、errors 升序、插入位置降序（同质量选最后一个）
    compilable_attempts.sort(key=lambda pa: (
        -pa[1]["eval"].get("verified_count", -1),
        pa[1]["eval"].get("errors_count", float('inf')) if pa[1]["eval"].get("errors_count", -1) >= 0 else float('inf'),
        -pa[0],  # 同质量时，插入位置越靠后越优先
    ))
    
    return compilable_attempts[0][1]


def compare_evals(eval1: Dict[str, Any], eval2: Dict[str, Any]) -> int:
    """
    比较两个评估结果，返回更优的那个。
    
    比较规则：
    1. 可编译优先于不可编译
    2. verified 多优先
    3. errors 少优先
    
    Args:
        eval1: 第一个评估结果
        eval2: 第二个评估结果
    
    Returns:
        -1 表示 eval1 更优，1 表示 eval2 更优，0 表示相同
    """
    # 可编译性比较
    comp1 = eval1.get("is_compilable", False)
    comp2 = eval2.get("is_compilable", False)
    
    if comp1 and not comp2:
        return -1
    if comp2 and not comp1:
        return 1
    
    # 如果都不可编译，视为相同
    if not comp1 and not comp2:
        return 0
    
    # 都可编译时，先比较 verified，再比较 errors
    ver1 = eval1.get("verified_count", -1)
    ver2 = eval2.get("verified_count", -1)

    if ver1 > ver2:
        return -1
    if ver2 > ver1:
        return 1

    err1 = eval1.get("errors_count", -1)
    err2 = eval2.get("errors_count", -1)
    
    # 处理 -1（无效值）
    if err1 < 0:
        err1 = float('inf')
    if err2 < 0:
        err2 = float('inf')
    
    if err1 < err2:
        return -1
    if err2 < err1:
        return 1
    
    return 0


def is_compilable(eval_result: Dict[str, Any]) -> bool:
    """
    检查评估结果是否表示可编译
    
    Args:
        eval_result: 评估结果
    
    Returns:
        是否可编译
    """
    return eval_result.get("is_compilable", False)


def is_verified(eval_result: Dict[str, Any]) -> bool:
    """
    检查评估结果是否表示完全验证通过
    
    Args:
        eval_result: 评估结果
    
    Returns:
        是否完全验证通过
    """
    return eval_result.get("is_verified", False)


def get_errors_count(eval_result: Dict[str, Any]) -> int:
    """
    获取错误数量
    
    Args:
        eval_result: 评估结果
    
    Returns:
        错误数量（-1 表示无效）
    """
    return eval_result.get("errors_count", -1)


def get_verified_count(eval_result: Dict[str, Any]) -> int:
    """
    获取验证通过数量
    
    Args:
        eval_result: 评估结果
    
    Returns:
        验证通过数量（-1 表示无效）
    """
    return eval_result.get("verified_count", -1)
