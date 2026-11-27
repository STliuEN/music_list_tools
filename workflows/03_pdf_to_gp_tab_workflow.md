# PDF 原始总谱 → Guitar Pro (.gp) 一次成谱工作流

本工作流沉淀自实战与全轨校对经验（`08_爱言叶III（愛言葉III）.pdf`，19 页、140 小节、含转调与多声部），定位为 `music_tools` 的标准制谱能力：**一次读谱、按轨精扒、零闪退导入、一次验收通过**。

- 技能入口：[`.agents/skills/pdf-to-gp-tab/SKILL.md`](../.agents/skills/pdf-to-gp-tab/SKILL.md) / [`.claude/skills/pdf-to-gp-tab/SKILL.md`](../.claude/skills/pdf-to-gp-tab/SKILL.md)
- 通用脚本：[`.agents/skills/pdf-to-gp-tab/scripts/gp_tab_pipeline.py`](../.agents/skills/pdf-to-gp-tab/scripts/gp_tab_pipeline.py)

---

## 1. 范围与执行边界

| 项目 | 约定 |
|---|---|
| **输入 / 输出** | 原始 PDF 总谱（扫描/矢量）→ 原生 Guitar Pro `.gp`（1:1 对齐小节、拍号、调号/转调、速度、音高/品位、歌词、段落） |
| **默认音轨** | **严格 1:1 保留原谱固有音轨**；额外辅助/预览轨（如单声部 `Vocal (Preview)`）为**可选项**，**仅在用户明确要求时开启**（`--add-vocal-preview`） |
| **环境与文件安全** | 不修改 `music_tools` 的 venv/模型/PATH；中间文件放临时目录；绝不覆盖模板 `.gp`，先另存目标路径再写 |
| **跨端路径** | `GuitarProMCP` 运行在 Windows 宿主 `GuitarPro.exe` 内，传给 `gp_open`/`gp_save` 的路径须为 Windows 路径（正斜杠 `C:/...`） |

---

## 2. 简化后的 4 步一次成谱闭环

```mermaid
flowchart LR
    A["1. 基线检查 + 全局 bar_map<br>核清每页小节数/转调/段落"] --> B["2. 按音轨并行精扒<br>1 轨 1 子代理 + 高清裁图核对"]
    B --> C["3. gp_tab_pipeline.py<br>校验 + 清洗 + <=70KB 分包"]
    C --> D["4. 零闪退导入循环<br>import->save_current->close->open<br>+ 补段落 + 抽检验收"]
```

### 为什么「按音轨并行」优于「按页混轨并行」？
实战对比证明：单子代理同时扒 7 条音轨极易出现弦位偏移、漏 `%` 反复、人声脑补和声与键盘八度错位；改为**每条音轨独立 1 个子代理通读全曲**后，同一乐器的定弦、八度、反复和织体保持全局一致，配合关键小节高清局部裁图，即可一次成谱、大幅减少返工。

### 精简审核清单（导入完成后 30 秒验收）
1. `gp_structure` 核对：`bar_count`、音轨列表、速度、转调点、全部段落起止小节；
2. `gp_playback(state)` 核对：`total_ticks` 与 `timeline` 末小节 `end_tick` 一致（防止末批小节无法播放）；
3. 抽检 4 类高风险点（`gp_read_bars`）：弱起/前奏指法、转调衔接小节、典型 `%` 反复小节、尾奏长音。

---

## 3. 精简踩坑与硬规则速查

| 类别 | 坑点 | 硬规则 / 解法 |
|---|---|---|
| **宿主崩溃 / 播放截断** | 同文档连续第 2 次 `gp_import_json(append)` 必致 `GuitarPro.exe` 闪退（`fetch failed`）；最后一包追加后若不重开，`GPRSE ConductorController` 的 `total_ticks` 停在上一包末尾导致末段无法播放 | **每包（含最后一包）** `applied` 后必走 **`gp_save_current → gp_close(discard) → gp_open(path)`** 重开标签页，并用 `gp_playback(state)` 核对 `total_ticks` |
| **包体 / 上下文** | 未压缩导出可达 9MB；单包 >80 KB 易报 `spec must contain a JSON object` 或网关 `EOF` | 本地脚本裁剪默认字段，单包严格 **≤70 KB（约 16–20 小节）** |
| **MCP 接口** | `append` 带乐器定义报 `cannot replace instruments`；`gp_save` 拒覆写当前打开路径；`replace` 加新轨缺原型 | `append` 仅留 `staves[].bars`；`replace` 新增音轨设 `source_track`；原地存盘统一用 `gp_save_current` |
| **原生回读** | 悬空跨包延音、`slide`、`dead`、三连 `tie`、非六线谱混合弦部分延音、`ottavia` 触发 `Native readback differs` | 由 `gp_tab_pipeline.py` 导入前统一清洗，段落标记后置 `gp_edit_section`；细节滑音导完后用 `gp_edit_note_effect` 微调 |
| **识谱准确度** | 日谱无符头延续符干误当休止、扫描页非固定 4 小节/行、跨行 `%` 反复遗漏、人声多写和声、`8va bassa` 漏移调 | 先建全局 `bar_map`；无符头延续符干展开扫弦；人声/键盘以五线谱实印符头为准；`8va bassa` 直接 MIDI `-12` |
