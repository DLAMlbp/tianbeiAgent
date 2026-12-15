"""命令行界面。

用法：
    python -m agent              # 以当前目录为工作区
    python -m agent D:\\my_proj   # 指定工作区
"""

import json
import sys

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Confirm

from agent import __version__
from agent.config import PROJECT_ROOT, load_settings
from agent.llm import OpenAICompatibleLLM
from agent.loop import Agent
from agent.memory import (
    MAIN_TOPIC,
    list_topics,
    read_memory,
    read_user_memory,
    set_user_dir,
)
from agent.prompts import build_system_prompt
from agent.skills import discover_skills, load_skill_content
from agent.tools import set_workspace

console = Console()
auto_approve = False

HELP = """[bold]命令[/bold]
  /help                  显示帮助
  /status                查看上下文占用、token 消耗、记忆与技能状态
  /memory                查看当前项目与全局记忆概览
  /init                  使用 init-memory 技能扫描项目并生成核心记忆
  /skills                列出所有可用技能
  /skill <名称> [说明]    显式加载并执行指定技能
  /compact               手动压缩当前对话上下文
  /clear                 清空对话，开始新任务
  /auto                  切换自动批准模式（写文件、执行命令不再询问）
  /exit                  退出"""


def preview(args: dict, limit: int = 300) -> str:
    text = ", ".join(f"{k}={v!r}" for k, v in args.items())
    return text if len(text) <= limit else text[:limit] + "…"


def on_event(kind: str, data: dict) -> None:
    if kind == "thinking":
        console.print(f"[italic dim]{data['text']}[/]")
    elif kind == "tool_call":
        console.print(f"[cyan]● {data['name']}[/] [dim]{preview(data['args'])}[/]")
    elif kind == "tool_result":
        first_line = data["result"].strip().splitlines()[0] if data["result"].strip() else ""
        console.print(f"  [dim]└ {first_line[:120]}[/]")
    elif kind == "compact":
        console.print(
            f"[magenta]⚡ 上下文已压缩（{data['strategy']}）："
            f"约 {data['before_tokens']} → {data['after_tokens']} tokens[/]"
        )
    elif kind == "compact_error":
        console.print(f"[yellow]⚠ 上下文自动压缩失败（将继续执行）：{data['error']}[/]")


def approve(name: str, args: dict) -> bool:
    if auto_approve:
        return True
    if name == "run_command":
        console.print(Panel(args["command"], title="要执行命令", border_style="yellow"))
    elif name == "write_file":
        console.print(Panel(f"{args['path']}（{len(args['content'].splitlines())} 行）",
                            title="要写入文件", border_style="yellow"))
    elif name == "edit_file":
        console.print(Panel(f"[red]- {args['old_text']}[/]\n[green]+ {args['new_text']}[/]",
                            title=f"要修改 {args['path']}", border_style="yellow"))
    else:
        body = json.dumps(args, ensure_ascii=False, indent=2)
        console.print(Panel(body, title=f"要执行 {name}", border_style="yellow"))
    return Confirm.ask("允许吗？", default=True)


class SpinnerLLM:
    """包一层：每次等待模型响应时显示“思考中”动画。"""

    def __init__(self, llm):
        self.llm = llm

    def chat(self, messages, tools):
        with console.status("[dim]思考中…[/]"):
            return self.llm.chat(messages, tools)


def _print_memory_overview(workspace) -> None:
    lines: list[str] = []
    u_mem = (read_user_memory() or "").strip()
    lines.append(f"全局记忆：{'已加载（' + str(len(u_mem)) + ' 字符）' if u_mem else '无'}")

    p_mem = (read_memory(MAIN_TOPIC, workspace) or "").strip()
    lines.append(f"项目核心记忆（.tianbei/MEMORY.md）：{'已加载（' + str(len(p_mem)) + ' 字符）' if p_mem else '无（可运行 /init 生成）'}")

    topics = list_topics(workspace)
    if topics:
        lines.append("\n主题记忆（.tianbei/memories/）：")
        for name, summary in topics:
            lines.append(f"  - {name}: {summary}")
    else:
        lines.append("主题记忆：无")

    console.print(Panel("\n".join(lines), title="记忆库状态", border_style="cyan"))


def _print_skills(workspace) -> None:
    skills = discover_skills(workspace)
    if not skills:
        console.print("[dim]当前没有发现可用技能。[/]")
        return
    lines = [
        f"[cyan]{s.name}[/] [dim][{s.source}][/] — {s.description}"
        for _, s in sorted(skills.items())
    ]
    console.print(Panel("\n".join(lines), title=f"可用技能（共 {len(skills)} 个）", border_style="cyan"))


def _print_status(agent: Agent, settings) -> None:
    est = agent.estimated_context_tokens()
    pct = min(100, int(est * 100 / max(1, agent.context_limit)))
    topics = list_topics(settings.workspace)
    has_main = read_memory(MAIN_TOPIC, settings.workspace) is not None
    skills = discover_skills(settings.workspace)
    info = (
        f"模型：{settings.model}\n"
        f"工作区：{settings.workspace}\n"
        f"当前上下文：约 {est} / {agent.context_limit} tokens（{pct}%，阈值 {int(agent.compact_threshold * 100)}%）\n"
        f"当前消息条数：{len(agent.messages)} 条\n"
        f"累计消耗 tokens：{agent.total_tokens}\n"
        f"项目记忆：核心记忆{'已建立' if has_main else '未建立'}，主题记忆 {len(topics)} 个\n"
        f"可用技能：{len(skills)} 个\n"
        f"自动批准：{'开' if auto_approve else '关'}"
    )
    console.print(Panel(info, title="运行状态", border_style="blue"))


def _build_skill_prompt(skill_name: str, extra_request: str, workspace) -> str | None:
    skills = discover_skills(workspace)
    if skill_name not in skills:
        avail = ", ".join(sorted(skills)) if skills else "无"
        console.print(f"[red]未找到技能 {skill_name!r}。[/]可用技能：{avail}")
        return None
    content = load_skill_content(skill_name, workspace)
    task = extra_request.strip() or f"请按 `{skill_name}` 技能的要求执行。"
    return f"请严格按照以下技能指令完成任务：\n\n{content}\n\n---\n用户补充要求：{task}"


def main() -> None:
    global auto_approve
    settings = load_settings(sys.argv[1] if len(sys.argv) > 1 else None)

    if not settings.api_key or settings.api_key.startswith("sk-在这里"):
        console.print(f"[red]没有找到 API Key。[/]请把 {PROJECT_ROOT / '.env.example'} "
                      f"复制为 {PROJECT_ROOT / '.env'}，并填入你的 DEEPSEEK_API_KEY。")
        sys.exit(1)

    set_workspace(settings.workspace)
    set_user_dir(settings.user_home_dir)

    llm = OpenAICompatibleLLM(settings.api_key, settings.base_url, settings.model)
    agent = Agent(
        SpinnerLLM(llm),
        lambda: build_system_prompt(settings.workspace),
        approve,
        on_event,
        context_limit=settings.context_limit,
        compact_threshold=settings.compact_threshold,
    )

    skills_count = len(discover_skills(settings.workspace))
    has_mem = read_memory(MAIN_TOPIC, settings.workspace) is not None
    console.print(Panel(
        f"模型：{settings.model}（上下文上限 {settings.context_limit} tokens）\n"
        f"工作区：{settings.workspace}\n"
        f"记忆：{'已加载项目核心记忆' if has_mem else '未初始化（可输入 /init）'} | 技能：{skills_count} 个\n"
        f"输入 /help 查看命令",
        title=f"🤖 编程智能体 v{__version__}", border_style="blue",
    ))

    while True:
        try:
            user_input = console.input("\n[bold green]你 › [/]").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not user_input:
            continue
        if user_input == "/exit":
            break
        if user_input == "/help":
            console.print(HELP)
            continue
        if user_input == "/status":
            _print_status(agent, settings)
            continue
        if user_input == "/memory":
            _print_memory_overview(settings.workspace)
            continue
        if user_input == "/skills":
            _print_skills(settings.workspace)
            continue
        if user_input == "/clear":
            agent.reset()
            console.print("[dim]对话已清空（已重新加载最新记忆与技能列表）。[/]")
            continue
        if user_input == "/auto":
            auto_approve = not auto_approve
            console.print(f"[yellow]自动批准：{'开' if auto_approve else '关'}[/]")
            continue
        if user_input == "/compact":
            try:
                res = agent.compact(force=True)
                if not res.compacted:
                    console.print("[dim]当前没有可压缩的历史对话。[/]")
            except Exception as e:
                console.print(f"[red]压缩失败：{type(e).__name__}: {e}[/]")
            continue

        prompt_to_run = user_input
        if user_input == "/init":
            prompt_to_run = _build_skill_prompt("init-memory", "扫描当前工作区并生成项目核心记忆。", settings.workspace)
            if prompt_to_run is None:
                continue
        elif user_input == "/skill" or user_input.startswith("/skill "):
            parts = user_input.split(maxsplit=2)
            if len(parts) < 2:
                console.print("[yellow]用法：/skill <技能名> [补充说明][/]（输入 /skills 查看可用列表）")
                continue
            skill_name = parts[1]
            extra = parts[2] if len(parts) > 2 else ""
            prompt_to_run = _build_skill_prompt(skill_name, extra, settings.workspace)
            if prompt_to_run is None:
                continue

        try:
            answer = agent.run(prompt_to_run)
            console.print()
            console.print(Markdown(answer))
            est = agent.estimated_context_tokens()
            pct = min(100, int(est * 100 / max(1, agent.context_limit)))
            console.print(
                f"[dim]上下文约 {est}/{agent.context_limit} tokens（{pct}%） | "
                f"累计消耗：{agent.total_tokens} tokens[/]"
            )
        except KeyboardInterrupt:
            console.print("\n[yellow]已中断当前任务。[/]")
        except Exception as e:
            console.print(f"[red]出错了：{type(e).__name__}: {e}[/]")

    console.print("再见 👋")


if __name__ == "__main__":
    main()
