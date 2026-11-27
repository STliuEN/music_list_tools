---
name: pdf-to-gp-tab
description: 根据原始乐谱 PDF（扫描页或矢量谱）与 GuitarProMCP 一次性高质量生成 1:1 对应的 Guitar Pro (.gp) 多轨总谱；采用「全局小节表 + 按音轨并行精扒 + 本地校验分包 + 零闪退导入」闭环。适用于 Antigravity、Claude Code 和 Codex。
---

# PDF 原始总谱 → Guitar Pro (.gp) 一次成谱技能

完整工作流与精简避坑手册见 [`workflows/03_pdf_to_gp_tab_workflow.md`](../../../workflows/03_pdf_to_gp_tab_workflow.md)；通用校验/合并/分包脚本见 [`.agents/skills/pdf-to-gp-tab/scripts/gp_tab_pipeline.py`](../../../.agents/skills/pdf-to-gp-tab/scripts/gp_tab_pipeline.py)。

## 1. 任务目标与执行边界

- **输入**：原始乐谱 PDF + 目标 `.gp` 路径（可选已有模板/断点 `.gp`）。
- **输出**：与原谱一一对应的原生 `.gp` 总谱（小节、拍号、调号/转调、速度、音高/品位/指法、歌词、段落）。
- **音轨范围（重要）**：**默认仅生成原谱固有音轨**。额外的辅助/预览音轨（如单声部 `Vocal (Preview)`）严格作为**可选项**，**除非用户明确要求，否则不要添加**。
- **强制边界**：
  - 不修改 `music_tools` 的 Python/CUDA 环境、PATH 或分轨模型；中间文件仅放临时/scratch 目录。
  - 绝不覆盖用户原有模板 `.gp`；先 `gp_save` 另存目标路径并用 `gp_open` 切换后再写入。
  - 纯原生 `GuitarProMCP` 驱动，不模拟键鼠；所有异步调用必须轮询 `gp_operation` 确认终态。
  - 严禁在主会话承载未压缩大 JSON 或线性跑 10+ 轮全轨扒谱（防上下文 `EOF`）。

## 2. 一次成谱标准流程（4 步闭环）

1. **基线检查与全局小节表（`bar_map`）**：查 `gp_documents`/`gp_structure`，另存目标 `.gp`；通读 PDF 锁定每页真实小节数（警惕 3/5 小节/行与弱起）、速度、转调与段落起止小节。
2. **按音轨并行精扒**：每条原谱音轨由独立子代理负责全曲并做 `Fraction` 时值校验。严格遵守：吉他/贝斯核准弦位与 PM 范围；日谱无符头延续符干展开扫弦；展开全部 `%` 反复；人声/键盘严格按五线谱实印符头记谱（`8va bassa` 直接降 12 半音）；密集处高清裁图确认。
3. **本地合并清洗分包**：运行 `gp_tab_pipeline.py merge-tracks`（仅在明确要求时加 `--add-vocal-preview`），裁剪默认值、剥离高危字段、按 **≤70 KB（~16–20 小节）** 分包并提取 `sections_to_apply.json`。
4. **零闪退导入与精简验收**：每包（**含最后一包**）执行 `gp_import_json → gp_operation(applied) → gp_save_current → gp_operation(saved) → gp_close(discard) → gp_open(path)`；导完后串行 `gp_edit_section` 补齐段落 → 最终 `gp_save_current` → `gp_structure` + `gp_playback(state)`（核对 `total_ticks` 覆盖全曲）+ 关键小节抽检。

## 3. 精简避坑铁律

- **二次 `append` 必闪退 & 末段无法播放**：每包（含最后一包）存盘后必须 `gp_close → gp_open` 重开标签页，既防插件崩溃，又强制刷新播放控制器 `total_ticks` 至全曲末尾。
- **单包 ≤70 KB**：超过 80 KB 易报 `spec must contain a JSON object` 或网关 `EOF`。
- **接口约束**：`append` 只保留 `staves[].bars`；`replace` 新增音轨须设 `source_track`；原地存盘用 `gp_save_current`。
- **原生回读雷区**：导入期自动剥离 `slide`/`dead`/三连 `tie`/非六线谱混合弦部分延音/`ottavia`/双引号歌词；段落标记后置 `gp_edit_section`。
- **额外音轨默认关闭**：除非用户明确说明，只输出原谱固有音轨。
