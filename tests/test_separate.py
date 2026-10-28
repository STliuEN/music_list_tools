import hashlib
import json
import shutil
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from app.separate import (
    MODEL_SPECS,
    SeparationError,
    _probe_audio,
    _validate_stem_alignment,
    build_pymss_command,
    execute_separation,
    project_environment,
    resolve_audio_input,
)
from scripts.bootstrap import PROJECT_ROOT


class SeparationTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_root = Path(tempfile.mkdtemp(prefix="separate-test-", dir=PROJECT_ROOT / "cache"))
        self.root = self.temp_root / "project"
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.temp_root)
        for relative in (
            "input",
            "models",
            "runs",
            "state",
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
            "state/pymss-plugins",
        ):
            (self.root / relative).mkdir(parents=True, exist_ok=True)
        self.audio = self.root / "input" / "short test.wav"
        self.audio.write_bytes(b"small test audio placeholder")


class InputBoundaryTests(SeparationTestCase):
    def test_input_inside_project_input_directory_is_accepted(self):
        self.assertEqual(resolve_audio_input("input/short test.wav", self.root), self.audio)

    def test_input_outside_input_directory_is_rejected(self):
        outside = self.root / "outside.wav"
        outside.write_bytes(b"placeholder")
        with self.assertRaisesRegex(SeparationError, "input/"):
            resolve_audio_input(outside, self.root)

    def test_input_outside_project_is_rejected(self):
        outside = self.temp_root / "external.wav"
        outside.write_bytes(b"placeholder")
        with self.assertRaisesRegex(SeparationError, "项目目录之外"):
            resolve_audio_input(outside, self.root)

    def test_internal_symlink_is_rejected(self):
        alias = self.root / "input" / "alias.wav"
        alias.symlink_to(self.audio)
        with self.assertRaisesRegex(SeparationError, "符号链接"):
            resolve_audio_input(alias, self.root)

    def test_unsupported_file_type_is_rejected(self):
        text = self.root / "input" / "notes.txt"
        text.write_text("not audio", encoding="utf-8")
        with self.assertRaisesRegex(SeparationError, "扩展名"):
            resolve_audio_input(text, self.root)


class CommandAndEnvironmentTests(SeparationTestCase):
    def test_command_uses_allowlisted_model_and_cuda(self):
        output_dir = self.root / "runs" / "job" / "stems"
        command = build_pymss_command(self.audio, output_dir, "HTDemucs4", self.root)
        self.assertEqual(command[0], str(self.root / "envs/linux-x86_64/bin/pymss"))
        self.assertEqual(command[command.index("--model-dir") + 1], str(self.root / "models"))
        self.assertEqual(command[command.index("--device") + 1], "cuda")
        self.assertIn("--save-as-folder", command)
        self.assertEqual(command[command.index("--format") + 1], "wav")

    def test_unregistered_model_is_rejected(self):
        with self.assertRaisesRegex(SeparationError, "允许列表"):
            build_pymss_command(self.audio, self.root / "runs" / "job", "arbitrary-model", self.root)

    def test_runtime_cache_paths_stay_inside_project(self):
        env = project_environment(self.root)
        for key in (
            "TMPDIR",
            "PIP_CACHE_DIR",
            "HF_HOME",
            "HUGGINGFACE_HUB_CACHE",
            "MODELSCOPE_CACHE",
            "TORCH_HOME",
            "TORCHINDUCTOR_CACHE_DIR",
            "TORCH_EXTENSIONS_DIR",
            "TRITON_CACHE_DIR",
            "CUDA_CACHE_PATH",
            "XDG_CACHE_HOME",
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "XDG_STATE_HOME",
        ):
            self.assertTrue(Path(env[key]).is_relative_to(self.root))
        self.assertTrue(Path(env["PYMSS_USER_MODELS"]).is_relative_to(self.root))


class SeparationExecutionTests(SeparationTestCase):
    def test_project_ffprobe_reads_audio_metadata(self):
        audio = self.temp_root / "ffprobe-smoke.wav"
        with wave.open(str(audio), "wb") as output:
            output.setnchannels(2)
            output.setsampwidth(2)
            output.setframerate(44100)
            output.writeframes(b"\0" * (44100 * 2 * 2))

        info = _probe_audio(audio, PROJECT_ROOT)
        self.assertEqual(info["sample_rate"], 44100)
        self.assertEqual(info["channels"], 2)
        self.assertAlmostEqual(info["duration_seconds"], 1.0, places=3)

    def _mock_runner(self, command, env, log_path, root):
        log_path.write_text("mock Pymss run\n", encoding="utf-8")
        output_dir = Path(command[command.index("-o") + 1])
        song_dir = output_dir / self.audio.stem
        song_dir.mkdir(parents=True)
        for stem in ("vocals", "drums", "bass", "other"):
            (song_dir / f"{self.audio.stem}_{stem}.wav").write_bytes(b"placeholder wav bytes")
        return 0

    def test_success_writes_outputs_and_completed_manifest(self):
        with patch(
            "app.separate._probe_audio",
            return_value={"sample_rate": 44100, "channels": 2, "duration_seconds": 1.0},
        ):
            with (
                patch("app.separate._ensure_project_deployment"),
                patch("app.separate.check_backend", return_value={"gpu_name": "test GPU"}),
                patch("app.separate._run_process", side_effect=self._mock_runner),
            ):
                status, run_dir = execute_separation(self.audio, "HTDemucs4", self.root)

        self.assertEqual(status, 0)
        self.assertIsNotNone(run_dir)
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["status"], "completed")
        self.assertEqual(manifest["expected_stems"], MODEL_SPECS["HTDemucs4"]["expected_stems"])
        self.assertEqual(len(manifest["outputs"]), 4)
        output = self.root / manifest["outputs"][0]["path"]
        self.assertEqual(manifest["outputs"][0]["sha256"], hashlib.sha256(output.read_bytes()).hexdigest())
        self.assertTrue((run_dir / "pymss.log").is_file())

    def test_nonzero_exit_keeps_failed_manifest_and_logs(self):
        def fail(command, env, log_path, root):
            log_path.write_text("backend failed\n", encoding="utf-8")
            return 7

        with patch(
            "app.separate._probe_audio",
            return_value={"sample_rate": 44100, "channels": 2, "duration_seconds": 1.0},
        ):
            with (
                patch("app.separate._ensure_project_deployment"),
                patch("app.separate.check_backend", return_value={"gpu_name": "test GPU"}),
                patch("app.separate._run_process", side_effect=fail),
            ):
                with self.assertRaisesRegex(SeparationError, "退出码为 7"):
                    execute_separation(self.audio, "HTDemucs4", self.root)

        runs = list((self.root / "runs").iterdir())
        self.assertEqual(len(runs), 1)
        manifest = json.loads((runs[0] / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["status"], "failed")
        self.assertEqual(manifest["error"].find("退出码为 7") >= 0, True)
        self.assertTrue((runs[0] / "pymss.log").is_file())

    def test_stem_alignment_rejects_mismatched_durations(self):
        input_info = {"sample_rate": 44100, "channels": 2, "duration_seconds": 10.0}
        outputs = [
            {"sample_rate": 44100, "channels": 2, "duration_seconds": 10.0},
            {"sample_rate": 44100, "channels": 2, "duration_seconds": 9.8},
        ]
        with self.assertRaisesRegex(SeparationError, "时长不一致"):
            _validate_stem_alignment(input_info, outputs)


if __name__ == "__main__":
    unittest.main()
