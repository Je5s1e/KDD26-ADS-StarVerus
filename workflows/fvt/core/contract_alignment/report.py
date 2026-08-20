"""
规约对齐报告生成

生成人类可读的 Markdown 格式规约对齐报告。
"""

import os.path as osp
from typing import List, Dict, Any


def generate_contract_alignment_report(
    contract_alignment_dir: str,
    safe_func: str,
    func_name: str,
    alignment_records: List[Dict[str, Any]],
    passed: int,
    total: int,
):
    """
    生成人类可读的规约对齐对比 Markdown 文件
    
    Args:
        contract_alignment_dir: 规约对齐结果目录
        safe_func: 安全的函数名（用于文件名）
        func_name: 原始函数名
        alignment_records: 规约对齐记录列表
        passed: 通过数量
        total: 总数量
    """
    md_file = osp.join(contract_alignment_dir, f"contract_alignment_{safe_func}.md")
    
    lines = [
        f"# Contract Alignment Report / 规约对齐报告: `{func_name}`",
        "",
        f"**通过/总数**: {passed}/{total}",
        "",
        "---",
        "",
    ]
    
    for i, contract_alignment in enumerate(alignment_records):
        cand_code = contract_alignment.get("candidate_code", contract_alignment.get("candidate_preview", ""))
        initial_pass = contract_alignment.get("pass", False)
        reason = contract_alignment.get("reason", "")
        rewrite_attempted = contract_alignment.get("rewrite_attempted", False)
        rewrite_result = contract_alignment.get("rewrite_result")
        
        lines.append(f"## 候选 {i + 1}")
        lines.append("")
        
        # 初次规约对齐结果
        status_icon = "✅" if initial_pass else "❌"
        lines.append(f"### 初次规约对齐: {status_icon} {'通过' if initial_pass else '不通过'}")
        lines.append("")
        lines.append(f"**原因**: {reason}")
        lines.append("")
        lines.append("**原始候选代码**:")
        lines.append("```rust")
        lines.append(cand_code)
        lines.append("```")
        lines.append("")
        
        # Rewrite 结果
        if rewrite_attempted and rewrite_result:
            if "error" in rewrite_result:
                lines.append(f"### Rewrite: ⚠️ 失败")
                lines.append("")
                lines.append(f"**错误**: {rewrite_result.get('error', '')}")
            else:
                rewritten_code = rewrite_result.get("rewritten_code", rewrite_result.get("rewritten_preview", ""))
                re_alignment_pass = rewrite_result.get("re_alignment_pass", False)
                re_alignment_reason = rewrite_result.get("re_alignment_reason", "")
                
                re_status_icon = "✅" if re_alignment_pass else "❌"
                lines.append(f"### Rewrite 后再规约对齐: {re_status_icon} {'通过' if re_alignment_pass else '不通过'}")
                lines.append("")
                lines.append(f"**再规约对齐原因**: {re_alignment_reason}")
                lines.append("")
                lines.append("**重写后代码** (优先修改 requires/ensures，必要时允许最小函数体调整):")
                lines.append("```rust")
                lines.append(rewritten_code)
                lines.append("```")
            lines.append("")
        
        lines.append("---")
        lines.append("")
    
    with open(md_file, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
