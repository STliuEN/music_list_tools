"""GPU-locked Transkun v2 launcher sharing music_tools' dispatcher & GPU locks."""

from __future__ import annotations

import argparse
import fcntl
import os
import subprocess
import sys
from pathlib import Path

from app.separate import PROJECT_ROOT, project_environment
from scripts.bootstrap import project_path


def run_transkun_locked(
    audio_path: str,
    output_midi_path: str,
    *,
    device: str = "cuda",
    project_root: Path = PROJECT_ROOT,
) -> int:
    root = project_root.resolve()
    transkun_bin = project_path(root / ".venv-amt" / "bin" / "transkun", root)
    if not transkun_bin.is_file():
        raise FileNotFoundError(f"Transkun binary not found in project .venv-amt: {transkun_bin}")

    ffmpeg_bin = project_path(root / "tooling" / "ffmpeg" / "linux-x86_64" / "bin", root)
    dispatcher_lock = project_path(root / "state" / "dispatcher.lock", root)
    gpu_lock = project_path(root / "state" / "gpu.lock", root)
    dispatcher_lock.parent.mkdir(parents=True, exist_ok=True)

    env = project_environment(root)
    env["PATH"] = f"{ffmpeg_bin}:{env.get('PATH', '')}"

    Path(output_midi_path).parent.mkdir(parents=True, exist_ok=True)

    # Acquire both dispatcher.lock and gpu.lock in consistent order to keep GPU concurrency == 1
    with dispatcher_lock.open("a+") as d_stream:
        fcntl.flock(d_stream, fcntl.LOCK_EX)
        with gpu_lock.open("a+") as g_stream:
            fcntl.flock(g_stream, fcntl.LOCK_EX)
            result = subprocess.run(
                [str(transkun_bin), audio_path, output_midi_path, "--device", device],
                cwd=root,
                env=env,
                stdin=subprocess.DEVNULL,
                check=False,
            )
            return int(result.returncode)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run project-local Transkun v2 under music_tools GPU lock.")
    parser.add_argument("audio_path", help="Input piano WAV path (WSL POSIX path)")
    parser.add_argument("output_midi_path", help="Output raw MIDI path (WSL POSIX path)")
    parser.add_argument("--device", default="cuda", choices=("cuda", "cpu"))
    args = parser.parse_args(argv)
    return run_transkun_locked(args.audio_path, args.output_midi_path, device=args.device)


if __name__ == "__main__":
    raise SystemExit(main())
