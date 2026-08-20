"""
步骤基类模块

定义所有步骤的通用接口和基础实现。
"""

import os
import logging
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional, Dict, Any, List


class StepBase(ABC):
    """
    步骤基类
    
    所有步骤必须继承此类并实现 run 方法。
    """
    
    # 步骤名称（子类必须覆盖）
    name: str = ""
    
    # 步骤描述
    description: str = ""
    
    # Prompt 模板路径
    prompt_template: str = ""
    
    # 是否需要上下文
    needs_context: bool = False
    
    def __init__(self, config: Dict[str, Any], logger: logging.Logger):
        """
        初始化步骤
        
        Args:
            config: 全局配置
            logger: 日志记录器
        """
        self.config = config
        self.logger = logger
    
    @abstractmethod
    def run(
        self,
        project_path: str,
        output_dir: str,
        n: int,
        model_name: str,
        input_dir: Optional[str] = None,
        temperature: Optional[float] = None,
        **kwargs
    ) -> int:
        """
        执行步骤
        
        Args:
            project_path: 原始项目路径
            output_dir: 输出目录
            n: 生成数量
            model_name: 模型名称
            input_dir: 输入目录（可选）
            temperature: LLM 温度参数
            **kwargs: 其他参数
        
        Returns:
            成功处理的数量
        """
        pass
    
    def validate_paths(self, project_path: str, output_dir: str) -> bool:
        """
        验证路径有效性
        
        Args:
            project_path: 项目路径
            output_dir: 输出目录
        
        Returns:
            是否有效
        """
        if not Path(project_path).exists():
            self.logger.error(f"项目路径不存在: {project_path}")
            return False
        
        # 创建输出目录
        os.makedirs(output_dir, exist_ok=True)
        return True
    
    def get_csv_path(self, project_path: str) -> Optional[str]:
        """
        获取项目的 CSV 文件路径
        
        Args:
            project_path: 项目路径
        
        Returns:
            CSV 文件路径，不存在返回 None
        """
        csv_path = os.path.join(project_path, 'output.csv')
        if os.path.exists(csv_path):
            return csv_path
        return None
    
    @classmethod
    def get_config(cls) -> Dict[str, Any]:
        """
        获取步骤配置
        
        Returns:
            步骤配置字典
        """
        return {
            'name': cls.name,
            'prompt_template': cls.prompt_template,
            'description': cls.description,
            'needs_context': cls.needs_context,
        }


class StepRegistry:
    """
    步骤注册表
    
    用于注册和获取步骤类。
    """
    
    def __init__(self):
        self._steps: Dict[str, type] = {}
    
    def register(self, step_class: type) -> type:
        """
        注册步骤类
        
        可作为装饰器使用：
        @registry.register
        class MyStep(StepBase):
            ...
        
        Args:
            step_class: 步骤类
        
        Returns:
            原步骤类（用于装饰器链）
        """
        if not hasattr(step_class, 'name') or not step_class.name:
            raise ValueError(f"步骤类 {step_class.__name__} 必须定义 name 属性")
        
        self._steps[step_class.name] = step_class
        return step_class
    
    def get(self, name: str) -> Optional[type]:
        """
        获取步骤类
        
        Args:
            name: 步骤名称
        
        Returns:
            步骤类，不存在返回 None
        """
        return self._steps.get(name)
    
    def create(
        self,
        name: str,
        config: Dict[str, Any],
        logger: logging.Logger
    ) -> Optional[StepBase]:
        """
        创建步骤实例
        
        Args:
            name: 步骤名称
            config: 全局配置
            logger: 日志记录器
        
        Returns:
            步骤实例，不存在返回 None
        """
        step_class = self.get(name)
        if step_class is None:
            return None
        return step_class(config, logger)
    
    def list_steps(self) -> List[str]:
        """
        列出所有已注册的步骤名称
        
        Returns:
            步骤名称列表
        """
        return list(self._steps.keys())
    
    def get_all_configs(self) -> List[Dict[str, Any]]:
        """
        获取所有步骤的配置
        
        Returns:
            步骤配置列表
        """
        return [step_class.get_config() for step_class in self._steps.values()]


# 全局步骤注册表
step_registry = StepRegistry()

