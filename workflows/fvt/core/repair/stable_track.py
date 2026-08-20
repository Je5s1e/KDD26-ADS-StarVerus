from typing import Any, Dict, Optional, Tuple

from core.repair.repair_types import TrackState


def is_compilation_regression(
    prev_eval: Optional[Dict[str, Any]],
    new_eval: Optional[Dict[str, Any]],
) -> bool:
    """判断是否发生编译退化（可编译 -> 不可编译）。"""
    prev_is_compilable = bool((prev_eval or {}).get("is_compilable", False))
    new_is_compilable = bool((new_eval or {}).get("is_compilable", False))
    return prev_is_compilable and (not new_is_compilable)


def should_revert_to_last_compilable(
    current_eval: Dict[str, Any],
    last_compilable_state: Optional[TrackState],
) -> bool:
    """当已有可编译锚点且当前状态不可编译时，需要回退。"""
    current_is_compilable = bool((current_eval or {}).get("is_compilable", False))
    return (last_compilable_state is not None) and (not current_is_compilable)


def update_stable_state_after_round(
    *,
    current_eval: Dict[str, Any],
    new_eval: Dict[str, Any],
    repaired_code: str,
    verus_stdout_after: str,
    verus_stderr_after: str,
    attempt_project_dir: str,
    stable_state: TrackState,
    last_compilable_state: Optional[TrackState],
    best_errors_so_far: int,
    best_verified_so_far: int,
    candidate_manager,
    attempt_id: str,
    round_no: int,
    logger,
) -> Tuple[TrackState, Optional[TrackState], int, int, str, bool]:
    """
    更新 Stable 轨状态，并返回：
    - stable_state
    - last_compilable_state
    - best_errors_so_far
    - best_verified_so_far
    - result_str
    - compilation_regression
    """
    new_is_compilable = bool(new_eval.get("is_compilable", False))
    compilation_regression = False

    if new_is_compilable:
        new_errors = int(new_eval.get("errors_count", -1))
        new_verified = int(new_eval.get("verified_count", -1))
        if new_errors >= 0 and (best_errors_so_far < 0 or new_errors < best_errors_so_far):
            best_errors_so_far = new_errors
        if new_verified > best_verified_so_far:
            best_verified_so_far = new_verified

        result_str = "Stable Track Updated"
        stable_state = TrackState(
            code=repaired_code,
            eval=new_eval,
            stdout=verus_stdout_after,
            stderr=verus_stderr_after,
            project_dir=attempt_project_dir,
        )
        last_compilable_state = stable_state
        return (
            stable_state,
            last_compilable_state,
            best_errors_so_far,
            best_verified_so_far,
            result_str,
            compilation_regression,
        )

    if is_compilation_regression(current_eval, new_eval):
        compilation_regression = True
        logger.warning(f"    [Regression] Round {round_no} broke compilation")
        if candidate_manager.attempts:
            last_attempt = candidate_manager.attempts[-1]
            if last_attempt.source == attempt_id:
                last_attempt.compilation_regression = True
                last_attempt.note = (
                    "Compilation regression: changed from compilable to non-compilable"
                )
        logger.info("    [Regression] Reverting to last compilable stable state")
        result_str = "Compilation Regression - Reverted to Stable"
        if last_compilable_state is not None:
            stable_state = last_compilable_state
        return (
            stable_state,
            last_compilable_state,
            best_errors_so_far,
            best_verified_so_far,
            result_str,
            compilation_regression,
        )

    logger.info(
        f"    [Stable Track] Round {round_no} still non-compilable, continuing on Stable"
    )
    result_str = "Stable Track Continued (Non-Compilable)"
    stable_state = TrackState(
        code=repaired_code,
        eval=new_eval,
        stdout=verus_stdout_after,
        stderr=verus_stderr_after,
        project_dir=attempt_project_dir,
    )
    return (
        stable_state,
        last_compilable_state,
        best_errors_so_far,
        best_verified_so_far,
        result_str,
        compilation_regression,
    )

