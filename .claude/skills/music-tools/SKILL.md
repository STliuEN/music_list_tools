---
name: music-tools
description: 使用本项目本地 MCP 做音轨分离、检查模型和后端、查询分轨任务，以及在用户明确要求“制作钢琴轨道”时配合 song_studio_hub 提取带踏板钢琴 MIDI；适用于 Claude、Codex 和 Antigravity。
---

使用 `music_tools` MCP；底层环境与路径由项目配置管理，不修改 Python、PATH 或模型安装。

- `music_list_models` 检查白名单模型和权重；`music_check_backend` 检查后端。
- `music_plan_separation` 接受 `audio_path`（服务项目 `input/` 下的相对路径）、可选 `model_id` 及可选 `name`（自定义歌名），生成只读计划。
- 按用户已授权的任务调用 `music_download_model` 或 `music_start_separation`。仅检查或规划请求不能推导为下载/推理授权。
- 保存返回的 `job_id`，用 `music_job_status` 查询；两个客户端可查询同一个任务。queued 表示等待底层锁，interrupted 表示执行进程丢失，不能自动重新提交。
- 新输出位于服务项目 `outputs/<歌名>/<YYYYMMDD-HHMM>_<模型名>/stems/<歌名>_<stem>.wav`（兼容旧 `runs/`）；从状态返回的 manifest 查找结果。不要覆盖历史输出或绕过 dispatcher 直接启动模型。
- **按需制作钢琴轨道（严格门禁）**：**仅当用户专门明确说出“制作钢琴轨道”时**，才允许基于分离出的 `<歌名>_piano.wav` 调用 `song_studio_hub` 的 `hub_make_piano_track`（或 `songctl make-piano`，底层走 WSL `.venv-amt` 的 `Transkun v2` CUDA）生成带真实力度与 CC64 延音踏板、对齐 `song_grid.json` 的免手弹钢琴 MIDI；常规分轨、扒歌或建工程时严禁自动启动。

客户端工作目录可以不同，但应连接同一个服务项目。无法发现 MCP 时查看项目 `docs/mcp.md`；不要临时更改运行环境或手写新的启动路径。
