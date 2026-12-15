---
name: init-memory
description: 扫描当前项目目录、配置文件和核心代码，生成或更新 .tianbei/MEMORY.md 项目核心记忆
---
# 初始化 / 更新项目记忆

按以下步骤为当前工作区建立精炼、准确的项目记忆：

1. **查看全局结构**：调用 `list_files` 浏览项目目录与主要文件。
2. **阅读关键入口与配置**：用 `read_file` 查看 `README.md`、依赖文件（如 `requirements.txt`、`pyproject.toml`、`package.json`）以及主入口和测试文件，不要凭猜测下结论。
3. **检查现有记忆**：调用 `memory_read(topic="MEMORY")` 查看是否已有记忆；如果已有，保留其中仍有效的用户约定和排坑记录。
4. **写入核心记忆**：调用 `memory_save(topic="MEMORY", content=...)` 生成结构化 Markdown，内容控制在 1500 字以内，包含：
   - 项目定位与技术栈
   - 目录结构与核心模块职责
   - 常用运行、构建和测试命令
   - 代码风格约定与已知注意事项
5. **汇报结果**：向用户简要说明已沉淀的要点以及保存位置。
