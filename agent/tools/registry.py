"""工具注册中心。

用 @tool 装饰器声明一个工具，它就会自动出现在给模型的工具列表里。
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict  # JSON Schema，告诉模型这个工具需要哪些参数
    func: Callable[..., str]
    needs_approval: bool = False  # 有副作用的工具（写文件、执行命令）需要用户确认


_REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, parameters: dict, needs_approval: bool = False):
    def decorator(func):
        _REGISTRY[name] = Tool(name, description, parameters, func, needs_approval)
        return func
    return decorator


def get_tool(name: str) -> Tool | None:
    return _REGISTRY.get(name)


def all_schemas() -> list[dict]:
    """转换成 OpenAI 格式的工具定义列表。"""
    return [
        {
            "type": "function",
            "function": {"name": t.name, "description": t.description, "parameters": t.parameters},
        }
        for t in _REGISTRY.values()
    ]


# ---------- 工作区沙箱 ----------

class Workspace:
    root: Path = Path.cwd()


def set_workspace(path: Path) -> None:
    Workspace.root = path.resolve()


def resolve_path(path: str) -> Path:
    """把相对路径转成绝对路径，并禁止访问工作区之外的文件。"""
    p = (Workspace.root / path).resolve()
    if not p.is_relative_to(Workspace.root):
        raise PermissionError(f"禁止访问工作区之外的路径: {path}")
    return p


def truncate(text: str, limit: int = 20000) -> str:
    """工具输出太长会撑爆上下文，这里做截断。"""
    if len(text) <= limit:
        return text
    half = limit // 2
    return text[:half] + f"\n\n...（中间省略 {len(text) - limit} 个字符）...\n\n" + text[-half:]
