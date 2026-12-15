"""技能系统：基于 SKILL.md 的渐进式披露（Progressive Disclosure）。

技能来源与覆盖优先级（后者覆盖前者同名技能）：
1. 内置技能：agent/skills_builtin/<name>/SKILL.md
2. 全局技能：~/.tianbei/skills/<name>/SKILL.md（可通过 TIANBEI_HOME 覆盖）
3. 项目技能：<workspace>/.tianbei/skills/<name>/SKILL.md

启动时仅将技能的 name + description 清单注入系统提示词；
正文指令由模型按需调用 load_skill 工具，或由用户在 CLI 中通过 /skill <name> 加载。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from agent.memory import get_user_dir
from agent.tools.registry import Workspace, truncate

BUILTIN_SKILLS_DIR = Path(__file__).resolve().parent / "skills_builtin"


@dataclass
class Skill:
    name: str
    description: str
    path: Path
    source: str  # "builtin" | "user" | "project"


def parse_skill_markdown(text: str, fallback_name: str) -> tuple[dict[str, str], str]:
    """解析可选的 YAML 风格 frontmatter，返回 (meta, body)。零第三方依赖。"""
    cleaned = text.lstrip("\ufeff")
    lines = cleaned.splitlines()
    meta: dict[str, str] = {}
    body_lines = lines

    if lines and lines[0].strip() == "---":
        end_idx = None
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                end_idx = i
                break
        if end_idx is not None:
            for line in lines[1:end_idx]:
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or ":" not in stripped:
                    continue
                key, val = stripped.split(":", 1)
                key = key.strip().lower()
                val = val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in {'"', "'"}:
                    val = val[1:-1]
                meta[key] = val
            body_lines = lines[end_idx + 1 :]

    body = "\n".join(body_lines).strip()
    meta.setdefault("name", fallback_name)
    if not meta.get("description"):
        for line in body_lines:
            s = line.strip().lstrip("#").strip()
            if s:
                meta["description"] = s[:120]
                break
        meta.setdefault("description", "无描述")
    return meta, body


def _scan_dir(root: Path, source: str) -> list[Skill]:
    if not root.is_dir():
        return []
    found: list[Skill] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir():
            continue
        skill_file = entry / "SKILL.md"
        if not skill_file.is_file():
            continue
        try:
            text = skill_file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        meta, _ = parse_skill_markdown(text, fallback_name=entry.name)
        name = meta["name"].strip() or entry.name
        found.append(
            Skill(
                name=name,
                description=meta["description"].strip(),
                path=skill_file.resolve(),
                source=source,
            )
        )
    return found


def discover_skills(workspace: Path | None = None) -> dict[str, Skill]:
    """按 builtin < user < project 优先级扫描所有可用技能。"""
    ws = (workspace or Workspace.root).resolve()
    roots = [
        (BUILTIN_SKILLS_DIR, "builtin"),
        (get_user_dir() / "skills", "user"),
        (ws / ".tianbei" / "skills", "project"),
    ]
    skills: dict[str, Skill] = {}
    for root, source in roots:
        for skill in _scan_dir(root, source):
            skills[skill.name] = skill
    return skills


def build_skills_prompt(workspace: Path | None = None) -> str:
    """仅生成技能元信息清单（不注入正文），控制提示词体积。"""
    skills = discover_skills(workspace)
    if not skills:
        return ""
    lines = [
        "# 可用技能",
        "以下技能封装了特定任务的标准工作流。当用户需求匹配某个技能时，"
        "先调用 `load_skill` 读取完整步骤，再严格按技能指令执行：",
    ]
    for name in sorted(skills):
        s = skills[name]
        lines.append(f"- `{s.name}` [{s.source}]: {s.description}")
    return "\n".join(lines)


def load_skill_content(name: str, workspace: Path | None = None) -> str:
    """加载指定技能的完整指令内容，不存在时返回带可用列表的错误提示。"""
    skills = discover_skills(workspace)
    target = skills.get(name.strip())
    if target is None:
        avail = ", ".join(sorted(skills)) if skills else "（无）"
        return f"错误：未找到名为 {name!r} 的技能。当前可用技能：{avail}"

    text = target.path.read_text(encoding="utf-8", errors="replace")
    _, body = parse_skill_markdown(text, fallback_name=target.name)

    extras: list[str] = []
    skill_dir = target.path.parent
    for p in sorted(skill_dir.rglob("*")):
        if p.is_file() and p.resolve() != target.path:
            extras.append(str(p.relative_to(skill_dir)))

    header = f"[技能: {target.name} | 来源: {target.source}]\n"
    footer = ""
    if extras:
        footer = "\n\n---\n该技能附带的资源文件：" + ", ".join(extras)
    return truncate(header + body + footer, 16000)
