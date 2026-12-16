"""Preview or explicitly migrate legacy runs into outputs/."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]


def _safe_stem(stem: str) -> str:
    value = re.sub(r'[\s/\\:*?"<>|\x00-\x1f\x7f-\x9f]+', "_", stem)
    value = value.strip("._-")[:48].rstrip("._-") or "audio"
    if re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", value.split(".")[0]):
        value = "_" + value[:47]
    return value


def _check_local_path(path: Path) -> None:
    # Reject junctions as well as symlinks, including links within the project.
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError(f"Refusing linked path: {path}")


def _output_directory(root: Path, song: str, stamp: str, model_id: str, *,
                      create: bool = False, reserved: set[Path] | None = None) -> Path:
    if not re.fullmatch(r"[\w-][\w.-]{0,99}", model_id) or model_id.endswith("."):
        raise ValueError(f"Invalid model_id: {model_id!r}")
    if not re.fullmatch(r"\d{8}-\d{4}", stamp) or not song or song in {".", ".."} or Path(song).name != song:
        raise ValueError("Invalid output directory name")
    parent = root / "outputs" / song
    for directory in (root / "outputs", parent):
        _check_local_path(directory)
        if create:
            directory.mkdir(exist_ok=True)
        elif directory.exists() and not directory.is_dir():
            raise NotADirectoryError(str(directory))
    base = f"{stamp}_{model_id}"
    index = 1
    while True:
        path = parent / (base if index == 1 else f"{base}_{index:02d}")
        index += 1
        if reserved is not None and path in reserved:
            continue
        if create:
            try:
                path.mkdir()
            except FileExistsError:
                continue
        elif path.exists() or path.is_symlink():
            continue
        return path


def _stem_moves(stems: Path, song: str) -> dict[Path, Path]:
    """Preflight all Pymss output names before moving any files."""
    _check_local_path(stems)
    _check_local_path(stems / "decoded_audio")
    moves = {}
    destinations = set()
    for directory in (stems, stems / "decoded_audio"):
        if not directory.is_dir():
            continue
        for source in sorted(directory.iterdir()):
            if source.suffix.lower() != ".wav":
                continue
            _check_local_path(source)
            label = source.stem.removeprefix("decoded_audio_")
            if not source.is_file() or not label:
                raise ValueError(f"Invalid stem: {source}")
            target = stems / f"{song}_{label}.wav"
            if target in destinations or (source != target and (target.exists() or target.is_symlink())):
                raise FileExistsError(f"Conflicting stem: {target}")
            destinations.add(target)
            if source != target:
                moves[source] = target
    return moves


def _timestamp(data: dict, folder: Path) -> str:
    for key in ("created_at", "started_at", "finished_at", "timestamp", "created_at_utc", "started_at_utc"):
        value = data.get(key)
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%Y%m%d-%H%M")
            except ValueError:
                continue
    match = re.match(r"(\d{8})[-_T](\d{4})", folder.name)
    if match:
        return datetime.strptime("".join(match.groups()), "%Y%m%d%H%M").strftime("%Y%m%d-%H%M")
    raise ValueError("缺少有效的运行时间")


def _update_paths(data: dict, old: Path, new: Path, moves: dict[Path, Path]) -> dict:
    root = old.parent.parent
    renamed = {src.relative_to(old).as_posix(): dst.relative_to(old).as_posix()
               for src, dst in moves.items()}
    before = old.relative_to(root).as_posix()
    after = new.relative_to(root).as_posix()

    def update(value):
        if isinstance(value, list):
            return [update(item) for item in value]
        if isinstance(value, dict):
            return {k: update(v) for k, v in value.items()}
        if not isinstance(value, str):
            return value
        path = value.replace("\\", "/")
        # Preserve the original path convention, including absolute WSL paths.
        match = re.fullmatch(r"(.*\/|)" + re.escape(before) + r"(?:/(.*))?", path)
        if match:
            prefix, suffix = match.groups()
            path = prefix + after
            if suffix:
                path += "/" + renamed.get(suffix, suffix)
        elif path in renamed:
            path = renamed[path]
        else:
            return value
        return path.replace("/", "\\") if "\\" in value else path

    return {key: value if key == "input" else update(value) for key, value in data.items()}


def _apply(old: Path, new: Path, moves: dict[Path, Path], data: dict) -> None:
    """Reserve an empty destination and roll back incomplete moves on failure."""
    content = json.dumps(_update_paths(data, old, new, moves), ensure_ascii=False, indent=2) + "\n"
    for directory in (new.parent.parent, new.parent):
        _check_local_path(directory)
        directory.mkdir(exist_ok=True)
    new.mkdir()
    moved = []
    temp = None
    try:
        with NamedTemporaryFile("w", dir=new, encoding="utf-8", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(content)
        for source in sorted(old.iterdir()):
            target = new / source.name
            if target.exists() or target.is_symlink():
                raise FileExistsError(str(target))
            source.rename(target)
            moved.append((source, target))
        for source, target in moves.items():
            src = new / source.relative_to(old)
            dst = new / target.relative_to(old)
            if dst.exists() or dst.is_symlink():
                raise FileExistsError(str(dst))
            src.rename(dst)
            moved.append((src, dst))
        nested = new / "stems/decoded_audio"
        if nested.is_dir() and not any(nested.iterdir()):
            nested.rmdir()
        old.rmdir()
        temp.replace(new / "manifest.json")
    except BaseException:
        old.mkdir(exist_ok=True)
        for src, dst in reversed(moved):
            src.parent.mkdir(exist_ok=True)
            if src.exists() or src.is_symlink():
                raise FileExistsError(f"无法回滚，原路径已被占用: {src}")
            dst.rename(src)
        if temp is not None:
            temp.unlink(missing_ok=True)
        new.rmdir()
        raise


def main(argv: list[str] | None = None, *, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="只预览（默认）")
    mode.add_argument("--apply", action="store_true", help="执行迁移")
    args = parser.parse_args(argv)
    print("APPLY" if args.apply else "DRY-RUN")
    runs = root / "runs"
    _check_local_path(runs)
    if not runs.is_dir():
        print("跳过：未找到 runs/ 目录")
        return 0
    reserved = set()
    for old in sorted(runs.iterdir()):
        try:
            _check_local_path(old)
            if not old.is_dir():
                continue
            manifest = old / "manifest.json"
            _check_local_path(manifest)
            if not manifest.is_file():
                raise ValueError("缺少 manifest.json")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("input"), dict):
                raise ValueError("无效的 manifest.json")
            if str(data.get("status", "")).lower() in ("running", "queued", "pending"):
                raise ValueError("任务仍在运行")
            path = data["input"].get("path")
            model = data.get("model_id")
            if not isinstance(path, str) or not path.strip() or not isinstance(model, str):
                raise ValueError("缺少 input.path 或 model_id")
            if path.endswith(("/", "\\")) or PurePosixPath(path.replace("\\", "/")).name in ("", ".", ".."):
                raise ValueError("无效的 input.path")
            song = _safe_stem(PurePosixPath(path.replace("\\", "/")).stem)
            moves = _stem_moves(old / "stems", song)
            if not moves and not any((old / "stems").glob("*.wav")):
                raise ValueError("没有可迁移的分轨")
            new = _output_directory(root, song, _timestamp(data, old), model, reserved=reserved)
        except (OSError, ValueError, RecursionError) as exc:
            print(f"跳过 {old.name} ({exc})")
            continue
        reserved.add(new)
        print(f"{old.relative_to(root)} -> {new.relative_to(root)}")
        for src, dst in moves.items():
            print(f"  {src.relative_to(old)} -> {dst.relative_to(old)}")
        if args.apply:
            try:
                _apply(old, new, moves, data)
            except OSError as exc:
                print(f"迁移失败 {old.name} ({exc})")
                return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
