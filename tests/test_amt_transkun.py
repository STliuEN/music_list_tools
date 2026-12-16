import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import amt_transkun


class TestAmtTranskun(unittest.TestCase):
    def test_run_transkun_locked_uses_project_locks_and_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            transkun_bin = root / ".venv-amt" / "bin" / "transkun"
            transkun_bin.parent.mkdir(parents=True)
            transkun_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            (root / "tooling" / "ffmpeg" / "linux-x86_64" / "bin").mkdir(parents=True)
            out_mid = root / "outputs" / "raw.mid"

            captured = {}

            def _fake_run(cmd, **kwargs):
                captured["cmd"] = cmd
                captured["kwargs"] = kwargs
                class _Res:
                    returncode = 0
                return _Res()

            with patch("app.amt_transkun.subprocess.run", side_effect=_fake_run):
                rc = amt_transkun.run_transkun_locked(
                    "/mnt/d/song_piano.wav",
                    str(out_mid),
                    device="cuda",
                    project_root=root,
                )

            self.assertEqual(rc, 0)
            self.assertEqual(
                captured["cmd"],
                [str(transkun_bin.resolve()), "/mnt/d/song_piano.wav", str(out_mid), "--device", "cuda"],
            )
            self.assertTrue((root / "state" / "dispatcher.lock").exists())
            self.assertTrue((root / "state" / "gpu.lock").exists())
            self.assertIn(str((root / "tooling" / "ffmpeg" / "linux-x86_64" / "bin").resolve()), captured["kwargs"]["env"]["PATH"])


if __name__ == "__main__":
    unittest.main()
