"""智能体循环 —— 整个项目的心脏。

原理只有一句话：
    把对话发给模型 → 模型要调用工具就执行并把结果发回去 → 重复，直到模型直接回答。
"""

import json
from typing import Callable, Protocol

from agent.compaction import CompactResult, compact_messages, estimate_messages_tokens
from agent.llm import LLMResponse, ToolCall
from agent.tools import all_schemas, get_tool


class LLM(Protocol):
    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResponse: ...


# 事件回调：让界面层（命令行 / 网页 / 机器人）决定如何展示，循环本身不关心
EventHandler = Callable[[str, dict], None]
# 审批回调：返回 True 表示允许执行
Approver = Callable[[str, dict], bool]
# 系统提示词既可以是静态字符串，也可以是动态生成函数（便于记忆更新后刷新）
SystemPrompt = str | Callable[[], str]

_MEMORY_MUTATING_TOOLS = {"memory_save", "memory_delete"}


class Agent:
    def __init__(
        self,
        llm: LLM,
        system_prompt: SystemPrompt,
        approve: Approver,
        on_event: EventHandler | None = None,
        max_steps: int = 40,
        context_limit: int = 64000,
        compact_threshold: float = 0.75,
        auto_compact: bool = True,
    ):
        self.llm = llm
        self.system_prompt = system_prompt
        self.approve = approve
        self.on_event = on_event or (lambda kind, data: None)
        self.max_steps = max_steps
        self.context_limit = context_limit
        self.compact_threshold = compact_threshold
        self.auto_compact = auto_compact
        self.total_tokens = 0
        self.last_prompt_tokens = 0
        self._last_prompt_msg_count = 0
        self.reset()

    def _render_system_prompt(self) -> str:
        return self.system_prompt() if callable(self.system_prompt) else self.system_prompt

    def reset(self) -> None:
        self.messages: list[dict] = [{"role": "system", "content": self._render_system_prompt()}]
        self.last_prompt_tokens = 0
        self._last_prompt_msg_count = 0

    def refresh_system_prompt(self) -> None:
        """重新生成系统提示词并原地更新 messages[0]（如记忆变更后调用）。"""
        new_prompt = self._render_system_prompt()
        if not self.messages:
            self.messages = [{"role": "system", "content": new_prompt}]
        elif self.messages[0].get("content") != new_prompt:
            self.messages[0] = {"role": "system", "content": new_prompt}
            self.last_prompt_tokens = 0
            self._last_prompt_msg_count = 0

    def estimated_context_tokens(self) -> int:
        """估算当前对话窗口占用的 token 数。

        若上一轮调用模型返回了精确的 prompt_tokens，则以其为基准加上之后新增消息的估算值；
        否则对全部消息做本地估算。
        """
        if self.last_prompt_tokens > 0 and len(self.messages) >= self._last_prompt_msg_count:
            delta = estimate_messages_tokens(self.messages[self._last_prompt_msg_count :])
            return self.last_prompt_tokens + delta
        return estimate_messages_tokens(self.messages)

    def compact(self, force: bool = True) -> CompactResult:
        """压缩当前对话上下文（force=True 表示手动强制压缩）。"""
        result = compact_messages(
            self.messages,
            self.llm,
            context_limit=self.context_limit,
            compact_threshold=self.compact_threshold,
            current_tokens=self.estimated_context_tokens(),
            force=force,
        )
        if result.summary_tokens_used:
            self.total_tokens += result.summary_tokens_used
        if result.compacted and result.messages is not None:
            self.messages = result.messages
            self.last_prompt_tokens = 0
            self._last_prompt_msg_count = 0
            self.on_event(
                "compact",
                {
                    "strategy": result.strategy,
                    "before_tokens": result.before_tokens,
                    "after_tokens": result.after_tokens,
                    "folded_tools": result.folded_tools,
                    "removed_messages": result.removed_messages,
                },
            )
        return result

    def _maybe_compact(self) -> None:
        if not self.auto_compact:
            return
        try:
            self.compact(force=False)
        except Exception as e:
            self.on_event("compact_error", {"error": f"{type(e).__name__}: {e}"})

    def run(self, user_input: str) -> str:
        """处理一次用户输入，返回最终回答。"""
        self.messages.append({"role": "user", "content": user_input})

        for _ in range(self.max_steps):
            self._maybe_compact()

            sent_count = len(self.messages)
            resp = self.llm.chat(self.messages, all_schemas())
            self.total_tokens += resp.prompt_tokens + resp.completion_tokens
            if resp.prompt_tokens > 0:
                self.last_prompt_tokens = resp.prompt_tokens
                self._last_prompt_msg_count = sent_count

            self.messages.append(self._assistant_message(resp))

            # 没有工具调用 = 模型认为任务完成，直接回答
            if not resp.tool_calls:
                return resp.content or ""

            # 模型在调用工具前说的话（例如"我先看看代码结构"）
            if resp.content:
                self.on_event("thinking", {"text": resp.content})

            memory_changed = False
            for call in resp.tool_calls:
                result = self._execute(call)
                self.messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
                if call.name in _MEMORY_MUTATING_TOOLS and not result.startswith("错误"):
                    memory_changed = True

            if memory_changed:
                self.refresh_system_prompt()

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
