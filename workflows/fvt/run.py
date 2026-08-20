#!/usr/bin/env python3

import os
import time
import argparse
import os.path as osp
from pathlib import Path
from typing import Optional

from utils.runtime_config import get_config, set_config
from utils.logger import setup_logger
from core.steps import step_registry


def parse_args():
    """解析命令行参数"""
    parser = argparse.ArgumentParser(description="多步骤代码生成任务")
    
    # 项目路径
    parser.add_argument(
        "--project_path", type=str,
        default='Dateset/Datasets_FVT/Y/fvt3-page-acquisition-safety',
        help="fvt项目根目录路径"
    )
    parser.add_argument(
        "--result_save_path", type=str,
        default='../../outputs/fvt/fvt3'
    )
    
    # 模型配置
    parser.add_argument(
        "--model_name", type=str, default=None,
        help="生成阶段模型名称（不指定时回退到 config.yaml 的 generation.model_name）"
    )
    parser.add_argument(
        "--repair_model_name", type=str, default=None,
        help="修复阶段统一使用的模型名称（如不指定则回落到 config.yaml / --model_name）"
    )
    parser.add_argument(
        "--planner_model_name", type=str, default=None,
        help="修复阶段 Planner 模型名称"
    )
    parser.add_argument(
        "--repairer_model_name", type=str, default=None,
        help="修复阶段 Repairer 模型名称"
    )
    parser.add_argument(
        "--actor_model_name", type=str, default=None,
        help="修复阶段 Actor 模型名称"
    )
    
    # 生成配置
    parser.add_argument(
        "--n", type=int, default=1,
        help="生成的候选数量"
    )
    parser.add_argument(
        "--temperature", type=float, default=None,
        help="LLM 采样温度"
    )
    
    # 步骤选择
    step_names = step_registry.list_steps()
    parser.add_argument(
        "--step", type=str, default="specification_func",
        choices=step_names,
        help=f"指定执行的步骤。可选: {', '.join(step_names)}"
    )
    parser.add_argument(
        "--input_dir", type=str, default=None,
        help="指定输入项目目录（包含 project_0, project_1, ... 的目录）"
    )
    
    return parser.parse_args()


def validate_paths(args) -> bool:
    """验证路径有效性"""
    project_path = Path(args.project_path)
    if not project_path.exists() or not project_path.is_dir():
        print(f"错误: 项目路径不存在或不是目录: {project_path}")
        return False
    
    # 检查输入目录
    if args.input_dir:
        input_root = Path(args.input_dir)
        if not input_root.exists() or not input_root.is_dir():
            print(f"错误: 输入目录不存在或不是目录: {input_root}")
            return False
        if (input_root / "output.csv").exists() or (input_root / "src").exists():
            return True
        if not (input_root / "project_0").exists():
            print(f"错误: 输入目录中不存在 project_0，且未检测到项目结构（output.csv/src）")
            return False
    
    return True


def main():
    """主入口"""
    args = parse_args()
    
    # 验证路径
    if not validate_paths(args):
        return
    
    # 加载全局配置
    config = get_config()
    # 将本次运行配置注册为唯一运行态来源，避免各模块重复读文件产生配置分裂
    set_config(config)
    
    # 选择生成模型：命令行优先，其次配置文件 generation.model_name，最后回退默认值
    generation_cfg = config.get("generation", {}) if isinstance(config, dict) else {}
    effective_model_name = (
        args.model_name
        or generation_cfg.get("model_name")
        or "qwen-coder"
    )

    # 设置输出目录
    project_name = Path(args.project_path).name
    exp_name = f'{project_name}_{args.step}'
    result_save_path = osp.join(args.result_save_path, exp_name)
    os.makedirs(result_save_path, exist_ok=True)
    
    # 配置 logger
    log_file_path = osp.join(result_save_path, f'{project_name}_{effective_model_name}.log')
    logger = setup_logger(log_file_path, name=__name__)
    
    logger.info(f'args = \n{args}')
    logger.info(f'生效生成模型: {effective_model_name}')
    logger.info(f'执行步骤: {args.step}')
    
    start_time = time.time()
    
    try:
        # 创建步骤实例
        step = step_registry.create(args.step, config, logger)
        if step is None:
            logger.error(f"未知步骤: {args.step}")
            return
        
        # 执行步骤
        success_count = step.run(
            project_path=str(args.project_path),
            output_dir=result_save_path,
            n=args.n,
            model_name=effective_model_name,
            input_dir=args.input_dir,
            temperature=args.temperature,
            repair_model_name=args.repair_model_name,
            planner_model_name=args.planner_model_name,
            repairer_model_name=args.repairer_model_name,
            actor_model_name=args.actor_model_name,
        )
        
        logger.info(f"========== 总结 ==========")
        logger.info(f"成功处理: {success_count}")
        
    except Exception as e:
        logger.exception(f"[FAIL] 执行失败: {e}")
    
    # 记录时间
    total_time = time.time() - start_time
    h, rem = divmod(total_time, 3600)
    m, s = divmod(rem, 60)
    logger.info(f"Total experiment time: {int(h)}h {int(m)}m {s:.2f}s")


if __name__ == "__main__":
    main()
