from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from core.contract_alignment import ContractAligner


@dataclass
class ContractAlignmentFlowResult:
    candidates: List[str]
    alignment_records: List[Dict]
    contract_alignment_hint: str
    proceed: bool


def _build_contract_alignment_hint(alignment_records: List[Dict]) -> str:
    hint_parts = []
    for entry_dict in alignment_records:
        if entry_dict.get("rewrite_attempted"):
            reason = entry_dict.get("reason", "")
            rewrite_result = entry_dict.get("rewrite_result") or {}
            body_changed = rewrite_result.get("body_changed", False)
            if reason:
                hint = f"- {reason}"
                if body_changed:
                    hint += " (function body was also modified during contract rewrite)"
                hint_parts.append(hint)
    return "\n".join(hint_parts)


def run_contract_alignment_flow(
    candidates: List[str],
    n_candidates: int,
    func_name: str,
    context_content: str,
    old_func_code: str,
    contract_alignment_enabled: bool,
    contract_alignment_model: str,
    contract_alignment_temperature: float,
    contract_alignment_max_topup_rounds: int,
    contract_alignment_soft_fail: bool,
    generate_topup_candidates: Callable[[int], List[str]],
    save_contract_alignment_result: Callable[[List[Dict], int, int, int], None],
    logger=None,
) -> ContractAlignmentFlowResult:
    if not contract_alignment_enabled:
        return ContractAlignmentFlowResult(
            candidates=candidates,
            alignment_records=[],
            contract_alignment_hint="",
            proceed=True,
        )

    original_candidates = list(candidates)
    aligner = ContractAligner(
        contract_alignment_model=contract_alignment_model,
        temperature=contract_alignment_temperature,
        logger=logger,
    )

    alignment_records: List[Dict] = []
    kept_candidates: List[str] = []
    round_idx = 0
    current_candidates = candidates

    while len(kept_candidates) < n_candidates and round_idx <= contract_alignment_max_topup_rounds:
        entries, kept = aligner.align_candidates(
            candidates=current_candidates,
            func_name=func_name,
            context=context_content,
            orig_func_code=old_func_code,
            n_required=n_candidates - len(kept_candidates),
        )
        alignment_records.extend([e.to_dict() for e in entries])
        kept_candidates.extend(kept)

        if len(kept_candidates) < n_candidates and round_idx < contract_alignment_max_topup_rounds:
            need = n_candidates - len(kept_candidates)
            if logger:
                logger.info(f"[TOPUP] 规约对齐通过 {len(kept_candidates)}/{n_candidates}，补充生成 {need} 个")
            current_candidates = generate_topup_candidates(need)
            round_idx += 1
        else:
            break

    save_contract_alignment_result(
        alignment_records=alignment_records,
        total_candidates=len(candidates) + round_idx,
        passed=len(kept_candidates),
        topup_rounds=round_idx,
    )

    if not kept_candidates:
        if logger:
            logger.warning(f"[CONTRACT_ALIGNMENT] 函数 {func_name} 所有候选均未通过规约对齐（含 rewrite 尝试）")
        if not contract_alignment_soft_fail:
            return ContractAlignmentFlowResult(
                candidates=[],
                alignment_records=alignment_records,
                contract_alignment_hint=_build_contract_alignment_hint(alignment_records),
                proceed=False,
            )
        if logger:
            logger.warning(
                f"[CONTRACT_ALIGNMENT] soft_fail=true：回退使用原始 {len(original_candidates)} 个候选继续评估"
            )
        candidates_after_contract_alignment = original_candidates
    else:
        candidates_after_contract_alignment = kept_candidates
        if logger:
            logger.info(f"[CONTRACT_ALIGNMENT] 函数 {func_name} 规约对齐完成，{len(candidates_after_contract_alignment)} 个候选通过（含 rewrite）")

    return ContractAlignmentFlowResult(
        candidates=candidates_after_contract_alignment,
        alignment_records=alignment_records,
        contract_alignment_hint=_build_contract_alignment_hint(alignment_records),
        proceed=True,
    )
