"""Read-only diagnostics for the music_tools project."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROJECT_DIRS = ("input", "models", "cache", "runs", "outputs", "logs", "state")
def is_within_project(path: Path, project_root: Path = PROJECT_ROOT) -> bool:
    """Return whether a path resolves inside the project root."""
    root = project_root.resolve()
    candidate = path.resolve()
    return candidate == root or root in candidate.parents


def _command_output(
    command: list[str],
    timeout: int = 8,
    env: dict[str, str] | None = None,
) -> str | None:
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    output = (completed.stdout or completed.stderr).strip()
    return output or None


def _project_tool(name: str, project_root: Path) -> str | None:
    """Find one bundled FFmpeg binary before falling back to the process PATH."""
    system = platform.system()
    if system not in {"Windows", "Linux"}:
        return None
    target = "windows-x86_64" if system == "Windows" else "linux-x86_64"
    tool_root = project_root / "tooling" / "ffmpeg" / target
    if not tool_root.is_dir() or not is_within_project(tool_root, project_root):
        return None
    binary_name = f"{name}.exe" if system == "Windows" else name
    matches = sorted(
        path.resolve()
        for path in tool_root.rglob(binary_name)
        if path.is_file() and is_within_project(path, project_root)
    )
    if len(matches) == 1:
        return str(matches[0])
    return None


def _tool_status(
    name: str,
    arguments: list[str],
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    project_executable = _project_tool(name, project_root)
    executable = project_executable or shutil.which(name)
    if executable is None:
        return {"available": False, "path": None, "version": None, "project_local": False}
    env = None
    if project_executable is not None and platform.system() == "Linux":
        target = "windows-x86_64" if platform.system() == "Windows" else "linux-x86_64"
        local_tool_root = project_root / "tooling" / "ffmpeg" / target
        library_dirs = [local_tool_root / "lib", local_tool_root / "lib64"]
        env = os.environ.copy()
        local_dirs = [str(path) for path in library_dirs if path.is_dir()]
        existing_dirs = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = ":".join(local_dirs + ([existing_dirs] if existing_dirs else []))
    output = _command_output([executable, *arguments], env=env)
    return {
        "available": True,
        "path": executable,
        "version": output.splitlines()[0] if output else None,
        "project_local": project_executable is not None,
    }


def _gpu_status() -> dict[str, Any]:
    executable = shutil.which("nvidia-smi")
    if executable is None:
        return {"available": False, "path": None, "devices": []}
    output = _command_output(
        [
            executable,
            "--query-gpu=name,memory.total,driver_version",
            "--format=csv,noheader",
        ]
    )
    devices = [line.strip() for line in (output or "").splitlines() if line.strip()]
    return {"available": bool(devices), "path": executable, "devices": devices}


def _input_file_count(directory: Path, project_root: Path) -> int:
    if not directory.is_dir() or not is_within_project(directory, project_root):
        return 0
    return sum(
        1
        for path in directory.rglob("*")
        if is_within_project(path, project_root)
        and path.is_file()
        and path.name != ".gitkeep"
        and not path.name.endswith(":Zone.Identifier")
    )


def collect_report(project_root: Path = PROJECT_ROOT) -> dict[str, Any]:
    root = project_root.resolve()
    project_dirs = {}
    for name in PROJECT_DIRS:
        path = root / name
        project_dirs[name] = {
            "exists": path.is_dir(),
            "path": str(path),
            "within_project": is_within_project(path, root),
        }

    try:
        disk = shutil.disk_usage(root)
        disk_status = {"total_bytes": disk.total, "free_bytes": disk.free}
    except OSError as error:
        disk_status = {"error": str(error)}

    input_dir = root / "input"
    input_file_count = _input_file_count(input_dir, root)
    return {
        "project_root": str(root),
        "platform": platform.platform(),
        "python": {
            "version": platform.python_version(),
            "executable": sys.executable,
        },
        "tools": {
            "ffmpeg": _tool_status("ffmpeg", ["-version"], root),
            "ffprobe": _tool_status("ffprobe", ["-version"], root),
        },
        "gpu": _gpu_status(),
        "project_directories": project_dirs,
        "input_audio_files": input_file_count,
        "input_media_files": input_file_count,
        "disk": disk_status,
        "read_only": True,
    }


def _human_report(report: dict[str, Any]) -> str:
    python = report["python"]
    tools = report["tools"]
    gpu = report["gpu"]
    disk = report["disk"]
    lines = [
        "music_tools doctor (read-only)",
        f"Project root: {report['project_root']}",
        f"Platform: {report['platform']}",
        f"Python: {python['version']} ({python['executable']})",
    ]
    for name in ("ffmpeg", "ffprobe"):
        item = tools[name]
        state = item["version"] if item["available"] else "not found"
        if item["available"] and not item["project_local"]:
            state += " (outside project)"
        lines.append(f"{name}: {state}")
    if gpu["available"]:
        lines.extend([f"NVIDIA GPU: {device}" for device in gpu["devices"]])
    else:
        lines.append("NVIDIA GPU: not detected via nvidia-smi")
    input_files = report.get("input_media_files", report["input_audio_files"])
    lines.append(f"Input files (excluding repository and download metadata): {input_files}")
    if "free_bytes" in disk:
        lines.append(f"Free disk space: {disk['free_bytes'] / (1024 ** 3):.1f} GiB")
    else:
        lines.append(f"Disk space: unavailable ({disk['error']})")
    missing = [name for name, item in report["project_directories"].items() if not item["exists"]]
    escaped = [name for name, item in report["project_directories"].items() if not item["within_project"]]
    lines.append(f"Project directories: {len(PROJECT_DIRS) - len(missing)}/{len(PROJECT_DIRS)} present")
    if missing:
        lines.append(f"Missing directories: {', '.join(missing)}")
    if escaped:
        lines.append(f"Boundary violations: {', '.join(escaped)}")
    missing_requirements = [
        name
        for name, item in report["tools"].items()
        if not item["available"] or not item["version"] or not item["project_local"]
    ]
    if not report["gpu"]["available"]:
        missing_requirements.append("NVIDIA GPU")
    lines.append(
        "Stage 0 prerequisites: "
        + ("available" if not missing_requirements else f"missing {', '.join(missing_requirements)}")
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only project environment diagnostics")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args()

    report = collect_report()
    print(json.dumps(report, indent=2) if args.json else _human_report(report))
    safe_paths = all(item["within_project"] for item in report["project_directories"].values())
    required_tools = all(
        item["available"] and item["version"] and item["project_local"]
        for item in report["tools"].values()
    )
    return 0 if safe_paths and required_tools and report["gpu"]["available"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
