"""智能体循环 —— 整个项目的心脏。

原理只有一句话：
    把对话发给模型 → 模型要调用工具就执行并把结果发回去 → 重复，直到模型直接回答。
"""

import json
from typing import Callable, Protocol

from agent.llm import LLMResponse, ToolCall
from agent.tools import all_schemas, get_tool


class LLM(Protocol):
    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResponse: ...


# 事件回调：让界面层（命令行 / 网页 / 机器人）决定如何展示，循环本身不关心
EventHandler = Callable[[str, dict], None]
# 审批回调：返回 True 表示允许执行
Approver = Callable[[str, dict], bool]


class Agent:
    def __init__(self, llm: LLM, system_prompt: str, approve: Approver,
                 on_event: EventHandler | None = None, max_steps: int = 40):
        self.llm = llm
        self.system_prompt = system_prompt
        self.approve = approve
        self.on_event = on_event or (lambda kind, data: None)
        self.max_steps = max_steps
        self.total_tokens = 0
        self.reset()

    def reset(self) -> None:
        self.messages: list[dict] = [{"role": "system", "content": self.system_prompt}]

    def run(self, user_input: str) -> str:
        """处理一次用户输入，返回最终回答。"""
        self.messages.append({"role": "user", "content": user_input})

        for _ in range(self.max_steps):
            resp = self.llm.chat(self.messages, all_schemas())
            self.total_tokens += resp.prompt_tokens + resp.completion_tokens
            self.messages.append(self._assistant_message(resp))

            # 没有工具调用 = 模型认为任务完成，直接回答
            if not resp.tool_calls:
                return resp.content or ""

            # 模型在调用工具前说的话（例如"我先看看代码结构"）
            if resp.content:
                self.on_event("thinking", {"text": resp.content})

            for call in resp.tool_calls:
                result = self._execute(call)
                self.messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

        return f"已达到最大步数（{self.max_steps}），任务暂停。你可以输入“继续”让我接着做。"

    # ---------- 内部方法 ----------

    @staticmethod
    def _assistant_message(resp: LLMResponse) -> dict:
        msg: dict = {"role": "assistant", "content": resp.content or ""}
        if resp.tool_calls:
            msg["tool_calls"] = [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
                for c in resp.tool_calls
            ]
        return msg

    def _execute(self, call: ToolCall) -> str:
        tool = get_tool(call.name)
        if tool is None:
            return f"错误：不存在名为 {call.name} 的工具。"
        try:
            args = json.loads(call.arguments)
        except json.JSONDecodeError as e:
            return f"错误：参数不是合法的 JSON：{e}"

        self.on_event("tool_call", {"name": call.name, "args": args})

        if tool.needs_approval and not self.approve(call.name, args):
            result = "用户拒绝了这次操作。请询问用户原因或换一种做法。"
        else:
            try:
                result = tool.func(**args)
            except Exception as e:  # 工具出错也要告诉模型，让它自己修正
                result = f"错误：{type(e).__name__}: {e}"

        self.on_event("tool_result", {"name": call.name, "result": result})
        return result
