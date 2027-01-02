# Agent Skills

可移植的学术报告与论文排版 Skill。

- [SKILL.md](academic-report-word/SKILL.md)
- [完整 ZIP 安装包](academic-report-word-skill.zip)
- [完整 Markdown 方法论](academic-report-word-methodology.md)
- [DOCX 只读检测脚本](academic-report-word/scripts/audit_docx.py)

将 ZIP 中的 `academic-report-word/` 目录完整放入兼容 Agent 的用户或项目 Skills 目录。Codex 可调用 `$academic-report-word`；支持 slash commands 的 Claude Code、Antigravity 可调用 `/academic-report-word`，其他兼容 Agent 读取 SKILL.md。具体目录及重新加载方式以相应 Agent 版本为准。

检测示例：`python academic-report-word/scripts/audit_docx.py report.docx --strict`。只检查 DOCX 内部结构，不修改文档，也不替代 Word 更新域、点击跳转和逐页核对。
