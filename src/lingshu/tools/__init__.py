"""工具注册。"""

from __future__ import annotations

from lingshu.tools.base import ToolRegistry
from lingshu.tools import files, shell, search


def build_registry() -> ToolRegistry:
    """构建包含所有工具的注册表。"""
    registry = ToolRegistry()
    files.register(registry)
    shell.register(registry)
    search.register(registry)
    return registry
