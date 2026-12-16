# music_tools

本地音轨分离工作台。把歌曲或带音轨的视频拆成人声、吉他、贝斯、鼓、钢琴和其他六条音轨，在你自己的 NVIDIA 显卡上运行。Python 环境、FFmpeg、模型权重、缓存和结果都放在项目目录里，不改动系统环境。

项目同时提供一个 MCP 服务和两个 Agent 技能，Claude Code、Codex 和 Antigravity 可以直接调用分轨，或按工作流把 PDF 总谱转成 Guitar Pro 文件。

![Platform](https://img.shields.io/badge/platform-WSL2%20%7C%20Linux%20x86__64-0b7285?style=flat-square)
![CUDA](https://img.shields.io/badge/CUDA-12.8-76b900?style=flat-square&logo=nvidia&logoColor=white)
![PyTorch](https://img.shields.io/badge/PyTorch-2.9.1-ee4c2c?style=flat-square&logo=pytorch&logoColor=white)
![Engine](https://img.shields.io/badge/engine-Pymss%202.1.12-6741d9?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-2f9e44?style=flat-square)

## 目录

- [环境要求](#环境要求)
- [安装](#安装)
- [分离一首歌](#分离一首歌)
- [模型](#模型)
- [运行结果](#运行结果)
- [Agent 接入](#agent-接入)
- [命令速查](#命令速查)
- [设计约束](#设计约束)
- [开发状态](#开发状态)
- [文档](#文档)
- [许可](#许可)

## 环境要求

| 项目 | 要求 |
|---|---|
| 系统 | WSL2 或 Linux x86_64。Windows 原生部署脚本存在，但未完整验证 |
| 显卡 | NVIDIA GPU，驱动支持 CUDA 12.8（开发机为 RTX 5070 Ti 16 GB） |
| Python | 主机上带 `venv` 模块的 `python3`，部署器会在项目内另建环境 |
| pnpm | 11.x，只作命令入口，不需要 `pnpm install`（可用 `corepack enable` 启用） |
| 磁盘 | 后端约数 GB，每个模型 50–700 MB，每次任务另写一份 32-bit float WAV |

## 安装

部署项目环境。这一步创建 `envs/linux-x86_64/`，下载便携 FFmpeg 并校验 SHA-256：

```bash
git clone https://github.com/STliuEN/music_list_tools.git
cd music_list_tools
pnpm run env:deploy
```

安装推理后端（PyTorch 2.9.1 + CUDA 12.8 + Pymss 2.1.12，只装进项目 venv），然后确认 CUDA 可用：

```bash
pnpm run backend:install
```

```bash
pnpm run backend:check
```

下载默认六轨模型 `BS-Roformer-SW`（约 699 MB，存到 `models/`）：

```bash
pnpm run model:download:six-stem
```

## 分离一首歌

把文件放进 `input/`，再运行分离：

```bash
cp ~/Music/song.mp3 input/
```

```bash
pnpm run separate -- input/song.mp3
```

结束后终端会打印结果目录，例如 `runs/20261028T135516Z-song-3f9a1c7b2d-a1b2c3/`。

- 支持 MP3、WAV、FLAC 等音频，以及 MP4 等带音轨的视频。视频只取第一条音轨，原文件不改动。
- 指定模型：`pnpm run separate -- --model HTDemucs4_6stems input/song.mp3`
- 自定义歌名（适合 B 站缓存数字文件名等）：`pnpm run separate -- --name 爱言叶III input/57940954.mp4`
- 只看将要执行的命令、不推理：`pnpm run separate -- --dry-run input/song.mp3`
- 第一次使用建议先用 30–60 秒的片段测试。

## 模型

| 模型 ID | 输出轨道 | 大小 | 说明 |
|---|---|---:|---|
| `BS-Roformer-SW` | vocals, drums, bass, guitar, piano, other | ~699 MB | 默认 |
| `logic_bs_roformer` | vocals, drums, bass, guitar, piano, other | ~699 MB | 同架构，用于对比 |
| `HTDemucs4_6stems` | vocals, drums, bass, guitar, piano, other | ~55 MB | 轻量六轨 |
| `HTDemucs4` | vocals, drums, bass, other | ~84 MB | 四轨，兼容性和速度基线 |
| `bs_roformer_voc_hyperacev2` | vocals, instrumental | — | 人声 / 伴奏二分 |

下载其他模型：

```bash
pnpm run model:download -- HTDemucs4_6stems
```

默认下载源是 modelscope，可加 `--source huggingface` 或 `--source hf-mirror`。推理时不会自动下载，缺少权重或 YAML 会直接报错并提示下载命令。

默认模型按架构选定，还没有做过系统的盲听对比。模型权重受各发布者的许可约束，公开或商用前请自行核查。详见 [模型兼容矩阵](docs/model_matrix.md)。

## 运行结果

每次运行在 `outputs/<歌名>/` 下新建带时间戳与模型名的目录，不覆盖已有结果，分轨扁平命名方便直接拖入 Cubase：

```text
outputs/<歌名>/<YYYYMMDD-HHMM>_<模型名>/
├── manifest.json          # 输入/输出哈希、模型、设备、命令、状态、错误
├── ffmpeg.log             # 音频抽取日志
├── pymss.log              # 推理日志
├── decoded_audio.wav      # 解码后的 32-bit float PCM，体积较大
└── stems/
    ├── <歌名>_vocals.wav
    ├── <歌名>_guitar.wav
    ├── <歌名>_bass.wav
    ├── <歌名>_drums.wav
    ├── <歌名>_piano.wav
    └── <歌名>_other.wav
```

> 历史 `runs/` 目录可用 `envs/linux-x86_64/bin/python scripts/organize_runs.py --dry-run` 预览迁移对照表，确认无误后加 `--apply` 一键归档至 `outputs/`。

处理流程：FFprobe 检查音频流 → FFmpeg 解码为 float WAV → 获取 GPU 锁 → Pymss CUDA 推理 → 校验轨道名、时长和采样率 → 写入 manifest。

## Agent 接入

### MCP 服务

服务名为 `music_tools`，Claude Code 和 Codex 共用同一个服务和同一份数据（`input/`、`models/`、`runs/`、`state/`）。入口是 [`scripts/mcp_server.sh`](scripts/mcp_server.sh)，协议实现在 [`app/mcp_server.py`](app/mcp_server.py)，没有外部依赖。

| 工具 | 作用 | 写入数据 |
|---|---|:---:|
| `music_list_models` | 列出模型、轨道和下载状态 | |
| `music_check_backend` | 检查 Pymss、PyTorch 和 CUDA | |
| `music_plan_separation` | 检查媒体并生成 dry-run 计划 | |
| `music_download_model` | 后台下载白名单模型，返回 job_id | ✔ |
| `music_start_separation` | 后台启动分轨，返回 job_id | ✔ |
| `music_job_status` | 查询任务状态和日志 | |

后台任务记录在 `state/jobs/`，日志在 `logs/mcp/`。任何连接到同一服务根目录的客户端都能查询任务，关闭客户端不会终止任务。下载和分轨通过 `state/dispatcher.lock` 串行执行。

### 配置客户端

在 WSL 中运行配置生成器，它会写入 `.mcp.json`（Claude Code）和 `.codex/config.toml`（Codex），不安装任何东西：

```bash
python3 -B scripts/configure_mcp.py --host windows --distro Ubuntu
```

Linux 原生客户端改用 `--host linux`。项目搬迁后重新运行即可。重新打开客户端，按提示信任项目 MCP 后，应能看到 `music_tools` 的 6 个工具。

worktree、多 host 配置和并发细节见 [MCP 说明](docs/mcp.md)。

### 技能

| 技能 | 作用 | 位置 |
|---|---|---|
| `music-tools` | 通过 MCP 做分轨、检查模型和后端、查询任务 | [`.claude/skills/music-tools`](.claude/skills/music-tools/SKILL.md)、[`.agents/skills/music-tools`](.agents/skills/music-tools/SKILL.md) |
| `pdf-to-gp-tab` | 配合 GuitarProMCP，把 PDF 总谱转成 1:1 对应的 `.gp` 多轨谱 | [`.claude/skills/pdf-to-gp-tab`](.claude/skills/pdf-to-gp-tab/SKILL.md)、[`.agents/skills/pdf-to-gp-tab`](.agents/skills/pdf-to-gp-tab/SKILL.md) |

`.claude/skills/` 给 Claude Code 用，`.agents/skills/` 给 Codex 和 Antigravity 用，两边内容保持一致。PDF 转谱的完整流程和避坑记录见 [workflows/03_pdf_to_gp_tab_workflow.md](workflows/03_pdf_to_gp_tab_workflow.md)。

## 命令速查

| 命令 | 作用 |
|---|---|
| `pnpm run separate -- [--model ID] [--dry-run] input/<文件>` | 分离音轨 |
| `pnpm run separate:models` | 列出可用模型 |
| `pnpm run model:download -- <ID> [--source ...]` | 下载模型 |
| `pnpm run model:download:six-stem` / `:four-stem` | 下载默认六轨 / 四轨模型 |
| `pnpm run backend:install` / `backend:check` | 安装 / 检查推理后端 |
| `pnpm run env:deploy` / `env:verify` | 部署 / 校验项目环境 |
| `pnpm run doctor` / `doctor:json` | 只读诊断：Python、GPU、FFmpeg、磁盘、目录边界 |
| `pnpm start` | 打开已激活项目环境的 shell，`exit` 退出 |
| `source scripts/project_env.sh` | 在当前终端激活项目环境 |
| `pnpm test` | 单元测试，不需要模型和 GPU |

## 设计约束

- **输入输出受限**：只接受项目 `input/` 中的普通文件，输出路径由程序生成。MCP 不提供任意 shell 或删除接口。
- **不隐式联网**：模型必须先显式下载。
- **版本固定**：Python 依赖锁定在 [`requirements-pymss.txt`](requirements-pymss.txt) 和 [`requirements-pymss.lock.txt`](requirements-pymss.lock.txt)，FFmpeg 归档锁定在 [`tooling/ffmpeg.linux.lock.json`](tooling/ffmpeg.linux.lock.json) 并校验 SHA-256。
- **不改系统**：不装系统 CUDA Toolkit，不改系统 Python、全局 PATH 或用户目录。
- **GPU 单任务**：文件锁保证不同终端和入口同一时间只跑一个推理。

## 开发状态

- [x] 项目内环境、便携 FFmpeg、Pymss CUDA 后端
- [x] 分轨 CLI、GPU 锁、manifest、视频音轨抽取
- [x] Claude Code / Codex 共用 MCP 服务，持久任务记录
- [x] PDF 总谱转 Guitar Pro 技能
- [ ] SQLite 任务队列与结果缓存（相同输入、模型、参数不重复推理）
- [ ] 接入 audio-separator / Demucs / MSST Worker
- [ ] 多歌曲质量评测与多模型融合
- [ ] Windows 原生环境完整验证

各阶段的验收标准见 [开发计划](docs/development_plan.md)。

## 文档

| 文档 | 内容 |
|---|---|
| [文档索引](docs/README.md) | 全部设计、调研和交接文档 |
| [项目结构](docs/project_structure.md) | 目录树、文件作用、运行时数据位置 |
| [MCP 说明](docs/mcp.md) | 客户端配置、任务与并发 |
| [模型兼容矩阵](docs/model_matrix.md) | 模型、轨道、许可和选型 |
| [开发计划](docs/development_plan.md) | 分阶段路线和验收标准 |
| [第三方许可](THIRD_PARTY_NOTICES.md) | 依赖、FFmpeg 和模型权重的许可 |

## 许可

项目代码以 [MIT License](LICENSE) 发布。PyTorch、FFmpeg 和模型权重不随仓库分发，各自的许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。请只处理你拥有权利或获得授权的音频。

推理引擎来自 [Pymss](https://github.com/pymss-project/pymss-studio)，FFmpeg 便携构建来自 [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds)，感谢 BS-RoFormer、HTDemucs 等模型的作者和社区。
