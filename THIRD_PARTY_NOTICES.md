# 第三方组件与许可

本仓库自身的代码和文档采用 [MIT License](LICENSE)。

仓库**不包含**下列第三方软件或模型权重的副本。它们由部署脚本或用户命令从各自的官方来源下载到本地被 Git 忽略的目录（`envs/`、`tooling/`、`models/`），并继续受各自许可约束。

## 运行时依赖

| 组件 | 版本 | 许可 | 来源 | 获取方式 |
|---|---|---|---|---|
| [pymss](https://github.com/pymss-project/pymss) | 2.1.12 | MIT，Copyright (c) 2025 KitsuneX07 | PyPI | `pnpm run backend:install` |
| [pymss-core](https://github.com/pymss-project/pymss-core) | 0.1.14 | MIT，Copyright (c) 2025 KitsuneX07 | PyPI（pymss 依赖） | 同上 |
| [PyTorch](https://github.com/pytorch/pytorch) | 2.9.1+cu128 | BSD-3-Clause | download.pytorch.org | 同上 |
| [torchvision](https://github.com/pytorch/vision) | 0.24.1+cu128 | BSD-3-Clause | download.pytorch.org | 同上 |
| NVIDIA CUDA 运行时库 | 随 PyTorch wheel | NVIDIA 软件许可 | PyTorch wheel 依赖 | 同上 |
| [FFmpeg](https://ffmpeg.org/)（[BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds) LGPL 构建） | 9.0 | LGPL-3.0-or-later | GitHub Releases | `pnpm run env:deploy` |

完整的传递依赖列表见 [`requirements-pymss.lock.txt`](requirements-pymss.lock.txt)。各包的许可文本可以在部署后的 `envs/linux-x86_64/lib/python3.11/site-packages/*.dist-info/` 中找到。

本项目只把 FFmpeg 作为独立可执行文件调用，不链接它的库。如需再分发 FFmpeg 二进制，请遵守 LGPL 的要求。

## 模型权重

`pnpm run model:download -- <ID>` 会从 ModelScope 或 Hugging Face 下载模型权重。Pymss 的模型目录没有提供许可字段，这些权重**不**在本项目的 MIT 许可范围内：

| 模型 ID | 架构 |
|---|---|
| `BS-Roformer-SW` | BS-RoFormer |
| `logic_bs_roformer` | BS-RoFormer |
| `HTDemucs4_6stems` | HTDemucs（[facebookresearch/demucs](https://github.com/facebookresearch/demucs)） |
| `HTDemucs4` | HTDemucs |
| `bs_roformer_voc_hyperacev2` | BS-RoFormer |

公开发布或商业使用分离结果前，请自行到模型的原始发布页面核查许可和使用条款。

## 音频内容

分离得到的音轨是原始音频的衍生作品。请只处理你拥有权利或获得授权的音频，并遵守当地著作权法规。
