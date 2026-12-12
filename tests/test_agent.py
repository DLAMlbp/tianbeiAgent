"""离线测试：用“假模型”验证循环和工具，不需要 API Key、不花钱。

运行：python -m unittest discover tests -v
"""

import json
import tempfile
import unittest
from pathlib import Path

from agent.llm import LLMResponse, ToolCall
from agent.loop import Agent
from agent.tools import set_workspace
from agent.tools.registry import resolve_path


class FakeLLM:
    """按剧本依次返回预设响应的假模型。"""

    def __init__(self, script: list[LLMResponse]):
        self.script = script
        self.received: list[list[dict]] = []

    def chat(self, messages, tools):
        self.received.append(list(messages))
        return self.script.pop(0)


def call(name, **args):
    return ToolCall(id=f"call_{name}", name=name, arguments=json.dumps(args, ensure_ascii=False))


class AgentLoopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        set_workspace(self.ws)

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_edit_read_run(self):
        llm = FakeLLM([
            LLMResponse("我来创建文件", [call("write_file", path="hello.py", content="print('hi')\n")]),
            LLMResponse(None, [call("edit_file", path="hello.py", old_text="hi", new_text="你好")]),
            LLMResponse(None, [call("run_command", command="python hello.py")]),
            LLMResponse("完成！"),
        ])
        events = []
        agent = Agent(llm, "sys", approve=lambda n, a: True, on_event=lambda k, d: events.append((k, d)))

        self.assertEqual(agent.run("写个 hello"), "完成！")
        self.assertEqual((self.ws / "hello.py").read_text(encoding="utf-8"), "print('你好')\n")
        # 命令执行结果应该被发回给模型
        last_tool_msg = llm.received[-1][-1]
        self.assertEqual(last_tool_msg["role"], "tool")
        self.assertIn("你好", last_tool_msg["content"])
        self.assertIn(("thinking", {"text": "我来创建文件"}), events)

    def test_rejection_is_reported_to_model(self):
        llm = FakeLLM([
            LLMResponse(None, [call("write_file", path="x.txt", content="x")]),
            LLMResponse("好的，不写了"),
        ])
        agent = Agent(llm, "sys", approve=lambda n, a: False)
        agent.run("写文件")
        self.assertFalse((self.ws / "x.txt").exists())
        self.assertIn("拒绝", llm.received[-1][-1]["content"])

    def test_tool_error_does_not_crash(self):
        llm = FakeLLM([
            LLMResponse(None, [call("read_file", path="不存在.txt")]),
            LLMResponse(None, [ToolCall(id="c2", name="no_such_tool", arguments="{}")]),
            LLMResponse("文件不存在"),
        ])
        agent = Agent(llm, "sys", approve=lambda n, a: True)
        self.assertEqual(agent.run("读文件"), "文件不存在")
        self.assertIn("错误", llm.received[1][-1]["content"])
        self.assertIn("不存在名为", llm.received[2][-1]["content"])

    def test_sandbox_blocks_outside_paths(self):
        with self.assertRaises(PermissionError):
            resolve_path("../outside.txt")

    def test_search_tools(self):
        (self.ws / "src").mkdir()
        (self.ws / "src" / "a.py").write_text("def foo():\n    return 1\n", encoding="utf-8")
        llm = FakeLLM([
            LLMResponse(None, [call("list_files", glob="*.py"), call("search_code", pattern=r"def \w+")]),
            LLMResponse("找到了"),
        ])
        agent = Agent(llm, "sys", approve=lambda n, a: True)
        agent.run("找函数")
        tool_msgs = [m for m in llm.received[-1] if m["role"] == "tool"]
        self.assertIn("a.py", tool_msgs[0]["content"])
        self.assertIn("a.py:1: def foo():", tool_msgs[1]["content"])


class WebToolTest(unittest.TestCase):
    def test_registered(self):
        from agent.tools import all_schemas
        self.assertIn("fetch_url", [s["function"]["name"] for s in all_schemas()])

    def test_rejects_non_http(self):
        from agent.tools.web import fetch_url
        self.assertIn("错误", fetch_url("ftp://example.com"))


if __name__ == "__main__":
    unittest.main()
