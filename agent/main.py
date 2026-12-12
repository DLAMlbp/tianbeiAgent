"""命令行界面。

用法：
    python -m agent              # 以当前目录为工作区
    python -m agent D:\\my_proj   # 指定工作区
"""

import sys

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Confirm

from agent import __version__
from agent.config import PROJECT_ROOT, load_settings
from agent.llm import OpenAICompatibleLLM
from agent.loop import Agent
from agent.prompts import build_system_prompt
from agent.tools import set_workspace

console = Console()
auto_approve = False

HELP = """[bold]命令[/bold]
  /help   显示帮助
  /clear  清空对话，开始新任务
  /auto   切换自动批准模式（写文件、执行命令不再询问）
  /exit   退出"""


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
    return Confirm.ask("允许吗？", default=True)


class SpinnerLLM:
    """包一层：每次等待模型响应时显示“思考中”动画。"""

    def __init__(self, llm):
        self.llm = llm

    def chat(self, messages, tools):
        with console.status("[dim]思考中…[/]"):
            return self.llm.chat(messages, tools)


def main() -> None:
    global auto_approve
    settings = load_settings(sys.argv[1] if len(sys.argv) > 1 else None)

    if not settings.api_key or settings.api_key.startswith("sk-在这里"):
        console.print(f"[red]没有找到 API Key。[/]请把 {PROJECT_ROOT / '.env.example'} "
                      f"复制为 {PROJECT_ROOT / '.env'}，并填入你的 DEEPSEEK_API_KEY。")
        sys.exit(1)

    set_workspace(settings.workspace)
    llm = OpenAICompatibleLLM(settings.api_key, settings.base_url, settings.model)
    agent = Agent(SpinnerLLM(llm), build_system_prompt(settings.workspace), approve, on_event)

    console.print(Panel(
        f"模型：{settings.model}\n工作区：{settings.workspace}\n输入 /help 查看命令",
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
        if user_input == "/clear":
            agent.reset()
            console.print("[dim]对话已清空。[/]")
            continue
        if user_input == "/auto":
            auto_approve = not auto_approve
            console.print(f"[yellow]自动批准：{'开' if auto_approve else '关'}[/]")
            continue

        try:
            answer = agent.run(user_input)
            console.print()
            console.print(Markdown(answer))
            console.print(f"[dim]累计消耗 tokens：{agent.total_tokens}[/]")
        except KeyboardInterrupt:
            console.print("\n[yellow]已中断当前任务。[/]")
        except Exception as e:
            console.print(f"[red]出错了：{type(e).__name__}: {e}[/]")

    console.print("再见 👋")


if __name__ == "__main__":
    main()
