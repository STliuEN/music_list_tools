# 混合多引擎调度器规划

## 目的

统一调度 Pymss、audio-separator、Demucs 和 MSST，将不同模型的结果保存、比较和融合。Pymss Studio 可以作为现成界面；需要跨引擎时，使用外层 Python 调度器。

实现和运行范围限定于当前项目根目录。调度核心须提供命令行和 MCP 两种入口，供本地 Agent 组合调用；这些入口都调用相同的调度 API，不直接执行模型推理。项目目录结构、分阶段计划和验收标准见 [development_plan.md](../docs/development_plan.md)。

## 设计原则

- GPU 推理并发为 1；预处理、日志和文件整理可并行。
- 每个引擎隔离在自己的 Python 环境，减少 PyTorch / CUDA 依赖冲突。
- 所有模型都实现相同的 Worker 接口：输入文件、输出目录、模型名、参数、进度、日志、退出码。
- 不删除原始模型结果。
- 结果按输入哈希、模型版本和参数缓存。
- 中间音频统一为 float32 WAV，导出阶段才做格式压缩。
- 程序、环境、工具、模型、缓存、任务状态和产物都留在项目目录内；对子进程显式设置项目内缓存路径。
- 所有调用入口共享 SQLite 队列和跨进程 GPU 锁。Agent/MCP 不能绕过 dispatcher 直接启动引擎。
- MCP stdio 前端与队列 Worker 分进程；提交任务后客户端可关闭，Worker 仍从 SQLite 取任务。Worker 由项目内脚本前台启动，不注册系统服务。
- MCP 服务端使用本地 stdio 启动，不暴露网络端口；MCP 入参接受项目相对路径，服务端校验解析结果未越出项目根目录。

## Worker 划分

### Pymss Worker

用于 BS-RoFormer、HyperACE、MDX23C、SCNet、HTDemucs 等 Pymss 能识别的模型。

### audio-separator Worker

用于 UVR 模型、Kim Vocals 2、特殊 MDX/VR/RoFormer 模型以及 Pymss 不识别的权重。

### Demucs Worker

用于 `htdemucs`、`htdemucs_ft` 和 `htdemucs_6s` 等需要独立 Demucs 命令的模型。

### MSST Worker

当某个 MSST checkpoint 无法被 Pymss 直接加载，或者需要 MSST 特有推理参数时使用。

## 任务生命周期

```text
queued -> preprocessing -> running -> postprocessing -> completed
                                     ├-> retrying -> running
                                     └-> failed
```

## 建议任务字段

```text
job_id
input_path
input_sha256
engine
model_id
model_version
parameters_json
status
created_at
started_at
finished_at
output_dir
manifest_path
stdout_log
stderr_log
retry_count
error_message
```

## 缓存键

```text
SHA256(input_audio)
+ engine
+ model_id
+ model_version
+ parameters_json
+ preprocessing_version
```

缓存命中时直接引用已有输出，但仍要检查文件是否存在、采样率和 manifest 是否完整。

## 调度策略

1. 预处理任务先统一音频格式。
2. 按模型分组，避免 GPU 频繁切换时产生过多重复加载。
3. 每组只启动一个 GPU Worker。
4. 运行完成后执行输出完整性检查。
5. 所有候选完成后再执行融合。
6. 生成 manifest 和试听索引。

## 最小实现建议

- 队列：SQLite 表，不必一开始引入 Redis。
- Worker：Python `subprocess`，调用 `pymss`、`audio-separator`、`demucs` 或 `msst`。
- GPU 锁：单机文件锁或 Python `Semaphore(1)`。
- 运行方式：CLI 和 MCP 写入/查询 SQLite；独立 `worker` 进程取队列并执行。仅用 Python 进程内 Semaphore 不足以防止多个 Worker 进程并行，跨进程锁必须使用 OS 锁或项目内文件锁。
- UI：先用命令行；需要试听时再加 Gradio。
- 文件监控：后续可加 n8n 或 Python watchdog。
- Prefect：只有在需要复杂重试、批次和可视化状态时再加入。

## Agent / MCP 接口

Agent 可以使用项目 CLI 或 MCP；核心接口须保持一致，避免分别维护两份队列逻辑。MCP 服务只提供经过校验的业务工具，不暴露通用 shell 或任意 Python 执行能力。

首版建议工具：`doctor`、`list_models`、`list_workflows`、`submit_job`、`get_job`、`wait_job`、`list_jobs`、`cancel_job`、`retry_job` 和 `list_artifacts`。提交任务返回稳定的 `job_id`；状态响应包含进度、错误摘要和项目相对 manifest 路径。MCP 客户端断开后任务仍由 dispatcher 管理，不应重提或丢失。

MCP 服务端代码、依赖环境和启动器都位于项目目录。另附 MCP Host 配置样例；Host 配置本身通常由 Host 管理，实际注册步骤单独说明，未获用户明确要求不自动改动项目目录之外的配置。

## 失败处理

- 模型下载失败：记录 URL、模型版本和重试次数。
- CUDA OOM：降低 batch/chunk，清理显存后重试；并发保持 1。
- 输出长度不一致：进入对齐阶段，不直接融合。
- 模型格式不支持：切换对应 Worker，不修改原始模型文件。
- 运行中断：保留已有输出，manifest 标记为 partial，允许重试。

## 质量选择

无参考音频时，评分只能用于排序候选，不等于真实 SDR。可以记录：

- 重混残差能量。
- 高频镲片泄漏。
- 人声基频连续性。
- 齿音和混响尾巴伪影。
- 贝斯瞬态和高频泛音保留。
- 片段首尾的拼接噪声。

最终选择应由原曲重混和盲听确认。
