# 本地多模型音轨分离工作台

这是“日摇 / 术力口”高精度多轨分离项目的交接目录。目标是在 Windows + NVIDIA RTX 5070 Ti 16GB 上建立一套可复现、可批处理、可调度多个本地模型的工作流。

## 当前结论

首选现成工作台是 [Pymss Studio](https://github.com/pymss-project/pymss-studio)。它支持 Windows CUDA、本地模型库、多模型融合、工作流、任务队列、日志、取消/重试和多轨编辑。

如果要统一调度 Pymss、UVR/audio-separator、Demucs 和 MSST 的全部模型，推荐在 Pymss 之上增加一个轻量 Python 调度器。Pymss 原生模型可直接运行，外部模型用独立 Worker 适配。

## 文档索引

- [对话记录和目标](docs/conversation_record.md)
- [调研结论和来源](docs/research_summary.md)
- [模型兼容矩阵](docs/model_matrix.md)
- [Agent 交接清单](docs/agent_handoff.md)
- [分阶段开发计划](docs/development_plan.md)
- [Pymss 首选工作流](workflows/01_pymss_workflow.md)
- [混合多引擎调度器规划](workflows/02_hybrid_dispatcher_spec.md)
- [拟议工作流配置](workflows/pipeline.yaml.example)

## 目录约定

- `input/`：待处理音频或带音轨的视频（例如 MP4）；建议先放 30–60 秒测试片段。
- `models/`：模型权重或模型缓存位置。
- `cache/`：按音频哈希、模型版本和参数生成的结果缓存。
- `runs/`：每次任务的中间结果和 manifest。
- `outputs/`：用户最终需要的音轨、工程和混音文件。
- `logs/`：调度器和模型运行日志。
- `docs/`：研究和交接文档。
- `workflows/`：工作流设计、配置模板和验收标准。

## 当前状态

目前已完成调研、WSL/Linux x86_64 项目内 Python、便携 FFmpeg/ffprobe 和 Pymss CUDA 后端部署，并实现分轨 CLI、GPU 单任务锁、运行日志和 manifest。`pnpm run backend:check` 已通过，识别到 RTX 5070 Ti；六轨候选 `BS-Roformer-SW` 已下载并设为默认模型。`input/hibana.mp4` 已完成六轨 CUDA 推理与轨道名、时长、采样率验收，结果位于 `runs/20261028T135516Z-hibana-e2ccde4bb6-f7ffea/`。这次验收确认了运行完整性，不代表主观音质排名；Windows 原生环境尚未部署。

后续默认以 WSL/Linux x86_64 为主要构建和运行环境；项目命令通过锁定为 pnpm 11.28.5 的 pnpm 入口执行，实际隔离环境仍是 `envs/linux-x86_64/` 中的 Python venv。项目不安装 Node 依赖，也不需要运行 `pnpm install`。

## 环境诊断

从项目根目录运行 `python scripts/doctor.py` 可查看 Python、GPU、FFmpeg/ffprobe、`input/` 文件数量、项目目录边界和磁盘空间。数量统计会排除 `.gitkeep` 与 Windows `Zone.Identifier` 下载元数据。添加 `--json` 可输出机器可读报告；阶段 0 所需工具或 GPU 缺失时命令以非零状态退出。运行 `python -m unittest discover -s tests -v` 可执行不依赖模型的项目路径边界测试。诊断和测试均不安装依赖或修改系统配置。

## 项目内部署

从项目根目录运行 `pnpm run env:deploy`。WSL/Linux x86_64 是默认构建目标，使用 `tooling/ffmpeg.linux.lock.json` 中的 LGPL FFmpeg 9.0 归档，并校验 SHA-256。Linux/WSL 环境保存在 `envs/linux-x86_64/`、`tooling/ffmpeg/linux-x86_64/`。Windows x86_64 仍可通过 `python scripts/bootstrap.py` 使用 `tooling/ffmpeg.lock.json`，环境保存在 `.venv/`、`tooling/ffmpeg/windows-x86_64/`。部署器只在仓库内创建这些环境及 `cache/` 内容，不安装模型/引擎，不改系统 Python 或全局 PATH，也不会覆盖或删除现有文件。遇到不完整或未经记录的目标安装时会停止，要求先人工检查。

WSL/Linux 手动启动：在项目根目录执行 `pnpm start`，它会打开一个已激活项目环境的交互式 Bash 子 shell；退出时输入 `exit`。也可以在当前 Bash 终端执行 `source scripts/project_env.sh`，让当前终端直接激活环境；关闭终端后变量消失。激活后可用 `python scripts/doctor.py` 检查环境。其他 pnpm 命令为 `pnpm run env:verify`、`pnpm run env:python -- --version`、`pnpm run doctor`、`pnpm run doctor:json` 和 `pnpm test`。Windows 可从项目根目录点源 `. .\scripts\project_env.ps1`。项目环境、下载归档和运行数据被 Git 忽略；pnpm 命令清单、锁定清单、部署器和启动/激活脚本由 Git 跟踪。

## 安装后端与运行分轨

如需在新环境安装后端，在项目根目录执行 `pnpm run backend:install`。脚本在 `envs/linux-x86_64/` 中安装固定版本 PyTorch 2.9.1 CUDA 12.8、torchvision 0.24.1 和 Pymss 2.1.12；pip 临时文件和包缓存指向项目 `cache/`。不会安装系统 CUDA Toolkit 或系统级软件。本项目当前环境已经安装；可执行 `pnpm run backend:check` 复核 CUDA 可用性。

把待处理歌曲或视频放到项目 `input/`。默认六轨候选是 `BS-Roformer-SW`，先下载约 699 MB 权重，再运行：

```bash
pnpm run model:download:six-stem
pnpm run separate -- input/歌曲文件.wav
```

默认输出 vocals、guitar、bass、drums、other、piano；这是效果优先的六轨候选，尚待用 Hibana 与其他六轨模型做实际试听对比。可用 `pnpm run separate:models` 查看模型。轻量六轨基线可用 `pnpm run model:download -- HTDemucs4_6stems` 并通过 `pnpm run separate -- --model HTDemucs4_6stems input/歌曲文件.wav` 运行；也可比较 `logic_bs_roformer`。旧四轨模型 `HTDemucs4` 和人声/伴奏模型 `bs_roformer_voc_hyperacev2` 仍保留，可单独下载后显式指定。

MP4 等带音轨的视频也可以直接传入：`pnpm run separate -- input/视频文件.mp4`。程序先用项目内 FFprobe 检查音频流，再用项目内 FFmpeg 抽取第一条音轨为任务目录中的 32-bit float WAV；视频画面会被忽略，原始文件不会被修改。FFmpeg 能读取的封装和编码通常都可用，最终以文件是否含可解码音频流为准。所有模型都必须先经 `pnpm run model:download -- MODEL_ID` 下载到项目 `models/`；推理入口会校验 checkpoint 和 YAML，缺失时立即报错，不会隐式下载。

每次任务在 `runs/<job_id>/` 保存原始输入媒体信息、FFmpeg 抽取日志、解码 WAV、Pymss 日志、模型、设备、输出文件哈希和状态 manifest。解码 WAV 是 32-bit float PCM，会额外占用项目磁盘空间；长视频处理前请预留空间。GPU 文件锁使不同终端的推理并发保持为 1；输入只接受项目内 `input/` 的普通文件，且必须含可解码音频流。输出路径由程序生成，不覆盖或删除现有任务结果。Pymss 固定版本和 CUDA wheel 约束记录在 [requirements-pymss.txt](requirements-pymss.txt)；模型权重按模型提供方的许可分别管理。

## 部署与调度边界

后续项目应用、隔离 Python 环境、便携工具、模型、缓存、数据库、输入副本、输出和日志均限定在当前仓库根目录。调度核心需同时保留 CLI、Agent 与 MCP 接入能力；不同入口统一提交到同一个任务队列和 GPU 锁。实施顺序、目录约定及验收标准见 [分阶段开发计划](docs/development_plan.md)。
