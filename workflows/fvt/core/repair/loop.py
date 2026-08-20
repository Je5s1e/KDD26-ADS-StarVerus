"""
修复循环模块

对单个候选代码执行多轮修复，采用"编译优先"策略和单轨机制。

核心策略：
1. 编译优先：优先保持可编译版本作为修复锚点
2. 单轨机制：使用三阶段修复（Planner -> Repairer -> Actor）

修复模式：
- 三阶段修复：完整的 Planner -> Repairer -> Actor 流程，用于逻辑错误修复

预算控制：
- max_rounds：Stable 轨最大轮次（仅统计三阶段修复）

停止条件：
- 达标：可编译且目标函数无错误
- Stable 轮次用尽：达到 max_rounds 上限
"""

import os.path as osp
import json
import logging
from typing import Optional, Dict, Any, List

from core.repair.candidate import CandidateEval, CandidateManager
from core.repair.history import RepairHistory
from core.repair.repair_loop_config import RepairLoopConfig
from core.repair.repair_round_executor import execute_round_patch
from core.repair.repair_types import RepairContext, RepairResult, TrackState
from core.repair.stable_track import (
    is_compilation_regression as _is_compilation_regression_impl,
    should_revert_to_last_compilable,
    update_stable_state_after_round,
)


def _is_compilation_regression(
    prev_eval: Optional[Dict[str, Any]],
    new_eval: Optional[Dict[str, Any]],
) -> bool:
    return _is_compilation_regression_impl(prev_eval=prev_eval, new_eval=new_eval)


class RepairLoop:
    """
    修复循环执行器
    
    实现"编译优先"策略和 Stable 单轨机制，对单个候选代码执行多轮修复。
    
    工作流程：
    1. 初始化：检查是否已达标，初始化 Stable 状态
    2. 循环修复：
       a. 选择 Stable 状态
       b. 执行三阶段修复并评估结果
       c. 更新 Stable 状态
    3. 终止：达标、轮次用尽或预算耗尽
    
    关键状态：
    - stable_state: Stable 轨当前状态（始终保持可编译版本）
    - last_compilable_state: 最近可编译版本（用于 Stable 轨回退保护）
    - stable_rounds_used: Stable 轨已用轮次（仅统计三阶段修复）
    """
    
    def __init__(
        self,
        config: Dict[str, Any],
        logger: logging.Logger,
        planner_model: str,
        repairer_model: str,
        actor_model: str,
        temperature: Optional[float] = None,
    ):
        """
        Args:
            config: 修复配置（包含 max_rounds 等）
            logger: 日志记录器
            planner_model: Planner 模型名称
            repairer_model: Repairer 模型名称
            actor_model: Actor 模型名称
            temperature: LLM 温度参数
        """
        loop_cfg = RepairLoopConfig.from_mapping(config)
        self.max_rounds = loop_cfg.max_rounds
        self.logger = logger
        self.planner_model = planner_model
        self.repairer_model = repairer_model
        self.actor_model = actor_model
        self.temperature = temperature
        self.actor_candidates_enabled = loop_cfg.actor_candidates_enabled
        self.num_actor_candidates = loop_cfg.num_actor_candidates
        self.planner_fallback_enabled = loop_cfg.planner_fallback_enabled
        self.planner_fallback_priority = loop_cfg.planner_fallback_priority
        self.planner_fallback_unknown_as_other = loop_cfg.planner_fallback_unknown_as_other
        self.planner_fallback_emit_stub = loop_cfg.planner_fallback_emit_stub
        self.planner_fallback_scope = loop_cfg.planner_fallback_scope
    
    def run(
        self,
        candidate: CandidateEval,
        initial_eval: Dict[str, Any],
        initial_stdout: str,
        initial_stderr: str,
        context: RepairContext,
        candidate_manager: CandidateManager,
    ) -> RepairResult:
        """
        对单个候选执行修复循环（轻量双轨机制）
        
        Args:
            candidate: 候选评估结果
            initial_eval: 初始评估字典
            initial_stdout: 初始 Verus stdout
            initial_stderr: 初始 Verus stderr
            context: 修复上下文
            candidate_manager: 候选管理器（用于记录所有尝试）
        
        Returns:
            修复结果
        """
        from core.repair.utils import (
            evaluate_repaired_in_tmp,
            save_attempt_llm_bundle, save_attempt_meta,
            save_actor_candidates, select_best_eval_item,
            check_function_clean, compute_spec_aux_range_in_project,
        )
        from core.eval.error_parser import parse_verus_errors
        from core.eval.range import compute_function_range_in_project
        from llm.context.context_builder import get_context_files_with_filter
        
        cand_idx = candidate.idx
        
        # ========== 初始化阶段 ==========
        # 1. 初始化历史记录器
        history = RepairHistory(
            context.per_func_tmp_root,
            cand_idx,
            self.logger,
            seed_rounds=context.history_seed,
        )
        history.record_initial_state(
            initial_eval, candidate.code, initial_stdout, initial_stderr,
            title=context.initial_state_title,
        )
        
        # 2. 检查是否已达标（提前退出）
        initial_project_dir = osp.join(context.per_func_tmp_root, f"cand_{cand_idx}")
        is_clean = self._check_if_clean(
            initial_eval, initial_project_dir, context,
            candidate.code, initial_stdout, initial_stderr
        )
        
        if is_clean:
            self.logger.info(f"    [Success] cand_{cand_idx} reached target (compilable & clean)")
            return RepairResult(
                reached_target=True,
                final_code=candidate.code,
                final_eval=initial_eval,
                repair_rounds=history.get_rounds(),
                result_type="Success",
            )
        
        # 3. 初始化双轨状态
        # Stable 轨：主推进轨，初始状态为候选代码
        stable_state = TrackState(
            code=candidate.code,
            eval=initial_eval,
            stdout=initial_stdout,
            stderr=initial_stderr,
            project_dir=initial_project_dir,
        )
        
        # 最近可编译版本：用于 Stable 轨回退保护
        last_compilable_state: Optional[TrackState] = (
            stable_state if initial_eval.get("is_compilable", False) else None
        )
        
        # 进展追踪：用于判断是否更新 best 指标
        best_errors_so_far = initial_eval.get("errors_count", -1)
        best_verified_so_far = initial_eval.get("verified_count", -1)
        
        # Stable 轨已使用轮次：仅统计三阶段修复
        stable_rounds_used = 0
        
        # ========== 修复循环 ==========
        while stable_rounds_used < self.max_rounds:
            # 轮次编号：用于日志和产物命名
            round_no = len(history.get_rounds()) + 1
            
            # ========== 步骤 1: 选择 Stable 轨状态 ==========
            current_code = stable_state.code
            current_eval = stable_state.eval
            current_stdout = stable_state.stdout
            current_stderr = stable_state.stderr
            current_project_dir = stable_state.project_dir
            
            # ========== 步骤 2: Stable 轨不可编译保护 ==========
            # 如果 Stable 轨已存在可编译锚点但当前不可编译，说明发生了意外退化
            # 此时回退到最近可编译版本，重新开始
            if should_revert_to_last_compilable(
                current_eval=current_eval,
                last_compilable_state=last_compilable_state,
            ):
                self.logger.info(
                    "    [Stable Track] Non-compilable state detected; reverting to last compilable version"
                )
                stable_state = last_compilable_state
                continue

            # ========== 步骤 3: 日志记录 ==========
            stable_rounds_used += 1
            src = (getattr(candidate, "source", None) or "").strip()
            src_hint = f" [{src}]" if src else ""
            self.logger.info(
                f"    [Round {round_no}] [Stable Track] Attempting to repair cand_{cand_idx}{src_hint} "
                f"(Stable round {stable_rounds_used}/{self.max_rounds})"
            )
            
            # ========== 步骤 5: 准备修复环境 ==========
            # 检查 Verus 输出是否可用
            if not current_stdout and not current_stderr:
                self.logger.warning(f"    [WARN] No verus output available for repair, skipping")
                break
            
            # 确定修复模式和产物命名
            mode = "repair"
            if context.attempt_tag:
                attempt_id = f"{context.attempt_tag}{mode}_{round_no}"
            else:
                attempt_id = f"cand_{cand_idx}_{mode}_{round_no}"
            attempt_dir = osp.join(context.per_func_tmp_root, attempt_id)
            attempt_project_dir = osp.join(attempt_dir, "project")
            
            # 动态计算函数行范围（用于错误过滤）
            dyn_start_line, dyn_end_line = compute_function_range_in_project(
                project_dir=current_project_dir,
                filename=context.filename,
                func_code=current_code,
                func_name=context.func_name,
            )
            use_start_line = dyn_start_line if dyn_start_line is not None else (context.csv_start_line or None)
            use_end_line = dyn_end_line if dyn_end_line is not None else (context.csv_end_line or None)
            spec_aux_range = compute_spec_aux_range_in_project(
                current_project_dir, context.filename, context.func_name
            )
            aux_ranges = [spec_aux_range] if spec_aux_range else None
            
            # ========== 步骤 6: 执行修复 ==========
            patch_raw_responses: List[str] = []
            patch_candidates_extracted: List[str] = []
            multi_eval_result: Optional[Dict[str, Any]] = None
            multi_candidates_added = False
            selected_actor_idx: Optional[int] = None
            patch_n = 1
            # 三阶段修复模式：Planner -> Repairer -> Actor
            # 用于 Stable 轨的逻辑错误修复（默认假设代码已可编译）
            # 获取 Planner 上下文（用于 Planner 阶段）
            planner_context = None
            if context.csv_path:
                planner_context = get_context_files_with_filter(
                    current_project_dir, context.csv_path,
                    context.filename, context.func_name,
                    target_start_line=context.csv_start_line,
                )
                if not planner_context:
                    self.logger.warning("    [WARN] Context files (src/**/*.rs) not found")
            else:
                # 单文件场景：直接使用当前 rs 内容作为上下文
                planner_context = context.context_content

            # 方向一：首轮将规约对齐提示附加到 Planner 上下文
            if context.contract_alignment_hint and round_no == 1:
                contract_alignment_note = f"\n\n[Contract Alignment Notes]\nThe following issues were detected and fixed during contract alignment before Verus evaluation:\n{context.contract_alignment_hint}"
                if planner_context:
                    planner_context = planner_context + contract_alignment_note
                else:
                    planner_context = contract_alignment_note.lstrip()

            # 构建额外替换（用于 prompt 模板）
            additional_replacements = {
                "$CALLED_FUNCS": context.called_funcs_str,
            }
            patch_n = self.num_actor_candidates if self.actor_candidates_enabled else 1

            round_patch = execute_round_patch(
                planner_fallback_enabled=self.planner_fallback_enabled,
                planner_fallback_scope=self.planner_fallback_scope,
                planner_fallback_priority=self.planner_fallback_priority,
                planner_fallback_unknown_as_other=self.planner_fallback_unknown_as_other,
                planner_fallback_emit_stub=self.planner_fallback_emit_stub,
                repairer_model=self.repairer_model,
                actor_model=self.actor_model,
                planner_model=self.planner_model,
                temperature=self.temperature,
                history_rounds=history.get_rounds(),
                current_code=current_code,
                current_stdout=current_stdout,
                current_stderr=current_stderr,
                planner_context=planner_context,
                current_project_dir=current_project_dir,
                additional_replacements=additional_replacements,
                context_filename=context.filename,
                use_start_line=use_start_line,
                use_end_line=use_end_line,
                aux_ranges=aux_ranges,
                patch_n=patch_n,
            )
            repaired_code = round_patch.repaired_code
            error_type = round_patch.error_type
            formatted_errors = round_patch.formatted_errors
            planner_messages = round_patch.planner_messages
            planner_text = round_patch.planner_text
            planner_parse_ok = round_patch.planner_parse_ok
            planner_obj = round_patch.planner_obj
            planner_skipped = round_patch.planner_skipped
            planner_skip_reason = round_patch.planner_skip_reason
            repairer_messages = round_patch.repairer_messages
            repairer_raw = round_patch.repairer_raw
            execution_plan = round_patch.execution_plan
            execution_plan_l1 = round_patch.execution_plan_l1
            do_not_text = round_patch.do_not
            patch_messages = round_patch.patch_messages
            patch_raw_response = round_patch.patch_raw_response
            patch_raw_responses = round_patch.patch_raw_responses
            patch_candidates_extracted = round_patch.patch_candidates_extracted

            # ========== Actor 多候选评估与择优 ==========
            if self.actor_candidates_enabled and patch_n > 1:
                    candidate_records = []
                    eval_items = []
                    for cand_i, cand_code in enumerate(patch_candidates_extracted):
                        raw_resp = patch_raw_responses[cand_i] if cand_i < len(patch_raw_responses) else ""
                        note = ""
                        if not cand_code or not cand_code.strip():
                            note = "empty_extracted_code"
                            eval_result = {
                                "replace_ok": False,
                                "eval_summary": {
                                    "errors_count": -1,
                                    "verified_count": -1,
                                    "is_compilable": False,
                                    "is_verified": False,
                                },
                                "full_result": None,
                                "tmp_dir": "",
                            }
                        else:
                            cand_project_dir = osp.join(attempt_dir, f"actor_cand_{cand_i}")
                            eval_result = evaluate_repaired_in_tmp(
                                src_project_dir=context.project_dir,
                                tmp_dir=cand_project_dir,
                                filename=context.filename,
                                old_func_code=context.old_func_code,
                                repaired_code=cand_code,
                                save_eval_json=True,
                            )

                        eval_summary = eval_result["eval_summary"]
                        eval_items.append({
                            "candidate_idx": cand_i,
                            "errors_count": eval_summary.get("errors_count", -1),
                            "verified_count": eval_summary.get("verified_count", -1),
                            "is_compilable": eval_summary.get("is_compilable", False),
                            "is_verified": eval_summary.get("is_verified", False),
                        })
                        candidate_records.append({
                            "candidate_idx": cand_i,
                            "raw_response": raw_resp,
                            "extracted_code": cand_code or "",
                            "eval_result": eval_result,
                            "note": note,
                        })

                    best_item = select_best_eval_item(eval_items)
                    if best_item is not None:
                        selected_actor_idx = int(best_item.get("candidate_idx", 0))
                        selected_record = candidate_records[selected_actor_idx]
                        selected_code = selected_record.get("extracted_code", "")
                        repaired_code = selected_code if selected_code.strip() else None
                        patch_raw_response = selected_record.get("raw_response")
                        multi_eval_result = selected_record.get("eval_result")
                        if multi_eval_result and multi_eval_result.get("tmp_dir"):
                            attempt_project_dir = multi_eval_result.get("tmp_dir")
                    else:
                        repaired_code = None
                        patch_raw_response = None
                        multi_eval_result = None

                    # 记录多候选到候选管理器
                    for record in candidate_records:
                        eval_summary = record["eval_result"]["eval_summary"]
                        candidate_manager.add(CandidateEval(
                            idx=cand_idx,
                            code=record.get("extracted_code", ""),
                            errors_count=eval_summary.get("errors_count", -1),
                            verified_count=eval_summary.get("verified_count", -1),
                            is_compilable=eval_summary.get("is_compilable", False),
                            is_verified=eval_summary.get("is_verified", False),
                            source=f"{attempt_id}_cand_{record.get('candidate_idx')}",
                            replace_ok=record["eval_result"].get("replace_ok", False),
                            note=record.get("note", ""),
                        ))
                    multi_candidates_added = True

                    # 保存多候选产物摘要与原始输出
                    save_actor_candidates(
                        attempt_dir=attempt_dir,
                        candidates=[
                            {
                                "candidate_idx": r.get("candidate_idx"),
                                "raw_response": r.get("raw_response", ""),
                                "extracted_code": r.get("extracted_code", ""),
                                "eval_summary": r["eval_result"].get("eval_summary", {}),
                                "replace_ok": r["eval_result"].get("replace_ok", False),
                                "tmp_dir": r["eval_result"].get("tmp_dir", ""),
                                "note": r.get("note", ""),
                            }
                            for r in candidate_records
                        ],
                        selected_idx=selected_actor_idx,
                    )
            
            # ========== 步骤 7: 保存修复产物 ==========
            repairer_text_for_bundle = repairer_raw or execution_plan or ""
            save_attempt_llm_bundle(
                attempt_dir=attempt_dir,
                planner_messages=planner_messages,
                planner_text=planner_text,
                repairer_messages=repairer_messages,
                repairer_text=repairer_text_for_bundle,
                patch_messages=patch_messages,
                patch_response=patch_raw_response,
            )
            
            # ========== 步骤 8: 处理修复失败 ==========
            if repaired_code is None:
                self.logger.warning(
                    f"    [WARN] Round {round_no} Patch LLM call failed (attempt_id={attempt_id})"
                )
                history.record_round(
                    round_no, error_type, formatted_errors,
                    planner_text, planner_parse_ok,
                    None, None, "Patch LLM Failed",
                    tmp_dir="N/A",
                    explore_mode=False,
                    attempt_id=attempt_id,
                    mode=mode,
                    execution_plan=execution_plan,
                    execution_plan_l1=execution_plan_l1,
                    compilation_regression=False,
                    planner_json=planner_obj,
                    do_not=do_not_text,
                    planner_skipped=planner_skipped,
                    planner_skip_reason=planner_skip_reason,
                )
                save_attempt_meta(
                    attempt_dir,
                    {
                        "attempt_id": attempt_id,
                        "cand_idx": cand_idx,
                        "round_no": round_no,
                        "mode": mode,
                        "error_type": error_type,
                        "result": "Patch LLM Failed",
                        "tmp_dir": attempt_project_dir,
                        "tmp_dir_created": False,
                    },
                )
                continue
            
            # ========== 步骤 9: 评估修复结果 ==========
            # 在临时目录中替换函数并运行 Verus 验证
            if multi_eval_result is not None:
                eval_result = multi_eval_result
            else:
                eval_result = evaluate_repaired_in_tmp(
                    src_project_dir=context.project_dir,
                    tmp_dir=attempt_project_dir,
                    filename=context.filename,
                    old_func_code=context.old_func_code,
                    repaired_code=repaired_code,
                    save_eval_json=True,
                )
            
            # 处理函数替换失败
            if not eval_result["replace_ok"]:
                self.logger.warning(
                    f"    [WARN] Round {round_no} Function replacement failed (attempt_id={attempt_id})"
                )
                history.record_round(
                    round_no, error_type, formatted_errors,
                    planner_text, planner_parse_ok,
                    repaired_code, None, "Function Replacement Failed",
                    tmp_dir="N/A",
                    explore_mode=False,
                    attempt_id=attempt_id,
                    mode=mode,
                    execution_plan=execution_plan,
                    execution_plan_l1=execution_plan_l1,
                    compilation_regression=False,
                    planner_json=planner_obj,
                    do_not=do_not_text,
                    planner_skipped=planner_skipped,
                    planner_skip_reason=planner_skip_reason,
                )
                save_attempt_meta(
                    attempt_dir,
                    {
                        "attempt_id": attempt_id,
                        "cand_idx": cand_idx,
                        "round_no": round_no,
                        "mode": mode,
                        "error_type": error_type,
                        "result": "Function Replacement Failed",
                        "tmp_dir": attempt_project_dir,
                        "tmp_dir_created": False,
                    },
                )
                continue
            
            # 提取评估结果
            new_eval = eval_result["eval_summary"]
            full_result = eval_result["full_result"]
            
            # 解析 Verus 输出（用于错误分析和历史记录）
            verus_stdout_after = full_result.get("stdout", "") if full_result else ""
            verus_stderr_after = full_result.get("stderr", "") if full_result else ""
            verus_errors_after = parse_verus_errors(verus_stdout_after + "\n" + verus_stderr_after)
            
            self.logger.info(
                f"    Round {round_no} [stable]: errors={new_eval['errors_count']}, "
                f"verified={new_eval['verified_count']}, compilable={new_eval['is_compilable']}"
            )
            
            # 记录到候选管理器（用于后续候选选择）
            if not multi_candidates_added:
                candidate_manager.add(CandidateEval(
                    idx=cand_idx,
                    code=repaired_code,
                    errors_count=new_eval.get("errors_count", -1),
                    verified_count=new_eval.get("verified_count", -1),
                    is_compilable=new_eval.get("is_compilable", False),
                    is_verified=new_eval.get("is_verified", False),
                    source=attempt_id,
                ))
            
            # ========== 步骤 10: 检查是否达标 ==========
            disk_code = eval_result.get("on_disk_func_code") or repaired_code
            is_clean = self._check_if_clean(
                new_eval, attempt_project_dir, context,
                disk_code, verus_stdout_after, verus_stderr_after
            )
            
            if is_clean:
                self.logger.info(f"    [Success] Round {round_no} reached target (function clean)")
                history.record_round(
                    round_no, error_type, formatted_errors,
                    planner_text, planner_parse_ok,
                    repaired_code, new_eval, "Success",
                    tmp_dir=attempt_project_dir,
                    verus_errors_after=verus_errors_after,
                    explore_mode=False,
                    attempt_id=attempt_id,
                    mode=mode,
                    execution_plan=execution_plan,
                    execution_plan_l1=execution_plan_l1,
                    compilation_regression=False,
                    planner_json=planner_obj,
                    do_not=do_not_text,
                    planner_skipped=planner_skipped,
                    planner_skip_reason=planner_skip_reason,
                )
                save_attempt_meta(
                    attempt_dir,
                    {
                        "attempt_id": attempt_id,
                        "cand_idx": cand_idx,
                        "round_no": round_no,
                        "mode": mode,
                        "error_type": error_type,
                        "result": "Success",
                        "eval": new_eval,
                        "tmp_dir": attempt_project_dir,
                    },
                )
                return RepairResult(
                    reached_target=True,
                    final_code=repaired_code,
                    final_eval=new_eval,
                    repair_rounds=history.get_rounds(),
                    result_type="Success",
                )

            # ========== 步骤 11: 更新 Stable 状态 ==========
            (
                stable_state,
                last_compilable_state,
                best_errors_so_far,
                best_verified_so_far,
                result_str,
                is_compilation_regression,
            ) = update_stable_state_after_round(
                current_eval=current_eval,
                new_eval=new_eval,
                repaired_code=repaired_code,
                verus_stdout_after=verus_stdout_after,
                verus_stderr_after=verus_stderr_after,
                attempt_project_dir=attempt_project_dir,
                stable_state=stable_state,
                last_compilable_state=last_compilable_state,
                best_errors_so_far=best_errors_so_far,
                best_verified_so_far=best_verified_so_far,
                candidate_manager=candidate_manager,
                attempt_id=attempt_id,
                round_no=round_no,
                logger=self.logger,
            )
            
            # ========== 步骤 12: 记录修复历史 ==========
            # 记录本轮修复到历史
            history.record_round(
                round_no, error_type, formatted_errors,
                planner_text, planner_parse_ok,
                repaired_code, new_eval, result_str,
                tmp_dir=attempt_project_dir,
                verus_errors_after=verus_errors_after,
                explore_mode=False,
                attempt_id=attempt_id,
                mode=mode,
                execution_plan=execution_plan,
                execution_plan_l1=execution_plan_l1,
                compilation_regression=is_compilation_regression,
                planner_json=planner_obj,
                do_not=do_not_text,
                planner_skipped=planner_skipped,
                planner_skip_reason=planner_skip_reason,
            )
            save_attempt_meta(
                attempt_dir,
                {
                    "attempt_id": attempt_id,
                    "cand_idx": cand_idx,
                    "round_no": round_no,
                    "mode": mode,
                    "error_type": error_type,
                    "result": result_str,
                    "eval": new_eval,
                    "tmp_dir": attempt_project_dir,
                },
            )
        
        # ========== 循环终止：Stable 轮次用尽 ==========
        # 未达标，返回 Stable 轨的最终状态
        self.logger.info(f"    [Stop] Stable rounds exhausted ({stable_rounds_used}/{self.max_rounds})")
        return RepairResult(
            reached_target=False,
            final_code=stable_state.code,
            final_eval=stable_state.eval,
            repair_rounds=history.get_rounds(),
            result_type="Failed",
        )
    
    def _check_if_clean(
        self,
        eval_dict: Dict[str, Any],
        project_dir: str,
        context: RepairContext,
        code: str,
        stdout: str,
        stderr: str,
    ) -> bool:
        """
        检查是否达标（全局无错 或 局部无错）
        """
        from core.repair.utils import check_function_clean
        
        if not eval_dict.get("is_compilable", False):
            return False
        
        # 全局无错
        if eval_dict.get("errors_count", -1) == 0:
            return True
        
        # 局部无错检查
        return check_function_clean(
            project_dir=project_dir,
            filename=context.filename,
            func_name=context.func_name,
            func_code=code,
            stdout=stdout,
            stderr=stderr,
            logger=self.logger,
            hint_start_line=context.csv_start_line,
        )
