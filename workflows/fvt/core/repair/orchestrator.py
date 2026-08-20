"""
修复编排模块

提供三阶段修复流程的编排：Planner -> Repairer -> Actor。
"""

from typing import Dict, List, Optional, Any, Tuple

from llm.generator import (
    call_planner_llm,
    call_repairer_llm,
    call_actor_llm,
    call_actor_llm_n,
)
from llm.prompts.planner import build_planner_prompt, parse_and_validate_planner_json
from llm.prompts.repairer import build_repairer_prompt, split_two_level_plan
from llm.prompts.actor import build_actor_prompt
from llm.extractors.code_extractor import extract_code_from_response
from core.eval.error_parser import extract_priority_errors, extract_errors_for_planner


def perform_multistage_repair(
    code: str,
    stdout: str,
    stderr: str,
    planner_model_name: str,
    actor_model_name: str,
    repairer_model_name: Optional[str] = None,
    history: Optional[List[Dict[str, Any]]] = None,
    temperature: Optional[float] = None,
    context_content: Optional[str] = None,
    project_dir: Optional[str] = None,
    target_file: Optional[str] = None,
    start_line: Optional[int] = None,
    end_line: Optional[int] = None,
    aux_ranges: Optional[List[Tuple[int, int]]] = None,
    additional_replacements: Optional[Dict[str, str]] = None,
    explore_mode: bool = False,
    patch_n: int = 1,
) -> Tuple[
    Optional[str],  # repaired_code
    str,            # error_type
    str,            # formatted_errors
    List[Dict[str, str]],  # planner_messages
    Optional[str],  # planner_text
    bool,           # planner_parse_ok
    Optional[Dict[str, Any]],  # planner_obj (parsed JSON dict)
    List[Dict[str, str]],  # repairer_messages
    Optional[str],  # repairer_raw (original LLM output)
    Optional[str],  # execution_plan (L2 for actor, not truncated)
    Optional[str],  # execution_plan_l1 (for history, ≤600 chars)
    str,            # do_not (Repairer [DO_NOT] section)
    List[Dict[str, str]],  # patch_messages
    Optional[str],  # patch_raw_response (first one)
    List[str],      # patch_raw_responses
    List[str],      # patch_candidates_extracted
]:
    """
    三阶段修复：Planner -> Repairer -> Actor。
    
    Args:
        code: 待修复的代码
        stdout: Verus 标准输出
        stderr: Verus 标准错误输出
        planner_model_name: Planner 模型名称
        actor_model_name: Actor 模型名称
        repairer_model_name: Repairer 模型名称（默认使用 Planner 模型）
        history: 历史修复轮次记录
        temperature: LLM 温度参数
        context_content: 上下文内容
        project_dir: 项目目录
        target_file: 目标文件路径（用于过滤错误）
        start_line: 起始行号
        end_line: 结束行号
        aux_ranges: 附加范围列表（如 SPEC_AUX marker 行段）
        additional_replacements: 额外的占位符替换
        explore_mode: 兼容参数（用于调整 repairer prompt 语气，默认关闭）
        patch_n: Actor 阶段候选数量（默认 1）
    
    Returns:
        (repaired_code, error_type, formatted_errors, 
         planner_messages, planner_text, planner_parse_ok,
         planner_obj, repairer_messages, repairer_raw,
         execution_plan, execution_plan_l1, do_not,
         patch_messages, patch_raw_response,
         patch_raw_responses, patch_candidates_extracted)
    """
    # 1) 抽取错误
    primary_error_type, _errors_list, primary_formatted_errors = extract_priority_errors(
        stdout,
        stderr,
        target_file=target_file,
        start_line=start_line,
        end_line=end_line,
        aux_ranges=aux_ranges,
    )
    planner_errors_text = extract_errors_for_planner(
        stdout,
        stderr,
        target_file=target_file,
        start_line=start_line,
        end_line=end_line,
        aux_ranges=aux_ranges,
        top_k_types=6,
        max_per_type=3,
        max_chars=10000,
        include_code_for_primary=False,
    )

    # 2) Planner 阶段
    planner_messages = build_planner_prompt(
        code=code,
        errors_text=planner_errors_text,
        error_type=primary_error_type,
        context_content=context_content or "",
        additional_replacements=additional_replacements,
    )
    planner_text = call_planner_llm(planner_messages, planner_model_name, temperature)
    planner_parse_ok = False
    planner_obj = None
    if planner_text is not None:
        planner_parse_ok, planner_obj = parse_and_validate_planner_json(planner_text)

    # 选择补丁目标类型
    patch_target_error_type = primary_error_type
    if planner_obj:
        fix_order = planner_obj.get("fix_order")
        if fix_order and isinstance(fix_order, list) and len(fix_order) > 0:
            first_fix_type = fix_order[0]
            if first_fix_type and isinstance(first_fix_type, str) and first_fix_type.strip():
                patch_target_error_type = first_fix_type.strip()
        elif "root_cause_error_type" in planner_obj:
            root_cause_type = planner_obj.get("root_cause_error_type")
            if root_cause_type and isinstance(root_cause_type, str) and root_cause_type.strip():
                patch_target_error_type = root_cause_type.strip()

    # 若 Planner 切换了目标类型，重新抽取该类型对应的错误文本，
    # 保证 Repairer/Actor 的 $ERRORS 与 $ERROR_TYPE 指向同一类错误。
    if patch_target_error_type != primary_error_type:
        _, _, patch_formatted_errors = extract_priority_errors(
            stdout,
            stderr,
            target_file=target_file,
            start_line=start_line,
            end_line=end_line,
            aux_ranges=aux_ranges,
            force_error_type=patch_target_error_type,
        )
    else:
        patch_formatted_errors = primary_formatted_errors

    # 3) Repairer 阶段
    repairer_messages = build_repairer_prompt(
        code=code,
        errors_text=patch_formatted_errors,
        error_type=patch_target_error_type,
        planner_obj=planner_obj,
        history=history or [],
        context_content=context_content or "",
        additional_replacements=additional_replacements,
        explore_mode=explore_mode,
        stderr=stderr or "",
        project_dir=project_dir,
    )

    repairer_model = repairer_model_name or planner_model_name
    repairer_raw = call_repairer_llm(repairer_messages, repairer_model, temperature)
    
    # 解析二层 plan：L1 给 history（短），L2 给 actor（完整）
    do_not = ""
    if repairer_raw:
        execution_plan_l1, execution_plan_l2, do_not = split_two_level_plan(repairer_raw)
    else:
        execution_plan_l1 = ""
        execution_plan_l2 = ""
    
    # L2 作为 execution_plan 给 actor（不裁剪）
    execution_plan = execution_plan_l2 if execution_plan_l2 else repairer_raw
    if not execution_plan:
        execution_plan = "Analyze errors and fix with specs/ghost/proof changes based on planner output and history."
        execution_plan_l1 = execution_plan  # fallback 时 L1 与 L2 相同

    # 4) Actor 阶段（使用 L2/完整 plan）
    patch_messages = build_actor_prompt(
        code=code,
        errors_text=patch_formatted_errors,
        execution_plan=execution_plan,
        additional_replacements=additional_replacements,
    )
    patch_raw_responses: List[str] = []
    if patch_n and patch_n > 1:
        patch_raw_responses = call_actor_llm_n(
            patch_messages, actor_model_name, n=patch_n, temperature=temperature
        )
    else:
        raw_response = call_actor_llm(patch_messages, actor_model_name, temperature)
        if raw_response is not None:
            patch_raw_responses = [raw_response]

    if not patch_raw_responses:
        return (
            None,
            patch_target_error_type,
            patch_formatted_errors,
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
            None,
            [],
            [],
        )

    patch_candidates_extracted = [
        extract_code_from_response(r) for r in patch_raw_responses
    ]
    raw_response = patch_raw_responses[0] if patch_raw_responses else None
    repaired_code = patch_candidates_extracted[0] if patch_candidates_extracted else None
    return (
        repaired_code,
        patch_target_error_type,
        patch_formatted_errors,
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
        raw_response,
        patch_raw_responses,
        patch_candidates_extracted,
    )


def perform_multistage_repair_without_planner(
    code: str,
    error_type: str,
    formatted_errors: str,
    actor_model_name: str,
    repairer_model_name: Optional[str] = None,
    history: Optional[List[Dict[str, Any]]] = None,
    temperature: Optional[float] = None,
    context_content: Optional[str] = None,
    project_dir: Optional[str] = None,
    additional_replacements: Optional[Dict[str, str]] = None,
    explore_mode: bool = False,
    stderr: str = "",
    patch_n: int = 1,
) -> Tuple[
    Optional[str],  # repaired_code
    str,            # error_type
    str,            # formatted_errors
    List[Dict[str, str]],  # repairer_messages
    Optional[str],  # repairer_raw
    Optional[str],  # execution_plan
    Optional[str],  # execution_plan_l1
    str,            # do_not (Repairer [DO_NOT] section)
    List[Dict[str, str]],  # patch_messages
    Optional[str],  # patch_raw_response (first one)
    List[str],      # patch_raw_responses
    List[str],      # patch_candidates_extracted
]:
    """
    跳过 Planner LLM，仅执行 Repairer -> Actor。
    
    Args:
        patch_n: Actor 阶段候选数量（默认 1）
    """
    repairer_messages = build_repairer_prompt(
        code=code,
        errors_text=formatted_errors,
        error_type=error_type,
        planner_obj=None,
        history=history or [],
        context_content=context_content or "",
        additional_replacements=additional_replacements,
        explore_mode=explore_mode,
        stderr=stderr or "",
        project_dir=project_dir,
    )

    repairer_model = repairer_model_name or actor_model_name
    repairer_raw = call_repairer_llm(repairer_messages, repairer_model, temperature)

    do_not = ""
    if repairer_raw:
        execution_plan_l1, execution_plan_l2, do_not = split_two_level_plan(repairer_raw)
    else:
        execution_plan_l1 = ""
        execution_plan_l2 = ""

    execution_plan = execution_plan_l2 if execution_plan_l2 else repairer_raw
    if not execution_plan:
        execution_plan = "Analyze errors and fix with specs/ghost/proof changes based on history."
        execution_plan_l1 = execution_plan

    patch_messages = build_actor_prompt(
        code=code,
        errors_text=formatted_errors,
        execution_plan=execution_plan,
        additional_replacements=additional_replacements,
    )
    patch_raw_responses: List[str] = []
    if patch_n and patch_n > 1:
        patch_raw_responses = call_actor_llm_n(
            patch_messages, actor_model_name, n=patch_n, temperature=temperature
        )
    else:
        raw_response = call_actor_llm(patch_messages, actor_model_name, temperature)
        if raw_response is not None:
            patch_raw_responses = [raw_response]

    if not patch_raw_responses:
        return (
            None,
            error_type,
            formatted_errors,
            repairer_messages,
            repairer_raw,
            execution_plan,
            execution_plan_l1,
            do_not,
            patch_messages,
            None,
            [],
            [],
        )

    patch_candidates_extracted = [
        extract_code_from_response(r) for r in patch_raw_responses
    ]
    raw_response = patch_raw_responses[0] if patch_raw_responses else None
    repaired_code = patch_candidates_extracted[0] if patch_candidates_extracted else None
    return (
        repaired_code,
        error_type,
        formatted_errors,
        repairer_messages,
        repairer_raw,
        execution_plan,
        execution_plan_l1,
        do_not,
        patch_messages,
        raw_response,
        patch_raw_responses,
        patch_candidates_extracted,
    )
