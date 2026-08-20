"""
规约对齐器

提供 ContractAligner 类，执行完整的规约对齐流程：
1. 初次规约对齐候选的 requires/ensures
2. 规约对齐不通过时，rewrite 允许必要的最小改动
3. 再次规约对齐 rewrite 后的候选
4. 记录规约对齐结果并生成报告
"""

import json
import os
import os.path as osp
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass, field

from llm.contract_alignment import check_contract_alignment, rewrite_contract_candidate
from core.contract_alignment.report import generate_contract_alignment_report


@dataclass
class ContractAlignmentEntry:
    """单个候选的规约对齐记录"""
    candidate_code: str
    stage: str = "initial"
    passed: bool = False
    reason: str = ""
    rewrite_attempted: bool = False
    rewrite_result: Optional[Dict[str, Any]] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "candidate_code": self.candidate_code,
            "stage": self.stage,
            "pass": self.passed,
            "reason": self.reason,
            "rewrite_attempted": self.rewrite_attempted,
            "rewrite_result": self.rewrite_result,
        }


@dataclass
class ContractAlignmentResult:
    """规约对齐结果汇总"""
    function_name: str
    total_candidates: int
    passed: int
    discarded: int
    topup_rounds: int
    entries: List[ContractAlignmentEntry] = field(default_factory=list)
    kept_candidates: List[str] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "function_name": self.function_name,
            "total_candidates": self.total_candidates,
            "passed": self.passed,
            "discarded": self.discarded,
            "topup_rounds": self.topup_rounds,
            "contract_alignments": [e.to_dict() for e in self.entries],
        }


class ContractAligner:
    """
    规约对齐器
    
    执行对齐检查、rewrite 和再次检查循环，筛选合格的候选。
    """
    
    def __init__(
        self,
        contract_alignment_model: str,
        temperature: float = 0,
        logger = None,
    ):
        """
        初始化规约对齐器
        
        Args:
            contract_alignment_model: 规约对齐/重写使用的模型名称
            temperature: LLM 温度参数
            logger: 日志记录器
        """
        self.contract_alignment_model = contract_alignment_model
        self.temperature = temperature
        self.logger = logger
    
    def _log(self, msg: str):
        """记录日志"""
        if self.logger:
            self.logger.info(msg)
        else:
            print(msg)
    
    def align_single(
        self,
        candidate: str,
        func_name: str,
        context: str,
        orig_func_code: str,
    ) -> Tuple[ContractAlignmentEntry, Optional[str]]:
        """
        规约对齐单个候选（含 rewrite 分支）
        
        Args:
            candidate: 候选代码
            func_name: 函数名
            context: 上下文信息
            orig_func_code: 原始函数代码
        
        Returns:
            (ContractAlignmentEntry, 保留的代码或 None)
        """
        # Step 1: 初次规约对齐
        contract_alignment_result = check_contract_alignment(
            contract_alignment_model=self.contract_alignment_model,
            func_name=func_name,
            cand_code=candidate,
            context=context,
            orig_func_code=orig_func_code,
            temperature=self.temperature,
        )
        
        entry = ContractAlignmentEntry(
            candidate_code=candidate,
            stage="initial",
            passed=contract_alignment_result.get("pass", False),
            reason=contract_alignment_result.get("reason", ""),
        )
        
        if entry.passed:
            self._log(f"[CONTRACT_ALIGNMENT] 候选通过规约对齐")
            return entry, candidate
        
        # Step 2: 规约对齐不通过 → 尝试 rewrite
        self._log(f"[CONTRACT_ALIGNMENT] 初次规约对齐不通过: {entry.reason}")
        self._log(f"[REWRITE] 尝试 rewrite 修复规约对齐问题...")
        
        rewritten_code, body_changed = rewrite_contract_candidate(
            rewrite_model=self.contract_alignment_model,
            func_name=func_name,
            orig_func_code=orig_func_code,
            cand_code=candidate,
            alignment_reason=entry.reason,
            context=context,
            temperature=0,  # rewrite 用低温度保证稳定
        )
        
        entry.rewrite_attempted = True
        
        if not rewritten_code:
            # rewrite 失败（无法提取有效代码）
            entry.rewrite_result = {"error": "rewrite 失败：无法提取有效代码"}
            self._log(f"[REWRITE] 重写失败，丢弃候选")
            return entry, None
        
        # Step 3: 对 rewrite 后的候选再次规约对齐（定向验证：传入初次失败原因）
        re_contract_alignment_result = check_contract_alignment(
            contract_alignment_model=self.contract_alignment_model,
            func_name=func_name,
            cand_code=rewritten_code,
            context=context,
            orig_func_code=orig_func_code,
            temperature=self.temperature,
            previous_alignment_reason=entry.reason,
        )
        
        entry.rewrite_result = {
            "rewritten_code": rewritten_code,
            "body_changed": body_changed,
            "re_alignment_pass": re_contract_alignment_result.get("pass", False),
            "re_alignment_reason": re_contract_alignment_result.get("reason", ""),
        }
        
        if re_contract_alignment_result.get("pass", False):
            self._log(f"[REWRITE] 重写后规约对齐通过")
            return entry, rewritten_code
        else:
            self._log(f"[REWRITE] 重写后仍不通过: {re_contract_alignment_result.get('reason', 'unknown')}")
            return entry, None
    
    def align_candidates(
        self,
        candidates: List[str],
        func_name: str,
        context: str,
        orig_func_code: str,
        n_required: int,
    ) -> Tuple[List[ContractAlignmentEntry], List[str]]:
        """
        规约对齐一批候选
        
        Args:
            candidates: 候选代码列表
            func_name: 函数名
            context: 上下文信息
            orig_func_code: 原始函数代码
            n_required: 需要保留的候选数量
        
        Returns:
            (所有规约对齐记录, 保留的候选代码列表)
        """
        entries = []
        kept = []
        
        for cand in candidates:
            entry, kept_code = self.align_single(
                candidate=cand,
                func_name=func_name,
                context=context,
                orig_func_code=orig_func_code,
            )
            entries.append(entry)
            
            if kept_code:
                kept.append(kept_code)
                if len(kept) >= n_required:
                    break
        
        return entries, kept
    
    def save_result(
        self,
        contract_alignment_dir: str,
        func_name: str,
        result: ContractAlignmentResult,
    ):
        """
        保存规约对齐结果（JSON + Markdown 报告）
        
        Args:
            contract_alignment_dir: 规约对齐结果保存目录
            func_name: 函数名
            result: 规约对齐结果
        """
        import re
        safe_func = re.sub(r'[^A-Za-z0-9._-]+', '_', func_name).strip('._-')[:80]
        if not safe_func:
            safe_func = "item"
        
        os.makedirs(contract_alignment_dir, exist_ok=True)
        
        # 保存 JSON
        json_file = osp.join(contract_alignment_dir, f"contract_alignment_{safe_func}.json")
        with open(json_file, 'w', encoding='utf-8') as f:
            json.dump(result.to_dict(), f, ensure_ascii=False, indent=2)
        
        # 生成 Markdown 报告
        generate_contract_alignment_report(
            contract_alignment_dir=contract_alignment_dir,
            safe_func=safe_func,
            func_name=func_name,
            alignment_records=[e.to_dict() for e in result.entries],
            passed=result.passed,
            total=result.total_candidates,
        )
