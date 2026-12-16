"""Client-neutral MCP adapter for the project-local music service."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# Running a file by path puts only scripts/ on sys.path. Add the repository
# root explicitly so the stdio command works both from Codex and from Bash.
_PROJECT_ROOT_FOR_IMPORT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT_FOR_IMPORT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT_FOR_IMPORT))

from app.separate import (
    DEFAULT_MODEL_ID,
    MODEL_SPECS,
    PROJECT_ROOT,
    SeparationError,
    _ensure_model_assets,
    build_audio_decode_command,
    build_pymss_command,
    check_backend,
    project_environment,
    resolve_audio_input,
    _probe_audio,
    _relative_command,
)
from scripts.bootstrap import DeploymentError, project_path, verify_deployment


SERVER_NAME = "music-tools"
SERVER_VERSION = "0.1.0"
MAX_MESSAGE_BYTES = 16 * 1024 * 1024
from app import dispatcher


def _tool_specs() -> list[dict[str, Any]]:
    model_ids = list(MODEL_SPECS)
    specs = [
        {
            "name": "music_list_models",
            "description": "列出项目允许的分轨模型、轨道和模型文件是否已下载。只读。",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "music_check_backend",
            "description": "检查项目内 Pymss、PyTorch 和 CUDA GPU。只读，不安装依赖。",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "music_plan_separation",
            "description": "检查项目 input/ 内媒体并生成分轨 dry-run 计划，不会创建任务目录或启动推理。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "audio_path": {"type": "string", "description": "项目 input/ 内的相对路径，例如 input/song.mp3。"},
                    "model_id": {"type": "string", "enum": model_ids, "default": DEFAULT_MODEL_ID},
                    "name": {"type": "string", "description": "可选自定义歌名，用于输出目录与分轨文件命名。"},
                },
                "required": ["audio_path"],
                "additionalProperties": False,
            },
        },
        {
            "name": "music_download_model",
            "description": "异步下载项目白名单内的模型到项目 models/；返回 job_id，之后用 music_job_status 查询。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "model_id": {"type": "string", "enum": model_ids},
                    "source": {"type": "string", "enum": ["modelscope", "huggingface", "hf-mirror"], "default": "modelscope"},
                },
                "required": ["model_id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "music_start_separation",
            "description": "异步启动 CUDA 分轨。只接受项目 input/ 内媒体、白名单模型和项目已下载权重；结果新建于 outputs/<歌名>/<时间>_<模型>/，不会覆盖旧结果。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "audio_path": {"type": "string", "description": "项目 input/ 内的相对路径，例如 input/song.mp4。"},
                    "model_id": {"type": "string", "enum": model_ids, "default": DEFAULT_MODEL_ID},
                    "name": {"type": "string", "description": "可选自定义歌名，用于输出目录与分轨文件命名。"},
                },
                "required": ["audio_path"],
                "additionalProperties": False,
            },
        },
        {
            "name": "music_job_status",
            "description": "查看本项目任一客户端提交的任务状态；支持跨 MCP 会话和重启查询。",
            "inputSchema": {
                "type": "object",
                "properties": {"job_id": {"type": "string"}},
                "required": ["job_id"],
                "additionalProperties": False,
            },
        },
    ]

    for spec in specs:
        readonly = spec["name"] not in {"music_download_model", "music_start_separation"}
        spec["annotations"] = {"readOnlyHint": readonly, "destructiveHint": False,
                               "idempotentHint": readonly,
                               "openWorldHint": spec["name"] == "music_download_model"}
    return specs


def _model_assets_exist(model_id: str) -> bool:
    root = PROJECT_ROOT.resolve()
    for relative in MODEL_SPECS[model_id]["model_files"]:
        path = project_path(root / "models" / relative, root)
        if not path.is_file():
            return False
    return True


def _list_models() -> dict[str, Any]:
    models = []
    for model_id, spec in MODEL_SPECS.items():
        models.append({
            "model_id": model_id,
            "description": spec["description"],
            "expected_stems": list(spec["expected_stems"]),
            "assets_ready": _model_assets_exist(model_id),
            "asset_paths": [f"models/{path}" for path in spec["model_files"]],
        })
    return {"project_root": str(PROJECT_ROOT), "models": models}


def _plan_separation(arguments: dict[str, Any]) -> dict[str, Any]:
    model_id = arguments.get("model_id", DEFAULT_MODEL_ID)
    if model_id not in MODEL_SPECS:
        raise SeparationError(f"模型不在当前允许列表中：{model_id}")
    audio = resolve_audio_input(arguments["audio_path"], PROJECT_ROOT)
    input_media = _probe_audio(audio, PROJECT_ROOT)
    ready = _model_assets_exist(model_id)
    song_name = arguments.get("name") or audio.stem
    run_dir = PROJECT_ROOT / "outputs" / song_name / f"<YYYYMMDD-HHMM>_{model_id}"
    decoded_audio = run_dir / "decoded_audio.wav"
    return {
        "input": audio.relative_to(PROJECT_ROOT).as_posix(),
        "input_media": input_media,
        "model_id": model_id,
        "expected_stems": MODEL_SPECS[model_id]["expected_stems"],
        "assets_ready": ready,
        "download_command": None if ready else f"pnpm run model:download -- {model_id}",
        "preprocess_command": _relative_command(
            build_audio_decode_command(audio, decoded_audio, PROJECT_ROOT), PROJECT_ROOT
        ),
        "inference_command": _relative_command(
            build_pymss_command(decoded_audio, run_dir / "stems", model_id, PROJECT_ROOT), PROJECT_ROOT
        ),
    }


def _tail(path: Path, limit: int = 4000) -> str:
    try:
        with path.open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            stream.seek(max(0, size - limit), os.SEEK_SET)
            return stream.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _start_job(kind: str, command: list[str], label: str) -> dict[str, Any]:
    return dispatcher.submit(PROJECT_ROOT, kind, command, label)


def _start_download(arguments: dict[str, Any]) -> dict[str, Any]:
    model_id = arguments["model_id"]
    if model_id not in MODEL_SPECS:
        raise SeparationError(f"模型不在当前允许列表中：{model_id}")
    source = arguments.get("source", "modelscope")
    if source not in {"modelscope", "huggingface", "hf-mirror"}:
        raise SeparationError(f"不支持的模型来源：{source}")
    verify_deployment(PROJECT_ROOT)
    command = [
        str(PROJECT_ROOT / "envs" / "linux-x86_64" / "bin" / "python"),
        "-m", "app.separate", "--download-model", model_id, "--source", source,
    ]
    return _start_job("model_download", command, model_id)


def _start_separation(arguments: dict[str, Any]) -> dict[str, Any]:
    model_id = arguments.get("model_id", DEFAULT_MODEL_ID)
    if model_id not in MODEL_SPECS:
        raise SeparationError(f"模型不在当前允许列表中：{model_id}")
    audio = resolve_audio_input(arguments["audio_path"], PROJECT_ROOT)
    _ensure_model_assets(model_id, PROJECT_ROOT)
    verify_deployment(PROJECT_ROOT)
    command = [
        str(PROJECT_ROOT / "envs" / "linux-x86_64" / "bin" / "python"),
        "-m", "app.separate", "--model", model_id,
    ]
    if arguments.get("name"):
        command.extend(["--name", str(arguments["name"])])
    command.append(audio.relative_to(PROJECT_ROOT).as_posix())
    return _start_job("separation", command, arguments.get("name") or audio.relative_to(PROJECT_ROOT).as_posix())


def _job_status(job_id: str) -> dict[str, Any]:
    job = dispatcher.status(PROJECT_ROOT, job_id)
    returncode = job["return_code"]
    status = job["status"]
    log_path = project_path(PROJECT_ROOT / job["log"], PROJECT_ROOT)
    log_text = _tail(log_path)
    result: dict[str, Any] = {
        "job_id": job_id,
        "kind": job["kind"],
        "label": job["label"],
        "status": status,
        "return_code": returncode,
        "elapsed_seconds": round(job.get("finished_at", time.time()) - job["started_at"], 1),
        "log": log_path.relative_to(PROJECT_ROOT).as_posix(),
        "log_tail": log_text,
    }
    if job["kind"] == "separation" and status in {"completed", "failed"}:
        marker = "任务清单："
        for line in reversed(log_text.splitlines()):
            if marker in line:
                manifest_path = line.split(marker, 1)[1].strip()
                if manifest_path.startswith(("outputs/", "runs/")) and ".." not in Path(manifest_path).parts:
                    safe_manifest = project_path(PROJECT_ROOT / manifest_path, PROJECT_ROOT)
                    if safe_manifest.is_file():
                        result["manifest"] = manifest_path
                        try:
                            manifest = json.loads(safe_manifest.read_text(encoding="utf-8"))
                            result["outputs"] = manifest.get("outputs", [])
                            result["separation_status"] = manifest.get("status")
                        except (OSError, json.JSONDecodeError):
                            pass
                break
    return result


def _call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "music_list_models":
        return _list_models()
    if name == "music_check_backend":
        try:
            verify_deployment(PROJECT_ROOT)
            return check_backend(PROJECT_ROOT)
        except (DeploymentError, OSError, SeparationError) as error:
            raise SeparationError(f"项目后端检查失败：{error}") from error
    if name == "music_plan_separation":
        return _plan_separation(arguments)
    if name == "music_download_model":
        return _start_download(arguments)
    if name == "music_start_separation":
        return _start_separation(arguments)
    if name == "music_job_status":
        return _job_status(arguments["job_id"])
    raise SeparationError(f"未知 MCP 工具：{name}")


def _send(message: dict[str, Any]) -> None:
    payload = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.write(payload + "\n")
    sys.stdout.flush()


def _handle(message: dict[str, Any]) -> None:
    method = message.get("method")
    request_id = message.get("id")
    if method == "notifications/initialized" or method == "notifications/cancelled":
        return
    if method == "initialize":
        params = message.get("params") or {}
        requested_version = params.get("protocolVersion")
        supported_versions = {"2024-11-05", "2025-03-26", "2025-06-18"}
        protocol_version = requested_version if requested_version in supported_versions else "2025-06-18"
        _send({
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": protocol_version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": "音乐分轨工具只处理项目 input/ 内媒体，只使用白名单模型，并把结果写入项目 outputs/<歌名>/（兼容读取旧 runs/）。",
            },
        })
        return
    if method == "ping":
        _send({"jsonrpc": "2.0", "id": request_id, "result": {}})
        return
    if method == "tools/list":
        _send({"jsonrpc": "2.0", "id": request_id, "result": {"tools": _tool_specs()}})
        return
    if method == "tools/call":
        params = message.get("params") or {}
        try:
            result = _call_tool(params.get("name", ""), params.get("arguments") or {})
            _send({
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}]},
            })
        except (KeyError, TypeError, ValueError, OSError, DeploymentError, SeparationError) as error:
            _send({
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {"isError": True, "content": [{"type": "text", "text": str(error)}]},
            })
        return
    if request_id is not None:
        _send({
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        })


def main() -> int:
    if Path(sys.executable).resolve() != (PROJECT_ROOT / "envs/linux-x86_64/bin/python").resolve():
        print("music-tools MCP must run with envs/linux-x86_64/bin/python", file=sys.stderr)
        return 2
    for raw in sys.stdin.buffer:
        if len(raw) > MAX_MESSAGE_BYTES:
            print("MCP request exceeds size limit", file=sys.stderr)
            return 2
        try:
            message = json.loads(raw.decode("utf-8"))
            if isinstance(message, dict):
                _handle(message)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            _send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(error)}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
