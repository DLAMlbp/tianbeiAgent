"""记忆库工具：让智能体自主读取、检索和维护项目记忆。"""

from agent.memory import (
    MAIN_TOPIC,
    delete_memory,
    list_topics,
    read_memory,
    save_memory,
    search_memories,
)
from agent.tools.registry import tool, truncate


@tool(
    name="memory_read",
    description=(
        "读取项目记忆。topic 填 'MEMORY' 读取核心记忆（.tianbei/MEMORY.md），"
        "或填主题名读取 .tianbei/memories/<topic>.md；不填或填 'LIST' 可查看已有主题列表。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "topic": {
                "type": "string",
                "description": "记忆主题名，例如 'MEMORY'、'architecture'、'pitfalls'，或 'LIST' 列出所有主题",
            },
        },
    },
)
def memory_read(topic: str = MAIN_TOPIC) -> str:
    if topic.strip().upper() == "LIST":
        has_main = read_memory(MAIN_TOPIC) is not None
        topics = list_topics()
        lines = []
        if has_main:
            lines.append("- MEMORY（项目核心记忆）")
        for name, summary in topics:
            lines.append(f"- {name}: {summary}")
        return "当前项目记忆列表：\n" + "\n".join(lines) if lines else "当前项目还没有任何记忆。"

    content = read_memory(topic)
    if content is None:
        available = [name for name, _ in list_topics()]
        hint = f"已有主题：{', '.join(available)}" if available else "当前尚无任何主题记忆"
        return f"未找到名为 {topic!r} 的项目记忆。（{hint}）"
    return truncate(f"[memory:{topic}]\n{content}", 12000)


@tool(
    name="memory_search",
    description="在全局用户记忆和项目所有记忆中按关键词或正则表达式搜索历史记录。",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "搜索关键词或正则表达式"},
        },
        "required": ["query"],
    },
)
def memory_search(query: str) -> str:
    hits = search_memories(query)
    if not hits:
        return f"在记忆库中没有找到与 {query!r} 相关的内容。"
    return truncate("\n".join(hits), 12000)


@tool(
    name="memory_save",
    description=(
        "保存或更新项目记忆（写入 .tianbei/ 目录）。"
        "当发现重要的项目架构、构建/测试命令、用户明确提出的规范或排坑经验时使用。"
        "topic='MEMORY' 写入常驻核心记忆（应保持精炼），其他主题名写入按需加载的主题记忆。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "topic": {
                "type": "string",
                "description": "主题名，'MEMORY' 表示项目核心记忆，或自定义如 'architecture'、'commands'、'pitfalls'",
            },
            "content": {"type": "string", "description": "要保存的完整 Markdown 内容"},
        },
        "required": ["topic", "content"],
    },
)
def memory_save(topic: str, content: str) -> str:
    path = save_memory(topic, content)
    lines = len(content.splitlines())
    return f"已保存项目记忆 {topic!r} -> {path.name}（{lines} 行）"


@tool(
    name="memory_delete",
    description="删除指定的项目记忆文件（用于清理已过时或错误的记忆）。",
    parameters={
        "type": "object",
        "properties": {
            "topic": {"type": "string", "description": "要删除的记忆主题名"},
        },
        "required": ["topic"],
    },
    needs_approval=True,
)
def memory_delete(topic: str) -> str:
    deleted = delete_memory(topic)
    if not deleted:
        return f"未找到名为 {topic!r} 的项目记忆，无需删除。"
    return f"已删除项目记忆 {topic!r}。"
