import json
import os.path as osp
import re
import shutil
import time
from typing import Dict, List, Tuple

from core.eval.verus_runner import evaluate_project
from core.repair.candidate import CandidateManager
from utils.indent_util import replace_function_in_file


def evaluate_candidates(
    project_dir: str,
    filename: str,
    old_func_code: str,
    func_name: str,
    candidates: List[str],
    per_func_tmp_root: str,
    replace_fn=replace_function_in_file,
    evaluate_project_fn=evaluate_project,
    logger=None,
) -> Tuple[List[Dict], CandidateManager]:
    """评估所有候选。"""
    eval_items = []
    candidate_manager = CandidateManager()

    for cand_idx, cand_code in enumerate(candidates):
        if not cand_code or not cand_code.strip():
            if logger:
                logger.warning(f"[WARN] 候选 {cand_idx} 为空，跳过")
            eval_items.append({
                "candidate_idx": cand_idx,
                "errors_count": -1,
                "verified_count": -1,
                "is_compilable": False,
                "is_verified": False,
                "replace_ok": False,
            })
            continue

        if "```" in cand_code:
            if logger:
                logger.warning(f"[WARN] 候选 {cand_idx} 包含 fence 残片，跳过")
            eval_items.append({
                "candidate_idx": cand_idx,
                "errors_count": -1,
                "verified_count": -1,
                "is_compilable": False,
                "is_verified": False,
                "replace_ok": False,
            })
            continue

        fn_pattern = rf"\bfn\s+{re.escape(func_name)}\b"
        if not re.search(fn_pattern, cand_code):
            if logger:
                logger.warning(f"[WARN] 候选 {cand_idx} 不包含目标函数 {func_name}，跳过")
            eval_items.append({
                "candidate_idx": cand_idx,
                "errors_count": -1,
                "verified_count": -1,
                "is_compilable": False,
                "is_verified": False,
                "replace_ok": False,
            })
            continue

        tmp_project_dir = osp.join(per_func_tmp_root, f"cand_{cand_idx}")
        if osp.exists(tmp_project_dir):
            ts = time.strftime("%Y%m%d_%H%M%S")
            backup_dir = f"{tmp_project_dir}_old_{ts}"
            suffix = 0
            while osp.exists(backup_dir):
                suffix += 1
                backup_dir = f"{tmp_project_dir}_old_{ts}_{suffix}"
            shutil.move(tmp_project_dir, backup_dir)

        shutil.copytree(project_dir, tmp_project_dir)
        tmp_file_path = osp.join(tmp_project_dir, filename)
        replace_result = replace_fn(tmp_file_path, old_func_code, cand_code)
        if isinstance(replace_result, tuple):
            replace_ok, on_disk_func_code = replace_result
        else:
            replace_ok, on_disk_func_code = replace_result, None

        if not replace_ok:
            if logger:
                logger.warning(f"[WARN] 候选 {cand_idx} 写入失败")
            eval_items.append({
                "candidate_idx": cand_idx,
                "errors_count": -1,
                "verified_count": -1,
                "is_compilable": False,
                "is_verified": False,
                "replace_ok": False,
            })
            continue

        try:
            result = evaluate_project_fn(tmp_project_dir)
            eval_items.append({
                "candidate_idx": cand_idx,
                "errors_count": result.get("errors_count", -1),
                "verified_count": result.get("verified_count", -1),
                "is_compilable": result.get("is_compilable", False),
                "is_verified": result.get("is_verified", False),
                "replace_ok": True,
                "on_disk_func_code": on_disk_func_code,
            })
            if logger:
                logger.info(
                    f"  cand_{cand_idx}: errors={eval_items[-1]['errors_count']}, "
                    f"verified={eval_items[-1]['verified_count']}, compilable={eval_items[-1]['is_compilable']}"
                )

            with open(osp.join(tmp_project_dir, "verus_eval.json"), "w", encoding="utf-8") as f:
                json.dump(result, f, ensure_ascii=False, indent=2)
        except Exception as e:
            if logger:
                logger.warning(f"[WARN] 候选 {cand_idx} verus 评估异常: {e}")
            eval_items.append({
                "candidate_idx": cand_idx,
                "errors_count": -1,
                "verified_count": -1,
                "is_compilable": False,
                "is_verified": False,
                "replace_ok": True,
                "exception": str(e),
            })

    return eval_items, candidate_manager

