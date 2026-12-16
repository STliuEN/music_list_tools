"""Project-local durable jobs shared by all MCP clients (stdlib only)."""
from __future__ import annotations
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid
from scripts.bootstrap import project_path

def _path(root, job_id):
    if not isinstance(job_id, str) or not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise ValueError("Invalid job_id")
    return project_path(root / "state" / "jobs" / (job_id + ".json"), root)

def _write(path, record):
    temporary = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
    with temporary.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)

def _identity(pid):
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return None if fields[0] == "Z" else fields[19]
    except (OSError, IndexError):
        return None

def submit(root: Path, kind: str, command: list[str], label: str):
    root = root.resolve()
    job_id = uuid.uuid4().hex
    path = _path(root, job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    log = project_path(root / "logs" / "mcp" / (job_id + ".log"), root)
    log.parent.mkdir(parents=True, exist_ok=True)
    record = dict(job_id=job_id, kind=kind, label=label, status="queued",
                  command=command, started_at=time.time(), return_code=None,
                  log=log.relative_to(root).as_posix())
    _write(path, record)
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        with log.open("x", encoding="utf-8") as stream:
            subprocess.Popen([sys.executable, "-B", "-m", "app.dispatcher", str(root), job_id],
                             cwd=root, env=env, stdin=subprocess.DEVNULL,
                             stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
    except Exception:
        record.update(status="failed", finished_at=time.time())
        _write(path, record)
        raise
    return {key: record[key] for key in ("job_id", "kind", "label", "status", "log")}

def status(root: Path, job_id: str):
    record = json.loads(_path(root, job_id).read_text(encoding="utf-8"))
    if record["status"] in {"queued", "running"}:
        pid = record.get("pid")
        if (pid and _identity(pid) != record.get("process_identity")) or (not pid and time.time() - record["started_at"] > 30):
            record["status"] = "interrupted"
    record.pop("command", None)
    return record

def worker(root: Path, job_id: str):
    from app.separate import project_environment
    path = _path(root, job_id)
    record = json.loads(path.read_text(encoding="utf-8"))
    record.update(pid=os.getpid(), process_identity=_identity(os.getpid()))
    _write(path, record)
    lock = project_path(root / "state" / "dispatcher.lock", root)
    # All clients use the same service root. Downloads and inference are serialized.
    with lock.open("a+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            record["status"] = "running"
            _write(path, record)
            result = subprocess.run(record["command"], cwd=root, env=project_environment(root), stdin=subprocess.DEVNULL, pass_fds=(stream.fileno(),))
            record.update(status="completed" if result.returncode == 0 else "failed", return_code=result.returncode)
        except Exception as error:
            record.update(status="failed", error=str(error))
        finally:
            record["finished_at"] = time.time()
            _write(path, record)
    return 0

if __name__ == "__main__":
    raise SystemExit(worker(Path(sys.argv[1]).resolve(), sys.argv[2]))
