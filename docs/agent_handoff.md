# Agent 交接清单

## 给下一位 Agent 的首要信息

本项目不是从零开始寻找方案。调研已经完成，当前重点是验证和落地。不要重复做泛泛的商业分轨搜索，优先做本地安装、短样本测试和工作流验证。

## 已完成

- 明确目标曲风：日摇、术力口 / Vocaloid。
- 明确硬件：Windows + RTX 5070 Ti 16GB。
- 调研商业工具：Moises、Yoohe StemX、RipX、LALAL.AI。
- 调研本地引擎：UVR、audio-separator、MSST、Demucs、Pymss Studio、pymss、comfy-mss。
- 得出首选工作台：Pymss Studio CUDA。
- 得出混合调度方向：Pymss 原生 Worker + audio-separator Worker + Demucs/MSST Worker。
- 已将资料和规划写入本目录。

## 推荐执行顺序

详细路线和分阶段验收见 [development_plan.md](development_plan.md)。当前接手顺序：

1. 阶段 0：默认在 WSL/Linux x86_64 构建。项目内 Python、便携 FFmpeg、缓存和 Pymss CUDA 后端已部署；`pnpm run backend:check` 与 28 项项目测试通过，检查识别 RTX 5070 Ti。四轨模型 `HTDemucs4` 已预下载；人声/伴奏模型 `bs_roformer_voc_hyperacev2` 尚未下载。pnpm 管理项目命令。手动交互 shell 用 `pnpm start`，当前终端激活用 `source scripts/project_env.sh`。尚未在目标 Windows 原生环境执行部署。所有后续操作继续限定在当前项目根目录，不改系统 Python、全局 PATH 或用户目录。
2. 阶段 1：`input/hibana.mp4`（H.264 视频 + AAC 双声道音频，约 203 秒）已完成真实四轨分离验收；输出、manifest、日志和时长一致性均已核对。任务目录：`runs/20261028T130856Z-hibana-e2ccde4bb6-838bbc/`。之后再下载并验证人声模型。
3. 阶段 2：开发共用的 SQLite dispatcher、项目内缓存和跨进程 GPU 锁；CLI 作为最早的调试入口。
4. 阶段 3：按实际兼容性逐步接入 audio-separator、Demucs 和必要时的 MSST。
5. 阶段 4：通过 CLI 和 MCP 向同一个 dispatcher 提交任务，验证 Agent/MCP 入口无法绕过 GPU 锁。
6. 阶段 5–6：完成至少三首不同密度歌曲的评测，并补齐恢复、失败处理和交接资料。

MCP 服务端与启动示例保存在项目目录中。MCP Host 注册可能需要修改 Host 自身配置，须单独处理；项目实施期间所有文件改动限定在当前项目根目录内。

## 验收标准

- 能从输入目录批量读取音频。
- 能顺序调用至少三个本地模型。
- GPU 推理并发保持为 1，不发生显存溢出。
- 每个模型生成独立输出目录。
- 任务失败时保留日志并可重试。
- 相同输入、模型版本和参数不会重复推理。
- 输出 WAV 的采样率、声道数和长度一致。
- 能试听原始模型结果和融合结果。
- 结果目录包含 `manifest.json`，能追溯模型、参数、时间和输入哈希。

## 不要做的事情

- 不要把 Moises 等商业云端产品声称为本地模型。
- 不要把 Pymss 模型加载缓存误写成完整的结果缓存。
- 不要在 16GB 显存上默认并发跑多个大模型。
- 不要只保留融合音轨而删除各模型原始结果。
- 不要使用没有明确许可证的模型权重制作商业分发包。
- 不要让 Agent 或 MCP 直接启动模型进程；统一由 dispatcher 负责任务队列、缓存和 GPU 锁。
- 不要把模型、工具、Python 环境、运行缓存或日志安装/写入项目目录之外。
