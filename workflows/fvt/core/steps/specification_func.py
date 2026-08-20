"""
为函数写规约证明

逐函数生成规约，每个函数生成 n 个候选，通过 verus 评估选择最优，
支持多轮修复循环。
"""

import os
import json
import shutil
import os.path as osp
from typing import Optional, Dict, Any, List

from core.steps.base import StepBase, step_registry
from core.repair.candidate import CandidateEval, CandidateManager
from core.repair.loop import RepairLoop, RepairContext
from core.steps.specfunc import (
    build_function_artifact_tag as _build_function_artifact_tag_impl,
    evaluate_candidates as _evaluate_candidates_impl,
    run_contract_alignment_flow as _run_contract_alignment_flow_impl,
    save_contract_alignment_result as _save_contract_alignment_result_impl,
    save_eval_result as _save_eval_result_impl,
    save_prompt_and_candidates as _save_prompt_and_candidates_impl,
    should_apply_param_invocation_fix as _should_apply_param_invocation_fix_impl,
    should_apply_strip_proof as _should_apply_strip_proof_impl,
)
from llm.context.context_builder import (
    get_functions_to_specify,
    get_context_files_with_filter,
    read_called_function_set,
)
from llm.generator import generate_for_function_n
from llm.strip_proof import strip_proof_blocks_with_agent
from llm.param_invocation_fix import apply_param_invocation_fix
from llm.assert_strip import apply_assert_strip
from core.eval.verus_runner import evaluate_project
from utils.indent_util import replace_function_in_file
from core.repair.utils import read_verus_eval_json, check_function_clean
from utils.runtime_config import get_config


def _build_function_artifact_tag(
    func_name: str,
    filename: str,
    start_line: int,
    end_line: int,
) -> str:
    return _build_function_artifact_tag_impl(
        func_name=func_name,
        filename=filename,
        start_line=start_line,
        end_line=end_line,
    )


def _should_apply_strip_proof(strip_proof_enabled: bool, is_verified: bool) -> bool:
    return _should_apply_strip_proof_impl(
        strip_proof_enabled=strip_proof_enabled,
        is_verified=is_verified,
    )


def _should_apply_param_invocation_fix(param_fix_enabled: bool) -> bool:
    return _should_apply_param_invocation_fix_impl(param_fix_enabled=param_fix_enabled)


@step_registry.register
class SpecificationFuncStep(StepBase):
    """
    规约函数步骤
    
    逐函数生成规约证明，支持多轮修复。
    """
    
    name = "specification_func"
    description = "生成函数的前置/后置条件规约以及证明"
    prompt_template = "./prompt/specification_func.txt"
    needs_context = True
    
    def run(
        self,
        project_path: str,
        output_dir: str,
        n: int,
        model_name: str,
        input_dir: Optional[str] = None,
        temperature: Optional[float] = None,
        repair_model_name: Optional[str] = None,
        planner_model_name: Optional[str] = None,
        repairer_model_name: Optional[str] = None,
        actor_model_name: Optional[str] = None,
        **kwargs
    ) -> int:
        """
        执行规约函数生成步骤
        """
        config = self.config if isinstance(self.config, dict) else get_config()
        
        self.logger.info("========== 逐函数生成 n 候选并 verus 择优 ==========")
        self.logger.info(f"生成模型: {model_name}")
        
        # 候选生成默认温度
        generation_temperature = temperature
        if generation_temperature is None:
            gen_cfg = config.get("generation", {}) if isinstance(config, dict) else {}
            generation_temperature = gen_cfg.get("temperature", 1)
        
        # 修复阶段模型
        repair_cfg = config.get("repair", {}) if isinstance(config, dict) else {}
        planner_model = planner_model_name or repair_cfg.get("planner_model_name") or repair_model_name or model_name
        repairer_model = repairer_model_name or repair_cfg.get("repairer_model_name") or planner_model
        actor_model = actor_model_name or repair_cfg.get("actor_model_name") or repair_model_name or model_name
        
        self.logger.info(f"Planner 模型: {planner_model}")
        self.logger.info(f"Repairer 模型: {repairer_model}")
        self.logger.info(f"Actor 模型: {actor_model}")
        
        # 确定项目目录
        if input_dir:
            base_project = osp.join(input_dir, 'project_0')
            if not osp.exists(base_project):
                self.logger.error(f"输入目录中不存在 project_0: {base_project}")
                return 0
        else:
            base_project = project_path
        
        # 复制项目到输出目录
        project_dir = osp.join(output_dir, "project_0")
        if osp.exists(project_dir):
            shutil.rmtree(project_dir)
        shutil.copytree(base_project, project_dir)
        self.logger.info(f"已复制项目到: {project_dir}")
        
        # 清理可能从 input_dir 带入的旧 artifacts 目录，确保工程目录干净
        legacy_artifacts_dir = osp.join(project_dir, "artifacts")
        if osp.exists(legacy_artifacts_dir):
            shutil.rmtree(legacy_artifacts_dir)
            self.logger.info(f"已清理旧遗留的 artifacts 目录: {legacy_artifacts_dir}")
        
        # 获取 CSV 路径
        csv_path = osp.join(project_dir, 'output.csv')
        if not osp.exists(csv_path):
            self.logger.error(f"项目目录下未找到 output.csv: {csv_path}")
            return 0

        specfunc_cfg = config.get("specification_func", {}) if isinstance(config, dict) else {}
        function_order_mode = str(specfunc_cfg.get("function_order_mode", "dot_then_csv")).strip().lower()
        if function_order_mode not in {"dot_then_csv", "csv_only"}:
            self.logger.warning(
                f"未知 specification_func.function_order_mode={function_order_mode}，回退为 dot_then_csv"
            )
            function_order_mode = "dot_then_csv"
        self.logger.info(f"函数处理顺序模式: {function_order_mode}")
        
        # 获取需要写规约的函数列表
        functions = get_functions_to_specify(
            csv_path,
            function_order_mode=function_order_mode,
        )
        if not functions:
            self.logger.warning("未找到需要写规约的函数")
            return 0
        
        self.logger.info(f"共有 {len(functions)} 个函数需要写规约，候选数 n={n}")
        
        # 临时项目根目录
        tmp_root = osp.join(osp.dirname(project_dir), "__tmp_specfunc__", osp.basename(project_dir))
        os.makedirs(tmp_root, exist_ok=True)
        
        # artifacts 目录（与 project_0 同级，不再放在 project_0 内部）
        artifact_root = osp.join(output_dir, "specfunc_artifacts")
        prompt_dir = osp.join(artifact_root, "prompts")
        eval_dir = osp.join(artifact_root, "evals")
        contract_alignment_dir = osp.join(artifact_root, "contract_alignment")
        os.makedirs(prompt_dir, exist_ok=True)
        os.makedirs(eval_dir, exist_ok=True)
        os.makedirs(contract_alignment_dir, exist_ok=True)
        
        # 规约对齐配置
        contract_alignment_cfg = config.get("contract_alignment", {}) if isinstance(config, dict) else {}
        contract_alignment_enabled = contract_alignment_cfg.get("enabled", False)
        contract_alignment_model = contract_alignment_cfg.get("model_name", "deepseek-reasoner")
        contract_alignment_temperature = contract_alignment_cfg.get("temperature", 0)
        contract_alignment_max_topup_rounds = contract_alignment_cfg.get("max_topup_rounds", 2)
        contract_alignment_soft_fail = contract_alignment_cfg.get("soft_fail", True)  # 默认 true：全灭时回退用原始候选
        
        if contract_alignment_enabled:
            self.logger.info(f"规约对齐已启用，对齐模型: {contract_alignment_model}, soft_fail={contract_alignment_soft_fail}")
        
        # StripProof 插件配置
        strip_proof_cfg = repair_cfg.get("strip_proof", {}) if isinstance(repair_cfg, dict) else {}
        strip_proof_enabled = strip_proof_cfg.get("enabled", False)
        strip_proof_model = strip_proof_cfg.get("model_name", actor_model)
        strip_proof_temperature = strip_proof_cfg.get("temperature", 0)
        strip_proof_template = strip_proof_cfg.get("prompt_template", "./prompt/strip_proof.txt")
        
        if strip_proof_enabled:
            self.logger.info(f"StripProof 插件已启用，模型: {strip_proof_model}")

        # 参数顺序标准化插件配置
        param_fix_cfg = repair_cfg.get("param_invocation_fix", {}) if isinstance(repair_cfg, dict) else {}
        param_fix_enabled = param_fix_cfg.get("enabled", False)
        param_fix_model = param_fix_cfg.get("model_name", actor_model)
        param_fix_temperature = param_fix_cfg.get("temperature", 0)
        param_fix_template = param_fix_cfg.get("prompt_template", "./prompt/param_invocation_fix.txt")

        if param_fix_enabled:
            self.logger.info(f"ParamInvocationFix 插件已启用，模型: {param_fix_model}")

        # AssertStrip 插件配置（修复轮次耗尽后触发）
        assert_strip_cfg = repair_cfg.get("assert_strip", {}) if isinstance(repair_cfg, dict) else {}
        assert_strip_enabled = assert_strip_cfg.get("enabled", False)
        assert_strip_model = assert_strip_cfg.get("model_name", actor_model)
        assert_strip_temperature = assert_strip_cfg.get("temperature", 0)
        assert_strip_template = assert_strip_cfg.get("prompt_template", "./prompt/repair/assert_strip.txt")
        assert_strip_max_rounds = int(assert_strip_cfg.get("max_rounds", repair_cfg.get("max_rounds", 3)))
        if assert_strip_max_rounds < 1:
            assert_strip_max_rounds = 1

        if assert_strip_enabled:
            self.logger.info(
                f"AssertStrip 插件已启用，模型: {assert_strip_model}, max_rounds={assert_strip_max_rounds}"
            )

        # 创建修复循环实例
        repair_loop = RepairLoop(
            config=repair_cfg,
            logger=self.logger,
            planner_model=planner_model,
            repairer_model=repairer_model,
            actor_model=actor_model,
            temperature=temperature,
        )
        
        success_count = 0
        current_weight = None
        
        for idx, func_info in enumerate(functions):
            func_name = func_info['function_name']
            filename = func_info['filename']
            old_func_code = func_info['function_struct']
            csv_start_line = func_info.get('start_line', 0)
            csv_end_line = func_info.get('end_line', 0)
            weight = func_info['weight']
            
            if weight != current_weight:
                current_weight = weight
                self.logger.info(f"--- 开始处理权重 {weight} 的函数 ---")
            
            self.logger.info(f"[{idx + 1}/{len(functions)}] 处理函数: {func_name} (weight={weight}, file={filename})")
            
            # 处理单个函数
            result = self._process_function(
                project_dir=project_dir,
                csv_path=csv_path,
                func_info=func_info,
                n_candidates=n,
                model_name=model_name,
                generation_temperature=generation_temperature,
                tmp_root=tmp_root,
                prompt_dir=prompt_dir,
                eval_dir=eval_dir,
                contract_alignment_dir=contract_alignment_dir,
                repair_loop=repair_loop,
                repair_cfg=repair_cfg,
                contract_alignment_enabled=contract_alignment_enabled,
                contract_alignment_model=contract_alignment_model,
                contract_alignment_temperature=contract_alignment_temperature,
                contract_alignment_max_topup_rounds=contract_alignment_max_topup_rounds,
                contract_alignment_soft_fail=contract_alignment_soft_fail,
                strip_proof_enabled=strip_proof_enabled,
                strip_proof_model=strip_proof_model,
                strip_proof_temperature=strip_proof_temperature,
                strip_proof_template=strip_proof_template,
                param_fix_enabled=param_fix_enabled,
                param_fix_model=param_fix_model,
                param_fix_temperature=param_fix_temperature,
                param_fix_template=param_fix_template,
                assert_strip_enabled=assert_strip_enabled,
                assert_strip_model=assert_strip_model,
                assert_strip_temperature=assert_strip_temperature,
                assert_strip_template=assert_strip_template,
                assert_strip_max_rounds=assert_strip_max_rounds,
            )
            
            if result:
                success_count += 1
        
        self.logger.info(f"========== 逐函数择优完成: {success_count}/{len(functions)} ==========")
        return success_count
    
    def _process_function(
        self,
        project_dir: str,
        csv_path: str,
        func_info: Dict[str, Any],
        n_candidates: int,
        model_name: str,
        generation_temperature: float,
        tmp_root: str,
        prompt_dir: str,
        eval_dir: str,
        contract_alignment_dir: str,
        repair_loop: RepairLoop,
        repair_cfg: Dict[str, Any],
        contract_alignment_enabled: bool = False,
        contract_alignment_model: str = "deepseek-reasoner",
        contract_alignment_temperature: float = 0,
        contract_alignment_max_topup_rounds: int = 2,
        contract_alignment_soft_fail: bool = True,
        strip_proof_enabled: bool = False,
        strip_proof_model: str = "qwen-coder",
        strip_proof_temperature: float = 0,
        strip_proof_template: str = "./prompt/strip_proof.txt",
        param_fix_enabled: bool = False,
        param_fix_model: str = "qwen-coder",
        param_fix_temperature: float = 0,
        param_fix_template: str = "./prompt/param_invocation_fix.txt",
        assert_strip_enabled: bool = False,
        assert_strip_model: str = "qwen-coder",
        assert_strip_temperature: float = 0,
        assert_strip_template: str = "./prompt/repair/assert_strip.txt",
        assert_strip_max_rounds: int = 3,
    ) -> bool:
        """
        处理单个函数的候选生成和修复
        
        Returns:
            是否成功写回
        """
        func_name = func_info['function_name']
        filename = func_info['filename']
        old_func_code = func_info['function_struct']
        csv_start_line = func_info.get('start_line', 0)
        csv_end_line = func_info.get('end_line', 0)
        weight = func_info['weight']
        
        # 获取上下文
        context_content = get_context_files_with_filter(
            project_dir, csv_path, filename, func_name, target_start_line=csv_start_line
        )
        if not context_content:
            self.logger.warning("未找到上下文文件")
        
        # 读取调用的函数列表
        called_funcs_set = read_called_function_set(csv_path, filename, func_name)
        called_funcs_str = ", ".join(sorted(list(called_funcs_set))) if called_funcs_set else ""

        additional_replacements = {"$CALLED_FUNCS": called_funcs_str}

        # 生成 n 个候选
        candidates, prompt_messages, raw_candidates = self._generate_candidates(
            function_code=old_func_code,
            context_content=context_content,
            model_name=model_name,
            n=n_candidates,
            temperature=generation_temperature,
            function_name=func_name,
            additional_replacements=additional_replacements,
            return_prompt=True,
            return_raw=True,
        )
        
        if not candidates:
            self.logger.error(f"[FAIL] 函数 {func_name} 生成候选为空")
            return False
        
        safe_func = _build_function_artifact_tag(
            func_name=func_name,
            filename=filename,
            start_line=csv_start_line,
            end_line=csv_end_line,
        )
        per_func_tmp_root = osp.join(tmp_root, safe_func)
        os.makedirs(per_func_tmp_root, exist_ok=True)
        self.logger.info(
            "[SpecFunc/tmp] %s 临时根目录: %s (任务表 start_line=%s end_line=%s)",
            func_name,
            per_func_tmp_root,
            csv_start_line,
            csv_end_line,
        )

        # 保存 prompt
        self._save_prompt_and_candidates(
            prompt_dir, safe_func, prompt_messages, raw_candidates
        )
        
        # ========== 规约对齐阶段（含 rewrite 分支） ==========
        contract_alignment_result = _run_contract_alignment_flow_impl(
            candidates=candidates,
            n_candidates=n_candidates,
            func_name=func_name,
            context_content=context_content,
            old_func_code=old_func_code,
            contract_alignment_enabled=contract_alignment_enabled,
            contract_alignment_model=contract_alignment_model,
            contract_alignment_temperature=contract_alignment_temperature,
            contract_alignment_max_topup_rounds=contract_alignment_max_topup_rounds,
            contract_alignment_soft_fail=contract_alignment_soft_fail,
            generate_topup_candidates=lambda need: self._generate_candidates(
                function_code=old_func_code,
                context_content=context_content,
                model_name=model_name,
                n=need,
                temperature=generation_temperature,
                function_name=func_name,
                additional_replacements=additional_replacements,
                return_prompt=True,
                return_raw=True,
            )[0],
            save_contract_alignment_result=lambda alignment_records, total_candidates, passed, topup_rounds: self._save_contract_alignment_result(
                contract_alignment_dir=contract_alignment_dir,
                safe_func=safe_func,
                func_name=func_name,
                alignment_records=alignment_records,
                total_candidates=total_candidates,
                passed=passed,
                topup_rounds=topup_rounds,
            ),
            logger=self.logger,
        )
        if not contract_alignment_result.proceed:
            return False
        candidates = contract_alignment_result.candidates
        alignment_records = contract_alignment_result.alignment_records
        contract_alignment_hint = contract_alignment_result.contract_alignment_hint

        # 评估所有候选
        eval_items, candidate_manager = self._evaluate_candidates(
            project_dir, filename, old_func_code, func_name,
            candidates, per_func_tmp_root
        )
        
        if not eval_items:
            self.logger.error(f"[FAIL] 函数 {func_name} 没有可用评估结果")
            return False
        
        # 按择优规则排序
        from core.repair.candidate import candidate_sort_key
        eval_sorted = sorted(eval_items, key=candidate_sort_key)
        
        # ========== 优先选择完全验证通过的候选（跳过修复） ==========
        verified_candidates = [e for e in eval_sorted if e.get("is_verified", False)]
        if verified_candidates:
            # 有完全验证通过的候选，直接选择最优的
            best_verified = verified_candidates[0]  # 已按 candidate_sort_key 排序
            cand_idx = int(best_verified["candidate_idx"])
            final_code = candidates[cand_idx]
            final_eval = best_verified
            reached_target = True
            
            self.logger.info(
                f"[VERIFIED] 函数 {func_name}: 发现完全验证通过的候选 cand_{cand_idx}，直接使用（跳过修复）"
            )
            
            # 写回主项目
            main_file_path = osp.join(project_dir, filename)
            write_ok, _ = replace_function_in_file(main_file_path, old_func_code, final_code)
            if write_ok:
                self.logger.info(f"[OK] 函数 {func_name} 已写回主项目")
                
                # 保存评估结果
                self._save_eval_result(
                    eval_dir, safe_func, func_name, filename, weight,
                    n_candidates, eval_items, candidate_manager
                )
                return True
            else:
                self.logger.error(f"[FAIL] 函数 {func_name} 写回主项目失败")
                return False
        
        # 修复循环
        repair_log = {"candidate_attempts": [], "final_choice": None}
        final_code = None
        final_eval = None
        reached_target = False
        
        for attempt_rank, sorted_eval in enumerate(eval_sorted):
            cand_idx = int(sorted_eval["candidate_idx"])
            current_code = candidates[cand_idx]
            
            self.logger.info(f"  [尝试候选 {attempt_rank+1}/{len(eval_sorted)}] cand_{cand_idx}")
            
            # 记录初始评估
            candidate_manager.add(CandidateEval(
                idx=cand_idx,
                code=current_code,
                errors_count=sorted_eval.get("errors_count", -1),
                verified_count=sorted_eval.get("verified_count", -1),
                is_compilable=sorted_eval.get("is_compilable", False),
                is_verified=sorted_eval.get("is_verified", False),
                source=f"cand_{cand_idx}_initial",
            ))
            
            # 获取初始 stdout/stderr
            tmp_cand_dir = osp.join(per_func_tmp_root, f"cand_{cand_idx}")
            current_stdout, current_stderr = read_verus_eval_json(tmp_cand_dir)
            
            # 检查是否已达标
            disk_code = sorted_eval.get("on_disk_func_code") or current_code
            is_clean = False
            if sorted_eval.get("is_compilable", False):
                if sorted_eval.get("errors_count", -1) == 0:
                    is_clean = True
                else:
                    is_clean = check_function_clean(
                        project_dir=tmp_cand_dir,
                        filename=filename,
                        func_name=func_name,
                        func_code=disk_code,
                        stdout=current_stdout,
                        stderr=current_stderr,
                        logger=self.logger,
                        hint_start_line=csv_start_line,
                    )
            
            if is_clean:
                self.logger.info(f"    [达标] cand_{cand_idx} 已达标")
                final_code = current_code
                final_eval = sorted_eval
                reached_target = True
                break
            
            # ========== StripProof 预处理（未验证候选） ==========
            code_for_repair = current_code
            eval_for_repair = sorted_eval
            stdout_for_repair = current_stdout
            stderr_for_repair = current_stderr
            stripproof_applied = False
            param_fix_applied = False
            
            if strip_proof_enabled:
                is_verified = sorted_eval.get("is_verified", False)
                
                if _should_apply_strip_proof(strip_proof_enabled, is_verified):
                    self.logger.info(
                        f"    [StripProof] cand_{cand_idx} 未完全验证，执行去 proof 预处理"
                    )
                    try:
                        stripped_code = strip_proof_blocks_with_agent(
                            cand_code=current_code,
                            func_name=func_name,
                            model_name=strip_proof_model,
                            prompt_template_path=strip_proof_template,
                            temperature=strip_proof_temperature,
                            logger=self.logger,
                        )
                        self.logger.info(f"    [StripProof] cand_{cand_idx} 去 proof 完成")
                        
                        # ========== StripProof 后二次 Verus 评估 ==========
                        stripproof_dir = osp.join(per_func_tmp_root, f"cand_{cand_idx}_stripproof")
                        self.logger.info(f"    [StripProof] 对去 proof 后代码进行二次 Verus 评估...")
                        
                        from core.repair.utils import evaluate_repaired_in_tmp
                        stripproof_eval_result = evaluate_repaired_in_tmp(
                            src_project_dir=project_dir,
                            tmp_dir=stripproof_dir,
                            filename=filename,
                            old_func_code=old_func_code,
                            repaired_code=stripped_code,
                            save_eval_json=True,
                        )
                        
                        if not stripproof_eval_result["replace_ok"]:
                            self.logger.warning(f"    [StripProof] 去 proof 后代码替换失败，使用原始代码")
                            code_for_repair = current_code
                        else:
                            stripproof_applied = True
                            stripproof_eval = stripproof_eval_result["eval_summary"]
                            stripproof_full = stripproof_eval_result["full_result"]
                            stripproof_stdout = stripproof_full.get("stdout", "") if stripproof_full else ""
                            stripproof_stderr = stripproof_full.get("stderr", "") if stripproof_full else ""
                            stripproof_disk_code = stripproof_eval_result.get("on_disk_func_code") or stripped_code
                            
                            self.logger.info(
                                f"    [StripProof] 二次评估完成: errors={stripproof_eval['errors_count']}, "
                                f"verified={stripproof_eval['verified_count']}, "
                                f"compilable={stripproof_eval['is_compilable']}"
                            )
                            
                            # 保存去 proof 后的代码
                            stripped_code_file = osp.join(stripproof_dir, "stripped_code.txt")
                            with open(stripped_code_file, 'w', encoding='utf-8') as f:
                                f.write(stripped_code)
                            
                            # 检查去 proof 后是否达标
                            is_stripproof_clean = False
                            if stripproof_eval.get("is_compilable", False):
                                if stripproof_eval.get("errors_count", -1) == 0:
                                    is_stripproof_clean = True
                                else:
                                    is_stripproof_clean = check_function_clean(
                                        project_dir=stripproof_dir,
                                        filename=filename,
                                        func_name=func_name,
                                        func_code=stripproof_disk_code,
                                        stdout=stripproof_stdout,
                                        stderr=stripproof_stderr,
                                        logger=self.logger,
                                        hint_start_line=csv_start_line,
                                    )
                            
                            if is_stripproof_clean:
                                # 去 proof 后达标，直接写回并跳过修复
                                self.logger.info(f"    [StripProof] cand_{cand_idx} 去 proof 后达标，直接写回（跳过修复）")
                                final_code = stripped_code
                                final_eval = stripproof_eval
                                reached_target = True
                                
                                # 记录到 candidate_manager
                                candidate_manager.add(CandidateEval(
                                    idx=cand_idx,
                                    code=stripped_code,
                                    errors_count=stripproof_eval.get("errors_count", -1),
                                    verified_count=stripproof_eval.get("verified_count", -1),
                                    is_compilable=stripproof_eval.get("is_compilable", False),
                                    is_verified=stripproof_eval.get("is_verified", False),
                                    source=f"cand_{cand_idx}_stripproof",
                                    note="StripProof applied and reached target"
                                ))
                                break
                            else:
                                # 去 proof 后未达标，使用去 proof 版本和其评估结果进入修复
                                self.logger.info(f"    [StripProof] cand_{cand_idx} 去 proof 后未达标，将使用去 proof 版本进入修复")
                                code_for_repair = stripped_code
                                eval_for_repair = stripproof_eval
                                stdout_for_repair = stripproof_stdout
                                stderr_for_repair = stripproof_stderr
                                
                                # 记录到 candidate_manager
                                candidate_manager.add(CandidateEval(
                                    idx=cand_idx,
                                    code=stripped_code,
                                    errors_count=stripproof_eval.get("errors_count", -1),
                                    verified_count=stripproof_eval.get("verified_count", -1),
                                    is_compilable=stripproof_eval.get("is_compilable", False),
                                    is_verified=stripproof_eval.get("is_verified", False),
                                    source=f"cand_{cand_idx}_stripproof",
                                    note="StripProof applied, will enter repair"
                                ))
                    
                    except Exception as e:
                        self.logger.warning(f"    [StripProof] cand_{cand_idx} 处理失败: {e}，使用原始代码")
                        import traceback
                        self.logger.debug(traceback.format_exc())
                        code_for_repair = current_code
                
                else:
                    self.logger.debug(f"    [StripProof] cand_{cand_idx} 已完全验证，跳过去 proof（不应到达此分支）")

            # ========== 参数顺序标准化预处理（进入 RepairLoop 前） ==========
            if _should_apply_param_invocation_fix(param_fix_enabled):
                self.logger.info(f"    [ParamInvokeFix] cand_{cand_idx} 执行参数顺序标准化预处理")
                try:
                    fixed_code = apply_param_invocation_fix(
                        cand_code=code_for_repair,
                        func_name=func_name,
                        model_name=param_fix_model,
                        prompt_template_path=param_fix_template,
                        temperature=param_fix_temperature,
                        errors_text=f"{stdout_for_repair}\n{stderr_for_repair}",
                        context=context_content,
                        logger=self.logger,
                    )
                    if not fixed_code:
                        self.logger.warning("    [ParamInvokeFix] 输出为空，回退原始代码")
                    else:
                        from core.repair.utils import evaluate_repaired_in_tmp
                        param_fix_dir = osp.join(per_func_tmp_root, f"cand_{cand_idx}_param_invocation_fix")
                        self.logger.info("    [ParamInvokeFix] 对标准化后的代码进行二次 Verus 评估...")
                        param_eval_result = evaluate_repaired_in_tmp(
                            src_project_dir=project_dir,
                            tmp_dir=param_fix_dir,
                            filename=filename,
                            old_func_code=old_func_code,
                            repaired_code=fixed_code,
                            save_eval_json=True,
                        )
                        if not param_eval_result["replace_ok"]:
                            self.logger.warning("    [ParamInvokeFix] 代码替换失败，回退原始代码")
                        else:
                            param_fix_applied = True
                            param_eval = param_eval_result["eval_summary"]
                            param_full = param_eval_result["full_result"]
                            param_stdout = param_full.get("stdout", "") if param_full else ""
                            param_stderr = param_full.get("stderr", "") if param_full else ""
                            self.logger.info(
                                f"    [ParamInvokeFix] 二次评估完成: errors={param_eval.get('errors_count', -1)}, "
                                f"verified={param_eval.get('verified_count', -1)}, "
                                f"compilable={param_eval.get('is_compilable', False)}"
                            )
                            code_for_repair = fixed_code
                            eval_for_repair = param_eval
                            stdout_for_repair = param_stdout
                            stderr_for_repair = param_stderr

                            candidate_manager.add(CandidateEval(
                                idx=cand_idx,
                                code=fixed_code,
                                errors_count=param_eval.get("errors_count", -1),
                                verified_count=param_eval.get("verified_count", -1),
                                is_compilable=param_eval.get("is_compilable", False),
                                is_verified=param_eval.get("is_verified", False),
                                source=f"cand_{cand_idx}_param_invocation_fix",
                                note="ParamInvocationFix applied"
                            ))
                except Exception as e:
                    self.logger.warning(f"    [ParamInvokeFix] 处理失败: {e}，回退原始代码")
            
            # 执行修复循环
            source_tag = f"cand_{cand_idx}"
            if stripproof_applied:
                source_tag = f"cand_{cand_idx}_stripproof"
            if param_fix_applied:
                source_tag = f"cand_{cand_idx}_param_invocation_fix"
            repair_context = RepairContext(
                project_dir=project_dir,
                filename=filename,
                func_name=func_name,
                old_func_code=old_func_code,
                csv_start_line=csv_start_line,
                csv_end_line=csv_end_line,
                per_func_tmp_root=per_func_tmp_root,
                context_content=context_content,
                called_funcs_str=called_funcs_str,
                csv_path=csv_path,
                contract_alignment_hint=contract_alignment_hint,
            )
            
            repair_result = repair_loop.run(
                candidate=CandidateEval(
                    idx=cand_idx,
                    code=code_for_repair,  # 使用去 proof 后的代码（如果 StripProof 生效）
                    errors_count=eval_for_repair.get("errors_count", -1),
                    verified_count=eval_for_repair.get("verified_count", -1),
                    is_compilable=eval_for_repair.get("is_compilable", False),
                    is_verified=eval_for_repair.get("is_verified", False),
                    source=source_tag,
                ),
                initial_eval=eval_for_repair,  # 使用去 proof 后的评估结果
                initial_stdout=stdout_for_repair,  # 使用去 proof 后的 stdout
                initial_stderr=stderr_for_repair,  # 使用去 proof 后的 stderr
                context=repair_context,
                candidate_manager=candidate_manager,
            )
            
            if repair_result.reached_target:
                final_code = repair_result.final_code
                final_eval = repair_result.final_eval
                reached_target = True
                break

            # ========== AssertStrip 二次修复（max_rounds 耗尽后触发） ==========
            if assert_strip_enabled:
                self.logger.info(f"    [AssertStrip] cand_{cand_idx} 触发 assert_strip 预处理")
                try:
                    stripped_code, raw_response, prompt_messages = apply_assert_strip(
                        cand_code=repair_result.final_code or code_for_repair,
                        func_name=func_name,
                        model_name=assert_strip_model,
                        prompt_template_path=assert_strip_template,
                        temperature=assert_strip_temperature,
                        logger=self.logger,
                    )

                    # 保存 prompt/response
                    assert_prompt_path = osp.join(per_func_tmp_root, f"cand_{cand_idx}_assert_strip_prompt.txt")
                    assert_response_path = osp.join(per_func_tmp_root, f"cand_{cand_idx}_assert_strip_response.txt")
                    with open(assert_prompt_path, "w", encoding="utf-8") as f:
                        for msg in prompt_messages:
                            role = msg.get("role", "unknown")
                            content = msg.get("content", "")
                            f.write(f"========== [{role.upper()}] ==========\n")
                            f.write(content)
                            f.write("\n\n")
                    with open(assert_response_path, "w", encoding="utf-8") as f:
                        f.write(raw_response or "")

                    # 评估 assert_strip 版本
                    assert_strip_dir = osp.join(per_func_tmp_root, f"cand_{cand_idx}_assert_strip")
                    from core.repair.utils import evaluate_repaired_in_tmp
                    assert_eval_result = evaluate_repaired_in_tmp(
                        src_project_dir=project_dir,
                        tmp_dir=assert_strip_dir,
                        filename=filename,
                        old_func_code=old_func_code,
                        repaired_code=stripped_code,
                        save_eval_json=True,
                    )

                    if not assert_eval_result["replace_ok"]:
                        self.logger.warning("    [AssertStrip] 代码替换失败，跳过 assert_strip 二次修复")
                        continue

                    assert_eval = assert_eval_result["eval_summary"]
                    assert_full = assert_eval_result["full_result"]
                    assert_stdout = assert_full.get("stdout", "") if assert_full else ""
                    assert_stderr = assert_full.get("stderr", "") if assert_full else ""
                    assert_disk_code = assert_eval_result.get("on_disk_func_code") or stripped_code

                    stripped_code_file = osp.join(assert_strip_dir, "stripped_code.txt")
                    with open(stripped_code_file, "w", encoding="utf-8") as f:
                        f.write(stripped_code)

                    candidate_manager.add(CandidateEval(
                        idx=cand_idx,
                        code=stripped_code,
                        errors_count=assert_eval.get("errors_count", -1),
                        verified_count=assert_eval.get("verified_count", -1),
                        is_compilable=assert_eval.get("is_compilable", False),
                        is_verified=assert_eval.get("is_verified", False),
                        source=f"cand_{cand_idx}_assert_strip",
                        note="AssertStrip applied",
                    ))

                    # 检查 assert_strip 后是否达标
                    is_assert_clean = False
                    if assert_eval.get("is_compilable", False):
                        if assert_eval.get("errors_count", -1) == 0:
                            is_assert_clean = True
                        else:
                            is_assert_clean = check_function_clean(
                                project_dir=assert_strip_dir,
                                filename=filename,
                                func_name=func_name,
                                func_code=assert_disk_code,
                                stdout=assert_stdout,
                                stderr=assert_stderr,
                                logger=self.logger,
                                hint_start_line=csv_start_line,
                            )

                    if is_assert_clean:
                        self.logger.info(f"    [AssertStrip] cand_{cand_idx} 预处理后达标，直接写回")
                        final_code = stripped_code
                        final_eval = assert_eval
                        reached_target = True
                        break

                    # 进入二次 RepairLoop（max_rounds = assert_strip_max_rounds）
                    assert_repair_cfg = dict(repair_cfg)
                    assert_repair_cfg["max_rounds"] = assert_strip_max_rounds
                    assert_repair_loop = RepairLoop(
                        config=assert_repair_cfg,
                        logger=self.logger,
                        planner_model=repair_loop.planner_model,
                        repairer_model=repair_loop.repairer_model,
                        actor_model=repair_loop.actor_model,
                        temperature=repair_loop.temperature,
                    )
                    assert_context = RepairContext(
                        project_dir=project_dir,
                        filename=filename,
                        func_name=func_name,
                        old_func_code=old_func_code,
                        csv_start_line=csv_start_line,
                        csv_end_line=csv_end_line,
                        per_func_tmp_root=per_func_tmp_root,
                        context_content=context_content,
                        called_funcs_str=called_funcs_str,
                        csv_path=csv_path,
                        attempt_tag=f"cand_{cand_idx}_assert_strip_",
                        history_seed=repair_result.repair_rounds,
                        initial_state_title="AssertStrip Start State",
                        contract_alignment_hint=contract_alignment_hint,
                    )
                    assert_result = assert_repair_loop.run(
                        candidate=CandidateEval(
                            idx=cand_idx,
                            code=stripped_code,
                            errors_count=assert_eval.get("errors_count", -1),
                            verified_count=assert_eval.get("verified_count", -1),
                            is_compilable=assert_eval.get("is_compilable", False),
                            is_verified=assert_eval.get("is_verified", False),
                            source=f"cand_{cand_idx}_assert_strip",
                        ),
                        initial_eval=assert_eval,
                        initial_stdout=assert_stdout,
                        initial_stderr=assert_stderr,
                        context=assert_context,
                        candidate_manager=candidate_manager,
                    )

                    if assert_result.reached_target:
                        final_code = assert_result.final_code
                        final_eval = assert_result.final_eval
                        reached_target = True
                        break
                except Exception as e:
                    self.logger.warning(f"    [AssertStrip] 处理失败: {e}，跳过二次修复")
        
        # 最终落地策略
        if reached_target and final_code is not None:
            self.logger.info(f"[SUCCESS] 函数 {func_name}: 达标版本已找到")
        else:
            best_compilable = candidate_manager.select_best_compilable()
            if best_compilable:
                final_code = best_compilable.code
                final_eval = {
                    "errors_count": best_compilable.errors_count,
                    "verified_count": best_compilable.verified_count,
                    "is_compilable": best_compilable.is_compilable,
                    "is_verified": best_compilable.is_verified,
                }
                self.logger.info(
                    f"[FALLBACK] 函数 {func_name}: 选择最优可编译版本 {best_compilable.source}"
                )
            else:
                self.logger.warning(f"[SKIP] 函数 {func_name}: 所有版本均不可编译")
                final_code = None
        
        # 写回主项目
        if final_code is not None:
            main_file_path = osp.join(project_dir, filename)
            write_ok, _ = replace_function_in_file(main_file_path, old_func_code, final_code)
            if write_ok:
                self.logger.info(f"[OK] 函数 {func_name} 已写回主项目")
                
                # 保存评估结果
                self._save_eval_result(
                    eval_dir, safe_func, func_name, filename, weight,
                    n_candidates, eval_items, candidate_manager
                )
                return True
            else:
                self.logger.error(f"[FAIL] 函数 {func_name} 写回主项目失败")
        
        return False

    def _generate_candidates(
        self,
        function_code: str,
        context_content: str,
        model_name: str,
        n: int,
        temperature: float,
        function_name: str,
        additional_replacements: Dict[str, str],
        return_prompt: bool = False,
        return_raw: bool = False,
    ):
        return generate_for_function_n(
            function_code=function_code,
            context_content=context_content,
            model_name=model_name,
            n=n,
            temperature=temperature,
            function_name=function_name,
            additional_replacements=additional_replacements,
            prompt_template_path=self.prompt_template,
            return_prompt=return_prompt,
            return_raw=return_raw,
        )
    
    def _evaluate_candidates(
        self,
        project_dir: str,
        filename: str,
        old_func_code: str,
        func_name: str,
        candidates: List[str],
        per_func_tmp_root: str,
    ) -> tuple:
        return _evaluate_candidates_impl(
            project_dir=project_dir,
            filename=filename,
            old_func_code=old_func_code,
            func_name=func_name,
            candidates=candidates,
            per_func_tmp_root=per_func_tmp_root,
            replace_fn=replace_function_in_file,
            evaluate_project_fn=evaluate_project,
            logger=self.logger,
        )
    
    def _save_prompt_and_candidates(
        self,
        prompt_dir: str,
        safe_func: str,
        prompt_messages: List[Dict],
        raw_candidates: List[str],
    ):
        _save_prompt_and_candidates_impl(
            prompt_dir=prompt_dir,
            safe_func=safe_func,
            prompt_messages=prompt_messages,
            raw_candidates=raw_candidates,
        )
    
    def _save_eval_result(
        self,
        eval_dir: str,
        safe_func: str,
        func_name: str,
        filename: str,
        weight: int,
        n_candidates: int,
        eval_items: List[Dict],
        candidate_manager: CandidateManager,
    ):
        _save_eval_result_impl(
            eval_dir=eval_dir,
            safe_func=safe_func,
            func_name=func_name,
            filename=filename,
            weight=weight,
            n_candidates=n_candidates,
            eval_items=eval_items,
            candidate_manager=candidate_manager,
        )
    
    def _save_contract_alignment_result(
        self,
        contract_alignment_dir: str,
        safe_func: str,
        func_name: str,
        alignment_records: List[Dict],
        total_candidates: int,
        passed: int,
        topup_rounds: int,
    ):
        _save_contract_alignment_result_impl(
            contract_alignment_dir=contract_alignment_dir,
            safe_func=safe_func,
            func_name=func_name,
            alignment_records=alignment_records,
            total_candidates=total_candidates,
            passed=passed,
            topup_rounds=topup_rounds,
        )
