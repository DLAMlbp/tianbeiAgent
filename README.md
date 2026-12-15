# 自研编程智能体

一个运行在本地、底层完全自研的编程智能体。当前是 **第二阶段：项目记忆库 + 技能系统 + 上下文压缩**（v0.2.0）。

## 快速开始

```powershell
# 1. 进入项目目录
cd tianbeiAgent

# 2. 配置 API Key：复制模板，然后用记事本打开 .env 填入你的 Key
copy .env.example .env
notepad .env

# 3. 启动（以当前目录为工作区）
.\.venv\Scripts\python.exe -m agent

# 或者指定一个项目目录作为工作区
.\.venv\Scripts\python.exe -m agent D:\你的项目
```

> 第一次使用前如果还没有 `.venv`：`python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt`

## 常用交互命令

| 命令 | 说明 |
|---|---|
| `/help` | 显示命令帮助 |
| `/status` | 查看当前上下文占用、累计 token、记忆与技能状态 |
| `/memory` | 查看全局记忆、项目核心记忆与主题记忆列表 |
| `/init` | 扫描当前项目并自动生成 `.tianbei/MEMORY.md` |
| `/skills` | 查看所有可用技能（内置 / 全局 / 项目级） |
| `/skill <名称> [说明]` | 显式加载并执行指定技能 |
| `/compact` | 手动触发上下文压缩 |
| `/clear` | 清空对话并重新加载最新记忆与技能列表 |
| `/auto` | 切换自动批准模式 |
| `/exit` | 退出 |

## 记忆与技能目录约定

- **全局用户目录**（默认 `~/.tianbei`，可用环境变量 `TIANBEI_HOME` 覆盖）：
  - `memory.md`：跨项目通用的个人偏好
  - `skills/<技能名>/SKILL.md`：全局自定义技能
- **项目工作区目录**（`<workspace>/.tianbei/`）：
  - `MEMORY.md`：项目核心记忆（每次启动自动注入系统提示词）
  - `memories/<主题>.md`：项目主题记忆（提示词仅列索引，按需通过 `memory_read` / `memory_search` 读取）
  - `skills/<技能名>/SKILL.md`：项目专属技能（同名时覆盖全局与内置技能）

## 代码结构

| 文件 | 作用 |
|---|---|
| `agent/loop.py` | **核心**：智能体循环、上下文水位估算、自动压缩触发与动态系统提示词刷新 |
| `agent/compaction.py` | 上下文压缩（微压缩折叠旧工具输出 + LLM 结构化摘要 + `tool_calls` 原子组保护） |
| `agent/memory.py` | 项目与全局 Markdown 记忆库（读写、检索、字符预算截断） |
| `agent/skills.py` | 技能扫描发现、Frontmatter 解析与渐进式披露按需加载 |
| `agent/skills_builtin/` | 内置示范技能（`init-memory`、`code-review`、`debug-fix`） |
| `agent/llm.py` | 模型适配层，统一不同厂商的 API |
| `agent/prompts.py` | 系统提示词，动态拼接环境信息、记忆摘要与技能清单 |
| `agent/config.py` | 环境变量配置读取（模型、工作区、上下文上限与压缩阈值） |
| `agent/tools/registry.py` | 工具注册中心 + 工作区沙箱 |
| `agent/tools/files.py` | `read_file` / `write_file` / `edit_file` |
| `agent/tools/shell.py` | `run_command` |
| `agent/tools/search.py` | `list_files` / `search_code` |
| `agent/tools/web.py` | `fetch_url` |
| `agent/tools/memory_tools.py` | `memory_read` / `memory_search` / `memory_save` / `memory_delete` |
| `agent/tools/skill_tools.py` | `load_skill` |
| `agent/main.py` | 命令行界面（显示、审批、记忆/技能/压缩命令） |
| `tests/` | 用假模型做的离线单元测试 |

## 运行测试（不需要 API Key）

```powershell
.\.venv\Scripts\python.exe -m unittest discover tests -v
```

## 路线图
- [x] 阶段 1：核心循环 + 基础工具 + 审批
- [x] 阶段 2：项目记忆库 + 技能系统 + 上下文压缩
- [ ] 阶段 3：常驻后台服务 + 网页界面
- [ ] 阶段 4：飞书 / 企业微信机器人
- [ ] 阶段 5：本地模型 + 模型路由
- [ ] 阶段 6：评测集
