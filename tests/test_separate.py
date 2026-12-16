import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from app.separate import (
    MODEL_SPECS,
    SeparationError,
    _probe_audio,
    _safe_stem,
    _validate_stem_alignment,
    _validate_stem_names,
    _ensure_model_assets,
    build_audio_decode_command,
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
        for spec in MODEL_SPECS.values():
            for relative in spec["model_files"]:
                asset = self.root / "models" / relative
                asset.parent.mkdir(parents=True, exist_ok=True)
                asset.write_bytes(b"test-only model placeholder")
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

    def test_unlisted_extension_is_allowed_for_media_probe(self):
        audio = self.root / "input" / "downloaded-video.mp4"
        audio.write_bytes(b"format validation is performed by ffprobe")
        self.assertEqual(resolve_audio_input(audio, self.root), audio)


class CommandAndEnvironmentTests(SeparationTestCase):
    def test_audio_decode_command_selects_audio_and_refuses_overwrite(self):
        output = self.root / "runs" / "job" / "decoded_audio.wav"
        command = build_audio_decode_command(self.audio, output, self.root)
        self.assertEqual(command[0], str(self.root / "tooling/ffmpeg/linux-x86_64/bin/ffmpeg"))
        self.assertIn("0:a:0", command)
        self.assertIn("pcm_f32le", command)
        self.assertIn("-n", command)
        self.assertEqual(command[-1], str(output))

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
    def _mock_decoder(self, input_path, output_path, log_path, root):
        output_path.write_bytes(b"mock decoded WAV data")
        log_path.write_text("mock FFmpeg extraction\n", encoding="utf-8")
        return {
            "bytes": output_path.stat().st_size,
            "sha256": hashlib.sha256(output_path.read_bytes()).hexdigest(),
            "media": {"sample_rate": 44100, "channels": 2, "duration_seconds": 1.0},
        }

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
        self.assertEqual(info["codec_name"], "pcm_s16le")
        self.assertIn("wav", info["container_format"])
        self.assertFalse(info["has_video"])
        self.assertAlmostEqual(info["duration_seconds"], 1.0, places=3)

    def test_ffprobe_rejects_file_without_audio_stream(self):
        text = self.temp_root / "notes.txt"
        text.write_text("not an audio or video container", encoding="utf-8")
        with self.assertRaisesRegex(SeparationError, "ffprobe 无法读取音频|没有可读取的音频流"):
            _probe_audio(text, PROJECT_ROOT)

    def test_ffmpeg_extracts_mp4_audio_and_pymss_loads_decoded_wav(self):
        source = self.temp_root / "test-audio.wav"
        video = self.temp_root / "test-video.mp4"
        decoded = self.temp_root / "decoded-audio.wav"
        with wave.open(str(source), "wb") as output:
            output.setnchannels(2)
            output.setsampwidth(2)
            output.setframerate(44100)
            output.writeframes(b"\0\0\x10\0" * 44100)

        ffmpeg = PROJECT_ROOT / "tooling/ffmpeg/linux-x86_64/bin/ffmpeg"
        python = PROJECT_ROOT / "envs/linux-x86_64/bin/python"
        project_env = project_environment(PROJECT_ROOT)
        make_video = subprocess.run(
            [
                str(ffmpeg),
                "-nostdin",
                "-hide_banner",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=64x64:r=4:d=1",
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "mpeg4",
                "-c:a",
                "aac",
                "-shortest",
                "-n",
                str(video),
            ],
            cwd=PROJECT_ROOT,
            env=project_env,
            capture_output=True,
            text=True,
            check=False,
        )
        if make_video.returncode != 0:
            self.skipTest(f"本机 FFmpeg 没有可用的 MP4 测试编码器：{make_video.stderr.strip()}")

        source_info = _probe_audio(video, PROJECT_ROOT)
        self.assertTrue(source_info["has_video"])
        self.assertIn("mp4", source_info["container_format"])
        decode_command = build_audio_decode_command(video, decoded, PROJECT_ROOT)
        subprocess.run(
            decode_command,
            cwd=PROJECT_ROOT,
            env=project_env,
            capture_output=True,
            check=True,
        )
        decoded_info = _probe_audio(decoded, PROJECT_ROOT)
        self.assertFalse(decoded_info["has_video"])
        subprocess.run(
            [
                str(python),
                "-c",
                "from pymss.audio_io import load_audio; import sys; audio, rate = load_audio(sys.argv[1]); assert audio.size > 0 and rate > 0",
                str(decoded),
            ],
            cwd=PROJECT_ROOT,
            env=project_env,
            capture_output=True,
            text=True,
            check=True,
        )

    def _mock_runner(self, command, env, log_path, root):
        log_path.write_text("mock Pymss run\n", encoding="utf-8")
        output_dir = Path(command[command.index("-o") + 1])
        song_dir = output_dir / self.audio.stem
        song_dir.mkdir(parents=True)
        model_id = command[2]
        for stem in MODEL_SPECS[model_id]["expected_stems"]:
            (song_dir / f"{self.audio.stem}_{stem}.wav").write_bytes(b"placeholder wav bytes")
        return 0

    def test_success_writes_outputs_and_completed_manifest(self):
        with patch(
            "app.separate._probe_audio",
            return_value={"sample_rate": 44100, "channels": 2, "duration_seconds": 1.0},
        ):
            with (
                patch("app.separate._ensure_project_deployment"),
                patch("app.separate._decode_input_audio", side_effect=self._mock_decoder),
                patch("app.separate.check_backend", return_value={"gpu_name": "test GPU"}),
                patch("app.separate._run_process", side_effect=self._mock_runner),
            ):
                status, run_dir = execute_separation(self.audio, "HTDemucs4", self.root)

        self.assertEqual(status, 0)
        self.assertIsNotNone(run_dir)
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["status"], "completed")
        self.assertEqual(manifest["expected_stems"], MODEL_SPECS["HTDemucs4"]["expected_stems"])
        self.assertEqual(manifest["decoded_audio"]["media"]["sample_rate"], 44100)
        self.assertEqual(len(manifest["outputs"]), 4)
        self.assertEqual(run_dir.parent.name, "short_test")
        self.assertEqual(run_dir.parent.parent.name, "outputs")
        output = self.root / manifest["outputs"][0]["path"]
        self.assertEqual(output.parent.name, "stems")
        self.assertTrue(output.name.startswith("short_test_"))
        self.assertEqual(manifest["outputs"][0]["sha256"], hashlib.sha256(output.read_bytes()).hexdigest())
        self.assertTrue((run_dir / "pymss.log").is_file())

    def test_unicode_name_custom_override_and_collision_suffix(self):
        self.assertEqual(_safe_stem(" 爱言叶III  初音ミク / live?.wav "), "爱言叶III_初音ミク_live_.wav")
        self.assertEqual(_safe_stem("../"), "audio")
        with patch(
            "app.separate._probe_audio",
            return_value={"sample_rate": 44100, "channels": 2, "duration_seconds": 1.0},
        ):
            with (
                patch("app.separate._ensure_project_deployment"),
                patch("app.separate._decode_input_audio", side_effect=self._mock_decoder),
                patch("app.separate.check_backend", return_value={"gpu_name": "test GPU"}),
                patch("app.separate._run_process", side_effect=self._mock_runner),
            ):
                status1, dir1 = execute_separation(self.audio, "HTDemucs4", self.root, name="爱言叶III")
                status2, dir2 = execute_separation(self.audio, "HTDemucs4", self.root, name="爱言叶III")

        self.assertEqual(status1, 0)
        self.assertEqual(status2, 0)
        self.assertEqual(dir1.parent.name, "爱言叶III")
        self.assertNotEqual(dir1, dir2)
        self.assertTrue(dir2.name.endswith("_02"))
        self.assertTrue((dir1 / "stems" / "爱言叶III_vocals.wav").is_file())
        self.assertFalse((dir1 / "stems" / self.audio.stem).exists())

    def test_six_stem_model_records_all_declared_tracks(self):
        model_id = "BS-Roformer-SW"
        with patch(
            "app.separate._probe_audio",
            return_value={"sample_rate": 44100, "channels": 2, "duration_seconds": 1.0},
        ):
            with (
                patch("app.separate._ensure_project_deployment"),
                patch("app.separate._decode_input_audio", side_effect=self._mock_decoder),
                patch("app.separate.check_backend", return_value={"gpu_name": "test GPU"}),
                patch("app.separate._run_process", side_effect=self._mock_runner),
            ):
                status, run_dir = execute_separation(self.audio, model_id, self.root)

        self.assertEqual(status, 0)
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["model_id"], model_id)
        self.assertEqual(len(manifest["outputs"]), 6)
        _validate_stem_names(manifest["expected_stems"], manifest["outputs"])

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
                patch("app.separate._decode_input_audio", side_effect=self._mock_decoder),
                patch("app.separate.check_backend", return_value={"gpu_name": "test GPU"}),
                patch("app.separate._run_process", side_effect=fail),
            ):
                with self.assertRaisesRegex(SeparationError, "退出码为 7"):
                    execute_separation(self.audio, "HTDemucs4", self.root)

        song_dirs = list((self.root / "outputs" / "short_test").iterdir())
        self.assertEqual(len(song_dirs), 1)
        manifest = json.loads((song_dirs[0] / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["status"], "failed")
        self.assertEqual(manifest["error"].find("退出码为 7") >= 0, True)
        self.assertTrue((song_dirs[0] / "pymss.log").is_file())

    def test_stem_alignment_rejects_mismatched_durations(self):
        input_info = {"sample_rate": 44100, "channels": 2, "duration_seconds": 10.0}
        outputs = [
            {"sample_rate": 44100, "channels": 2, "duration_seconds": 10.0},
            {"sample_rate": 44100, "channels": 2, "duration_seconds": 9.8},
        ]
        with self.assertRaisesRegex(SeparationError, "时长不一致"):
            _validate_stem_alignment(input_info, outputs)

    def test_all_multi_stem_models_include_required_instruments(self):
        required = {"vocals", "guitar", "bass", "drums", "other"}
        for model_id in ("BS-Roformer-SW", "HTDemucs4_6stems", "logic_bs_roformer"):
            with self.subTest(model_id=model_id):
                stems = MODEL_SPECS[model_id]["expected_stems"]
                self.assertGreaterEqual(len(stems), 5)
                self.assertTrue(required.issubset(stems))

    def test_stem_name_validation_matches_model_declaration(self):
        expected = MODEL_SPECS["HTDemucs4_6stems"]["expected_stems"]
        outputs = [
            {"path": f"runs/job/stems/decoded_audio/decoded_audio_{stem}.wav"}
            for stem in expected
        ]
        _validate_stem_names(expected, outputs)
        outputs.pop()
        with self.assertRaisesRegex(SeparationError, "轨道名称与声明不符"):
            _validate_stem_names(expected, outputs)

    def test_model_asset_check_fails_closed_without_downloading(self):
        asset = self.root / "models" / MODEL_SPECS["HTDemucs4_6stems"]["model_files"][0]
        asset.unlink()
        with self.assertRaisesRegex(SeparationError, "pnpm run model:download"):
            _ensure_model_assets("HTDemucs4_6stems", self.root)


if __name__ == "__main__":
    unittest.main()
