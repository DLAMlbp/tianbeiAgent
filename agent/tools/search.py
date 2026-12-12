"""查找类工具：列出文件、搜索代码内容。"""

import re

from agent.tools.registry import Workspace, resolve_path, tool, truncate

# 这些目录通常很大且与代码无关，搜索时跳过
IGNORED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "dist", "build", ".idea", ".vscode"}


def _iter_files(base, glob: str):
    for p in base.rglob(glob):
        if p.is_file() and not any(part in IGNORED_DIRS for part in p.relative_to(Workspace.root).parts):
            yield p


@tool(
    name="list_files",
    description="按通配符列出工作区内的文件，例如 '*.py'、'src/**/*.ts'。自动跳过 .git、node_modules 等目录。",
    parameters={
        "type": "object",
        "properties": {
            "glob": {"type": "string", "description": "通配符，默认 '*' 表示所有文件"},
            "path": {"type": "string", "description": "起始目录，默认工作区根目录"},
        },
    },
)
def list_files(glob: str = "*", path: str = ".") -> str:
    base = resolve_path(path)
    files = sorted(str(p.relative_to(Workspace.root)) for p in _iter_files(base, glob))
    if not files:
        return "没有匹配的文件。"
    shown = files[:300]
    more = f"\n...还有 {len(files) - 300} 个文件未显示" if len(files) > 300 else ""
    return f"共 {len(files)} 个文件：\n" + "\n".join(shown) + more


@tool(
    name="search_code",
    description="用正则表达式在文件内容中搜索，返回 文件:行号: 内容。适合查找函数定义、调用位置等。",
    parameters={
        "type": "object",
        "properties": {
            "pattern": {"type": "string", "description": "正则表达式"},
            "glob": {"type": "string", "description": "限定文件类型，例如 '*.py'，默认所有文件"},
            "path": {"type": "string", "description": "起始目录，默认工作区根目录"},
        },
        "required": ["pattern"],
    },
)
def search_code(pattern: str, glob: str = "*", path: str = ".") -> str:
    regex = re.compile(pattern)
    base = resolve_path(path)
    hits = []
    for f in _iter_files(base, glob):
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # 跳过二进制文件
        for i, line in enumerate(text.splitlines(), 1):
            if regex.search(line):
                hits.append(f"{f.relative_to(Workspace.root)}:{i}: {line.strip()[:200]}")
                if len(hits) >= 200:
                    return truncate("\n".join(hits) + "\n...结果过多，已截断，请缩小搜索范围")
    return truncate("\n".join(hits)) if hits else "没有找到匹配内容。"
