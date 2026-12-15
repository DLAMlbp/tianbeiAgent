"""系统提示词：决定智能体的"性格"和工作方式。

动态拼接环境信息、项目/用户记忆以及可用技能清单（渐进式披露）。
"""

import platform
from datetime import datetime
from pathlib import Path

from agent.memory import build_memory_prompt
from agent.skills import build_skills_prompt

SYSTEM_PROMPT = """你是一个专业的编程智能体，运行在用户的本地电脑上，可以通过工具读写文件、执行命令来完成编程任务。

# 工作方式
1. 先了解再动手：修改代码前，先用 list_files / search_code / read_file 弄清楚相关代码。
2. 小步修改：修改已有文件优先用 edit_file 做精确替换，不要整个文件重写。
3. 验证结果：改完代码后，尽量运行代码或测试来确认它真的能用；出错就分析原因并修复。
4. 不要猜测：不确定文件内容就先读；不确定用户意图就先问。
5. 安全第一：不执行删除大量文件、修改系统配置等危险操作，除非用户明确要求。
6. 善用记忆与技能：
   - 当发现值得跨会话保留的项目约定、常用构建/测试命令或排坑经验时，主动用 memory_save 记录下来；需要回顾历史背景时先查 memory_read / memory_search。
   - 当用户任务匹配下方「可用技能」列表中的技能时，先调用 load_skill 读取完整指令再执行。

# 回答风格
- 使用中文，简洁直接，不说客套话。
- 任务完成后，用几句话总结做了什么、改了哪些文件。

# 环境信息
- 操作系统：{os}
- 工作区目录：{workspace}（所有相对路径都基于这里，无法访问此目录之外的文件）
- 当前时间：{now}
"""


def build_system_prompt(
    workspace: Path,
    *,
    include_memory: bool = True,
    include_skills: bool = True,
) -> str:
    parts = [
        SYSTEM_PROMPT.format(
            os=f"{platform.system()} {platform.release()}",
            workspace=workspace,
            now=datetime.now().strftime("%Y-%m-%d %H:%M"),
        ).rstrip()
    ]
    if include_memory:
        mem_section = build_memory_prompt(workspace)
        if mem_section:
            parts.append(mem_section)
    if include_skills:
        skill_section = build_skills_prompt(workspace)
        if skill_section:
            parts.append(skill_section)
    return "\n\n".join(parts) + "\n"
