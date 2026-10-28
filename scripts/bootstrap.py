"""Create a project-local Python environment and install pinned FFmpeg binaries."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tarfile
import urllib.request
import venv
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO


PROJECT_ROOT = Path(__file__).resolve().parent.parent
INSTALL_MANIFEST = ".music_tools_install.json"
MAX_DOWNLOAD_BYTES = 512 * 1024 * 1024
CACHE_DIRS = (
    "cache/tmp",
    "cache/pip",
    "cache/huggingface",
    "cache/huggingface/hub",
    "cache/modelscope",
    "cache/torch",
    "cache/torch-inductor",
    "cache/torch-extensions",
    "cache/triton",
    "cache/cuda",
    "cache/xdg",
    "cache/xdg/config",
    "cache/xdg/data",
    "cache/xdg/state",
    "cache/pycache",
)


class DeploymentError(RuntimeError):
    """Raised when a deployment step would leave the project boundary."""


def _within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _is_reparse_point(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & reparse_flag)


def project_path(path: Path, root: Path = PROJECT_ROOT) -> Path:
    """Validate a lexical path and every existing component under the project."""
    root = root.resolve()
    candidate = Path(os.path.abspath(path))
    if not _within(candidate, root):
        raise DeploymentError(f"Refusing a path outside the project root: {path}")

    current = root
    for component in candidate.relative_to(root).parts:
        current = current / component
        if _is_reparse_point(current):
            raise DeploymentError(f"Refusing a symbolic link or reparse point: {current}")
        if current.exists() and not _within(current.resolve(), root):
            raise DeploymentError(f"Resolved path leaves the project root: {current}")
    return candidate


def ensure_directory(relative: str, root: Path = PROJECT_ROOT) -> Path:
    path = project_path(root / relative, root)
    path.mkdir(parents=True, exist_ok=True)
    return project_path(path, root)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _platform_lock(root: Path = PROJECT_ROOT) -> tuple[dict[str, Any], bool]:
    system = platform.system()
    machine = platform.machine().lower()
    if system == "Windows" and machine in {"amd64", "x86_64"}:
        lock_name, archive_is_zip = "ffmpeg.lock.json", True
    elif system == "Linux" and machine in {"x86_64", "amd64"}:
        lock_name, archive_is_zip = "ffmpeg.linux.lock.json", False
    else:
        raise DeploymentError(
            f"No pinned FFmpeg asset is defined for {system} {machine}; "
            "supported targets are Windows x86_64 and Linux x86_64."
        )

    lock_path = project_path(root / "tooling" / lock_name, root)
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise DeploymentError(f"Cannot read FFmpeg lock file {lock_path}: {error}") from error

    asset = lock.get("asset", "")
    url = lock.get("url", "")
    digest = lock.get("sha256", "")
    expected_suffix = ".zip" if archive_is_zip else ".tar.xz"
    expected_asset = (
        r"ffmpeg-n9\.0-latest-win64-lgpl-9\.0\.zip"
        if archive_is_zip
        else r"ffmpeg-n9\.0-latest-linux64-lgpl-9\.0\.tar\.xz"
    )
    if (
        lock.get("version") != "9.0"
        or lock.get("license") != "LGPL-3.0-or-later"
        or not re.fullmatch(r"[0-9a-fA-F]{64}", digest)
        or not re.fullmatch(expected_asset, asset)
        or not asset.endswith(expected_suffix)
        or not url.startswith("https://github.com/BtbN/FFmpeg-Builds/releases/download/")
        or not url.endswith("/" + asset)
    ):
        raise DeploymentError(f"FFmpeg lock file is invalid: {lock_path}")
    return lock, archive_is_zip


def _platform_tool_root(root: Path, windows: bool) -> Path:
    target = "windows-x86_64" if windows else "linux-x86_64"
    return project_path(root / "tooling" / "ffmpeg" / target, root)


def _cache_environment(root: Path) -> dict[str, str]:
    env = os.environ.copy()
    mapping = {
        "TEMP": "cache/tmp",
        "TMP": "cache/tmp",
        "TMPDIR": "cache/tmp",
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
    for name, relative in mapping.items():
        env[name] = str(ensure_directory(relative, root))
    tempfile.tempdir = env["TMPDIR"]
    return env


def _download_archive(lock: dict[str, Any], root: Path) -> Path:
    downloads = ensure_directory("tooling/downloads", root)
    archive = project_path(downloads / lock["asset"], root)
    expected = lock["sha256"].lower()
    if archive.exists():
        if sha256_file(archive) != expected:
            raise DeploymentError(f"Existing FFmpeg archive hash mismatch; retained: {archive}")
        return archive

    temporary = ensure_directory("cache/tmp", root)
    partial = project_path(temporary / (lock["asset"] + ".partial"), root)
    if partial.exists():
        raise DeploymentError(f"A partial download already exists; retained for inspection: {partial}")

    print(f"Downloading pinned FFmpeg asset into {downloads}", flush=True)
    request = urllib.request.Request(lock["url"], headers={"User-Agent": "music-tools-bootstrap/1"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response, partial.open("xb") as target:
            total = 0
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    raise DeploymentError(
                        f"FFmpeg archive exceeds the {MAX_DOWNLOAD_BYTES} byte safety limit; retained: {partial}"
                    )
                target.write(chunk)
    except Exception as error:
        raise DeploymentError(
            f"FFmpeg download failed; any partial file was retained for inspection: {partial}: {error}"
        ) from error

    if sha256_file(partial) != expected:
        raise DeploymentError(f"Downloaded FFmpeg SHA-256 mismatch; retained: {partial}")
    partial.rename(archive)
    return project_path(archive, root)


def _archive_parts(member_name: str) -> tuple[str, ...]:
    if "\\" in member_name:
        raise DeploymentError(f"Refusing archive entry with a backslash: {member_name!r}")
    if member_name.startswith("/") or re.match(r"^[A-Za-z]:", member_name):
        raise DeploymentError(f"Refusing absolute archive entry: {member_name!r}")
    normalized = member_name[:-1] if member_name.endswith("/") else member_name
    while normalized.startswith("./"):
        normalized = normalized[2:]
    if normalized == ".":
        return ()
    if not normalized:
        raise DeploymentError(f"Refusing empty archive entry: {member_name!r}")
    parts = tuple(normalized.split("/"))
    if not normalized or any(part in {".", "..", ""} or ":" in part for part in parts):
        raise DeploymentError(f"Refusing unsafe archive entry: {member_name!r}")
    return parts


def _archive_destination(
    root: Path,
    destination_root: Path,
    member_name: str,
    common_root: str | None,
) -> Path | None:
    parts = _archive_parts(member_name)
    if not parts:
        return None
    if common_root is not None and parts[0] == common_root:
        parts = parts[1:]
    if not parts:
        return None
    destination = project_path(destination_root.joinpath(*parts), root)
    if not _within(destination, destination_root):
        raise DeploymentError(f"Refusing archive entry outside FFmpeg directory: {member_name!r}")
    if destination.name == INSTALL_MANIFEST and destination.parent == destination_root:
        raise DeploymentError(f"Refusing reserved archive entry: {member_name!r}")
    return destination


def _common_archive_root(entries: list[str]) -> str | None:
    parts = [item for item in (_archive_parts(name) for name in entries) if item]
    if not parts:
        return None
    candidate = parts[0][0]
    if not candidate.lower().startswith("ffmpeg-"):
        return None
    return candidate if all(item[0] == candidate for item in parts) else None


def _copy_member(source: BinaryIO, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as target:
        shutil.copyfileobj(source, target, length=1024 * 1024)


def _extract_zip(archive: Path, destination_root: Path, root: Path) -> None:
    with zipfile.ZipFile(archive) as bundle:
        entries = bundle.infolist()
        common_root = _common_archive_root([entry.filename for entry in entries])
        for info in entries:
            destination = _archive_destination(root, destination_root, info.filename, common_root)
            if destination is None:
                continue
            mode = info.external_attr >> 16
            if info.is_dir():
                file_type = stat.S_IFMT(mode)
                if file_type and file_type != stat.S_IFDIR:
                    raise DeploymentError(f"Refusing non-directory archive entry: {info.filename!r}")
                destination.mkdir(parents=True, exist_ok=True)
                continue
            file_type = stat.S_IFMT(mode)
            if file_type and file_type != stat.S_IFREG:
                raise DeploymentError(f"Refusing link or special archive entry: {info.filename!r}")
            with bundle.open(info) as source:
                _copy_member(source, destination)


def _extract_tar(archive: Path, destination_root: Path, root: Path) -> None:
    with tarfile.open(archive, mode="r:xz") as bundle:
        members = bundle.getmembers()
        common_root = _common_archive_root([member.name for member in members])
        for member in members:
            destination = _archive_destination(root, destination_root, member.name, common_root)
            if destination is None:
                continue
            if member.isdir():
                destination.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                source = bundle.extractfile(member)
                if source is None:
                    raise DeploymentError(f"Cannot read archive entry: {member.name!r}")
                with source:
                    _copy_member(source, destination)
            elif member.issym():
                link_target = member.linkname
                if "\\" in link_target or link_target.startswith("/") or re.match(r"^[A-Za-z]:", link_target):
                    raise DeploymentError(f"Refusing absolute archive link target: {member.name!r} -> {link_target!r}")
                target_parts = list(destination.parent.relative_to(destination_root).parts)
                for part in PurePosixPath(link_target).parts:
                    if part in {"", "."}:
                        continue
                    if part == "..":
                        if not target_parts:
                            raise DeploymentError(
                                f"Refusing archive link outside FFmpeg directory: {member.name!r} -> {link_target!r}"
                            )
                        target_parts.pop()
                    elif ":" in part:
                        raise DeploymentError(f"Refusing drive-qualified archive link target: {link_target!r}")
                    else:
                        target_parts.append(part)
                target = destination_root.joinpath(*target_parts)
                if not _within(target, destination_root):
                    raise DeploymentError(
                        f"Refusing archive link outside FFmpeg directory: {member.name!r} -> {link_target!r}"
                    )
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.symlink_to(link_target)
            else:
                raise DeploymentError(f"Refusing link or special archive entry: {member.name!r}")


def _tool_paths(destination_root: Path, windows: bool, root: Path) -> tuple[Path, Path]:
    suffix = ".exe" if windows else ""
    result: list[Path] = []
    for name in ("ffmpeg", "ffprobe"):
        matches = []
        for candidate in destination_root.rglob(name + suffix):
            candidate = project_path(candidate, root)
            if candidate.is_file():
                matches.append(candidate)
        if len(matches) != 1:
            raise DeploymentError(
                f"Expected exactly one {name}{suffix} under {destination_root}; found {len(matches)}."
            )
        result.append(matches[0])
    if result[0].parent != result[1].parent:
        raise DeploymentError("The pinned archive must provide ffmpeg and ffprobe in the same directory.")
    expected_parent = destination_root / "bin"
    if result[0].parent != expected_parent:
        raise DeploymentError(f"Expected pinned FFmpeg binaries under {expected_parent}; found {result[0].parent}.")
    return result[0], result[1]


def _verify_binary(path: Path, name: str) -> str:
    env = os.environ.copy()
    library_dirs = [path.parent.parent / "lib", path.parent.parent / "lib64"]
    local_dirs = [str(directory) for directory in library_dirs if directory.is_dir()]
    existing_dirs = env.get("LD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = os.pathsep.join(local_dirs + ([existing_dirs] if existing_dirs else []))
    try:
        result = subprocess.run(
            [str(path), "-version"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise DeploymentError(f"Cannot execute project-local {name}: {error}") from error
    output = (result.stdout or result.stderr).strip()
    first_line = output.splitlines()[0] if output else ""
    if result.returncode != 0 or not re.search(rf"\b{name} version n?9\.0(?:\b|-)", first_line):
        raise DeploymentError(f"Project-local {name} verification failed: {first_line or result.returncode}")
    return first_line


def _load_installed_ffmpeg(
    root: Path,
    lock: dict[str, Any],
    windows: bool,
) -> tuple[Path, Path]:
    destination_root = _platform_tool_root(root, windows)
    manifest_path = project_path(destination_root / INSTALL_MANIFEST, root)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise DeploymentError(
            f"Existing FFmpeg destination has no valid project install record; inspect it manually: {destination_root}"
        ) from error

    if manifest.get("asset") != lock["asset"] or manifest.get("archive_sha256") != lock["sha256"].lower():
        raise DeploymentError(f"FFmpeg install record does not match the pinned archive: {manifest_path}")

    tools: list[Path] = []
    for name in ("ffmpeg", "ffprobe"):
        relative = manifest.get(name, {}).get("path")
        if not isinstance(relative, str):
            raise DeploymentError(f"FFmpeg install record is missing {name}: {manifest_path}")
        path = project_path(root / relative, root)
        if not _within(path, destination_root) or not path.is_file():
            raise DeploymentError(f"Recorded {name} is missing or outside tooling/ffmpeg: {path}")
        if sha256_file(path) != manifest[name].get("sha256"):
            raise DeploymentError(f"Recorded {name} hash changed; inspect the installation: {path}")
        _verify_binary(path, name)
        tools.append(path)
    if tools[0].name != ("ffmpeg.exe" if windows else "ffmpeg") or tools[1].name != (
        "ffprobe.exe" if windows else "ffprobe"
    ):
        raise DeploymentError("Recorded FFmpeg executable names do not match this platform.")
    if tools[0].parent != tools[1].parent:
        raise DeploymentError("Recorded FFmpeg binaries are not in the same directory.")
    return tools[0], tools[1]


def _install_ffmpeg(
    root: Path,
    lock: dict[str, Any],
    archive: Path,
    archive_is_zip: bool,
) -> tuple[Path, Path]:
    destination_root = _platform_tool_root(root, archive_is_zip)
    if destination_root.exists():
        if any(destination_root.iterdir()):
            return _load_installed_ffmpeg(root, lock, archive_is_zip)
    else:
        destination_root.mkdir(parents=True)

    if archive_is_zip:
        _extract_zip(archive, destination_root, root)
    else:
        _extract_tar(archive, destination_root, root)

    ffmpeg, ffprobe = _tool_paths(destination_root, archive_is_zip, root)
    if not archive_is_zip:
        for binary in (ffmpeg, ffprobe):
            binary.chmod(binary.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    _verify_binary(ffmpeg, "ffmpeg")
    _verify_binary(ffprobe, "ffprobe")

    manifest_path = project_path(destination_root / INSTALL_MANIFEST, root)
    manifest = {
        "asset": lock["asset"],
        "version": lock["version"],
        "archive_sha256": lock["sha256"].lower(),
        "ffmpeg": {
            "path": ffmpeg.relative_to(root).as_posix(),
            "sha256": sha256_file(ffmpeg),
        },
        "ffprobe": {
            "path": ffprobe.relative_to(root).as_posix(),
            "sha256": sha256_file(ffprobe),
        },
    }
    with manifest_path.open("x", encoding="utf-8") as output:
        json.dump(manifest, output, indent=2)
        output.write("\n")
    return ffmpeg, ffprobe


def _venv_python(root: Path) -> Path:
    windows = os.name == "nt"
    venv_relative = ".venv" if windows else "envs/linux-x86_64"
    venv_root = project_path(root / venv_relative, root)
    relative = "Scripts/python.exe" if windows else "bin/python"
    return project_path(venv_root / relative, root)


def _ensure_venv(root: Path) -> Path:
    venv_relative = ".venv" if os.name == "nt" else "envs/linux-x86_64"
    venv_root = project_path(root / venv_relative, root)
    python_path = _venv_python(root)
    if python_path.is_file():
        return python_path
    if venv_root.exists() and any(venv_root.iterdir()):
        raise DeploymentError(f"An incomplete virtual environment already exists; inspect it manually: {venv_root}")
    venv_root.parent.mkdir(parents=True, exist_ok=True)
    venv.EnvBuilder(with_pip=True, symlinks=False).create(venv_root)
    if not python_path.is_file():
        raise DeploymentError(f"Python did not create the expected project interpreter: {python_path}")
    project_path(venv_root, root)
    return python_path


def verify_deployment(root: Path = PROJECT_ROOT) -> tuple[Path, Path, Path]:
    lock, archive_is_zip = _platform_lock(root)
    archive_path = project_path(root / "tooling" / "downloads" / lock["asset"], root)
    if not archive_path.is_file() or sha256_file(archive_path) != lock["sha256"].lower():
        raise DeploymentError(f"Pinned FFmpeg archive is missing or has a hash mismatch: {archive_path}")
    ffmpeg, ffprobe = _load_installed_ffmpeg(root, lock, archive_is_zip)
    python_path = _venv_python(root)
    if not python_path.is_file():
        raise DeploymentError(f"Project virtual environment is missing: {python_path}")
    for relative in CACHE_DIRS:
        cache_path = project_path(root / relative, root)
        if not cache_path.is_dir():
            raise DeploymentError(f"Project cache directory is missing: {cache_path}")
    plugin_path = project_path(root / "state" / "pymss-plugins", root)
    if not plugin_path.is_dir():
        raise DeploymentError(f"Project Pymss plugin directory is missing: {plugin_path}")
    return python_path, ffmpeg, ffprobe


def deploy(root: Path = PROJECT_ROOT) -> tuple[Path, Path, Path]:
    root = root.resolve()
    env = _cache_environment(root)
    ensure_directory("state/pymss-plugins", root)
    os.environ.update(env)
    lock, archive_is_zip = _platform_lock(root)
    archive = _download_archive(lock, root)
    ffmpeg, ffprobe = _install_ffmpeg(root, lock, archive, archive_is_zip)
    python_path = _ensure_venv(root)
    return python_path, ffmpeg, ffprobe


def main() -> int:
    parser = argparse.ArgumentParser(description="Project-local environment and pinned FFmpeg deployment")
    parser.add_argument("--verify", action="store_true", help="verify the existing deployment without writing")
    args = parser.parse_args()
    try:
        if args.verify:
            python_path, ffmpeg, ffprobe = verify_deployment()
        else:
            python_path, ffmpeg, ffprobe = deploy()
    except (DeploymentError, OSError, tarfile.TarError, zipfile.BadZipFile) as error:
        print(f"Deployment failed: {error}", file=sys.stderr)
        return 1

    print(f"Project Python: {python_path}")
    print(f"Project FFmpeg: {ffmpeg}")
    print(f"Project ffprobe: {ffprobe}")
    if args.verify:
        print("Project deployment verified without writing.")
    else:
        activation = (
            "scripts/project_env.ps1 in a PowerShell session"
            if platform.system() == "Windows"
            else "scripts/project_env.sh in the current Bash shell"
        )
        print(f"Deployment complete. Source {activation} to activate project-local paths.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
