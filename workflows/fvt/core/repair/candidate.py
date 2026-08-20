"""
候选代码管理模块

提供候选代码的评估结果存储、排序和最优选择功能。
"""

from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any, Tuple


@dataclass
class CandidateEval:
    """
    候选代码的评估结果
    
    Attributes:
        idx: 候选索引
        code: 候选代码内容
        errors_count: 错误数量（-1 表示不可用）
        verified_count: 验证通过数量（-1 表示不可用）
        is_compilable: 是否可编译
        is_verified: 是否完全验证通过
        source: 来源标识，如 "cand_0_initial", "cand_0_repair_1"
        replace_ok: 替换是否成功
        compilation_regression: 是否发生编译退化
        note: 附加说明
    """
    idx: int
    code: str
    errors_count: int = -1
    verified_count: int = -1
    is_compilable: bool = False
    is_verified: bool = False
    source: str = ""
    replace_ok: bool = True
    compilation_regression: bool = False
    note: str = ""
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典格式"""
        return {
            "candidate_idx": self.idx,
            "errors_count": self.errors_count,
            "verified_count": self.verified_count,
            "is_compilable": self.is_compilable,
            "is_verified": self.is_verified,
            "source": self.source,
            "replace_ok": self.replace_ok,
            "compilation_regression": self.compilation_regression,
            "note": self.note,
        }
    
    @classmethod
    def from_dict(cls, d: Dict[str, Any], code: str = "") -> "CandidateEval":
        """从字典创建实例"""
        return cls(
            idx=d.get("candidate_idx", 0),
            code=code,
            errors_count=d.get("errors_count", -1),
            verified_count=d.get("verified_count", -1),
            is_compilable=d.get("is_compilable", False),
            is_verified=d.get("is_verified", False),
            source=d.get("source", ""),
            replace_ok=d.get("replace_ok", True),
            compilation_regression=d.get("compilation_regression", False),
            note=d.get("note", ""),
        )


class CandidateManager:
    """
    候选代码管理器
    
    负责：
    - 存储所有候选评估结果
    - 按择优规则排序
    - 选择最优可编译版本
    """
    
    def __init__(self):
        self.attempts: List[CandidateEval] = []
    
    def add(self, candidate: CandidateEval) -> None:
        """添加候选评估结果"""
        self.attempts.append(candidate)
    
    def add_from_eval_dict(
        self,
        idx: int,
        code: str,
        eval_dict: Dict[str, Any],
        source: str = "",
    ) -> CandidateEval:
        """
        从评估字典添加候选
        
        Args:
            idx: 候选索引
            code: 候选代码
            eval_dict: 评估结果字典
            source: 来源标识
        
        Returns:
            创建的 CandidateEval 实例
        """
        candidate = CandidateEval(
            idx=idx,
            code=code,
            errors_count=eval_dict.get("errors_count", -1),
            verified_count=eval_dict.get("verified_count", -1),
            is_compilable=eval_dict.get("is_compilable", False),
            is_verified=eval_dict.get("is_verified", False),
            source=source,
            replace_ok=eval_dict.get("replace_ok", True),
        )
        self.attempts.append(candidate)
        return candidate
    
    def clear(self) -> None:
        """清空所有候选"""
        self.attempts.clear()
    
    @staticmethod
    def sort_key(candidate: CandidateEval) -> Tuple[int, float, int]:
        """
        候选择优排序键
        
        排序规则（升序）：
        1. verified_count 降序（-1 视为最差）
        2. errors_count 升序（-1 或不可编译视为 +inf）
        3. idx 降序（同质量时选取 idx 更大的候选，即更后生成的）
        
        Args:
            candidate: 候选评估结果
        
        Returns:
            排序键元组 (-verified_key, errors_key, -idx)
        """
        errors = candidate.errors_count
        is_compilable = candidate.is_compilable
        
        if (not is_compilable) or (errors is None) or (errors < 0):
            errors_key = float('inf')
        else:
            errors_key = errors
        
        verified = candidate.verified_count
        verified_key = verified if (verified is not None and verified >= 0) else -1
        
        return (-verified_key, errors_key, -candidate.idx)
    
    def get_sorted(self) -> List[CandidateEval]:
        """
        获取按择优规则排序后的候选列表
        
        Returns:
            排序后的候选列表（不修改原列表）
        """
        return sorted(self.attempts, key=self.sort_key)
    
    def select_best_compilable(self) -> Optional[CandidateEval]:
        """
        从所有尝试中选择最优可编译版本
        
        排序规则：verified 降序、errors 升序；同质量时选最后插入（最新修复结果）
        
        Returns:
            最优可编译版本，若无可编译版本返回 None
        """
        # 带插入位置编号，用于同质量时偏好最后插入的候选
        compilable = [
            (pos, a) for pos, a in enumerate(self.attempts) if a.is_compilable
        ]
        
        if not compilable:
            return None
        
        # 按 verified 降序、errors 升序、插入位置降序（同质量选最后一个）
        compilable.sort(key=lambda pa: (
            -pa[1].verified_count if pa[1].verified_count >= 0 else 1,
            pa[1].errors_count if pa[1].errors_count >= 0 else float('inf'),
            -pa[0],  # 同质量时，插入位置越靠后越优先
        ))
        
        return compilable[0][1]
    
    def get_summary(self) -> List[Dict[str, Any]]:
        """
        获取所有尝试的摘要（用于 JSON 落盘）
        
        Returns:
            尝试摘要列表，代码字段截断到前 500 字符
        """
        summaries = []
        for attempt in self.attempts:
            summary = {
                "source": attempt.source,
                "eval": {
                    "errors_count": attempt.errors_count,
                    "verified_count": attempt.verified_count,
                    "is_compilable": attempt.is_compilable,
                    "is_verified": attempt.is_verified,
                },
                "compilation_regression": attempt.compilation_regression,
            }
            if attempt.note:
                summary["note"] = attempt.note
            
            # 代码预览（截断）
            code_preview = attempt.code[:500] if attempt.code else ""
            if len(attempt.code) > 500:
                code_preview += "...(truncated)"
            summary["code_preview"] = code_preview
            
            summaries.append(summary)
        
        return summaries
    
    def count_regressions(self) -> int:
        """统计发生编译退化的版本数量"""
        return sum(1 for a in self.attempts if a.compilation_regression)
    
    def __len__(self) -> int:
        return len(self.attempts)
    
    def __iter__(self):
        return iter(self.attempts)


# ==================== 兼容函数（向后兼容） ====================

def candidate_sort_key(eval_item: Dict[str, Any]) -> Tuple[int, float, int]:
    """
    候选择优排序（兼容旧代码的字典格式）
    
    1) verified_count 降序（-1 视为最差）
    2) errors_count 升序（-1 或不可编译视为 +inf）
    3) candidate_idx 降序（同质量时选 idx 更大的，即更后生成的）
    """
    errors = eval_item.get('errors_count', -1)
    is_compilable = eval_item.get('is_compilable', False)
    if (not is_compilable) or (errors is None) or (errors < 0):
        errors_key = float('inf')
    else:
        errors_key = errors

    verified = eval_item.get('verified_count', -1)
    verified_key = verified if (verified is not None and verified >= 0) else -1

    cand_idx = eval_item.get('candidate_idx', 0)
    return (-verified_key, errors_key, -cand_idx)
