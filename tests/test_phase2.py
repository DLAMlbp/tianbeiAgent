"""阶段 2 离线单元测试：验证项目记忆库、技能系统与上下文压缩。

运行：python -m unittest discover tests -v
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent.compaction import (
    OMITTED_PREFIX,
    compact_messages,
    group_messages,
    micro_compact,
)
from agent.config import load_settings
from agent.llm import LLMResponse, ToolCall
from agent.loop import Agent
from agent.memory import (
    MAIN_TOPIC,
    build_memory_prompt,
    delete_memory,
    get_user_dir,
    list_topics,
    read_memory,
    save_memory,
    search_memories,
    set_user_dir,
)
from agent.prompts import build_system_prompt
from agent.skills import (
    build_skills_prompt,
    discover_skills,
    load_skill_content,
    parse_skill_markdown,
)
from agent.tools import all_schemas, set_workspace


class FakeLLM:
    def __init__(self, script: list[LLMResponse]):
        self.script = list(script)
        self.received: list[list[dict]] = []
        self.received_tools: list[list[dict]] = []

    def chat(self, messages, tools):
        self.received.append([dict(m) for m in messages])
        self.received_tools.append(list(tools))
        return self.script.pop(0)


def call(tool_name: str, /, **args) -> ToolCall:
    return ToolCall(id=f"call_{tool_name}_{abs(hash(json.dumps(args, sort_keys=True))) % 10000}",
                    name=tool_name,
                    arguments=json.dumps(args, ensure_ascii=False))


def assert_valid_tool_pairing(test_case: unittest.TestCase, messages: list[dict]) -> None:
    """校验 OpenAI/DeepSeek 消息协议不变量：
    1. 每条 role=tool 必须紧跟在声明对应 tool_call_id 的 assistant 消息之后；
    2. 每个含 tool_calls 的 assistant 消息后面必须配齐全部对应的 tool 消息。
    """
    i = 0
    n = len(messages)
    while i < n:
        msg = messages[i]
        role = msg.get("role")
        test_case.assertNotEqual(role, "tool", f"发现孤立的 tool 消息（索引 {i}）：{msg}")
        if role == "assistant" and msg.get("tool_calls"):
            expected_ids = [tc["id"] for tc in msg["tool_calls"]]
            found_ids = []
            j = i + 1
            while j < n and messages[j].get("role") == "tool":
                found_ids.append(messages[j].get("tool_call_id"))
                j += 1
            test_case.assertEqual(
                found_ids,
                expected_ids,
                f"assistant tool_calls 与后续 tool 响应不匹配：期望 {expected_ids}，实际 {found_ids}",
            )
            i = j
        else:
            i += 1


class IsolatedEnvTestCase(unittest.TestCase):
    """隔离工作区与全局 ~/.tianbei 目录，避免污染宿主机环境。"""

    def setUp(self):
        self._orig_user_dir = get_user_dir()
        self.tmp_ws = tempfile.TemporaryDirectory()
        self.tmp_home = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp_ws.name)
        self.home = Path(self.tmp_home.name)
        set_workspace(self.ws)
        set_user_dir(self.home)

    def tearDown(self):
        set_user_dir(self._orig_user_dir)
        self.tmp_ws.cleanup()
        self.tmp_home.cleanup()


class MemoryTest(IsolatedEnvTestCase):
    def test_read_empty_does_not_create_dir(self):
        self.assertIsNone(read_memory(MAIN_TOPIC))
        self.assertEqual(list_topics(), [])
        self.assertEqual(build_memory_prompt(), "")
        self.assertFalse((self.ws / ".tianbei").exists())

    def test_save_read_list_search_delete(self):
        (self.home / "memory.md").write_text("全局偏好：始终使用类型注解\n", encoding="utf-8")
        save_memory("MEMORY", "# 项目概况\n使用 Python 3.11 和 unittest。")
        save_memory("排坑记录", "# Windows 编码\nPowerShell 需要强制 UTF-8。")

        self.assertIn("Python 3.11", read_memory("MEMORY") or "")
        self.assertIn("UTF-8", read_memory("排坑记录") or "")
        topics = list_topics()
        self.assertEqual(len(topics), 1)
        self.assertEqual(topics[0][0], "排坑记录")

        hits = search_memories("UTF-8|类型注解")
        self.assertEqual(len(hits), 2)
        self.assertTrue(any("[USER:" in h for h in hits))
        self.assertTrue(any("[排坑记录:" in h for h in hits))

        self.assertTrue(delete_memory("排坑记录"))
        self.assertIsNone(read_memory("排坑记录"))
        self.assertFalse(delete_memory("排坑记录"))

    def test_topic_path_traversal_blocked(self):
        for bad in ("../outside", "..", "a/b", "a\\b", ""):
            with self.assertRaises(ValueError):
                save_memory(bad, "hack")

    def test_memory_prompt_respects_budget(self):
        save_memory("MEMORY", "核心规则：" + "很长的说明" * 1000)
        save_memory("commands", "# 常用命令\npytest -q")
        prompt = build_memory_prompt(max_chars=600)
        self.assertIn("已截断", prompt)
        self.assertIn("`commands`", prompt)
        self.assertLess(len(prompt), 1200)

    def test_agent_memory_save_refreshes_prompt_and_persists(self):
        llm = FakeLLM([
            LLMResponse(None, [call("memory_save", topic="MEMORY", content="# 约定\n测试用 unittest")]),
            LLMResponse("已记住"),
        ])
        agent = Agent(llm, lambda: build_system_prompt(self.ws), approve=lambda n, a: True)
        self.assertNotIn("测试用 unittest", agent.messages[0]["content"])
        self.assertEqual(agent.run("记住测试框架"), "已记住")
        # 保存记忆后，第二次调用模型时 system prompt 应已动态刷新
        self.assertIn("测试用 unittest", llm.received[1][0]["content"])

        # 新建 Agent 实例（跨会话），自动带上持久化记忆
        llm2 = FakeLLM([LLMResponse("用 unittest")])
        agent2 = Agent(llm2, lambda: build_system_prompt(self.ws), approve=lambda n, a: True)
        agent2.run("测试怎么跑？")
        self.assertIn("测试用 unittest", llm2.received[0][0]["content"])

    def test_memory_delete_requires_approval(self):
        save_memory("old", "旧内容")
        llm = FakeLLM([
            LLMResponse(None, [call("memory_delete", topic="old")]),
            LLMResponse("好，不删了"),
        ])
        agent = Agent(llm, "sys", approve=lambda n, a: False)
        agent.run("删掉 old 记忆")
        self.assertIsNotNone(read_memory("old"))


class SkillTest(IsolatedEnvTestCase):
    def test_builtin_skills_discovered(self):
        skills = discover_skills(self.ws)
        for name in ("init-memory", "code-review", "debug-fix"):
            self.assertIn(name, skills)
            self.assertEqual(skills[name].source, "builtin")

    def test_priority_project_overrides_user_overrides_builtin(self):
        user_skill = self.home / "skills" / "code-review" / "SKILL.md"
        user_skill.parent.mkdir(parents=True)
        user_skill.write_text(
            "---\nname: code-review\ndescription: 全局版审查\n---\n全局审查正文\n",
            encoding="utf-8",
        )
        skills = discover_skills(self.ws)
        self.assertEqual(skills["code-review"].source, "user")
        self.assertEqual(skills["code-review"].description, "全局版审查")

        proj_skill = self.ws / ".tianbei" / "skills" / "code-review" / "SKILL.md"
        proj_skill.parent.mkdir(parents=True)
        proj_skill.write_text(
            "---\nname: code-review\ndescription: 项目专属审查\n---\n项目审查正文：必须检查版权头\n",
            encoding="utf-8",
        )
        (proj_skill.parent / "references").mkdir()
        (proj_skill.parent / "references" / "checklist.md").write_text("检查清单", encoding="utf-8")

        skills = discover_skills(self.ws)
        self.assertEqual(skills["code-review"].source, "project")
        self.assertEqual(skills["code-review"].description, "项目专属审查")

        # 渐进式披露：系统提示词只含元信息，不含正文
        sys_prompt = build_system_prompt(self.ws)
        self.assertIn("项目专属审查", sys_prompt)
        self.assertNotIn("必须检查版权头", sys_prompt)

        # 按需加载才返回正文和附带资源清单
        loaded = load_skill_content("code-review", self.ws)
        self.assertIn("必须检查版权头", loaded)
        self.assertIn("checklist.md", loaded)

    def test_parse_skill_without_frontmatter_and_with_bom(self):
        meta, body = parse_skill_markdown("\ufeff# 自定义流程\n第一步做 A\n", fallback_name="custom")
        self.assertEqual(meta["name"], "custom")
        self.assertEqual(meta["description"], "自定义流程")
        self.assertIn("第一步做 A", body)

    def test_agent_loads_skill_via_tool(self):
        llm = FakeLLM([
            LLMResponse(None, [call("load_skill", name="debug-fix")]),
            LLMResponse(None, [call("load_skill", name="no-such-skill")]),
            LLMResponse("按流程处理完成"),
        ])
        agent = Agent(llm, lambda: build_system_prompt(self.ws), approve=lambda n, a: True)
        self.assertEqual(agent.run("帮我排错"), "按流程处理完成")
        first_tool_msg = llm.received[1][-1]["content"]
        second_tool_msg = llm.received[2][-1]["content"]
        self.assertIn("复现问题", first_tool_msg)
        self.assertIn("未找到名为", second_tool_msg)


class CompactionTest(IsolatedEnvTestCase):
    def test_group_messages_preserves_tool_pairs(self):
        body = [
            {"role": "user", "content": "看下代码"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": '{"path":"a.py"}'}},
                    {"id": "c2", "type": "function", "function": {"name": "read_file", "arguments": '{"path":"b.py"}'}},
                ],
            },
            {"role": "tool", "tool_call_id": "c1", "content": "A"},
            {"role": "tool", "tool_call_id": "c2", "content": "B"},
            {"role": "assistant", "content": "看完了"},
        ]
        groups = group_messages(body)
        self.assertEqual(len(groups), 3)
        self.assertEqual(len(groups[1]), 3)  # assistant + 2 tool responses

    def test_micro_compact_folds_old_tools_without_mutating_originals(self):
        msgs = [{"role": "system", "content": "sys"}]
        for i in range(4):
            cid = f"c{i}"
            msgs.append({"role": "user", "content": f"任务 {i}"})
            msgs.append({
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": cid, "type": "function", "function": {"name": "read_file", "arguments": json.dumps({"path": f"f{i}.py"})}}],
            })
            msgs.append({"role": "tool", "tool_call_id": cid, "content": f"内容{i}:" + "x" * 1200})

        orig_first_tool_content = msgs[3]["content"]
        compacted, folded = micro_compact(msgs, keep_recent_tools=2, max_old_tool_chars=500)

        self.assertEqual(folded, 2)
        self.assertTrue(compacted[3]["content"].startswith(OMITTED_PREFIX))
        self.assertIn("f0.py", compacted[3]["content"])
        # 最近 2 条工具输出保持原文
        self.assertFalse(compacted[-1]["content"].startswith(OMITTED_PREFIX))
        # 原消息 dict 未被原地修改
        self.assertEqual(msgs[3]["content"], orig_first_tool_content)
        assert_valid_tool_pairing(self, compacted)

    def test_micro_compact_alone_avoids_llm_summary_call(self):
        msgs = [{"role": "system", "content": "sys"}]
        for i in range(4):
            cid = f"c{i}"
            msgs.append({"role": "user", "content": f"步骤 {i}"})
            msgs.append({
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": cid, "type": "function", "function": {"name": "read_file", "arguments": '{"path":"big.py"}'}}],
            })
            msgs.append({"role": "tool", "tool_call_id": cid, "content": "a" * 3000 if i < 2 else "short"})

        # 如果调用了 LLM 摘要就会抛出 IndexError（剧本为空）
        llm = FakeLLM([])
        res = compact_messages(
            msgs,
            llm,
            context_limit=1200,
            compact_threshold=0.75,
            keep_recent_tools=2,
            max_old_tool_chars=500,
            force=False,
        )
        self.assertTrue(res.compacted)
        self.assertEqual(res.strategy, "micro")
        self.assertEqual(res.folded_tools, 2)
        self.assertEqual(len(llm.received), 0)
        assert_valid_tool_pairing(self, res.messages or [])

    def test_summary_compaction_keeps_protocol_invariants(self):
        msgs = [{"role": "system", "content": "sys"}]
        for i in range(5):
            cid = f"c{i}"
            msgs.append({"role": "user", "content": f"请分析模块 {i}：" + "细节描述" * 40})
            msgs.append({
                "role": "assistant",
                "content": f"正在检查模块 {i}：" + "分析推理" * 40,
                "tool_calls": [{"id": cid, "type": "function", "function": {"name": "read_file", "arguments": json.dumps({"path": f"m{i}.py"})}}],
            })
            msgs.append({"role": "tool", "tool_call_id": cid, "content": f"模块 {i} 源码：" + "code_line()\n" * 60})
            msgs.append({"role": "assistant", "content": f"模块 {i} 结论完成。"})

        llm = FakeLLM([LLMResponse("1. 目标：分析5个模块\n2. 已完成：m0~m3\n3. 下一步：m4", prompt_tokens=300, completion_tokens=80)])
        res = compact_messages(msgs, llm, context_limit=800, compact_threshold=0.75, force=False)

        self.assertTrue(res.compacted)
        self.assertIn("summary", res.strategy)
        self.assertEqual(len(llm.received), 1)
        self.assertEqual(llm.received_tools[0], [])  # 摘要调用不传 tools
        rebuilt = res.messages or []
        self.assertEqual(rebuilt[0]["role"], "system")
        self.assertIn("目标：分析5个模块", rebuilt[1]["content"])
        self.assertLess(len(rebuilt), len(msgs))
        assert_valid_tool_pairing(self, rebuilt)

    def test_agent_auto_compact_mid_loop_and_manual_compact(self):
        # 创建一个大文件供 read_file 返回大内容，触发循环中途自动压缩
        (self.ws / "big.txt").write_text("\n".join(f"line_{i} = 'data_{i}'" for i in range(250)), encoding="utf-8")

        events: list[tuple[str, dict]] = []
        llm = FakeLLM([
            # 第 1 步：读大文件
            LLMResponse("我先读大文件", [call("read_file", path="big.txt")], prompt_tokens=100, completion_tokens=20),
            # 第 2 步前达到阈值触发摘要压缩（这次调用给 compact_messages）
            LLMResponse("摘要：已读取 big.txt 并定位数据格式。", prompt_tokens=150, completion_tokens=40),
            # 压缩后主循环继续调用模型，得到最终回答
            LLMResponse("分析完了！", prompt_tokens=90, completion_tokens=15),
            # 手动 /compact 时的摘要调用
            LLMResponse("手动摘要：任务已完成。", prompt_tokens=80, completion_tokens=20),
        ])
        agent = Agent(
            llm,
            "sys",
            approve=lambda n, a: True,
            on_event=lambda k, d: events.append((k, d)),
            context_limit=400,
            compact_threshold=0.6,
            auto_compact=True,
        )
        ans = agent.run("读取并分析 big.txt")
        self.assertEqual(ans, "分析完了！")
        compact_events = [d for k, d in events if k == "compact"]
        self.assertGreaterEqual(len(compact_events), 1)
        # 所有发往主模型的消息都必须满足 tool_calls 配对合法性
        for sent in llm.received:
            assert_valid_tool_pairing(self, sent)
        # 摘要调用的 tokens 也计入 total_tokens
        self.assertEqual(agent.total_tokens, (100 + 20) + (150 + 40) + (90 + 15))

        # 手动压缩
        manual = agent.compact(force=True)
        self.assertTrue(manual.compacted)
        self.assertIn("手动摘要", agent.messages[1]["content"])

    def test_auto_compact_failure_does_not_crash_agent(self):
        class FlakyCompactLLM:
            def __init__(self):
                self.calls = 0

            def chat(self, messages, tools):
                self.calls += 1
                if not tools:  # 摘要调用故意抛异常
                    raise RuntimeError("summary network error")
                return LLMResponse("照常完成", prompt_tokens=500, completion_tokens=10)

        events: list[tuple[str, dict]] = []
        agent = Agent(
            FlakyCompactLLM(),
            "sys",
            approve=lambda n, a: True,
            on_event=lambda k, d: events.append((k, d)),
            context_limit=200,
            compact_threshold=0.5,
            auto_compact=True,
        )
        # 先塞两条历史让下次 run 超过阈值
        agent.messages.extend([
            {"role": "user", "content": "很长的历史背景" * 40},
            {"role": "assistant", "content": "好的" * 40},
        ])
        self.assertEqual(agent.run("继续"), "照常完成")
        self.assertTrue(any(k == "compact_error" for k, _ in events))


class ConfigAndToolsRegistrationTest(IsolatedEnvTestCase):
    def test_phase2_tools_registered(self):
        names = {s["function"]["name"] for s in all_schemas()}
        for expected in ("memory_read", "memory_search", "memory_save", "memory_delete", "load_skill"):
            self.assertIn(expected, names)

    def test_config_env_parsing_and_fallback(self):
        with patch.dict(
            os.environ,
            {"CONTEXT_LIMIT": "128000", "COMPACT_THRESHOLD": "0.8", "TIANBEI_HOME": str(self.home)},
            clear=False,
        ):
            s = load_settings(str(self.ws))
            self.assertEqual(s.context_limit, 128000)
            self.assertAlmostEqual(s.compact_threshold, 0.8)
            self.assertEqual(s.user_home_dir, self.home.resolve())

        with patch.dict(os.environ, {"CONTEXT_LIMIT": "not_a_number", "COMPACT_THRESHOLD": "2.5"}, clear=False):
            s = load_settings(str(self.ws))
            self.assertEqual(s.context_limit, 64000)
            self.assertAlmostEqual(s.compact_threshold, 0.75)

    def test_cli_skill_prompt_helper(self):
        from agent.main import _build_skill_prompt

        prompt = _build_skill_prompt("code-review", "只看 agent/loop.py", self.ws)
        self.assertIsNotNone(prompt)
        self.assertIn("结构化代码审查", prompt or "")
        self.assertIn("只看 agent/loop.py", prompt or "")
        self.assertIsNone(_build_skill_prompt("nonexistent-skill", "", self.ws))


if __name__ == "__main__":
    unittest.main()
