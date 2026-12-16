from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts import organize_runs


class OrganizeRunsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.runs = self.root / "runs"
        self.runs.mkdir()
        self.target = self.root / "outputs/愛言葉_III/20261103-0915_HTDemucs4"

    def make_run(self, name="old"):
        folder = self.runs / name
        nested = folder / "stems/decoded_audio"
        nested.mkdir(parents=True)
        stem = nested / "decoded_audio_vocals.wav"
        stem.write_bytes(b"vocals")
        (folder / "log.txt").write_bytes(b"log")
        manifest = {
            "input": {"path": "/project/input/愛言葉  III.mp3"},
            "model_id": "HTDemucs4",
            "created_at": "2026-11-03T09:15:32+08:00",
            "output_dir": str(folder),
            "log": f"/project/runs/{name}/log.txt",
            "outputs": [str(stem), "stems/decoded_audio/decoded_audio_vocals.wav"],
        }
        (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return folder

    def invoke(self, *args):
        stream = io.StringIO()
        with redirect_stdout(stream):
            result = organize_runs.main(list(args), root=self.root)
        self.assertEqual(result, 0, stream.getvalue())
        return stream.getvalue()

    def test_default_dry_run_and_skips(self):
        old = self.make_run()
        (self.runs / "test").mkdir()
        bad = self.runs / "bad"
        bad.mkdir()
        (bad / "manifest.json").write_bytes(b"{")
        before = (old / "manifest.json").read_bytes()
        preview = self.invoke()
        self.assertEqual(preview, self.invoke("--dry-run"))
        for token in ("test", "bad", "manifest.json", "decoded_audio_vocals.wav",
                      "愛言葉_III_vocals.wav", self.target.name):
            self.assertIn(token, preview)
        self.assertEqual((old / "manifest.json").read_bytes(), before)
        self.assertFalse((self.root / "outputs").exists())
        self.assertTrue((old / "stems/decoded_audio/decoded_audio_vocals.wav").exists())

    def test_apply_updates_paths_and_reserves_duplicate_targets(self):
        self.target.mkdir(parents=True)
        (self.target / "keep").write_bytes(b"original")
        self.make_run("one")
        self.make_run("two")
        preview = self.invoke()
        for suffix in ("_02", "_03"):
            self.assertIn(self.target.name + suffix, preview)
        self.invoke("--apply")
        self.assertEqual((self.target / "keep").read_bytes(), b"original")
        self.assertFalse(list(self.runs.iterdir()))
        for suffix in ("_02", "_03"):
            output = self.target.with_name(self.target.name + suffix)
            relative = "stems/愛言葉_III_vocals.wav"
            self.assertEqual((output / relative).read_bytes(), b"vocals")
            self.assertFalse((output / "stems/decoded_audio").exists())
            self.assertEqual((output / "log.txt").read_bytes(), b"log")
            data = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(data["input"]["path"], "/project/input/愛言葉  III.mp3")
            self.assertEqual(data["output_dir"], str(output))
            self.assertEqual(data["log"], "/project/" + output.relative_to(self.root).as_posix() + "/log.txt")
            self.assertEqual(data["outputs"], [str(output / relative), relative])

    def test_reject_conflicting_stems_and_unsafe_model(self):
        old = self.make_run()
        duplicate = old / "stems/decoded_audio_vocals.wav"
        duplicate.write_bytes(b"duplicate")
        other = self.make_run("unsafe")
        manifest = other / "manifest.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["model_id"] = "../../outside"
        manifest.write_text(json.dumps(data), encoding="utf-8")
        self.invoke("--apply")
        self.assertEqual(duplicate.read_bytes(), b"duplicate")
        self.assertTrue(manifest.exists())
        self.assertFalse((self.root / "outputs").exists())

    def test_failed_manifest_replace_restores_source(self):
        old = self.make_run()
        before = (old / "manifest.json").read_bytes()
        with patch.object(Path, "replace", side_effect=OSError("write failed")), redirect_stdout(io.StringIO()):
            self.assertEqual(organize_runs.main(["--apply"], root=self.root), 1)
        self.assertEqual((old / "manifest.json").read_bytes(), before)
        self.assertEqual((old / "stems/decoded_audio/decoded_audio_vocals.wav").read_bytes(), b"vocals")
        self.assertFalse(self.target.exists())

    def test_unicode_and_control_characters(self):
        self.assertEqual(organize_runs._safe_stem(" .-爱言叶III  ミク 2026.- "), "爱言叶III_ミク_2026")
        self.assertEqual(organize_runs._safe_stem('中/\\:*?"<>|\0文'), "中_文")
        self.assertEqual(organize_runs._safe_stem("界" * 60), "界" * 48)
        self.assertEqual(organize_runs._safe_stem("../"), "audio")

    def test_running_job_and_unrelated_file_are_untouched(self):
        old = self.make_run()
        manifest = old / "manifest.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["status"] = "running"
        manifest.write_text(json.dumps(data), encoding="utf-8")
        (self.runs / "keep").write_bytes(b"keep")
        self.assertIn("运行", self.invoke("--apply"))
        self.assertTrue(manifest.exists())
        self.assertEqual((self.runs / "keep").read_bytes(), b"keep")
        self.assertFalse((self.root / "outputs").exists())
