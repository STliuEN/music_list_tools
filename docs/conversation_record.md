# 对话记录与目标

- 日期：2026-10-27
- 项目目录：当前工作区根目录（不绑定盘符）
- 目标平台：Windows
- 已知硬件：NVIDIA RTX 5070 Ti，16 GB 显存
- 音乐类型：日摇、术力口 / Vocaloid
- 交付偏好：先给方案，不画图；最终希望能落地为本地工作流或工作台。

## 用户需求演进

1. 寻找高精度音轨分离方案，并检索开源成果、商业模型、插件、skill 和网站，判断能否落地成工作流。
2. 明确需要多轨分轨，并要求参考 YouTube 与 B 站，寻找效果和性能较好的商业模型，同时保留本地实现兜底。
3. 补充目标曲风为日摇、术力口。
4. 询问是否存在可在本地运行的多模型调度方案或工作台，也接受自己搭建。
5. 进一步确认能否调度前面提到的多个本地模型。
6. 当前要求：把对话记录、目标、调研结论和工作流规划保留在当前项目目录，方便其他 Agent 接手。

后续边界更新：项目构建和所有文件改动只在当前工作区内进行，不再使用任何固定的外部部署路径。

## 已形成的决策

- 商业工具只作为质量基准和特殊素材补充，不把云端服务当作本地兜底。
- 本地首选工作台：Pymss Studio CUDA 版。
- 本地核心引擎：pymss；UVR 模型优先通过 audio-separator；Demucs 6-stem 可用独立 Demucs Worker；MSST/SCNet 可通过 Pymss 原生或独立 Worker。
- RTX 5070 Ti 16GB 的 GPU 推理并发先设为 1；不同模型顺序执行，CPU 预处理和文件整理可以并行。
- 中间结果保留 float32 WAV；最终再输出 24-bit WAV 或 FLAC。
- 每个模型的原始结果必须保留，融合结果不能覆盖原始结果。
- 结果缓存需要在外层调度器实现，不能假定 Pymss 自动跳过所有重复任务。

## 尚未完成

- 没有使用同一首日摇 / 术力口音频对全部模型做盲听或客观对照。
- WSL/Linux x86_64 的项目内 Python 3.11.7、固定哈希的 LGPL FFmpeg/ffprobe 9.0 和缓存路径已部署；doctor 与路径安全测试通过。尚未在 Windows 原生 PowerShell 环境执行部署。
- Pymss 命令行后端已安装；尚未安装 Pymss Studio、audio-separator、Demucs 或 MSST。
- 尚未实现统一的 Python 调度器、任务数据库和试听页面。
- 尚未确认每个计划模型在当前 Pymss 版本中的具体 catalog 名称和权重许可。

## 项目环境和启动约定（2026-10-28）

- 后续主要在 x86_64 Linux on WSL 构建与运行；Windows 原生部署作为独立兼容路径。
- pnpm 是项目命令入口，Python venv 是实际隔离环境；不安装 Node 依赖。
- WSL 环境保存在 `envs/linux-x86_64/`，便携 FFmpeg 保存在 `tooling/ffmpeg/linux-x86_64/`，部署产物与缓存留在项目根目录内。
- 使用 `pnpm start` 打开已激活的交互式 Bash 子 shell，或在当前 Bash 终端运行 `source scripts/project_env.sh`。
- WSL/Linux 项目内 Pymss CUDA 后端已安装并通过 `pnpm run backend:check`；PyTorch 为 2.9.1+cu128，CUDA 12.8。四轨模型 `HTDemucs4` 已预下载；人声模型 `bs_roformer_voc_hyperacev2` 尚未下载。
- 已新增 `app/separate.py`、Pymss CUDA 后端安装器和 pnpm 分轨入口；默认运行命令为 `pnpm run separate -- input/song.wav`。`input/hibana.mp4`（H.264 + AAC，约 203 秒）已完成真实四轨推理；四条输出时长一致，原视频哈希未变化。任务清单位于 `runs/20261028T130856Z-hibana-e2ccde4bb6-838bbc/manifest.json`。
