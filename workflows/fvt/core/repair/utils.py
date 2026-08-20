"""
修复流程辅助模块

提供修复阶段的文件操作和临时目录管理功能：
- 目录轮转与管理
- 评估结果 JSON 读写
- 修复产物保存
- 临时目录评估
"""

import os
import time
import json
import shutil
import os.path as osp
from typing import List, Dict, Any, Optional, Tuple

from utils.indent_util import replace_function_in_file
from core.eval.verus_runner import evaluate_project
from core.eval.selector import summarize_eval
from core.eval.error_parser import parse_verus_errors
from core.eval.range import compute_function_range_in_project


# ==================== 目录管理 ====================

def rotate_dir_if_exists(path: str) -> Optional[str]:
    """
    若目录已存在则重命名备份并返回备份路径，否则返回 None。
    
    Args:
        path: 目录路径
    
    Returns:
        备份路径（若进行了备份），或 None
    """
    if not osp.exists(path):
        return None
    
    ts = time.strftime("%Y%m%d_%H%M%S")
    backup_dir = f"{path}_old_{ts}"
    # 避免极端情况下重名
    suffix = 0
    while osp.exists(backup_dir):
        suffix += 1
        backup_dir = f"{path}_old_{ts}_{suffix}"
    shutil.move(path, backup_dir)
    return backup_dir


def stage_project_for_eval(src_project_dir: str, dst_tmp_dir: str) -> Optional[str]:
    """
    将源项目复制到临时目录，复制前先轮转已存在的目标目录。
    
    Args:
        src_project_dir: 源项目目录
        dst_tmp_dir: 目标临时目录
    
    Returns:
        备份路径（若进行了轮转），否则 None
    """
    backup_path = rotate_dir_if_exists(dst_tmp_dir)
    shutil.copytree(src_project_dir, dst_tmp_dir)
    return backup_path


# ==================== 评估 JSON 读写 ====================

def read_verus_eval_json(dir_path: str) -> Tuple[str, str]:
    """
    从 verus_eval.json 读取 stdout/stderr。
    
    Args:
        dir_path: 包含 verus_eval.json 的目录路径
    
    Returns:
        (stdout, stderr)，读取失败返回空字符串
    """
    verus_eval_json_path = osp.join(dir_path, "verus_eval.json")
    if not osp.exists(verus_eval_json_path):
        return "", ""
    
    try:
        with open(verus_eval_json_path, 'r', encoding='utf-8') as f:
            verus_data = json.load(f)
            return verus_data.get("stdout", ""), verus_data.get("stderr", "")
    except Exception:
        return "", ""


def write_verus_eval_json(dir_path: str, eval_result: Dict[str, Any]) -> bool:
    """
    落盘评估详情（含 stdout/stderr）到 verus_eval.json。
    
    Args:
        dir_path: 目标目录
        eval_result: 评估结果字典
    
    Returns:
        是否成功
    """
    try:
        with open(osp.join(dir_path, "verus_eval.json"), "w", encoding="utf-8") as f:
            json.dump(eval_result, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


# ==================== 产物保存 ====================

def save_repair_round_artifacts(
    per_func_tmp_root: str,
    cand_idx: int,
    round_no: int,
    messages: List[Dict[str, str]],
    repaired_code: str,
) -> Tuple[Optional[str], Optional[str]]:
    """
    保存修复轮的 prompt 和 response 文件。
    
    Args:
        per_func_tmp_root: 函数级临时目录
        cand_idx: 候选索引
        round_no: 修复轮次（从 1 开始）
        messages: prompt 消息列表
        repaired_code: 修复后的代码
    
    Returns:
        (prompt_file_path, response_file_path)，失败返回 (None, None)
    """
    repair_prompt_file = osp.join(per_func_tmp_root, f"cand_{cand_idx}_repair_round_{round_no}_prompt.txt")
    repair_response_file = osp.join(per_func_tmp_root, f"cand_{cand_idx}_repair_round_{round_no}_response.txt")
    
    try:
        with open(repair_prompt_file, 'w', encoding='utf-8') as f:
            for msg in messages:
                f.write(f"========== [{msg.get('role', 'unknown').upper()}] ==========\n")
                f.write(msg.get('content', ''))
                f.write("\n\n")
        with open(repair_response_file, 'w', encoding='utf-8') as f:
            f.write(repaired_code)
        return repair_prompt_file, repair_response_file
    except Exception:
        return None, None


# ==================== 保存 Planner/Repairer/Actor prompt/response ====================
def save_repair_stage_artifacts(
    per_func_tmp_root: str,
    cand_idx: int,
    round_no: int,
    stage: str,
    messages: List[Dict[str, str]],
    response_text: str,
) -> Tuple[Optional[str], Optional[str]]:
    """
    按 stage（planner/repairer/actor 等）保存本轮的 prompt 和 response。
    """
    stage = stage.strip().lower()
    prompt_file = osp.join(per_func_tmp_root, f"cand_{cand_idx}_{stage}_round_{round_no}_prompt.txt")
    response_file = osp.join(per_func_tmp_root, f"cand_{cand_idx}_{stage}_round_{round_no}_response.txt")

    try:
        with open(prompt_file, 'w', encoding='utf-8') as f:
            for msg in messages:
                f.write(f"========== [{msg.get('role', 'unknown').upper()}] ==========\n")
                f.write(msg.get('content', ''))
                f.write("\n\n")
        with open(response_file, 'w', encoding='utf-8') as f:
            f.write(response_text if response_text is not None else "")
        return prompt_file, response_file
    except Exception:
        return None, None


def _write_messages_markdown(f, messages: List[Dict[str, str]]) -> None:
    for msg in messages:
        role = msg.get("role", "unknown").upper()
        content = msg.get("content", "")
        f.write(f"#### {role}\n\n")
        f.write("```\n")
        f.write(content)
        if content and not content.endswith("\n"):
            f.write("\n")
        f.write("```\n\n")


def save_attempt_llm_bundle(
    attempt_dir: str,
    planner_messages: List[Dict[str, str]],
    planner_text: Optional[str],
    repairer_messages: List[Dict[str, str]],
    repairer_text: Optional[str],
    patch_messages: List[Dict[str, str]],
    patch_response: Optional[str],
) -> Optional[str]:
    """
    保存单轮修复的 LLM 交互产物，拆分为 planner.md / repairer.md / actor.md。
    """
    try:
        os.makedirs(attempt_dir, exist_ok=True)

        def _write_stage_md(path: str, stage: str, messages: List[Dict[str, str]], response_text: Optional[str]) -> None:
            with open(path, "w", encoding="utf-8") as f:
                f.write(f"# {stage} Bundle\n\n")
                f.write("## Prompt\n\n")
                _write_messages_markdown(f, messages)
                f.write("## Response\n\n")
                f.write("```\n")
                f.write(response_text or "")
                if response_text and not response_text.endswith("\n"):
                    f.write("\n")
                f.write("```\n\n")

        planner_path = osp.join(attempt_dir, "planner.md")
        repairer_path = osp.join(attempt_dir, "repairer.md")
        actor_path = osp.join(attempt_dir, "actor.md")
        _write_stage_md(planner_path, "Planner", planner_messages, planner_text)
        _write_stage_md(repairer_path, "Repairer", repairer_messages, repairer_text)
        _write_stage_md(actor_path, "Actor", patch_messages, patch_response)
        return actor_path
    except Exception:
        return None


def save_attempt_meta(attempt_dir: str, meta: Dict[str, Any]) -> Optional[str]:
    """
    保存单轮修复的元信息（meta.json）。
    """
    try:
        os.makedirs(attempt_dir, exist_ok=True)
        meta_path = osp.join(attempt_dir, "meta.json")
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        return meta_path
    except Exception:
        return None


def select_best_eval_item(eval_items: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    从 eval_items 中选择最优项（使用候选排序规则）。
    """
    if not eval_items:
        return None
    from core.repair.candidate import candidate_sort_key
    return sorted(eval_items, key=candidate_sort_key)[0]


def save_actor_candidates(
    attempt_dir: str,
    candidates: List[Dict[str, Any]],
    selected_idx: Optional[int] = None,
) -> Optional[str]:
    """
    保存 Actor 多候选原始输出与评估摘要到 attempt_dir。
    
    candidates 每项包含：
    - candidate_idx
    - raw_response
    - extracted_code
    - eval_summary
    - replace_ok
    - tmp_dir
    - note
    """
    try:
        os.makedirs(attempt_dir, exist_ok=True)
        summary = {
            "selected_idx": selected_idx,
            "candidates": [],
        }
        for cand in candidates:
            cand_idx = cand.get("candidate_idx", 0)
            response_file = f"actor_cand_{cand_idx}_response.txt"
            code_file = f"actor_cand_{cand_idx}_code.txt"
            response_path = osp.join(attempt_dir, response_file)
            code_path = osp.join(attempt_dir, code_file)

            raw_response = cand.get("raw_response") or ""
            extracted_code = cand.get("extracted_code") or ""

            with open(response_path, "w", encoding="utf-8") as f:
                f.write(raw_response)
            with open(code_path, "w", encoding="utf-8") as f:
                f.write(extracted_code)

            summary["candidates"].append({
                "candidate_idx": cand_idx,
                "response_file": response_file,
                "code_file": code_file,
                "eval_summary": cand.get("eval_summary", {}),
                "replace_ok": cand.get("replace_ok", False),
                "tmp_dir": cand.get("tmp_dir", ""),
                "note": cand.get("note", ""),
            })

        summary_path = osp.join(attempt_dir, "actor_candidates.json")
        with open(summary_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        return summary_path
    except Exception:
        return None


# ==================== 临时目录评估 ====================

def evaluate_repaired_in_tmp(
    src_project_dir: str,
    tmp_dir: str,
    filename: str,
    old_func_code: str,
    repaired_code: str,
    save_eval_json: bool = True,
) -> Dict[str, Any]:
    """
    在临时目录中评估修复后的代码。
    
    流程：
    1. 复制源项目到临时目录（自动轮转已存在目录）
    2. 替换函数代码
    3. 运行 verus 评估
    4. 可选落盘 verus_eval.json
    
    Args:
        src_project_dir: 源项目目录
        tmp_dir: 临时目录路径
        filename: 目标文件相对路径
        old_func_code: 原函数代码
        repaired_code: 修复后的代码
        save_eval_json: 是否保存 verus_eval.json
    
    Returns:
        评估结果字典，包含：
        - replace_ok: 是否替换成功
        - eval_summary: summarize_eval 返回的摘要
        - full_result: evaluate_project 返回的完整结果（若替换失败则为 None）
        - tmp_dir: 临时目录路径
    """
    # 复制项目
    stage_project_for_eval(src_project_dir, tmp_dir)
    
    # 替换函数
    tmp_file_path = osp.join(tmp_dir, filename)
    replace_ok, on_disk_func_code = replace_function_in_file(tmp_file_path, old_func_code, repaired_code)
    
    if not replace_ok:
        return {
            "replace_ok": False,
            "eval_summary": {
                "errors_count": -1,
                "verified_count": -1,
                "is_compilable": False,
                "is_verified": False,
            },
            "full_result": None,
            "tmp_dir": tmp_dir,
            "on_disk_func_code": None,
        }
    
    # 评估
    full_result = evaluate_project(tmp_dir)
    eval_summary = summarize_eval(full_result)
    
    # 落盘
    if save_eval_json:
        write_verus_eval_json(tmp_dir, full_result)
    
    return {
        "replace_ok": True,
        "eval_summary": eval_summary,
        "full_result": full_result,
        "tmp_dir": tmp_dir,
        "on_disk_func_code": on_disk_func_code,
    }


# ==================== 局部无错检查 ====================

def compute_spec_aux_range_in_project(
    project_dir: str,
    filename: str,
    func_name: str,
) -> Optional[Tuple[int, int]]:
    """
    定位指定函数的 SPEC_AUX marker 行段。

    Marker 格式：
    // === [SPEC_AUX_BEGIN func_name] ===
    ...
    // === [SPEC_AUX_END func_name] ===

    Returns:
        (begin_line, end_line)；若不存在则返回 None。
        若只有 BEGIN 无 END，保守返回到文件末尾。
    """
    file_path = osp.join(project_dir, filename)
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        begin_marker = f"// === [SPEC_AUX_BEGIN {func_name}] ==="
        end_marker = f"// === [SPEC_AUX_END {func_name}] ==="
        begin_idx = content.find(begin_marker)
        if begin_idx == -1:
            return None
        begin_line = content[:begin_idx].count("\n") + 1
        end_idx = content.find(end_marker, begin_idx + len(begin_marker))
        if end_idx != -1:
            end_line = content[:end_idx].count("\n") + 1
            return (begin_line, end_line)
        # marker 未闭合，保守覆盖到文件末尾
        return (begin_line, content.count("\n") + 1)
    except Exception:
        return None

def check_function_clean(
    project_dir: str,
    filename: str,
    func_name: str,
    func_code: str,
    stdout: str,
    stderr: str,
    logger: Optional[Any] = None,
    hint_start_line: Optional[int] = None,
) -> bool:
    """
    判断当前函数是否"局部无错"：所有 Verus 报错都不落在该函数范围内。
    若存在 SPEC_AUX marker，则将辅助 proof/spec 区块视为该函数范围的一部分。
    若无法定位函数范围，返回 False 以避免误判。
    """
    combined_output = stdout + "\n" + stderr
    errors = parse_verus_errors(combined_output)

    # 无错误，直接认为局部无错
    if not errors:
        # 回退：仍有 Verus/Rust 失败痕迹但解析器未抽出结构化项时，不得判干净
        low = combined_output.lower()
        if "-->" in combined_output and (
            "error:" in low
            or "aborting due to" in low
            or "error[" in low
        ):
            if logger:
                logger.warning(
                    "[check_clean] 输出含 error/--> 但未解析到结构化错误，保守判定为不干净"
                )
            return False
        return True

    # 定位函数行号范围
    start_line, end_line = compute_function_range_in_project(
        project_dir=project_dir,
        filename=filename,
        func_code=func_code,
        func_name=func_name,
        hint_start_line=hint_start_line,
    )
    
    if logger:
        logger.debug(f"[check_clean] 函数 {func_name} 定位范围: L{start_line}-L{end_line}")
    
    if start_line is None or end_line is None:
        if logger:
            logger.warning(f"[check_clean] 无法定位函数 {func_name} 的范围，返回不干净以避免误判")
        return False

    # 定位 SPEC_AUX marker 区间（辅助 proof/spec 函数）
    spec_aux_range = compute_spec_aux_range_in_project(project_dir, filename, func_name)
    if spec_aux_range and logger:
        logger.debug(
            f"[check_clean] SPEC_AUX {func_name} 范围: L{spec_aux_range[0]}-L{spec_aux_range[1]}"
        )

    def _matches_target(file_path: str, target: str) -> bool:
        fp = file_path.replace("\\", "/")
        tf = target.replace("\\", "/")
        return fp.endswith(tf) or (tf in fp)

    external_errors = 0
    same_file_out_of_range = []  # 同文件但超出范围的错误行号，用于诊断
    
    for err in errors:
        is_target_file = _matches_target(err.get("file_path", ""), filename)
        line = err.get("line")
        if is_target_file and line is not None:
            if start_line <= line <= end_line:
                if logger:
                    logger.debug(f"[check_clean] 发现函数内错误: Line {line} (范围 L{start_line}-L{end_line})")
                return False
            if spec_aux_range and spec_aux_range[0] <= line <= spec_aux_range[1]:
                if logger:
                    logger.debug(
                        f"[check_clean] 发现 SPEC_AUX 内错误: Line {line} "
                        f"(范围 L{spec_aux_range[0]}-L{spec_aux_range[1]})"
                    )
                return False
            external_errors += 1
            # 记录同文件但超出范围的情况（可能是范围计算错误）
            same_file_out_of_range.append(line)
        else:
            external_errors += 1

    if external_errors > 0 and logger:
        logger.info(f"[check_clean] 当前函数无错误，忽略 {external_errors} 个外部错误")
        # 如果有同文件但超出范围的错误，打印警告便于排查范围问题
        if same_file_out_of_range:
            logger.debug(
                f"[check_clean] 同文件但超出范围的错误行: {same_file_out_of_range} "
                f"(函数范围 L{start_line}-L{end_line})"
            )

    return True
