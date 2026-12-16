# Claude / Codex 共用 MCP

统一服务名 `music_tools`，同一组 6 个工具，同一服务根目录。MCP 协议适配在 `app/mcp_server.py`，任务提交和持久状态在 `app/dispatcher.py`，分轨实现仍为 `app/separate.py`。旧 `scripts/codex_mcp.py` 保留兼容。

## 已部署机器

Windows Claude Code 和 Codex 均使用项目配置，经 `wsl.exe -d Ubuntu -- bash <服务根>/scripts/mcp_server.sh` 进入现有 WSL 环境。配置中的绝对路径由脚本生成，不依赖客户端当前目录，也不需每次启动修改。

打开 `\\wsl.localhost\Ubuntu\home\sternliu\music_tools` 项目。旧的 `E:\music_tools` 不存在。重载客户端 MCP/重新打开会话；Claude 首次要求信任项目 MCP 时确认，Codex 需信任该项目。项目配置不能替用户绕过客户端信任。两个客户端都应能看到 `music_tools` 的 6 个工具。

项目技能分别位于 `.agents/skills/music-tools` 与 `.claude/skills/music-tools`。内容保持一致。

## 一次性生成配置 / 项目移动

在 WSL 中执行（不安装或修改环境）：

```bash
python3 -B scripts/configure_mcp.py --host windows --distro Ubuntu
```

Linux 原生客户端改用 `--host linux`。同一配置目录面向一种 host；不同 host 使用不同项目配置目录。

另一个 worktree/工作目录要复用已部署服务时，从服务项目运行：

```bash
python3 -B scripts/configure_mcp.py --host windows --target /absolute/path/to/worktree
```

只更新目标目录的 `.mcp.json` 和 `.codex/config.toml`，保留其他 MCP 服务。不会复制、安装或链接环境。两端都指向主服务根，使用同一份 input/models/runs/state，而不是 worktree 的数据。项目搬迁后重跑生成器即可。已有独立 worktree 未自动改动。

## 任务与并发

`music_start_separation` / `music_download_model` 返回 job_id，任务持久记录在 `state/jobs/`，日志在 `logs/mcp/`。任何连接此服务根的客户端都可查询；关闭 MCP 不会终止后台任务。状态为 queued/running/completed/failed/interrupted。进程丢失时只报告 interrupted，不自动重试。

独立 worker 用项目 `state/dispatcher.lock` 串行执行下载和分轨；原分轨 GPU 锁保留。锁按服务根作用，两个客户端或 worktree 必须配置到同一服务根，才能共用锁。直接运行底层下载 CLI 不在此 MCP 调度约束内。

这是持久任务记录和跨进程互斥，不提供 FIFO、公平队列、自动恢复、取消或结果去重。进程异常被杀时可能留下子进程；先检查日志和 GPU 使用再手动重试。两客户端属于同一本机用户信任边界，不是多用户权限隔离。

## 验证

```bash
PYTHONDONTWRITEBYTECODE=1 envs/linux-x86_64/bin/python -m unittest discover -s tests -v
```

协议验证可从任意目录启动绝对路径 launcher，发送 initialize 和 tools/list；不需要下载模型或运行 GPU 推理。
