from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class RoundPatchOutput:
    repaired_code: Optional[str]
    error_type: str
    formatted_errors: str
    planner_messages: List[Dict[str, Any]]
    planner_text: Optional[str]
    planner_parse_ok: bool
    planner_obj: Optional[Dict[str, Any]]
    repairer_messages: List[Dict[str, Any]]
    repairer_raw: str
    execution_plan: str
    execution_plan_l1: str
    do_not: str
    patch_messages: List[Dict[str, Any]]
    patch_raw_response: Optional[str]
    patch_raw_responses: List[str]
    patch_candidates_extracted: List[str]
    patch_n: int
    planner_skipped: bool = False
    planner_skip_reason: Optional[str] = None


def execute_round_patch(
    *,
    planner_fallback_enabled: bool,
    planner_fallback_scope: str,
    planner_fallback_priority: List[str],
    planner_fallback_unknown_as_other: bool,
    planner_fallback_emit_stub: bool,
    repairer_model: str,
    actor_model: str,
    planner_model: str,
    temperature: Optional[float],
    history_rounds: List[Dict[str, Any]],
    current_code: str,
    current_stdout: str,
    current_stderr: str,
    planner_context: Optional[str],
    current_project_dir: str,
    additional_replacements: Dict[str, str],
    context_filename: str,
    use_start_line: Optional[int],
    use_end_line: Optional[int],
    aux_ranges: Optional[List[Tuple[int, int]]],
    patch_n: int,
):
    """
    执行单轮三阶段修复或 planner-fallback 分支。
    """
    from core.repair.orchestrator import (
        perform_multistage_repair,
        perform_multistage_repair_without_planner,
    )

    if planner_fallback_enabled:
        from core.repair.planner_fallback import select_priority_error

        if planner_fallback_scope == "project":
            target_file = None
            scope_start = None
            scope_end = None
        elif planner_fallback_scope == "file":
            target_file = context_filename
            scope_start = None
            scope_end = None
        else:
            target_file = context_filename
            scope_start = use_start_line
            scope_end = use_end_line

        error_type, _errors_list, formatted_errors = select_priority_error(
            stdout=current_stdout,
            stderr=current_stderr,
            target_file=target_file,
            start_line=scope_start,
            end_line=scope_end,
            aux_ranges=aux_ranges,
            priority_list=planner_fallback_priority,
            unknown_as_other=planner_fallback_unknown_as_other,
        )

        planner_messages: List[Dict[str, Any]] = []
        planner_text: Optional[str] = None
        if planner_fallback_emit_stub:
            planner_messages = [
                {"role": "system", "content": "Planner skipped (fallback)."},
                {"role": "user", "content": formatted_errors},
            ]
            planner_text = (
                f"[Planner Fallback] Selected error_type: {error_type}\n\n{formatted_errors}"
            )

        planner_parse_ok = False
        planner_obj = None
        planner_skipped = True
        planner_skip_reason = "planner_fallback"
        (
            repaired_code,
            error_type,
            formatted_errors,
            repairer_messages,
            repairer_raw,
            execution_plan,
            execution_plan_l1,
            do_not,
            patch_messages,
            patch_raw_response,
            patch_raw_responses,
            patch_candidates_extracted,
        ) = perform_multistage_repair_without_planner(
            code=current_code,
            error_type=error_type,
            formatted_errors=formatted_errors,
            repairer_model_name=repairer_model,
            actor_model_name=actor_model,
            history=history_rounds,
            temperature=temperature,
            context_content=planner_context,
            project_dir=current_project_dir,
            additional_replacements=additional_replacements,
            explore_mode=False,
            stderr=current_stderr,
            patch_n=patch_n,
        )
    else:
        (
            repaired_code,
            error_type,
            formatted_errors,
            planner_messages,
            planner_text,
            planner_parse_ok,
            planner_obj,
            repairer_messages,
            repairer_raw,
            execution_plan,
            execution_plan_l1,
            do_not,
            patch_messages,
            patch_raw_response,
            patch_raw_responses,
            patch_candidates_extracted,
        ) = perform_multistage_repair(
            code=current_code,
            stdout=current_stdout,
            stderr=current_stderr,
            planner_model_name=planner_model,
            repairer_model_name=repairer_model,
            actor_model_name=actor_model,
            history=history_rounds,
            temperature=temperature,
            context_content=planner_context,
            project_dir=current_project_dir,
            target_file=context_filename,
            start_line=use_start_line,
            end_line=use_end_line,
            aux_ranges=aux_ranges,
            additional_replacements=additional_replacements,
            explore_mode=False,
            patch_n=patch_n,
        )
        planner_skipped = False
        planner_skip_reason = None

    return RoundPatchOutput(
        repaired_code=repaired_code,
        error_type=error_type,
        formatted_errors=formatted_errors,
        planner_messages=planner_messages,
        planner_text=planner_text,
        planner_parse_ok=planner_parse_ok,
        planner_obj=planner_obj,
        repairer_messages=repairer_messages,
        repairer_raw=repairer_raw,
        execution_plan=execution_plan,
        execution_plan_l1=execution_plan_l1,
        do_not=do_not,
        patch_messages=patch_messages,
        patch_raw_response=patch_raw_response,
        patch_raw_responses=patch_raw_responses,
        patch_candidates_extracted=patch_candidates_extracted,
        patch_n=patch_n,
        planner_skipped=planner_skipped,
        planner_skip_reason=planner_skip_reason,
    )
