"""命令执行工具。"""

import platform
import subprocess

from agent.tools.registry import Workspace, tool, truncate

IS_WINDOWS = platform.system() == "Windows"


@tool(
    name="run_command",
    description=(
        "在工作区目录下执行 shell 命令（Windows 上是 PowerShell，其他系统是 bash），"
        "返回标准输出、错误输出和退出码。不要运行需要交互输入或永不结束的命令。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "要执行的命令"},
            "timeout": {"type": "integer", "description": "超时秒数，默认 120"},
        },
        "required": ["command"],
    },
    needs_approval=True,
)
def run_command(command: str, timeout: int = 120) -> str:
    if IS_WINDOWS:
        # 强制 UTF-8 输出，避免中文乱码
        args = ["powershell", "-NoProfile", "-Command",
                "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + command]
    else:
        args = ["bash", "-c", command]
    try:
        r = subprocess.run(
            args, cwd=Workspace.root, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return f"错误：命令超过 {timeout} 秒未结束，已终止。"
    out = f"退出码: {r.returncode}\n"
    if r.stdout:
        out += f"--- stdout ---\n{r.stdout}\n"
    if r.stderr:
        out += f"--- stderr ---\n{r.stderr}\n"
    return truncate(out)
