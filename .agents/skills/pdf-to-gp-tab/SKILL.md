---
name: pdf-to-gp-tab
description: 根据原始乐谱 PDF（扫描页或矢量谱）与 GuitarProMCP 一次性高质量生成 1:1 对应的 Guitar Pro (.gp) 多轨总谱；采用「全局小节表 + 按音轨并行精扒 + 本地校验分包 + 零闪退导入」闭环。适用于 Antigravity、Claude Code 和 Codex。
---

# PDF 原始总谱 → Guitar Pro (.gp) 一次成谱技能

完整工作流与精简避坑手册见 [`workflows/03_pdf_to_gp_tab_workflow.md`](../../../workflows/03_pdf_to_gp_tab_workflow.md)；通用校验/合并/分包脚本见 [`scripts/gp_tab_pipeline.py`](./scripts/gp_tab_pipeline.py)。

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

### Step 1：基线检查与全局小节表（`bar_map`）
1. 调 `gp_documents` / `gp_structure` 检查现有文档、音轨与定弦；另存到目标 `.gp` 路径。
2. 通读 PDF，先锁定全曲唯一 `bar_map`：每页实际小节数（警惕 3/5 小节/行、2/4 弱起）、速度、调号及转调点、全部段落起止小节，确保所有音轨零错位。

### Step 2：按音轨并行精扒（核心提质策略）
- **按音轨（而非按页混轨）并行派发子代理**：每条原谱音轨由独立子代理负责全曲，引用 `scripts/gp_tab_pipeline.py` 输出 `{"bars": [...]}` 并通过 `Fraction` 时值校验。
- **识谱硬规则**（从源头避免返工）：
  - **吉他/贝斯**：严格对照六线谱弦位（`string 0=最粗弦`），核准 PM (`M`) 括号范围与双声部织体；
  - **日谱特有记号**：**无符头延续符干**须按扫弦节奏展开，切勿误写成休止符；1/2/4 小节 `%` 反复（含跨行/跨页反复）必须完整展开；
  - **人声/键盘（五线谱）**：严格以五线谱实印符头为准（不臆造和声，单符头写单音、双符头写双音）；遇 `8va bassa` 直接将 MIDI 降 12 半音；核准 Synth 与 Piano 的八度关系及临时变音。
  - 密集小节或看不清的符头/品位，优先高清局部裁图确认后再落盘。

### Step 3：本地合并、清洗与安全分包
运行 `scripts/gp_tab_pipeline.py merge-tracks`（仅在用户明确要求时才加 `--add-vocal-preview`）：
- 校验全轨 × 全小节 `Fraction` 总时值；
- 裁剪默认字段，统一剥离导入期高危项（`slide`、`dead`、三连跨拍 `tie`、非六线谱混合弦部分延音、`ottavia`、歌词英文双引号 `"`），鼓点按 MIDI 排序；
- 分包严格控制在 **≤70 KB（约 16–20 小节/包）**，首包 `mode="replace"`，后续包 `mode="append"`（仅含 `staves[].bars`），提取 `sections_to_apply.json`。

### Step 4：零闪退导入 + 段落补齐 + 精简验收
1. **导入循环**：每包（**含最后一包**）严格执行
   `gp_import_json` → `gp_operation(applied)` → `gp_save_current` → `gp_operation(saved)` → **`gp_close(unsaved="discard")` → `gp_open(path)`**（中间包用于重置插件防二次 `append` 闪退；最后一包用于刷新 `GPRSE ConductorController` 的 `total_ticks`，避免最后一段无法播放）。
2. **后置段落**：串行 `gp_edit_section` 补齐全部段落标记 → 最终 `gp_save_current`。
3. **精简审核**：调 `gp_structure` 核对总小节数、音轨数、速度与段落；调 `gp_playback(state)` 确认 `total_ticks` 覆盖至最后一小节；必要时抽检弱起、转调点、反复段和尾奏小节（`gp_read_bars`）。如需精细滑音/哑音，导完后再用 `gp_edit_note_effect` 按小节微调。

## 3. 精简避坑清单（7 条铁律）

1. **防二次 `append` 闪退 & 末段无法播放**：同文档连续第 2 次 `gp_import_json(append)` 必致宿主断开，且最后一包追加后若不重开会导致播放控制器 `total_ticks` 停在上一包末尾；因此**每包（含最后一包）`gp_save_current` 后必走 `gp_close → gp_open`**。
2. **防包体超限**：单包严格 **≤70 KB**（>80 KB 易报 `spec must contain a JSON object` 或触发网关 `EOF`）。
3. **防接口参数错**：`append` 禁用 `name`/`tuning`/`instrument_type`；`replace` 新增音轨须设 `source_track`；原地保存一律用 `gp_save_current`。
4. **防原生回读报错**：切分边界自动清悬空延音；导入前清 `slide`/`dead`/三连 `tie`/非六线谱混合弦部分延音；段落标记后置 `gp_edit_section`。
5. **防小节错位**：先建全局 `bar_map`，绝不默认每行 4 小节。
6. **防多余音轨**：未明确要求时不加额外预览轨，保持与原谱音轨 1:1。
