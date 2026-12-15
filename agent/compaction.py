"""上下文压缩模块：在对话逼近窗口上限时自动收紧上下文。

采用两层策略 + 协议不变量保护：
1. 微压缩（零 LLM 成本）：保留最近若干条工具输出原文，把更早的大段工具结果折叠为占位符。
2. 摘要压缩（LLM 兜底 / /compact 手动触发）：将较早历史总结为结构化交接单，
   同时严格保证绝不拆散 assistant(tool_calls) 与其对应的 role="tool" 消息组。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Protocol

from agent.llm import LLMResponse

COMPACT_SYSTEM_PROMPT = """你负责将一段编程智能体的历史对话压缩成简洁、高密度的中文状态交接摘要，供后续对话无缝衔接。

请严格按以下四部分输出（若某部分暂无内容写“无”）：
1. **用户目标与约束**：用户最初想完成什么，有哪些明确要求或限制。
2. **已完成工作与文件变更**：已做完的事情、创建/修改过的文件路径及关键改动点。
3. **关键发现与上下文**：代码结构结论、报错根因、已确认的配置/命令/环境信息。
4. **当前进度与下一步**：尚未完成的部分、当前卡点及接下来应该执行的步骤。

要求：
- 只保留对后续编程和决策真正有用的事实，去掉寒暄和重复试错细节。
- 保留精确的文件路径、函数/类名、命令和关键错误信息。
- 控制在 800 字以内。"""

OMITTED_PREFIX = "[已省略较早的工具输出："


class CompactLLM(Protocol):
    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResponse: ...


@dataclass
class CompactResult:
    compacted: bool
    strategy: str  # "none" | "micro" | "summary" | "micro+summary"
    before_tokens: int
    after_tokens: int
    removed_messages: int = 0
    folded_tools: int = 0
    summary_tokens_used: int = 0
    summary: str = ""
    messages: list[dict] | None = None


# ---------- Token 估算（零外部依赖） ----------

def estimate_text_tokens(text: str) -> int:
    """粗略估算中英混合/代码文本的 token 数。"""
    if not text:
        return 0
    non_ascii = sum(1 for ch in text if ord(ch) > 127)
    ascii_cnt = len(text) - non_ascii
    return int(non_ascii * 1.2 + ascii_cnt / 3.5) + 1


def estimate_message_tokens(msg: dict) -> int:
    """估算单条消息的 token 数（含 tool_calls）。"""
    tokens = 4  # 角色与结构开销
    content = msg.get("content")
    if isinstance(content, str):
        tokens += estimate_text_tokens(content)
    elif content is not None:
        tokens += estimate_text_tokens(json.dumps(content, ensure_ascii=False))

    tool_calls = msg.get("tool_calls")
    if tool_calls:
        for tc in tool_calls:
            fn = tc.get("function", {})
            tokens += 6
            tokens += estimate_text_tokens(str(fn.get("name", "")))
            tokens += estimate_text_tokens(str(fn.get("arguments", "")))
    return tokens


def estimate_messages_tokens(messages: list[dict]) -> int:
    return sum(estimate_message_tokens(m) for m in messages)


# ---------- 协议不变量：原子消息分组 ----------

def group_messages(body: list[dict]) -> list[list[dict]]:
    """把 system 之后的消息切成不可拆分的原子组。

    保证包含 tool_calls 的 assistant 消息和紧随其后的所有 tool 响应永远在同一组，
    防止切分后触发 OpenAI/DeepSeek API 的 400 配对错误。
    """
    groups: list[list[dict]] = []
    i = 0
    n = len(body)
    while i < n:
        msg = body[i]
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            group = [msg]
            i += 1
            while i < n and body[i].get("role") == "tool":
                group.append(body[i])
                i += 1
            groups.append(group)
        elif msg.get("role") == "tool" and groups:
            # 兜底：若出现意外孤立的 tool 消息，并入前一组
            groups[-1].append(msg)
            i += 1
        else:
            groups.append([msg])
            i += 1
    return groups


# ---------- 第一层：微压缩（折叠较早的工具输出） ----------

def _tool_call_labels(messages: list[dict]) -> dict[str, str]:
    """构建 tool_call_id -> 易读工具标签（如 read_file(path='a.py')）。"""
    labels: dict[str, str] = {}
    for msg in messages:
        if msg.get("role") != "assistant":
            continue
        for tc in msg.get("tool_calls") or []:
            tc_id = tc.get("id")
            fn = tc.get("function", {})
            name = fn.get("name", "tool")
            raw_args = fn.get("arguments", "")
            hint = ""
            try:
                parsed = json.loads(raw_args) if isinstance(raw_args, str) and raw_args else {}
                if isinstance(parsed, dict):
                    for key in ("path", "command", "pattern", "url", "topic", "name", "query"):
                        if key in parsed:
                            val = str(parsed[key])
                            if len(val) > 60:
                                val = val[:60] + "…"
                            hint = f"({key}={val!r})"
                            break
            except json.JSONDecodeError:
                pass
            if tc_id:
                labels[tc_id] = f"{name}{hint}"
    return labels


def micro_compact(
    messages: list[dict],
    keep_recent_tools: int = 6,
    max_old_tool_chars: int = 500,
) -> tuple[list[dict], int]:
    """折叠较早的大段工具输出，返回（新消息列表，折叠条数）。不原地修改旧 dict。"""
    tool_indices = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
    if len(tool_indices) <= keep_recent_tools:
        return list(messages), 0

    protected = set(tool_indices[-keep_recent_tools:] if keep_recent_tools > 0 else [])
    labels = _tool_call_labels(messages)
    new_messages = list(messages)
    folded = 0

    for idx in tool_indices:
        if idx in protected:
            continue
        msg = messages[idx]
        content = msg.get("content") or ""
        if len(content) <= max_old_tool_chars or content.startswith(OMITTED_PREFIX):
            continue
        label = labels.get(msg.get("tool_call_id", ""), "tool")
        placeholder = (
            f"{OMITTED_PREFIX}{label}，原长 {len(content)} 字符，如需查看请重新调用工具]"
        )
        new_messages[idx] = {**msg, "content": placeholder}
        folded += 1

    return new_messages, folded


# ---------- 第二层：LLM 结构化摘要压缩 ----------

def _format_transcript(messages: list[dict], per_tool_limit: int = 1500, max_total_chars: int = 40000) -> str:
    """将待压缩消息序列化为适合摘要模型阅读的纯文本记录。"""
    lines: list[str] = []
    for msg in messages:
        role = msg.get("role", "unknown")
        content = (msg.get("content") or "").strip()
        if role == "user":
            lines.append(f"[用户]\n{content}")
        elif role == "assistant":
            parts = []
            if content:
                parts.append(content)
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function", {})
                args_str = str(fn.get("arguments", ""))
                if len(args_str) > 300:
                    args_str = args_str[:300] + "…"
                parts.append(f"调用工具 {fn.get('name', '')}({args_str})")
            lines.append("[助手]\n" + "\n".join(parts))
        elif role == "tool":
            snippet = content
            if len(snippet) > per_tool_limit:
                snippet = snippet[:per_tool_limit] + f"\n...（已截断，原长 {len(content)} 字符）"
            lines.append(f"[工具结果]\n{snippet}")

    transcript = "\n\n".join(lines)
    if len(transcript) > max_total_chars:
        half = max_total_chars // 2
        transcript = (
            transcript[:half]
            + f"\n\n...（中间省略 {len(transcript) - max_total_chars} 字符）...\n\n"
            + transcript[-half:]
        )
    return transcript


def _split_groups(
    groups: list[list[dict]],
    keep_budget_tokens: int,
    force: bool,
) -> tuple[list[dict], list[dict]]:
    """把原子组切分为 (待摘要历史, 保留的近期完整历史)。"""
    if not groups:
        return [], []

    # 手动强制压缩且只有少量消息时，允许把整个历史压成摘要
    if force and len(groups) <= 2:
        to_sum = [m for g in groups for m in g]
        return to_sum, []

    retained_groups: list[list[dict]] = []
    kept_tokens = 0

    for g in reversed(groups):
        g_tokens = estimate_messages_tokens(g)
        # 自动压缩时尽量至少保留最后 1 组（如当前用户输入或最新一步工具交互）
        if not retained_groups and not force:
            retained_groups.append(g)
            kept_tokens += g_tokens
            continue
        if kept_tokens + g_tokens <= keep_budget_tokens and len(retained_groups) < len(groups) - 1:
            retained_groups.append(g)
            kept_tokens += g_tokens
        else:
            break

    retained_groups.reverse()
    split_idx = len(groups) - len(retained_groups)

    # 手动 /compact 如果预算内把所有组都留下了，至少压缩前半部分
    if split_idx == 0 and force and len(groups) >= 2:
        split_idx = max(1, len(groups) - 1)
        retained_groups = groups[split_idx:]

    to_summarize = [m for g in groups[:split_idx] for m in g]
    retained = [m for g in retained_groups for m in g]
    return to_summarize, retained


def _rebuild_with_summary(system_msg: dict, summary: str, retained: list[dict]) -> list[dict]:
    """重建消息列表，确保角色交替合法且不破坏 tool_call 配对。"""
    summary_user_msg = {
        "role": "user",
        "content": (
            "[以下为先前对话的压缩摘要，请将其作为已知背景继续工作]\n\n"
            f"{summary.strip()}"
        ),
    }
    if not retained:
        return [
            system_msg,
            summary_user_msg,
            {"role": "assistant", "content": "已了解以上上下文摘要，请告诉我下一步需要做什么。"},
        ]

    # 如果保留区以 assistant 开头（例如单轮多步中途压缩），直接接在 summary user 后即可
    if retained[0].get("role") == "assistant":
        return [system_msg, summary_user_msg, *retained]

    # 如果保留区以 user 开头，插入简短 assistant 确认以保持严格的 user/assistant 交替
    return [
        system_msg,
        summary_user_msg,
        {"role": "assistant", "content": "已了解以上上下文摘要，将继续处理后续请求。"},
        *retained,
    ]


def compact_messages(
    messages: list[dict],
    llm: CompactLLM,
    *,
    context_limit: int = 64000,
    compact_threshold: float = 0.75,
    current_tokens: int | None = None,
    keep_recent_tools: int = 6,
    max_old_tool_chars: int = 500,
    force: bool = False,
) -> CompactResult:
    """按需执行上下文压缩（先微压缩，必要时再调用 LLM 摘要）。"""
    before_tokens = current_tokens if current_tokens is not None else estimate_messages_tokens(messages)
    trigger_tokens = int(context_limit * compact_threshold)

    if len(messages) <= 1:
        return CompactResult(
            compacted=False,
            strategy="none",
            before_tokens=before_tokens,
            after_tokens=before_tokens,
            messages=list(messages),
        )

    if not force and before_tokens < trigger_tokens:
        return CompactResult(
            compacted=False,
            strategy="none",
            before_tokens=before_tokens,
            after_tokens=before_tokens,
            messages=list(messages),
        )

    # 第一层：微压缩
    working, folded = micro_compact(
        messages,
        keep_recent_tools=keep_recent_tools,
        max_old_tool_chars=max_old_tool_chars,
    )
    after_micro_tokens = estimate_messages_tokens(working)

    if not force and folded > 0 and after_micro_tokens < trigger_tokens:
        return CompactResult(
            compacted=True,
            strategy="micro",
            before_tokens=before_tokens,
            after_tokens=after_micro_tokens,
            folded_tools=folded,
            messages=working,
        )

    # 第二层：LLM 结构化摘要
    system_msg = working[0]
    groups = group_messages(working[1:])
    keep_budget = max(50, int(context_limit * 0.25))
    to_summarize, retained = _split_groups(groups, keep_budget_tokens=keep_budget, force=force)

    if not to_summarize:
        # 无法切分（例如只有单条用户输入），若微压缩有效仍返回微压缩结果
        return CompactResult(
            compacted=folded > 0,
            strategy="micro" if folded > 0 else "none",
            before_tokens=before_tokens,
            after_tokens=after_micro_tokens if folded > 0 else before_tokens,
            folded_tools=folded,
            messages=working,
        )

    transcript = _format_transcript(to_summarize)
    summary_req = [
        {"role": "system", "content": COMPACT_SYSTEM_PROMPT},
        {"role": "user", "content": f"请压缩以下历史对话：\n\n{transcript}"},
    ]
    resp = llm.chat(summary_req, [])
    summary_text = (resp.content or "").strip() or "（历史对话已压缩，无额外细节）"
    summary_tokens_used = resp.prompt_tokens + resp.completion_tokens

    rebuilt = _rebuild_with_summary(system_msg, summary_text, retained)
    after_tokens = estimate_messages_tokens(rebuilt)
    strategy = "micro+summary" if folded > 0 else "summary"

    return CompactResult(
        compacted=True,
        strategy=strategy,
        before_tokens=before_tokens,
        after_tokens=after_tokens,
        removed_messages=len(to_summarize),
        folded_tools=folded,
        summary_tokens_used=summary_tokens_used,
        summary=summary_text,
        messages=rebuilt,
    )
