"""文件类工具：读、写、精确编辑。"""

from agent.tools.registry import resolve_path, tool, truncate


@tool(
    name="read_file",
    description="读取文本文件内容，每行带行号。大文件可用 start_line/end_line 分段读取。",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "相对于工作区的文件路径"},
            "start_line": {"type": "integer", "description": "起始行（从 1 开始，可选）"},
            "end_line": {"type": "integer", "description": "结束行（包含，可选）"},
        },
        "required": ["path"],
    },
)
def read_file(path: str, start_line: int = 1, end_line: int | None = None) -> str:
    p = resolve_path(path)
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    end = end_line or len(lines)
    chunk = lines[start_line - 1 : end]
    numbered = "\n".join(f"{i:>5}| {line}" for i, line in enumerate(chunk, start=start_line))
    header = f"[{path}] 共 {len(lines)} 行，显示 {start_line}-{min(end, len(lines))} 行\n"
    return header + truncate(numbered)


@tool(
    name="write_file",
    description="创建新文件或完整覆盖已有文件。修改已有文件的一小部分时，优先使用 edit_file。",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "相对于工作区的文件路径"},
            "content": {"type": "string", "description": "文件的完整内容"},
        },
        "required": ["path", "content"],
    },
    needs_approval=True,
)
def write_file(path: str, content: str) -> str:
    p = resolve_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    existed = p.exists()
    p.write_text(content, encoding="utf-8")
    return f"{'已覆盖' if existed else '已创建'} {path}（{len(content.splitlines())} 行）"


@tool(
    name="edit_file",
    description=(
        "精确替换文件中的一段文本。old_text 必须与文件内容逐字一致（包括缩进），"
        "且在文件中只出现一次；如果出现多次，请加入更多上下文使其唯一。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "old_text": {"type": "string", "description": "要被替换的原文"},
            "new_text": {"type": "string", "description": "替换后的新文本"},
        },
        "required": ["path", "old_text", "new_text"],
    },
    needs_approval=True,
)
def edit_file(path: str, old_text: str, new_text: str) -> str:
    p = resolve_path(path)
    text = p.read_text(encoding="utf-8")
    count = text.count(old_text)
    if count == 0:
        return "错误：没有找到 old_text。请先用 read_file 确认文件的准确内容。"
    if count > 1:
        return f"错误：old_text 出现了 {count} 次，请提供更多上下文使其唯一。"
    p.write_text(text.replace(old_text, new_text, 1), encoding="utf-8")
    return f"已修改 {path}"
