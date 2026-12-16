# 项目开发计划

> **2026-12-16 架构定位更新（与 Windows 侧 `song-studio-hub` 分开部署协同）**
> 本仓库现明确收敛为整套音乐制作与演出现场工作台的 **WSL2 本地 GPU 音频计算节点**：
> - **当前主力能力（已落地且够用）**：`BS-Roformer-SW` 六轨分轨 + `app/dispatcher.py` 轻量持久调度与 `state/dispatcher.lock` / `state/gpu.lock` 并发保护 + `app/mcp_server.py` Client-neutral MCP 服务 + `outputs/<歌名>/<时间>_<模型>/` 扁平输出 + `app/amt_transkun.py`（供 `song-studio-hub` 按需调用 `.venv-amt` 的 Transkun v2，共享同一把 GPU 锁）。
> - **降级为远期备选（暂不投入）**：下方早期规划中的“阶段 2 SQLite 完整任务队列、阶段 3 接入 audio-separator/Demucs/MSST 多引擎 Worker、阶段 5 多模型融合、阶段 6 Windows 原生完整移植”均降级为远期备选——除非遇到 `BS-Roformer-SW` 无法胜任的真实曲目痛点，否则不再做重，重心全面服务于与 `song-studio-hub` 的端到端制作与演出闭环。

## 目标

在当前项目根目录内落地可复现的本地多模型音轨分离工作流。先验证单模型和短音频，再建设外层调度器；同一套调度核心同时供命令行、Agent 和 MCP 客户端调用。后续增加模型或入口时，不改变 GPU 并发控制、任务记录和结果追溯规则。

## 范围与边界

- 应用代码、Python 环境、便携工具、模型权重、缓存、输入副本、运行结果、日志和数据库均放在项目目录内。
- 禁止为了本项目向系统 Python、全局 PATH、用户级模型缓存或其他项目目录安装依赖或写入运行数据。GPU 驱动是已有系统前置条件，不由本项目安装或修改。
- subprocess 的缓存环境变量只在项目启动器或子进程环境中设置，指向项目内 `cache/`。运行时检查真实写入路径，避免依赖默认写入 `%APPDATA%`、用户目录或系统临时目录。
- 对外部音频或带音轨的视频先复制到 `input/` 再处理；工作流生成的文件限定在 `runs/`、`outputs/`、`cache/` 和 `logs/`。数据库和锁文件也放在项目内。
- `agent` 和 MCP 是调度入口，不直接并行启动模型。所有入口必须提交到同一个 dispatcher 和任务队列，由 dispatcher 控制 GPU 锁、状态和重试。
- MCP 服务端及其示例配置保存在项目内。将服务注册到某个 Agent/MCP Host 通常需要改动 Host 自身配置；该集成只提供可复制的项目路径示例，未经单独明确要求不自动修改项目目录之外的配置。
- 商业在线服务仅供人工质量对比，不纳入本地 Worker，也不自动上传用户音频。

## 目标目录布局

```text
<项目根目录>/
  app/                  调度核心、Worker 适配器、CLI、MCP 服务端
  envs/                 项目专用 Python 环境（按引擎隔离）
  tooling/              项目内便携工具，例如 FFmpeg
  input/                用户主动放入或复制的输入音频、带音轨视频和短测试样本
  models/               项目专用模型权重和模型配置
  cache/                音频转换、模型及推理缓存；GPU 锁文件
  runs/                 每次任务、模型原始输出和 manifest
  outputs/              经用户挑选的最终导出
  logs/                 调度器和 Worker 日志
  state/                SQLite 队列和迁移记录
  configs/              项目、引擎与工作流配置
  scripts/              项目内启动、诊断和恢复脚本
  tests/                不需模型即可运行的单元/集成测试
  docs/                 研究、开发计划和交接文档
  workflows/            工作流配置和验收样例
```

代码建议按功能组织，等进入实施阶段再按实际需要创建文件：

```text
app/  (或 src/music_tools/)
  config.py, db.py, models.py, scheduler.py, api.py
  cli.py, mcp_server.py
  workers/               base.py, pymss.py, audio_separator.py, demucs.py, msst.py
scripts/                 bootstrap.ps1, doctor.ps1, run_worker.ps1
tests/                   unit/, integration/
configs/                 project.yaml, engines/, workflows/
```

如实际目录有所不同，以根目录解析出的路径为准；所有外部传入路径须解析并验证仍位于项目根目录内，拒绝路径穿越和默认写到根目录之外的参数。

## 分阶段实施

### 阶段 0：项目内环境基线

**工作**

- 默认构建与运行目标为 x86_64 Linux on WSL；记录 WSL/Linux 发行版、GPU 型号/显存/驱动、Python 版本、磁盘空间和当前项目状态。Windows 原生部署作为单独兼容目标。
- 在项目目录内准备受控 Python 环境和便携 FFmpeg；当前 WSL 环境位于 `envs/linux-x86_64/` 与 `tooling/ffmpeg/linux-x86_64/`。pnpm 提供部署、验证、诊断、测试和启动命令入口，不替代 Python venv，也不引入 Node 依赖。
- 明确各环境的 Python、PyTorch、CUDA 兼容矩阵和锁定依赖；对下载源、版本和哈希留记录。
- 配置项目启动脚本，按项目路径设置 Hugging Face、Torch、XDG 等可能使用的缓存变量，并验证实际落盘位置。
- 项目启动脚本将临时目录、pip/uv 下载缓存和各模型工具缓存重定向到项目内位置；不设置全局环境变量。无法配置缓存位置的工具不应纳入首版部署。
- 不安装 CUDA 驱动、不改全局 PATH、不改系统/用户级 Python，不在此阶段下载全部模型。

**验收**

- 项目内启动脚本能显示环境诊断信息；停用项目环境后系统 Python 和 PATH 没有新增项目依赖。
- `ffmpeg` / `ffprobe` 版本可查询，测试转码的输入副本和输出均位于项目目录。
- GPU 可被选中；小型诊断不会启动多个推理 Worker。
- 清单能列出环境、工具和依赖的版本及其项目内位置。

### 阶段 1：一条本地模型基准链路

**工作**

- 由用户提供或选择一段 30–60 秒日摇 / 术力口素材，保留原文件，项目内生成统一采样率、立体声的测试副本。
- 先安装/运行 Pymss Studio 或 pymss 的项目内版本，确认短片段能生成可试听结果；先验证 BS-RoFormer / HyperACE 与 HTDemucs 或 SCNet 中的最小组合。
- 检查模型权重许可、实际 catalog 名称、权重和 YAML 配对、显存峰值、输出长度/采样率/声道数。
- 每个候选模型保存独立原始输出和任务日志；不融合覆盖原结果。

**验收**

- 至少一个人声模型和一个四轨模型在目标机器上完成短样本推理。
- 输出可试听，manifest 记录输入哈希、模型、参数、版本、起止时间、退出状态和输出文件校验信息。
- GPU 推理并发保持为 1；短样本结果与原曲重混可检查相位和泄漏。

### 阶段 2：调度核心和可恢复队列

**工作**

- 实现 `app/` 下的统一 Python dispatcher，使用 SQLite；首版不引入 Redis 或独立服务依赖。
- SQLite 是任务状态的唯一数据源；CLI/API/MCP 只提交或查询任务，独立的项目内 Worker 进程消费队列。首版由项目脚本前台启动 Worker，不注册 Windows 服务或计划任务。
- 定义稳定的 Worker 接口：校验、命令构造、执行、进度/日志、产物检查、取消和错误分类。
- 用项目内 SQLite 事务、子进程控制和跨进程 GPU 锁实现排队；所有前端入口共用该锁，进程崩溃后可识别失效任务并恢复/重试。
- 任务键由输入 SHA-256、引擎、模型/权重版本、参数和预处理版本构成。缓存命中仍须校验 manifest、文件存在及媒体属性。
- 设置状态生命周期：`queued -> preprocessing -> running -> postprocessing -> completed`，失败可进入 `retrying` 或 `failed`；中断结果标记 `partial` 并保留。
- 添加 `doctor`、`submit`、`status`、`list`、`cancel`、`retry`、`inspect` 等 CLI 命令。

**验收**

- 两个终端同时提交推理任务时只会有一个 GPU Worker 运行；CPU 文件操作可并行。
- 重复提交同输入/模型/参数可命中缓存；改变关键参数会生成新任务。
- 取消、崩溃重启、失败重试均保留日志和已有输出，不产生虚假完成状态。
- 任务、日志、数据库和缓存均写入项目目录。
- 停止 CLI 或 MCP 前端不会终止独立 Worker；Worker 崩溃后，重启时识别旧 `running` 任务，保留 partial 产物并置为可恢复状态。
- 使用离线 fake Worker 覆盖队列状态、路径校验、幂等、并发锁和崩溃恢复，不需下载模型即可测试核心调度。

### 阶段 3：引擎 Worker 扩展

**次序**

1. Pymss：BS-RoFormer/HyperACE、MDX23C、SCNet 或 HTDemucs。
2. audio-separator：Kim Vocals 2、MDX23C InstVoc、DrumSep 等实际兼容的权重。
3. Demucs：`htdemucs_6s`，重点评估吉他/钢琴轨。
4. MSST：仅为 Pymss 无法加载或需要 MSST 特有推理参数的 checkpoint 增加 Worker。

**工作与验收**

- 每个引擎使用项目内隔离环境和单独的 Worker 适配器，通过 dispatcher 获取 GPU 锁。
- 先逐个引擎验证一个模型和一段短音频，再增加模型目录；按许可证和实际兼容情况决定是否纳入。
- 成功、失败、取消、超时和 OOM 均返回统一结构；保留 stdout/stderr、参数、版本和原始 stem。
- 原始 stem 的文件名和映射以引擎实际输出为准，不能仅按配置猜测。

### 阶段 4：Agent 与 MCP 调度接口

**架构**

- Agent 可通过 CLI 调度，也可经 MCP 调度；两者都只调用 dispatcher 的公开 API，不复制任务状态或直接运行模型命令。
- MCP 服务端采用可由 Host 启动的本地 stdio 进程，代码和启动脚本位于 `app/`；不要求把调度器暴露到网络。
- 工作目录、模型、日志和 SQLite 状态以项目根目录为边界；MCP 入参采用项目相对路径，服务端解析后验证范围。
- Agent 可负责选择工作流、组织批次和解读任务结果；GPU 推理调度、锁、缓存、取消和恢复始终由 dispatcher 负责。
- Worker 与 Agent/MCP 前端分离运行。MCP stdio 进程退出时，任务仍保存在 SQLite，由独立 Worker 继续执行；如 Worker 未运行，任务留在队列等待下次启动。

**首版 MCP 工具**

- `doctor`：环境与引擎可用性诊断。
- `list_models` / `list_workflows`：列出已配置并可验证的模型和工作流。
- `submit_job`：提交单个音频任务或已定义工作流，返回 `job_id`；支持幂等请求键。
- `get_job` / `wait_job` / `list_jobs`：读取状态、等待状态变化、进度、错误摘要和 manifest 路径。
- `cancel_job` / `retry_job`：取消或重试任务。
- `list_artifacts`：列出任务产物及其项目相对路径，不把音频内容直接塞入工具响应。

**安全与验收**

- MCP 工具只接受项目内路径和允许的模型/工作流 ID；拒绝任意 shell、任意 Python、任意输出路径、路径穿越和未登记的命令参数。
- 一个 MCP 提交、一个 CLI 提交共用数据库、幂等逻辑和 GPU 锁；MCP 断开不能遗失或重复启动任务。
- CLI 与 MCP 使用同一任务 schema 和 `job_id`；任务 manifest 记录提交来源（CLI、Agent 或 MCP），但来源不改变执行规则。
- 工具描述、输入 JSON Schema、错误码和 MCP 启动示例写入项目文档；提供只读状态工具和带副作用工具的区分。
- 交付项目内启动命令与 MCP Host 配置样例。Host 的实际注册步骤单独说明；任何目录外配置更改须由用户明确授权。

### 阶段 5：多歌质量评测和人工融合

**工作**

- 选择至少三首不同密度曲目：低密度摇滚、高密度术力口、强失真吉他；若版权或隐私有限，使用用户可合法处理的自有素材。
- 统一输入片段与听音条件，按 vocals、drums、bass、guitar、piano、other 检查泄漏、瞬态、齿音、混响尾巴和伪影。
- 先保存人工盲听/重混判断，再尝试相位和长度对齐后的加权融合；不默认把所有输出平均。
- 生成可试听的比较索引；若之后需要网页 UI，再作为单独阶段添加。

**验收**

- 至少三首歌有可追溯的原始输出、参数、manifest、听评记录和选中结果。
- 融合结果能与原始结果并存；相加重混无明显整体错位，采样率、声道数和长度一致。
- 对融合参数的每次更改均可复现，不把无参考自动分数宣称为客观 SDR。

### 阶段 6：稳定化与可交接发布

**工作**

- 验证 SQLite 迁移/备份、日志轮转、磁盘空间不足、断网、模型缺失、OOM、Worker 超时及异常退出。
- 为干净的项目副本编写安装与恢复说明；清单记录权重许可和模型下载来源。
- 固化配置模板、工作流版本、诊断报告和人工验收结果；更新 README 和 Agent 交接清单。

**完成标准**

- 从项目内文档可在目标 Windows 主机上重建可工作的环境。
- CLI 和 MCP 都能提交任务、读取状态、取消/重试，并遵守相同队列、缓存和 GPU 并发规则。
- 任务失败可定位；同样的输入、模型、参数和预处理版本不会重复推理。
- 至少三首不同类型素材完成验证，保留原始 stems、选定结果及可复现 manifest。
- MCP server 结束后，独立 Worker 可继续执行，或将尚未开始的任务留在队列中。

## 推荐首个里程碑

先完成阶段 0 与阶段 1：把本机依赖和缓存限制在项目目录内，然后用一段短样本完成 Pymss 人声与四轨基准。此时同步确定 Worker、任务和 manifest 的字段；通过短测后再实现 SQLite dispatcher。MCP 设计在核心接口阶段冻结，MCP 服务端可在调度核心稳定后交付，避免入口层绕过队列或 GPU 锁。

当前仓库提供 `scripts/doctor.py` 作为阶段 0 的只读诊断入口，并以单元测试验证项目根目录与归档解包边界。WSL/Linux x86_64 的项目内 Python、锁定哈希的 LGPL FFmpeg/ffprobe、缓存路径和 Pymss CUDA 后端均已部署；后端检查识别到 RTX 5070 Ti，28 项测试通过。四轨模型 `HTDemucs4` 已下载到项目 `models/`。运行入口为 `pnpm run env:deploy`、`pnpm run env:verify`、`pnpm run doctor`、`pnpm test`；`pnpm start` 打开已激活的 Bash 子 shell，当前 shell 手动激活命令为 `source scripts/project_env.sh`。MP4 测试视频已完成真实分轨验收；人声模型尚未下载。

## 交接时需要记录

- 当前阶段与未完成的验收条目。
- 系统驱动版本、项目内 Python/FFmpeg/各引擎版本和实际路径。
- 已验证的模型 ID、权重来源/哈希/许可、峰值显存、输入和输出媒体属性。
- 数据库 schema 版本、任务 ID、失败日志位置和可复现命令。
- Agent/MCP 工具版本、Host 配置样例位置，以及任何尚未执行的 Host 注册步骤。
