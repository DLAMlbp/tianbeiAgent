"""导入所有工具模块，让 @tool 装饰器完成注册。

新增工具：在 tools/ 下建一个文件，用 @tool 声明函数，然后在这里 import 它。
"""

from agent.tools import files, memory_tools, search, shell, skill_tools, web  # noqa: F401
from agent.tools.registry import all_schemas, get_tool, set_workspace

__all__ = ["all_schemas", "get_tool", "set_workspace"]
