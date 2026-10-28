# Pymss 首选工作流

## 目标

先用现成工作台验证质量和模型兼容性，不急于开发完整调度器。该流程适合单曲测试，也适合后续批量运行。

## 推荐步骤

### 1. 输入预处理

- 使用 FFmpeg 将输入转为 WAV。
- 保持 44.1 kHz 或 48 kHz，立体声。
- 不要在模型前做有损 MP3 转码。
- 保留原始文件和预处理文件的哈希。

### 2. 人声候选

优先尝试：

- BS-RoFormer / HyperACE vocal
- MDX23C vocal
- UVR Kim Vocals 2（通过 audio-separator）

术力口歌曲要重点检查：齿音、气声、叠唱、长混响尾巴和高音区破音。

### 3. 四轨候选

- HTDemucs 或 SCNet：得到 vocals、drums、bass、other。
- 如果只需要伴奏，可保留 instrumental / other 的候选并与人声结果互相校验。

### 4. 鼓和乐器补充

- DrumSep MDX23C：检查 kick、snare、tom、hi-hat、cymbal 的泄漏。
- Demucs 6-stem：尝试 guitar / piano，但钢琴结果需要人工确认。

### 5. 融合与输出

- 只融合同一目标音轨的候选。
- 先保留每个原始结果，再尝试 `avg_wave`、`avg_fft` 或加权融合。
- 统一采样率、声道数和长度后再融合。
- 最终输出建议为 24-bit WAV 或 FLAC；中间结果保留 float32 WAV。

## Pymss CLI 参考

```powershell
pymss workflow init -o vocal_chain.yaml
pymss workflow validate -c vocal_chain.yaml
pymss workflow run -c vocal_chain.yaml `
  -i .\input `
  -o .\runs `
  --download
```

单独融合：

```powershell
pymss ensemble vocal_roformer.wav vocal_mdx.wav `
  --algorithm avg_wave `
  --weights 1 0.8 `
  -o .\outputs\vocals_ensemble.wav
```

Comfy JSON 工作流可以通过 pymss 直接运行，不需要启动完整 ComfyUI：

```powershell
pymss comfy run -c workflow.json `
  -i .\input\song.wav `
  -o .\runs `
  --download
```

## 推荐输出布局

```text
runs/<song>/<model>/vocals.wav
runs/<song>/<model>/drums.wav
runs/<song>/<model>/bass.wav
runs/<song>/<model>/other.wav
runs/<song>/ensemble/vocals.wav
outputs/<song>_vocals.wav
outputs/<song>_drums.wav
outputs/<song>_bass.wav
outputs/<song>_other.wav
```

## 验收重点

先不要只听“人声是否出来”，还要做原曲重混：把 vocals 与 instrumental 相加，检查相位、鼓瞬态、镲片失真、贝斯断裂和混响尾巴。
