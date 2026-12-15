"""技能工具：按需加载技能的完整指令。"""

from agent.skills import load_skill_content
from agent.tools.registry import tool


@tool(
    name="load_skill",
    description="加载指定技能的完整工作流指令（SKILL.md 正文）。当任务匹配系统提示词中列出的技能时先调用此工具。",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "技能名称，例如 'init-memory'、'code-review'、'debug-fix'"},
        },
        "required": ["name"],
    },
)
def load_skill(name: str) -> str:
    return load_skill_content(name)
