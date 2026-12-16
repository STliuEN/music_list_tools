# 项目结构

本文说明仓库里每个目录和文件的作用，以及运行时数据写到哪里。使用方法见 [主 README](../README.md)。

## 总览

```text
music_tools/
├── app/                        # 核心 Python 代码
│   ├── __init__.py
│   ├── separate.py             # 分轨 CLI：模型白名单、下载、解码、推理、校验、manifest（新输出至 outputs/<歌名>/）
│   ├── dispatcher.py           # 轻量持久任务提交、跨进程锁（state/dispatcher.lock）与状态追踪
│   ├── mcp_server.py           # 零依赖 client-neutral stdio MCP 服务端（6 个 music_* 工具）
│   └── amt_transkun.py         # 受控 Transkun v2 GPU 锁包装（与分轨共享 dispatcher.lock + gpu.lock）
├── scripts/                    # 部署、诊断和命令入口
│   ├── bootstrap.py            # 项目内部署：创建 venv、下载并校验 FFmpeg
│   ├── bootstrap.ps1           # Windows 部署包装
│   ├── install_backend.py      # 安装 PyTorch CUDA + Pymss 到项目 venv
│   ├── doctor.py               # 只读环境诊断
│   ├── codex_mcp.py            # 零依赖 stdio MCP 服务
│   ├── separate.sh             # pnpm separate 入口
│   ├── download_model.sh       # pnpm model:download 入口
│   ├── python.sh               # pnpm env:python 入口
│   ├── start.sh                # pnpm start：打开项目交互 shell
│   ├── project_env.sh          # Bash 环境激活（source）
│   └── project_env.ps1         # PowerShell 环境激活（点源）
├── tests/                      # unittest，不需要 GPU 和模型
│   ├── test_separate.py
│   ├── test_doctor.py
│   └── test_codex_mcp.py
├── docs/                       # 文档（见 docs/README.md）
├── workflows/                  # 工作流设计和配置模板
├── tooling/                    # 便携工具锁定清单 + 下载后的二进制
├── .codex/config.toml.example  # Codex MCP 注册模板（本地复制为 config.toml）
├── package.json                # pnpm 命令清单（不含 Node 依赖）
├── pnpm-lock.yaml
├── requirements-pymss.txt      # 直接依赖版本
├── requirements-pymss.lock.txt # 完整传递依赖锁定
├── LICENSE                     # MIT
├── THIRD_PARTY_NOTICES.md      # 第三方依赖与模型许可
│
├── input/                      # ⬇ 运行时目录（Git 只跟踪 .gitkeep）
├── models/
├── runs/
├── outputs/
├── cache/
├── logs/
├── state/
└── envs/                       # 项目 Python 环境（完全被 Git 忽略）
```

## 源码与配置（Git 跟踪）

### `app/`

| 文件 | 说明 |
|---|---|
| `separate.py` | 唯一的推理入口，通过 `python -m app.separate` 调用。`MODEL_SPECS` 定义模型白名单、预期轨道和权重路径；`DEFAULT_MODEL_ID` 是默认模型。依次负责：输入路径校验 → FFprobe 检查 → FFmpeg 解码 → 获取 GPU 锁 → 调用 Pymss → 校验轨道名、数量和时长 → 写 manifest。 |

### `scripts/`

| 文件 | 对应命令 | 说明 |
|---|---|---|
| `bootstrap.py` | `pnpm run env:deploy` / `env:verify` | 在 `envs/linux-x86_64/`（Windows 上是 `.venv/`）创建 venv，按 `tooling/*.lock.json` 下载 FFmpeg 并校验 SHA-256，同时创建 `cache/` 子目录。遇到未记录的安装会停止，不覆盖。 |
| `bootstrap.ps1` | — | Windows PowerShell 包装，拒绝符号链接或 junction 路径。 |
| `install_backend.py` | `pnpm run backend:install` | 从 PyTorch CUDA 12.8 索引安装固定版本的 torch、torchvision 和 pymss；日志写到 `logs/backend-install.log`。 |
| `doctor.py` | `pnpm run doctor` / `doctor:json` | 只读诊断，检查 Python、GPU、FFmpeg、`input/` 文件数、目录边界和磁盘空间。 |
| `codex_mcp.py` | 由 `.codex/config.toml` 启动 | MCP stdio 服务，提供 6 个 `music_*` 工具；日志写到 `logs/codex-mcp/`。 |
| `separate.sh` | `pnpm run separate` / `separate:models` / `backend:check` / `model:download:*` | 用项目 Python 运行 `app.separate`。 |
| `download_model.sh` | `pnpm run model:download -- <ID>` | 等同于 `app.separate --download-model <ID>`。 |
| `python.sh` | `pnpm run env:python -- ...` | 用项目 Python 执行任意参数。 |
| `start.sh` | `pnpm start` | 激活环境后进入交互式 Bash。 |
| `project_env.sh` / `.ps1` | `source` / 点源 | 设置 PATH 和各类缓存环境变量（HF、ModelScope、Torch、pip、XDG 等），让它们都指向项目 `cache/`。 |

### `tests/`

运行 `pnpm test`，等同于 `python -m unittest discover -s tests -v`。测试覆盖路径边界、命令构造、manifest、诊断输出和 MCP 协议，不需要 GPU，也不需要模型权重。

### `tooling/`

| 文件 | 说明 |
|---|---|
| `ffmpeg.linux.lock.json` | Linux x86_64 的 LGPL FFmpeg 9.0 归档 URL 和 SHA-256 |
| `ffmpeg.lock.json` | Windows x86_64 的 FFmpeg 归档锁定 |
| `downloads/` *(忽略)* | 下载的归档 |
| `ffmpeg/<platform>/` *(忽略)* | 解压后的 `ffmpeg` / `ffprobe` |

### `workflows/`

| 文件 | 说明 |
|---|---|
| `01_pymss_workflow.md` | 以 Pymss 为主的推荐分轨流程和 CLI 参考 |
| `02_hybrid_dispatcher_spec.md` | 多引擎调度器设计：Worker 划分、任务生命周期、缓存键 |
| `pipeline.yaml.example` | 拟议的流水线配置模板（尚未被代码读取） |

### 根目录配置

| 文件 | 说明 |
|---|---|
| `package.json` | 只用作命令清单；`packageManager` 锁定为 pnpm 11.28.5。不需要 `pnpm install`。 |
| `requirements-pymss.txt` | 直接依赖：`torch==2.9.1+cu128`、`torchvision==0.24.1+cu128`、`pymss==2.1.12` |
| `requirements-pymss.lock.txt` | 完整传递依赖约束 |
| `.codex/config.toml.example` | Codex MCP 注册模板。复制为 `.codex/config.toml`（被 Git 忽略）并把 `/path/to/music_tools` 替换为本地绝对路径。 |
| `LICENSE` | 本项目代码的 MIT 许可 |
| `THIRD_PARTY_NOTICES.md` | Pymss、PyTorch、FFmpeg 和模型权重的许可与来源 |
| `.gitignore` | 忽略环境、音频、模型、运行产物、下载的工具和本地 `.codex/config.toml`，只保留 `.gitkeep` 和锁定清单 |

## 运行时目录（Git 忽略）

这些目录在仓库中只保留 `.gitkeep`，内容都在本地生成。

| 目录 | 写入者 | 内容 |
|---|---|---|
| `input/` | 用户 | 待处理的音频或视频。CLI 和 MCP **只接受**这里的文件。 |
| `models/` | `model:download` | 模型权重和 YAML，例如 `models/music_stems/six_stem/BS-Roformer-SW.ckpt`，还有 `user_models.json`。 |
| `runs/<job_id>/` | `separate` | 每次任务一个目录，详见下文。 |
| `outputs/` | 用户 / 后续融合流程 | 预留给最终交付的音轨和混音。 |
| `cache/` | 部署器、pip、HF、Torch 等 | `pip/`、`huggingface/`、`modelscope/`、`torch/`、`triton/`、`cuda/`、`xdg/`、`tmp/`、`pycache/` |
| `logs/` | 后端安装、下载、MCP | `backend-install.log`、`model-download/`、`codex-mcp/` |
| `state/` | 运行时 | `gpu.lock`（跨进程 GPU 文件锁）、`pymss-plugins/` |
| `envs/linux-x86_64/` | `env:deploy` | 项目 Python venv（Linux/WSL） |
| `.venv/` | `bootstrap.py`（Windows） | 项目 Python venv（Windows） |

### 任务目录 `runs/<job_id>/`

`job_id` 的格式是 `<UTC 时间>-<文件名>-<输入 SHA-256 前 10 位>-<6 位随机>`，例如 `20261028T135516Z-song-3f9a1c7b2d-a1b2c3`。

| 路径 | 说明 |
|---|---|
| `manifest.json` | `job_id`、`status`、时间戳、`engine`、`model_id`、`expected_stems`、`device`、`input`（含哈希和媒体信息）、`decoded_audio`、`command`、`backend`、`outputs`（含哈希）、`error` |
| `ffmpeg.log` | 音频抽取日志 |
| `pymss.log` | 推理日志 |
| `decoded_audio.wav` | 32-bit float PCM，处理长视频时注意磁盘空间 |
| `stems/decoded_audio/decoded_audio_<stem>.wav` | 分离得到的各条音轨 |

## 数据流

```text
input/<文件>
  → FFprobe 检查音频流
  → FFmpeg 解码 → runs/<id>/decoded_audio.wav
  → state/gpu.lock 加锁
  → Pymss（权重来自 models/）→ runs/<id>/stems/
  → 校验轨道名、数量、时长
  → runs/<id>/manifest.json
```

## 路径约束

- 输入路径解析后必须位于 `input/` 内，而且必须是普通文件。
- 所有输出、缓存和日志路径在写入前都会确认位于项目根目录内。
- 部署器不会写入项目之外的任何位置，也不会修改系统 Python 或全局 PATH。
