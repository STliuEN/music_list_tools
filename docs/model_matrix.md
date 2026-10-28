# 本地模型兼容矩阵

| 模型 / 引擎 | Pymss 原生 | 需要适配器的情况 | 主要用途 | 备注 |
|---|---:|---|---|---|
| BS-RoFormer / MelBand RoFormer | 是 | 权重缺少匹配 YAML 时 | 人声、伴奏 | 术力口人声优先测试 |
| BS-RoFormer HyperACE v2 | 是 | catalog 或权重版本不匹配时 | 人声 | 示例 catalog 名称：`bs_roformer_voc_hyperacev2` |
| MDX23C | 是 | UVR 特殊封装或不标准权重 | 人声、伴奏、鼓 | 可由 Pymss 或 audio-separator 运行 |
| SCNet | 是 | checkpoint 结构与配置不匹配时 | 四轨、其他乐器 | 需要匹配 YAML / checkpoint |
| HTDemucs | 是 | 特定 legacy checkpoint | 人声、鼓、贝斯、其他 | 四轨基线 |
| Demucs 6-stem | 部分 | 6-stem checkpoint 或输出定义不兼容时 | 吉他、钢琴补充 | 建议保留 Demucs Worker |
| UVR Kim Vocals 2 | 取决于实际文件格式 | 推荐 audio-separator | 人声 | 不要把 UVR GUI 当作调度接口 |
| UVR MDX23C InstVoc | 通常可以 | 推荐 audio-separator 兜底 | 伴奏 | 注意模型文件格式和版本 |
| DrumSep MDX23C | 通常可以 | 特殊模型用 audio-separator | 鼓组细分 | 输出音轨名依模型配置而定 |
| MSST checkpoint | 多数可 | Pymss 不识别时用 MSST Worker | 各类分轨 | MSST 仓库主要是训练和推理代码 |
| audio-separator | 不是模型 | 作为独立 Worker | UVR/MDX/VR/RoFormer/Demucs | 适合批处理和模型切换 |
| UVR GUI | 不适合作为服务 | 无界面自动化需换 CLI/API | 人工试听 | 适合建立模型候选清单 |
| Moises / LALAL / Yoohe / RipX | 否 | 只能厂商 API 或人工操作 | 商业基准、修补 | 不是本地模型 |

## Pymss 支持的常见架构

```text
bs_roformer
mel_band_roformer
mdx23c
htdemucs
scnet
apollo
bandit
bandit_v2
vr
```

实际能否加载某个 checkpoint，取决于权重格式、YAML 配置、Pymss 版本和模型许可证。交接 Agent 在安装后应使用模型列表命令和一段短音频验证，不要只凭模型名称判断兼容性。
