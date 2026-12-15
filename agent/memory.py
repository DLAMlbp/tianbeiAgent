"""项目与用户记忆库：基于 Markdown 文件的持久化记忆。

目录约定：
- 全局用户记忆：~/.tianbei/memory.md（跨项目偏好，可通过 TIANBEI_HOME 覆盖）
- 项目核心记忆：<workspace>/.tianbei/MEMORY.md（每次启动注入系统提示词）
- 项目主题记忆：<workspace>/.tianbei/memories/<topic>.md（提示词仅列索引，按需读取）
"""

from __future__ import annotations

import re
from pathlib import Path

from agent.tools.registry import Workspace

MAIN_TOPIC = "MEMORY"
_TOPIC_RE = re.compile(r"^[\w\-]+$", re.UNICODE)

_USER_DIR: Path = Path.home() / ".tianbei"


def get_user_dir() -> Path:
    return _USER_DIR


def set_user_dir(path: Path) -> None:
    global _USER_DIR
    _USER_DIR = path.expanduser().resolve()


def _ws(workspace: Path | None) -> Path:
    return (workspace or Workspace.root).resolve()


def user_memory_file() -> Path:
    return get_user_dir() / "memory.md"


def project_memory_dir(workspace: Path | None = None) -> Path:
    return _ws(workspace) / ".tianbei"


def project_main_file(workspace: Path | None = None) -> Path:
    return project_memory_dir(workspace) / "MEMORY.md"


def project_topics_dir(workspace: Path | None = None) -> Path:
    return project_memory_dir(workspace) / "memories"


def normalize_topic(topic: str) -> str:
    """校验并规范化记忆主题名，防止路径穿越。"""
    cleaned = topic.strip()
    if cleaned.lower().endswith(".md"):
        cleaned = cleaned[:-3].strip()
    if not cleaned:
        raise ValueError("记忆主题名不能为空。")
    if cleaned.upper() == MAIN_TOPIC:
        return MAIN_TOPIC
    if len(cleaned) > 64 or cleaned in {".", ".."} or not _TOPIC_RE.match(cleaned):
        raise ValueError(f"非法的记忆主题名：{topic!r}（仅允许字母、数字、中文、下划线和短横线）")
    return cleaned


def resolve_topic_file(topic: str, workspace: Path | None = None) -> Path:
    """把主题名映射为工作区 .tianbei/ 下的绝对文件路径。"""
    norm = normalize_topic(topic)
    base = project_memory_dir(workspace).resolve()
    target = (
        project_main_file(workspace).resolve()
        if norm == MAIN_TOPIC
        else (project_topics_dir(workspace) / f"{norm}.md").resolve()
    )
    if not target.is_relative_to(base):
        raise PermissionError(f"禁止访问记忆目录之外的路径：{topic}")
    return target


def _first_summary_line(text: str, limit: int = 80) -> str:
    for line in text.splitlines():
        stripped = line.strip().lstrip("#").strip()
        if stripped:
            return stripped if len(stripped) <= limit else stripped[:limit] + "…"
    return "（空）"


def list_topics(workspace: Path | None = None) -> list[tuple[str, str]]:
    """列出所有项目主题记忆：[(topic, 首行摘要), ...]。"""
    tdir = project_topics_dir(workspace)
    if not tdir.is_dir():
        return []
    items: list[tuple[str, str]] = []
    for p in sorted(tdir.glob("*.md"), key=lambda x: x.name.lower()):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        items.append((p.stem, _first_summary_line(text)))
    return items


def read_memory(topic: str = MAIN_TOPIC, workspace: Path | None = None) -> str | None:
    """读取指定项目记忆（topic='MEMORY' 表示核心记忆），不存在返回 None。"""
    path = resolve_topic_file(topic, workspace)
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8", errors="replace")


def read_user_memory() -> str | None:
    path = user_memory_file()
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8", errors="replace")


def save_memory(topic: str, content: str, workspace: Path | None = None) -> Path:
    """保存或更新项目记忆（自动创建 .tianbei 目录）。"""
    path = resolve_topic_file(topic, workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = content.rstrip() + "\n"
    path.write_text(text, encoding="utf-8")
    return path


def delete_memory(topic: str, workspace: Path | None = None) -> bool:
    """删除指定项目记忆，返回是否实际删除了文件。"""
    path = resolve_topic_file(topic, workspace)
    if not path.is_file():
        return False
    path.unlink()
    return True


def search_memories(query: str, workspace: Path | None = None, max_hits: int = 50) -> list[str]:
    """在全局用户记忆、项目核心记忆及所有主题记忆中搜索关键词或正则。"""
    if not query.strip():
        return []
    try:
        pattern = re.compile(query, re.IGNORECASE)
    except re.error:
        pattern = re.compile(re.escape(query), re.IGNORECASE)

    sources: list[tuple[str, Path]] = []
    ufile = user_memory_file()
    if ufile.is_file():
        sources.append(("USER", ufile))
    mfile = project_main_file(workspace)
    if mfile.is_file():
        sources.append((MAIN_TOPIC, mfile))
    tdir = project_topics_dir(workspace)
    if tdir.is_dir():
        for p in sorted(tdir.glob("*.md"), key=lambda x: x.name.lower()):
            sources.append((p.stem, p))

    hits: list[str] = []
    for label, path in sources:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if pattern.search(line):
                hits.append(f"[{label}:{lineno}] {line.strip()[:200]}")
                if len(hits) >= max_hits:
                    return hits
    return hits


def _clip(text: str, limit: int, hint: str) -> str:
    stripped = text.strip()
    if len(stripped) <= limit:
        return stripped
    return stripped[:limit].rstrip() + f"\n\n...（已截断，{hint}）"


def build_memory_prompt(workspace: Path | None = None, max_chars: int = 4000) -> str:
    """构建拼接到系统提示词中的记忆段落；若无任何记忆则返回空字符串。"""
    sections: list[str] = []
    remaining = max_chars

    user_text = (read_user_memory() or "").strip()
    if user_text:
        user_budget = min(1200, max(300, max_chars // 3))
        clipped = _clip(user_text, user_budget, "全局记忆过长")
        sections.append(f"## 全局用户偏好\n{clipped}")
        remaining = max(400, remaining - len(clipped))

    main_text = (read_memory(MAIN_TOPIC, workspace) or "").strip()
    if main_text:
        clipped = _clip(main_text, remaining, "请调用 memory_read(topic='MEMORY') 查看完整内容")
        sections.append(f"## 项目核心记忆（.tianbei/MEMORY.md）\n{clipped}")

    topics = list_topics(workspace)
    if topics:
        topic_lines = [f"- `{name}`: {summary}" for name, summary in topics]
        sections.append(
            "## 可按需读取的项目主题记忆\n"
            "如需以下主题详情，请调用 `memory_read` 或 `memory_search`：\n"
            + "\n".join(topic_lines)
        )

    if not sections:
        return ""
    return "# 记忆库\n" + "\n\n".join(sections)
