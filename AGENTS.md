# music_tools

Claude、Codex 与 Antigravity 共用项目 `music_tools` MCP。使用说明见 `docs/mcp.md`；音轨分离技能见 `.agents/skills/music-tools/SKILL.md` / `.claude/skills/music-tools/SKILL.md`，PDF 总谱转 Guitar Pro 制谱技能见 `.agents/skills/pdf-to-gp-tab/SKILL.md` / `.claude/skills/pdf-to-gp-tab/SKILL.md`（完整工作流与避坑实践见 `workflows/03_pdf_to_gp_tab_workflow.md`）。

## 运行与环境约定
- 保持已有环境和模型不变。
- 数据相对 MCP 服务根目录解析，不相对客户端工作目录。

## Git 提交与推送约定
- 当用户要求提交并推送时，**仅推送到用户自己的 `music_tools` 仓库**（`origin`: `git@github.com:STliuEN/music_list_tools.git`）。
- 若联动修改了外部上游仓库（如 `GuitarProMCP`），仅在本地 `commit`、编译和安装验证，**不要尝试向他人上游仓库推送**。
