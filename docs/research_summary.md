# 调研结论和来源

## 商业工具

### Moises

- 链接：[Moises](https://moises.ai/pricing/)
- YouTube 实测参考：[13 首歌曲、12 款分轨工具测试](https://www.youtube.com/watch?v=qYK_8xkIIOw)
- 结论：商业综合体验较好，伴唱、叠唱和电子鼓相对稳，适合做质量基准。
- 限制：模型和训练集不公开；没有针对术力口和高密度日摇的同条件盲测；不能直接当作本地 Worker。

### Yoohe StemX

- 链接：[Yoohe](https://www.yoohe.net/)
- B 站多轨演示：[BV1rWDEBjEAX](https://www.bilibili.com/video/BV1rWDEBjEAX)
- 结论：国内可访问候选，但当前证据主要是单曲演示，不能据此宣称绝对最强。

### RipX

- 链接：[RipX](https://hitnmix.com/ripx/)
- B 站演示：[BV1psTg6HEcL](https://www.bilibili.com/video/BV1psTg6HEcL)
- 结论：分离后修补、移动音符、尝试 MIDI 化很强，适合作为人工后期工具，不一定是一键分离的最高质量方案。

### LALAL.AI

- 链接：[LALAL.AI](https://www.lalal.ai/pricing/)
- 结论：适合快速试听和指定乐器提取，建议作为对比工具，不作为唯一方案。

Moises、Yoohe、LALAL 和 RipX 的云端或商业能力不能默认作为本地模型被调度。除非厂商提供可用 API，否则应当保留为人工基准。

## 本地开源引擎

### Pymss Studio / pymss

- [Pymss Studio](https://github.com/pymss-project/pymss-studio)
- [pymss 核心](https://github.com/pymss-project/pymss)
- [comfy-mss 节点](https://github.com/pymss-project/comfy-mss)

能力包括 Windows x64 NVIDIA CUDA、多模型融合、模型库、自定义模型、工作流、批处理、任务队列、进度日志、取消、重试、试听和多轨编辑。`pymss` 支持 YAML workflow、Comfy JSON workflow、Python API、HTTP server 和 ensemble。

注意：Pymss Studio README 标注项目仍在积极迭代，发行版可能包含预发布版本；许可证为 AGPL-3.0；模型权重遵循各自许可证。

### UVR / Ultimate Vocal Remover

- [Ultimate Vocal Remover GUI](https://github.com/Anjok07/ultimatevocalremovergui)

适合人工试听多个 UVR 模型。GUI 本身不适合作为无界面调度器；建议使用 [audio-separator](https://github.com/nomadkaraoke/python-audio-separator) 调用 UVR/MDX/VR/RoFormer 模型。

### MSST / ZFTurbo

- [Music-Source-Separation-Training](https://github.com/ZFTurbo/Music-Source-Separation-Training)

支持 MDX23C、HTDemucs、BS-RoFormer、MelBand RoFormer、SCNet、BandIt、Apollo 等模型架构和预训练模型，也提供 ensemble 工具。训练工具本身不应充当最终任务队列；建议作为 Pymss 引擎或独立 Worker。

### Demucs

- [Demucs](https://github.com/adefossez/demucs)

`htdemucs` 适合四轨基线，`htdemucs_6s` 可提供人声、鼓、贝斯、其他、吉他和钢琴。6-stem 的钢琴分离需要人工检查，精确模型兼容时建议保留独立 Demucs Worker。

## 针对日摇 / 术力口的实际限制

- 合成主唱、叠唱、和声、失真双吉他和高密度镲片会增加泄漏和伪影。
- 贝斯通常会损失高频泛音和瞬态。
- 发行级结果可能需要重新演奏、MIDI 重建或 RipX / DAW 后期修补。
- 任何自动评分都只能缩小候选范围，最终仍要用原曲重混和盲听确认。
