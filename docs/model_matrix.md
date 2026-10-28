# 本地模型兼容矩阵

此矩阵反映项目当前固定的 Pymss 2.1.12 catalog 和项目分轨包装器。Catalog 的 `supported=true` 表示该版本能够尝试加载模型，不代表模型效果排名、许可已审核或特定显卡一定不会 OOM。

## 项目已开放的分轨模型

| 模型 ID | 轨道 | 权重大小 | 项目定位 | 状态 |
|---|---|---:|---|---|
| `BS-Roformer-SW` | vocals、drums、bass、other、guitar、piano | 约 699 MB | 当前默认的效果优先六轨候选 | 已接入；运行 Hibana 对比前不宣称客观最佳 |
| `logic_bs_roformer` | vocals、drums、bass、other、guitar、piano | 约 699 MB | 同架构六轨对比候选 | 已接入 |
| `HTDemucs4_6stems` | vocals、drums、bass、other、guitar、piano | 约 55 MB | 轻量六轨基线 | 已接入 |
| `HTDemucs4` | vocals、drums、bass、other | 约 84 MB | 兼容和速度基线 | 已接入 |
| `bs_roformer_voc_hyperacev2` | vocals、instrumental | catalog 用途为人声/伴奏 | 人声候选，不是完整多轨方案 | 已接入 |

六轨模型都包含用户要求的 vocals、guitar、bass、drums、other，并额外给出 piano。`other` 是模型的剩余混合类别，并不保证只含效果器或混响。项目会检查输出轨道数和文件名，且要求每个模型的权重与 YAML 预先存在，缺失时必须通过项目的 `pnpm run model:download -- <模型ID>` 下载；推理过程不会让 Pymss 在包装器外悄悄下载。

## 可考虑的更多轨候选

Pymss catalog 还列出 `mvsep_mega_model_bs_roformer_53_stems_v1`，约 1.37 GB，目标标签包含 acoustic-guitar、electric-guitar、vocal、lead-vocal、back-vocal、kick、snare 等 53 类。但其目标列表没有 `other`，而且 Pymss catalog 没有显存要求、许可字段或项目已验证的输出配置。它目前不在项目运行白名单中，不能作为满足完整要求的替代模型。若将来要试用，应先确认配置中的实际输出标签、模型来源许可与 16 GB 显存可运行性，再实现残差 `other` 的定义和测试。

## 模型效果结论

项目选择 `BS-Roformer-SW` 作为默认六轨候选，是为了优先测试多轨 RoFormer；这不是基于本项目 Hibana 音频完成的盲听排名。三个六轨模型都已在 Pymss catalog 标为支持，target 列表相同；catalog 没有音质、VRAM 或许可数据。权重文件大小不能说明分离质量。需要以同一首歌的实际听感、原曲重混、吉他和贝斯串音、鼓瞬态及人声混响尾巴为依据，在 `BS-Roformer-SW`、`logic_bs_roformer` 与 `HTDemucs4_6stems` 之间比较。

权重分别受模型发布者许可约束；Pymss catalog 未提供明确许可字段，因此使用者应在公开或商业分发前核查各模型的原始发布页面。

## Pymss 架构支持范围

当前版本常见架构包括 `bs_roformer`、`mel_band_roformer`、`mdx23c`、`htdemucs`、`scnet`、`apollo`、`bandit`、`bandit_v2` 和 `vr`。实际兼容性还取决于 checkpoint、YAML、配置中的 `training.instruments` 与 Pymss 版本。Pymss 按 YAML 中的 instruments 命名和写出 stem；catalog `target_stem` 不代表输出顺序。
