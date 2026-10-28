"""Install the pinned CUDA PyTorch and Pymss backend into the project venv."""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
from scripts.bootstrap import project_path


VENV_ROOT = PROJECT_ROOT / "envs" / "linux-x86_64"
PROJECT_PYTHON = VENV_ROOT / "bin" / "python"
TORCH_INDEX = "https://download.pytorch.org/whl/cu128"
PYPI_INDEX = "https://pypi.org/simple"
TORCH_VERSION = "2.9.1"
TORCHVISION_VERSION = "0.24.1"
PYMSS_VERSION = "2.1.12"


def project_environment(root: Path = PROJECT_ROOT) -> dict[str, str]:
    root = root.resolve()
    env = os.environ.copy()
    for variable, relative in {
        "TMPDIR": "cache/tmp",
        "TEMP": "cache/tmp",
        "TMP": "cache/tmp",
        "PIP_CACHE_DIR": "cache/pip",
        "PYTHONPYCACHEPREFIX": "cache/pycache",
        "HF_HOME": "cache/huggingface",
        "HUGGINGFACE_HUB_CACHE": "cache/huggingface/hub",
        "MODELSCOPE_CACHE": "cache/modelscope",
        "PYMSS_PLUGINS_DIR": "state/pymss-plugins",
        "TORCH_HOME": "cache/torch",
        "TORCHINDUCTOR_CACHE_DIR": "cache/torch-inductor",
        "TORCH_EXTENSIONS_DIR": "cache/torch-extensions",
        "TRITON_CACHE_DIR": "cache/triton",
        "CUDA_CACHE_PATH": "cache/cuda",
        "XDG_CACHE_HOME": "cache/xdg",
        "XDG_CONFIG_HOME": "cache/xdg/config",
        "XDG_DATA_HOME": "cache/xdg/data",
        "XDG_STATE_HOME": "cache/xdg/state",
    }.items():
        path = project_path(root / relative, root)
        path.mkdir(parents=True, exist_ok=True)
        project_path(path, root)
        env[variable] = str(path)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    return env


def verify_runtime(root: Path = PROJECT_ROOT) -> bool:
    root = root.resolve()
    expected = project_path(root / "envs" / "linux-x86_64" / "bin" / "python", root).resolve()
    if Path(sys.executable).resolve() != expected:
        print(f"Run this installer with project Python: {expected}", file=sys.stderr)
        return False
    if platform.system() != "Linux" or platform.machine().lower() not in {"x86_64", "amd64"}:
        print("The Pymss CUDA backend installer supports x86_64 Linux/WSL only.", file=sys.stderr)
        return False
    ffmpeg = project_path(root / "tooling" / "ffmpeg" / "linux-x86_64" / "bin" / "ffmpeg", root)
    if not ffmpeg.is_file():
        print("Project FFmpeg is missing; run `pnpm run env:deploy` first.", file=sys.stderr)
        return False
    return True


def install() -> int:
    root = PROJECT_ROOT.resolve()
    if not verify_runtime(root):
        return 1
    env = project_environment(root)
    logs = project_path(root / "logs", root)
    logs.mkdir(parents=True, exist_ok=True)
    project_path(logs, root)
    constraints = str(project_path(root / "requirements-pymss.lock.txt", root))
    pip = [
        str(PROJECT_PYTHON),
        "-m",
        "pip",
        "install",
        "--require-virtualenv",
        "--disable-pip-version-check",
        "--cache-dir",
        env["PIP_CACHE_DIR"],
        "--log",
        str(project_path(root / "logs" / "backend-install.log", root)),
        "--constraint",
        constraints,
    ]
    steps = [
        (
            "Installing CUDA 12.8 PyTorch",
            [
                *pip,
                "--index-url",
                TORCH_INDEX,
                "--extra-index-url",
                PYPI_INDEX,
                f"torch=={TORCH_VERSION}+cu128",
                f"torchvision=={TORCHVISION_VERSION}+cu128",
            ],
        ),
        (
            "Installing Pymss",
            [*pip, "--index-url", PYPI_INDEX, f"pymss=={PYMSS_VERSION}"],
        ),
    ]
    for label, command in steps:
        print(f"\n{label} in {VENV_ROOT}", flush=True)
        result = subprocess.run(command, cwd=root, env=env, check=False)
        if result.returncode != 0:
            print(f"Backend setup stopped with exit code {result.returncode}; no project files were removed.", file=sys.stderr)
            return result.returncode

    verify_command = [
        str(PROJECT_PYTHON),
        "-c",
        "import importlib.metadata, sys, torch; "
        "print('pymss', importlib.metadata.version('pymss')); "
        "print('torch', torch.__version__, 'cuda', torch.version.cuda); "
        "print('cuda_available', torch.cuda.is_available()); "
        "assert importlib.metadata.version('pymss') == '2.1.12'; "
        "assert torch.__version__.startswith('2.9.1') and torch.version.cuda == '12.8'; "
        "assert torch.cuda.is_available(), 'CUDA is not available'; "
        "print('gpu', torch.cuda.get_device_name(0), torch.cuda.get_device_properties(0).major, torch.cuda.get_device_properties(0).minor)",
    ]
    result = subprocess.run(verify_command, cwd=root, env=env, check=False)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(install())
