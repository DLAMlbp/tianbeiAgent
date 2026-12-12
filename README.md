# 自研编程智能体

一个运行在本地、底层完全自研的编程智能体。当前是 **第一阶段：核心循环**。

## 快速开始

```powershell
# 1. 进入项目目录
cd C:\Users\Administrator\Desktop\Agent

# 2. 配置 API Key：复制模板，然后用记事本打开 .env 填入你的 Key
copy .env.example .env
notepad .env

# 3. 启动（以当前目录为工作区）
.\.venv\Scripts\python.exe -m agent

# 或者指定一个项目目录作为工作区
.\.venv\Scripts\python.exe -m agent D:\你的项目
```

> 第一次使用前如果还没有 `.venv`：`python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt`

## 代码结构

| 文件 | 作用 |
|---|---|
| `agent/loop.py` | **核心**：智能体循环（调模型 → 执行工具 → 回传结果 → 重复） |
| `agent/llm.py` | 模型适配层，统一不同厂商的 API |
| `agent/prompts.py` | 系统提示词，决定智能体的行为方式 |
| `agent/tools/registry.py` | 工具注册中心 + 工作区沙箱 |
| `agent/tools/files.py` | read_file / write_file / edit_file |
| `agent/tools/shell.py` | run_command |
| `agent/tools/search.py` | list_files / search_code |
| `agent/main.py` | 命令行界面（显示、审批） |
| `tests/test_agent.py` | 用假模型做的离线测试 |

## 运行测试（不需要 API Key）

```powershell
.\.venv\Scripts\python.exe -m unittest discover tests -v
```

## 路线图
- [x] 阶段 1：核心循环 + 基础工具 + 审批
- [ ] 阶段 2：项目记忆库 + 技能系统 + 上下文压缩
- [ ] 阶段 3：常驻后台服务 + 网页界面
- [ ] 阶段 4：飞书 / 企业微信机器人
- [ ] 阶段 5：本地模型 + 模型路由
- [ ] 阶段 6：评测集
