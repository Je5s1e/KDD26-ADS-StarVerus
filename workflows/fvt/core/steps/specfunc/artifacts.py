import json
import os.path as osp
from typing import Dict, List

from core.contract_alignment.report import generate_contract_alignment_report


def save_prompt_and_candidates(
    prompt_dir: str,
    safe_func: str,
    prompt_messages: List[Dict],
    raw_candidates: List[str],
) -> None:
    """保存 prompt 和候选内容。"""
    prompt_file = osp.join(prompt_dir, f"prompt_specfunc_{safe_func}.txt")
    with open(prompt_file, "w", encoding="utf-8") as f:
        for msg in prompt_messages:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            f.write(f"========== [{role.upper()}] ==========\n")
            f.write(content)
            f.write("\n\n")
        f.write("========== [RAW_CANDIDATES] ==========\n")
        for cand_idx, cand_code in enumerate(raw_candidates):
            f.write(f"\n---------- cand_{cand_idx} ----------\n")
            f.write(cand_code)
            f.write("\n")


def save_eval_result(
    eval_dir: str,
    safe_func: str,
    func_name: str,
    filename: str,
    weight: int,
    n_candidates: int,
    eval_items: List[Dict],
    candidate_manager,
) -> None:
    """保存评估结果。"""
    eval_file = osp.join(eval_dir, f"eval_specfunc_{safe_func}.json")
    eval_dump = {
        "function_name": func_name,
        "filename": filename,
        "weight": weight,
        "n_candidates": n_candidates,
        "candidates_eval": eval_items,
        "all_attempts_summary": candidate_manager.get_summary(),
    }
    with open(eval_file, "w", encoding="utf-8") as f:
        json.dump(eval_dump, f, ensure_ascii=False, indent=2)


def save_contract_alignment_result(
    contract_alignment_dir: str,
    safe_func: str,
    func_name: str,
    alignment_records: List[Dict],
    total_candidates: int,
    passed: int,
    topup_rounds: int,
) -> None:
    """保存规约对齐结果（JSON + 人类可读 Markdown）。"""
    contract_alignment_file = osp.join(contract_alignment_dir, f"contract_alignment_{safe_func}.json")

    contract_alignment_dump = {
        "function_name": func_name,
        "total_candidates": total_candidates,
        "passed": passed,
        "discarded": total_candidates - passed,
        "topup_rounds": topup_rounds,
        "contract_alignments": alignment_records,
    }
    with open(contract_alignment_file, "w", encoding="utf-8") as f:
        json.dump(contract_alignment_dump, f, ensure_ascii=False, indent=2)

    generate_contract_alignment_report(
        contract_alignment_dir=contract_alignment_dir,
        safe_func=safe_func,
        func_name=func_name,
        alignment_records=alignment_records,
        passed=passed,
        total=total_candidates,
    )
