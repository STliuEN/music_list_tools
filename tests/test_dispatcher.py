import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from app import dispatcher
from scripts.configure_mcp import configure


def run_worker(root, job_id):
    with patch("app.separate.project_environment", return_value=os.environ.copy()):
        dispatcher.worker(root, job_id)


class SharedJobsTests(unittest.TestCase):
    def test_two_processes_serialize_and_status_survives(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / "exclusive"
            command = [sys.executable, "-B", "-c",
                       "import os,time; from pathlib import Path; p=Path(" + repr(str(marker)) + "); f=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY); time.sleep(.15); os.close(f); p.unlink()"]
            with patch("app.dispatcher.subprocess.Popen"):
                first = dispatcher.submit(root, "test", command, "one")
                second = dispatcher.submit(root, "test", command, "two")
            jobs = [first, second]
            workers = [multiprocessing.get_context("fork").Process(target=run_worker, args=(root, j["job_id"])) for j in jobs]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(10)
                if worker.is_alive():
                    worker.terminate()
                    self.fail("worker timed out")
                self.assertEqual(worker.exitcode, 0)
            for job in jobs:
                self.assertEqual(dispatcher.status(root, job["job_id"])["status"], "completed")
            query = "from pathlib import Path; from app.dispatcher import status; print(status(Path(" + repr(str(root)) + ")," + repr(first["job_id"]) + ")['status'])"
            result = subprocess.check_output([sys.executable, "-B", "-c", query], text=True)
            self.assertEqual(result.strip(), "completed")

    def test_dead_worker_and_invalid_id(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch("app.dispatcher.subprocess.Popen"):
                job = dispatcher.submit(root, "test", ["unused"], "test")
            path = dispatcher._path(root, job["job_id"])
            record = json.loads(path.read_text())
            record.update(pid=999999999, process_identity="gone")
            dispatcher._write(path, record)
            self.assertEqual(dispatcher.status(root, job["job_id"])["status"], "interrupted")
            with self.assertRaises(ValueError):
                dispatcher.status(root, "../../etc/passwd")

    def test_configurations_match_preserve_other_servers_and_repeat(self):
        import tomllib
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            (root / "scripts/mcp_server.sh").touch()
            (root / ".mcp.json").write_text('{"mcpServers":{"other":{"command":"keep"}}}')
            (root / ".codex").mkdir()
            (root / ".codex/config.toml").write_text('[mcp_servers.other]\ncommand="keep"\n')
            for host in ("windows", "linux"):
                configure(root, root, host)
                original = (root / ".codex/config.toml").read_text()
                configure(root, root, host)
                self.assertEqual(original, (root / ".codex/config.toml").read_text())
                codex = tomllib.loads(original)["mcp_servers"]
                claude = json.loads((root / ".mcp.json").read_text())["mcpServers"]
                for key in ("command", "args"):
                    self.assertEqual(codex["music_tools"][key], claude["music_tools"][key])
                self.assertEqual(codex["other"]["command"], "keep")
                self.assertEqual(claude["other"]["command"], "keep")
