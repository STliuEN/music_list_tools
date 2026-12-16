"""Safe project-local music separation CLI backed by Pymss."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import importlib.metadata
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from scripts.bootstrap import DeploymentError, project_path, verify_deployment


PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENV_ROOT = PROJECT_ROOT / "envs" / "linux-x86_64"
PROJECT_PYTHON = VENV_ROOT / "bin" / "python"
PYMSS_BINARY = VENV_ROOT / "bin" / "pymss"
MODEL_DIR = PROJECT_ROOT / "models"
GPU_LOCK_PATH = PROJECT_ROOT / "state" / "gpu.lock"
OUTPUT_AUDIO_SUFFIXES = {".aac", ".aiff", ".flac", ".m4a", ".mp3", ".ogg", ".opus", ".wav"}

MODEL_SPECS = {
    "BS-Roformer-SW": {
        "description": "效果优先六轨候选：vocals、drums、bass、other、guitar、piano；尚待实际试听对比",
        "expected_stems": ["vocals", "drums", "bass", "other", "guitar", "piano"],
        "model_files": [
            "music_stems/six_stem/BS-Roformer-SW.ckpt",
            "music_stems/six_stem/BS-Roformer-SW.yaml",
        ],
    },
    "HTDemucs4_6stems": {
        "description": "轻量六轨基线：vocals、drums、bass、other、guitar、piano",
        "expected_stems": ["vocals", "drums", "bass", "other", "guitar", "piano"],
        "model_files": [
            "music_stems/six_stem/HTDemucs4_6stems.th",
            "music_stems/six_stem/HTDemucs4_6stems.yaml",
        ],
    },
    "logic_bs_roformer": {
        "description": "六轨 RoFormer 对比候选：vocals、drums、bass、other、guitar、piano",
        "expected_stems": ["vocals", "drums", "bass", "other", "guitar", "piano"],
        "model_files": [
            "music_stems/six_stem/logic_bs_roformer.ckpt",
            "music_stems/six_stem/logic_bs_roformer.yaml",
        ],
    },
    "HTDemucs4": {
        "description": "四轨分离：vocals、drums、bass、other",
        "expected_stems": ["vocals", "drums", "bass", "other"],
        "model_files": [
            "music_stems/four_stem/HTDemucs4.th",
            "music_stems/four_stem/HTDemucs4.yaml",
        ],
    },
    "bs_roformer_voc_hyperacev2": {
        "description": "人声与伴奏分离",
        "expected_stems": ["vocals", "instrumental"],
        "model_files": [
            "vocal/vocal_extraction/bs_roformer_voc_hyperacev2.ckpt",
            "vocal/vocal_extraction/bs_roformer_voc_hyperacev2.yaml",
        ],
    },
}


class SeparationError(RuntimeError):
    """Raised for invalid inputs or a failed local inference run."""


DEFAULT_MODEL_ID = "BS-Roformer-SW"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_audio_input(raw_path: str | Path, project_root: Path = PROJECT_ROOT) -> Path:
    root = project_root.resolve()
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = root / candidate
    lexical_candidate = Path(os.path.abspath(candidate))
    try:
        lexical_candidate.relative_to(root)
    except ValueError as error:
        raise SeparationError(f"拒绝读取项目目录之外的音频：{lexical_candidate}；请先复制到 input/。") from error
    try:
        project_path(lexical_candidate, root)
    except DeploymentError as error:
        raise SeparationError(f"拒绝使用越界路径或符号链接：{lexical_candidate}") from error
    try:
        resolved = lexical_candidate.resolve(strict=True)
    except OSError as error:
        raise SeparationError(f"输入音频不存在或不可访问：{candidate}") from error

    try:
        relative = resolved.relative_to(root)
    except ValueError as error:
        raise SeparationError(f"拒绝读取项目目录之外的音频：{resolved}；请先复制到 input/。") from error
    if not relative.parts or relative.parts[0] != "input":
        raise SeparationError("音频必须位于项目 input/ 目录内；请先复制或移动文件到 input/。")
    if not resolved.is_file():
        raise SeparationError(f"输入路径不是普通文件：{resolved}")
    return project_path(resolved, root)


def _safe_stem(stem: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]+', "_", stem)
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned).strip("._-")
    cleaned = cleaned[:48].strip("._-")
    if not cleaned or cleaned in {".", ".."}:
        return "audio"
    return cleaned


def make_run_id(audio_path: Path, input_sha256: str) -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{timestamp}-{_safe_stem(audio_path.stem)}-{input_sha256[:10]}-{uuid.uuid4().hex[:6]}"


def reserve_output_dir(
    song_name: str,
    model_id: str,
    project_root: Path = PROJECT_ROOT,
) -> tuple[str, Path]:
    root = project_root.resolve()
    safe_song = _safe_stem(song_name)
    safe_model = _safe_stem(model_id)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    song_parent = project_path(root / "outputs" / safe_song, root)
    base_name = f"{stamp}_{safe_model}"
    candidate = project_path(song_parent / base_name, root)
    index = 2
    while candidate.exists():
        candidate = project_path(song_parent / f"{base_name}_{index:02d}", root)
        index += 1
    run_id = f"{safe_song}/{candidate.name}"
    return run_id, candidate


def _flatten_and_rename_stems(stems_dir: Path, song_name: str, project_root: Path) -> None:
    root = project_root.resolve()
    safe_song = _safe_stem(song_name)
    candidates = [
        project_path(p, root)
        for p in sorted(stems_dir.rglob("*"))
        if p.is_file() and p.suffix.lower() in OUTPUT_AUDIO_SUFFIXES
    ]
    planned: list[tuple[Path, Path]] = []
    seen_targets: set[Path] = set()
    for src in candidates:
        stem_label = src.stem.rsplit("_", maxsplit=1)[-1]
        target = project_path(stems_dir / f"{safe_song}_{stem_label}{src.suffix.lower()}", root)
        if target in seen_targets:
            raise SeparationError(f"分轨重命名冲突：{target.name}")
        seen_targets.add(target)
        planned.append((src, target))
    for src, target in planned:
        if src != target:
            src.replace(target)
    for sub in sorted((p for p in stems_dir.rglob("*") if p.is_dir()), reverse=True):
        try:
            sub.rmdir()
        except OSError:
            pass


def build_pymss_command(
    audio_path: Path,
    output_dir: Path,
    model_id: str,
    project_root: Path = PROJECT_ROOT,
) -> list[str]:
    if model_id not in MODEL_SPECS:
        raise SeparationError(f"模型不在当前允许列表中：{model_id}")
    root = project_root.resolve()
    return [
        str(project_path(root / "envs" / "linux-x86_64" / "bin" / "pymss", root)),
        "infer",
        model_id,
        "--model-dir",
        str(project_path(root / "models", root)),
        "-i",
        str(project_path(audio_path, root)),
        "-o",
        str(project_path(output_dir, root)),
        "--save-as-folder",
        "--device",
        "cuda",
        "--format",
        "wav",
    ]


def build_audio_decode_command(
    input_path: Path,
    output_path: Path,
    project_root: Path = PROJECT_ROOT,
) -> list[str]:
    root = project_root.resolve()
    ffmpeg = project_path(root / "tooling" / "ffmpeg" / "linux-x86_64" / "bin" / "ffmpeg", root)
    return [
        str(ffmpeg),
        "-nostdin",
        "-hide_banner",
        "-v",
        "error",
        "-i",
        str(project_path(input_path, root)),
        "-map",
        "0:a:0",
        "-vn",
        "-sn",
        "-dn",
        "-c:a",
        "pcm_f32le",
        "-f",
        "wav",
        "-n",
        str(project_path(output_path, root)),
    ]


def project_environment(project_root: Path = PROJECT_ROOT) -> dict[str, str]:
    root = project_root.resolve()
    mapping = {
        "TMPDIR": "cache/tmp",
        "TEMP": "cache/tmp",
        "TMP": "cache/tmp",
        "PIP_CACHE_DIR": "cache/pip",
        "HF_HOME": "cache/huggingface",
        "HUGGINGFACE_HUB_CACHE": "cache/huggingface/hub",
        "MODELSCOPE_CACHE": "cache/modelscope",
        "TORCH_HOME": "cache/torch",
        "TORCHINDUCTOR_CACHE_DIR": "cache/torch-inductor",
        "TORCH_EXTENSIONS_DIR": "cache/torch-extensions",
        "TRITON_CACHE_DIR": "cache/triton",
        "CUDA_CACHE_PATH": "cache/cuda",
        "XDG_CACHE_HOME": "cache/xdg",
        "XDG_CONFIG_HOME": "cache/xdg/config",
        "XDG_DATA_HOME": "cache/xdg/data",
        "XDG_STATE_HOME": "cache/xdg/state",
        "PYTHONPYCACHEPREFIX": "cache/pycache",
    }
    env = os.environ.copy()
    for name, relative in mapping.items():
        cache_path = project_path(root / relative, root)
        cache_path.mkdir(parents=True, exist_ok=True)
        project_path(cache_path, root)
        env[name] = str(cache_path)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONNOUSERSITE"] = "1"

    ffmpeg_dir = project_path(root / "tooling" / "ffmpeg" / "linux-x86_64" / "bin", root)
    env["FFMPEG_BINARY"] = str(ffmpeg_dir / "ffmpeg")
    env["FFPROBE_BINARY"] = str(ffmpeg_dir / "ffprobe")
    project_bins = (str(root / "envs" / "linux-x86_64" / "bin"), str(ffmpeg_dir))
    env["PATH"] = os.pathsep.join((*project_bins, env.get("PATH", "")))
    env["PYMSS_USER_MODELS"] = str(project_path(root / "models" / "user_models.json", root))
    plugin_dir = project_path(root / "state" / "pymss-plugins", root)
    plugin_dir.mkdir(parents=True, exist_ok=True)
    project_path(plugin_dir, root)
    env["PYMSS_PLUGINS_DIR"] = str(plugin_dir)

    library_dirs = (
        root / "tooling" / "ffmpeg" / "linux-x86_64" / "lib",
        root / "tooling" / "ffmpeg" / "linux-x86_64" / "lib64",
    )
    local_libraries = [str(project_path(path, root)) for path in library_dirs if path.is_dir()]
    previous = env.get("LD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = os.pathsep.join(local_libraries + ([previous] if previous else []))
    return env


def check_backend(project_root: Path = PROJECT_ROOT) -> dict[str, Any]:
    root = project_root.resolve()
    expected_python = project_path(root / "envs" / "linux-x86_64" / "bin" / "python", root)
    current_python = Path(sys.executable).resolve()
    if current_python != expected_python.resolve():
        raise SeparationError(
            f"必须使用项目 Python：{expected_python}；当前解释器是 {current_python}。"
        )
    pymss_binary = project_path(root / "envs" / "linux-x86_64" / "bin" / "pymss", root)
    if not pymss_binary.is_file():
        raise SeparationError("Pymss 尚未安装；请先执行 `pnpm run backend:install`。")
    try:
        pymss_version = importlib.metadata.version("pymss")
        import torch
    except (importlib.metadata.PackageNotFoundError, ImportError) as error:
        raise SeparationError("Pymss/PyTorch 尚未完整安装；请先执行 `pnpm run backend:install`。") from error

    if pymss_version != "2.1.12":
        raise SeparationError(f"要求 pymss==2.1.12，当前安装的是 {pymss_version}。")
    if not torch.__version__.startswith("2.9.1") or torch.version.cuda != "12.8":
        raise SeparationError(
            f"要求 PyTorch 2.9.1 CUDA 12.8，当前为 torch {torch.__version__} / CUDA {torch.version.cuda}。"
        )
    if not torch.cuda.is_available():
        raise SeparationError("当前项目 PyTorch 未检测到可用 CUDA GPU；请检查 WSL NVIDIA 驱动映射。")

    device_index = torch.cuda.current_device()
    properties = torch.cuda.get_device_properties(device_index)
    return {
        "pymss_version": pymss_version,
        "torch_version": torch.__version__,
        "torch_cuda_version": torch.version.cuda,
        "device_index": device_index,
        "gpu_name": properties.name,
        "gpu_capability": f"{properties.major}.{properties.minor}",
        "gpu_memory_bytes": properties.total_memory,
    }


def download_model(model_id: str, project_root: Path = PROJECT_ROOT, source: str = "modelscope") -> Path:
    root = project_root.resolve()
    if model_id not in MODEL_SPECS:
        raise SeparationError(f"模型不在当前允许列表中：{model_id}")
    _ensure_project_deployment(root)
    if Path(sys.executable).resolve() != project_path(root / "envs" / "linux-x86_64" / "bin" / "python", root).resolve():
        raise SeparationError("模型下载必须使用项目 Python；请通过 pnpm run model:download 运行。")
    pymss_binary = project_path(root / "envs" / "linux-x86_64" / "bin" / "pymss", root)
    if not pymss_binary.is_file():
        raise SeparationError("Pymss 尚未安装；请先执行 `pnpm run backend:install`。")
    try:
        version = importlib.metadata.version("pymss")
    except importlib.metadata.PackageNotFoundError as error:
        raise SeparationError("Pymss 尚未安装；请先执行 `pnpm run backend:install`。") from error
    if version != "2.1.12":
        raise SeparationError(f"要求 pymss==2.1.12，当前安装的是 {version}。")
    if source not in {"modelscope", "huggingface", "hf-mirror"}:
        raise SeparationError(f"不支持的模型来源：{source}")

    model_dir = project_path(root / "models", root)
    log_dir = project_path(root / "logs" / "model-download", root)
    log_dir.mkdir(parents=True, exist_ok=True)
    project_path(log_dir, root)
    log_path = project_path(
        log_dir / f"{_safe_stem(model_id)}-{uuid.uuid4().hex[:10]}.log",
        root,
    )
    command = [str(pymss_binary), "download", model_id, "--model-dir", str(model_dir), "--source", source]
    print(f"下载 Pymss 模型 {model_id}；缓存目录：{model_dir.relative_to(root)}", flush=True)
    result = _run_process(command, project_environment(root), log_path, root)
    if result != 0:
        raise SeparationError(f"Pymss 模型下载退出码为 {result}；日志：{log_path.relative_to(root)}。")

    assets = []
    for relative in MODEL_SPECS[model_id]["model_files"]:
        path = project_path(model_dir / relative, root)
        if not path.is_file():
            raise SeparationError(f"模型下载完成但缺少文件 {path.relative_to(root)}；日志：{log_path.relative_to(root)}。")
        assets.append({
            "path": path.relative_to(root).as_posix(),
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        })
    print(json.dumps({"model": model_id, "assets": assets, "log": log_path.relative_to(root).as_posix()}, ensure_ascii=False, indent=2))
    return log_path


def _ensure_model_assets(model_id: str, project_root: Path = PROJECT_ROOT) -> None:
    root = project_root.resolve()
    missing = [
        (root / "models" / relative).relative_to(root).as_posix()
        for relative in MODEL_SPECS[model_id]["model_files"]
        if not project_path(root / "models" / relative, root).is_file()
    ]
    if missing:
        files = ", ".join(missing)
        raise SeparationError(
            f"模型 {model_id} 尚未完整下载（缺少：{files}）；请先运行 `pnpm run model:download -- {model_id}`。"
        )


def _write_manifest(run_dir: Path, manifest: dict[str, Any], project_root: Path) -> None:
    root = project_root.resolve()
    safe_run_dir = project_path(run_dir, root)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=safe_run_dir,
            prefix=".manifest-",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(manifest, temporary, ensure_ascii=False, indent=2)
            temporary.write("\n")
        project_path(temporary_path, root)
        os.replace(temporary_path, safe_run_dir / "manifest.json")
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


@contextmanager
def gpu_lock(project_root: Path = PROJECT_ROOT) -> Iterator[None]:
    root = project_root.resolve()
    lock_path = project_path(root / "state" / "gpu.lock", root)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    project_path(lock_path, root)
    if lock_path.is_symlink():
        raise SeparationError(f"拒绝使用符号链接 GPU 锁文件：{lock_path}")
    with lock_path.open("a+") as lock_file:
        print("等待项目 GPU 锁（GPU 推理并发限制为 1）…", flush=True)
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _probe_audio(path: Path, project_root: Path = PROJECT_ROOT) -> dict[str, Any]:
    root = project_root.resolve()
    path = project_path(path, root)
    ffprobe = project_path(root / "tooling" / "ffmpeg" / "linux-x86_64" / "bin" / "ffprobe", root)
    command = [
        str(ffprobe),
        "-v",
        "error",
        "-show_entries",
        "stream=codec_type,codec_name,codec_long_name,sample_rate,channels,channel_layout,duration,duration_ts,time_base:format=format_name,duration",
        "-of",
        "json",
        str(path),
    ]
    result = subprocess.run(
        command,
        cwd=root,
        env=project_environment(root),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode != 0:
        raise SeparationError(f"ffprobe 无法读取音频 {path.relative_to(root)}：{result.stderr.strip()}")
    try:
        report = json.loads(result.stdout)
        streams = report.get("streams", [])
        audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
        if not audio_streams:
            raise SeparationError(f"输入文件没有可读取的音频流：{path.relative_to(root)}")
        stream = audio_streams[0]
        duration = stream.get("duration", report.get("format", {}).get("duration"))
        if duration is None:
            duration = float(stream["duration_ts"]) * _parse_time_base(stream["time_base"])
        return {
            "codec_name": stream.get("codec_name"),
            "codec_long_name": stream.get("codec_long_name"),
            "container_format": report.get("format", {}).get("format_name"),
            "sample_rate": int(stream["sample_rate"]),
            "channels": int(stream["channels"]),
            "channel_layout": stream.get("channel_layout"),
            "has_video": any(stream.get("codec_type") == "video" for stream in streams),
            "duration_seconds": round(float(duration), 6),
        }
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise SeparationError(f"ffprobe 返回的音频信息不完整：{path.relative_to(root)}") from error


def _parse_time_base(value: str) -> float:
    numerator, denominator = value.split("/", maxsplit=1)
    if int(denominator) == 0:
        raise ValueError("invalid time base")
    return int(numerator) / int(denominator)


def _output_files(stems_dir: Path, project_root: Path) -> list[dict[str, Any]]:
    root = project_root.resolve()
    results: list[dict[str, Any]] = []
    for candidate in sorted(stems_dir.rglob("*")):
        candidate = project_path(candidate, root)
        if not candidate.is_file() or candidate.suffix.lower() not in OUTPUT_AUDIO_SUFFIXES:
            continue
        results.append(
            {
                "path": candidate.relative_to(root).as_posix(),
                "bytes": candidate.stat().st_size,
                "sha256": sha256_file(candidate),
            }
        )
        try:
            results[-1].update(_probe_audio(candidate, root))
        except SeparationError as error:
            results[-1]["probe_error"] = str(error)
    return results


def _validate_stem_alignment(input_info: dict[str, Any], outputs: list[dict[str, Any]]) -> None:
    if not outputs:
        raise SeparationError("没有检测到音频 stem 输出。")
    reference = outputs[0]
    for output in outputs:
        if "probe_error" in output:
            raise SeparationError(f"无法检查模型输出音频属性：{output['path']}：{output['probe_error']}")
        if output["sample_rate"] != reference["sample_rate"] or output["channels"] != reference["channels"]:
            raise SeparationError("模型输出的 stems 采样率或声道数不一致。")
        if abs(output["duration_seconds"] - reference["duration_seconds"]) > 0.03:
            raise SeparationError("模型输出的 stems 时长不一致，无法保证同步。")
    if abs(reference["duration_seconds"] - input_info["duration_seconds"]) > 0.1:
        raise SeparationError("模型输出时长与输入音频相差超过 100 ms。")


def _validate_stem_names(expected_stems: list[str], outputs: list[dict[str, Any]]) -> None:
    actual = set()
    for output in outputs:
        filename = Path(output["path"]).stem.casefold()
        actual.add(filename.rsplit("_", maxsplit=1)[-1])
    expected = {stem.casefold() for stem in expected_stems}
    if actual != expected:
        missing = sorted(expected - actual)
        unexpected = sorted(actual - expected)
        raise SeparationError(
            f"模型输出轨道名称与声明不符；缺少：{missing or '无'}；额外：{unexpected or '无'}。"
        )


def _run_process(command: list[str], env: dict[str, str], log_path: Path, root: Path) -> int:
    safe_log_path = project_path(log_path, root)
    with safe_log_path.open("x", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            command,
            cwd=root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            bufsize=1,
            start_new_session=True,
        )
        assert process.stdout is not None
        try:
            for line in process.stdout:
                log_file.write(line)
                log_file.flush()
                sys.stdout.write(line)
                sys.stdout.flush()
            return process.wait()
        except KeyboardInterrupt:
            print("收到中断，正在请求 Pymss 停止并保留当前产物…", file=sys.stderr, flush=True)
            try:
                os.killpg(process.pid, signal.SIGINT)
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait()
            raise


def _decode_input_audio(
    input_path: Path,
    output_path: Path,
    log_path: Path,
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    root = project_root.resolve()
    safe_output = project_path(output_path, root)
    command = build_audio_decode_command(input_path, safe_output, root)
    exit_code = _run_process(command, project_environment(root), log_path, root)
    if exit_code != 0:
        raise SeparationError(
            f"FFmpeg 音轨抽取退出码为 {exit_code}；详细信息见 {log_path.relative_to(root)}。"
        )
    if not safe_output.is_file() or safe_output.stat().st_size <= 44:
        raise SeparationError(f"FFmpeg 未生成有效 WAV 音轨；日志：{log_path.relative_to(root)}。")
    return {
        "bytes": safe_output.stat().st_size,
        "sha256": sha256_file(safe_output),
        "media": _probe_audio(safe_output, root),
    }


def _relative_command(command: list[str], root: Path) -> list[str]:
    result = []
    for value in command:
        try:
            result.append(Path(value).relative_to(root).as_posix())
        except ValueError:
            result.append(value)
    return result


def _manifest_base(
    run_id: str,
    audio_path: Path,
    audio_sha256: str,
    input_media: dict[str, Any],
    model_id: str,
    run_dir: Path,
    decoded_audio_path: Path,
    decode_command: list[str],
    command: list[str],
    project_root: Path,
) -> dict[str, Any]:
    root = project_root.resolve()
    return {
        "schema_version": 1,
        "job_id": run_id,
        "status": "queued",
        "created_at_utc": _utc_now(),
        "started_at_utc": None,
        "finished_at_utc": None,
        "engine": "pymss",
        "model_id": model_id,
        "expected_stems": MODEL_SPECS[model_id]["expected_stems"],
        "device": "cuda",
        "input": {
            "path": audio_path.relative_to(root).as_posix(),
            "bytes": audio_path.stat().st_size,
            "sha256": audio_sha256,
            "media": input_media,
        },
        "decoded_audio": {
            "path": decoded_audio_path.relative_to(root).as_posix(),
            "bytes": None,
            "sha256": None,
            "media": None,
        },
        "output_dir": run_dir.relative_to(root).as_posix(),
        "preprocess_command": _relative_command(decode_command, root),
        "command": _relative_command(command, root),
        "backend": None,
        "outputs": [],
        "preprocess_log": (run_dir / "ffmpeg.log").relative_to(root).as_posix(),
        "log": (run_dir / "pymss.log").relative_to(root).as_posix(),
        "error": None,
    }


def _ensure_project_deployment(root: Path) -> None:
    try:
        verify_deployment(root)
    except (DeploymentError, OSError) as error:
        raise SeparationError(f"项目 Python/FFmpeg 环境未通过核验：{error}") from error


def execute_separation(
    audio_path: Path,
    model_id: str = DEFAULT_MODEL_ID,
    project_root: Path = PROJECT_ROOT,
    dry_run: bool = False,
    name: str | None = None,
) -> tuple[int, Path | None]:
    root = project_root.resolve()
    audio_path = resolve_audio_input(audio_path, root)
    if model_id not in MODEL_SPECS:
        raise SeparationError(f"模型不在当前允许列表中：{model_id}")

    audio_sha256 = sha256_file(audio_path)
    song_name = _safe_stem(name) if name else _safe_stem(audio_path.stem)
    run_id, run_dir = reserve_output_dir(song_name, model_id, root)
    stems_dir = project_path(run_dir / "stems", root)
    decoded_audio_path = project_path(run_dir / "decoded_audio.wav", root)
    decode_command = build_audio_decode_command(audio_path, decoded_audio_path, root)
    command = build_pymss_command(decoded_audio_path, stems_dir, model_id, root)

    if dry_run:
        print(json.dumps({
            "input": audio_path.relative_to(root).as_posix(),
            "song_name": song_name,
            "model": model_id,
            "expected_stems": MODEL_SPECS[model_id]["expected_stems"],
            "run_dir": run_dir.relative_to(root).as_posix(),
            "preprocess_command": _relative_command(decode_command, root),
            "command": _relative_command(command, root),
        }, ensure_ascii=False, indent=2))
        return 0, None

    _ensure_project_deployment(root)
    _ensure_model_assets(model_id, root)
    input_media = _probe_audio(audio_path, root)
    project_path(run_dir.parent, root)
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    project_path(run_dir.parent, root)
    run_dir.mkdir()
    project_path(run_dir, root)
    stems_dir.mkdir()
    project_path(stems_dir, root)
    log_path = run_dir / "pymss.log"
    preprocess_log_path = run_dir / "ffmpeg.log"
    manifest = _manifest_base(
        run_id,
        audio_path,
        audio_sha256,
        input_media,
        model_id,
        run_dir,
        decoded_audio_path,
        decode_command,
        command,
        root,
    )
    manifest_path = run_dir / "manifest.json"
    _write_manifest(run_dir, manifest, root)

    try:
        manifest["status"] = "preprocessing"
        manifest["started_at_utc"] = _utc_now()
        _write_manifest(run_dir, manifest, root)
        manifest["decoded_audio"].update(
            _decode_input_audio(audio_path, decoded_audio_path, preprocess_log_path, root)
        )
        _write_manifest(run_dir, manifest, root)

        with gpu_lock(root):
            manifest["status"] = "running"
            manifest["backend"] = check_backend(root)
            _write_manifest(run_dir, manifest, root)
            process_exit = _run_process(command, project_environment(root), log_path, root)

        if sha256_file(audio_path) != audio_sha256:
            raise SeparationError("推理期间输入文件发生变化，已将任务标记失败并保留产物。")
        if sha256_file(decoded_audio_path) != manifest["decoded_audio"]["sha256"]:
            raise SeparationError("推理期间项目内解码音频发生变化，已将任务标记失败并保留产物。")
        if process_exit != 0:
            manifest["outputs"] = _output_files(stems_dir, root)
            raise SeparationError(f"Pymss 退出码为 {process_exit}；详细信息见 {log_path.relative_to(root)}。")
        _flatten_and_rename_stems(stems_dir, song_name, root)
        manifest["outputs"] = _output_files(stems_dir, root)
        if len(manifest["outputs"]) != len(MODEL_SPECS[model_id]["expected_stems"]):
            raise SeparationError(
                f"Pymss 应生成 {len(MODEL_SPECS[model_id]['expected_stems'])} 个 stems，实际检测到 "
                f"{len(manifest['outputs'])} 个；详情见 {log_path.relative_to(root)}。"
            )
        _validate_stem_names(MODEL_SPECS[model_id]["expected_stems"], manifest["outputs"])
        _validate_stem_alignment(manifest["decoded_audio"]["media"], manifest["outputs"])

        manifest["status"] = "completed"
        manifest["finished_at_utc"] = _utc_now()
        _write_manifest(run_dir, manifest, root)
        print(f"分轨完成，结果目录：{run_dir.relative_to(root)}")
        print(f"任务清单：{manifest_path.relative_to(root)}")
        return 0, run_dir
    except KeyboardInterrupt:
        manifest["status"] = "interrupted"
        manifest["finished_at_utc"] = _utc_now()
        manifest["error"] = "用户中断；已保留已有日志和产物。"
        manifest["outputs"] = _output_files(stems_dir, root)
        _write_manifest(run_dir, manifest, root)
        return 130, run_dir
    except Exception as error:
        manifest["status"] = "failed"
        manifest["finished_at_utc"] = _utc_now()
        manifest["error"] = str(error)
        manifest["outputs"] = _output_files(stems_dir, root)
        _write_manifest(run_dir, manifest, root)
        raise


def _print_models() -> None:
    for model_id, spec in MODEL_SPECS.items():
        print(f"{model_id}: {spec['description']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="在项目 input/ 中使用本地 Pymss CUDA 模型执行音轨分离。"
    )
    parser.add_argument("audio", nargs="?", help="项目 input/ 内的音频文件或带音轨的视频文件")
    parser.add_argument("--model", choices=tuple(MODEL_SPECS), default=DEFAULT_MODEL_ID)
    parser.add_argument("--name", help="可选自定义歌名（用于输出目录与分轨文件命名，支持中/日/英文）")
    parser.add_argument("--download-model", choices=tuple(MODEL_SPECS), help="预先下载一个允许的模型到项目 models/，不运行推理")
    parser.add_argument("--source", choices=("modelscope", "huggingface", "hf-mirror"), default="modelscope")
    parser.add_argument("--check-backend", action="store_true", help="检查固定版本的 Pymss、PyTorch 和 CUDA GPU")
    parser.add_argument("--dry-run", action="store_true", help="只显示将执行的模型命令，不下载模型或启动推理")
    parser.add_argument("--list-models", action="store_true", help="列出已开放的模型 ID")
    args = parser.parse_args(argv)

    if args.list_models:
        _print_models()
        return 0
    if args.check_backend:
        try:
            _ensure_project_deployment(PROJECT_ROOT)
            print(json.dumps(check_backend(), ensure_ascii=False, indent=2))
            return 0
        except (SeparationError, DeploymentError, OSError) as error:
            print(f"后端检查失败：{error}", file=sys.stderr)
            return 1
    if args.download_model:
        if args.audio:
            parser.error("--download-model 只下载权重，不要同时指定音频")
        try:
            download_model(args.download_model, source=args.source)
            return 0
        except (SeparationError, DeploymentError, OSError) as error:
            print(f"模型下载失败：{error}", file=sys.stderr)
            return 1
    if not args.audio:
        parser.error("需要指定 input/ 目录内含音轨的媒体文件；例如：pnpm run separate -- input/short.wav 或 input/video.mp4")

    try:
        status, _ = execute_separation(args.audio, args.model, dry_run=args.dry_run, name=args.name)
        return status
    except (SeparationError, DeploymentError, OSError) as error:
        print(f"分轨失败：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
