import platform
import io
import shutil
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from scripts.doctor import PROJECT_ROOT, _input_file_count, _project_tool, is_within_project
from scripts.bootstrap import DeploymentError, _archive_parts, _extract_tar, _extract_zip, project_path


class ProjectBoundaryTests(unittest.TestCase):
    def test_project_root_is_within_itself(self):
        root = Path("workspace") / "music_tools"
        self.assertTrue(is_within_project(root, root))

    def test_child_path_is_within_project(self):
        root = Path("workspace") / "music_tools"
        self.assertTrue(is_within_project(root / "runs" / "job-1", root))

    def test_parent_traversal_is_rejected(self):
        root = Path("workspace") / "music_tools"
        self.assertFalse(is_within_project(root / ".." / "outside" / "result.wav", root))

    def test_sibling_with_similar_prefix_is_rejected(self):
        root = Path("workspace") / "music_tools"
        self.assertFalse(is_within_project(Path("workspace") / "music_tools_backup", root))


class ProjectToolTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="doctor-test-", dir=PROJECT_ROOT / "cache"))
        self.addCleanup(shutil.rmtree, self.root)

    def test_linux_project_tool_is_found_before_path_lookup(self):
        binary = self.root / "tooling" / "ffmpeg" / "linux-x86_64" / "bin" / "ffmpeg"
        binary.parent.mkdir(parents=True)
        binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        binary.chmod(0o755)

        with patch("scripts.doctor.platform.system", return_value="Linux"):
            self.assertEqual(_project_tool("ffmpeg", self.root), str(binary.resolve()))

    @unittest.skipUnless(platform.system() == "Linux", "requires Linux symlink behavior")
    def test_tool_link_resolving_outside_project_is_rejected(self):
        external = self.root.parent / (self.root.name + "-outside")
        external.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        external.chmod(0o755)
        self.addCleanup(external.unlink, missing_ok=True)
        binary = self.root / "tooling" / "ffmpeg" / "linux-x86_64" / "bin" / "ffmpeg"
        binary.parent.mkdir(parents=True)
        binary.symlink_to(external)

        with patch("scripts.doctor.platform.system", return_value="Linux"):
            self.assertIsNone(_project_tool("ffmpeg", self.root))


class InputMediaTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="doctor-input-test-", dir=PROJECT_ROOT / "cache"))
        self.addCleanup(shutil.rmtree, self.root)

    def test_input_file_count_includes_video_and_unknown_extensions(self):
        input_dir = self.root / "input"
        nested_dir = input_dir / "nested"
        nested_dir.mkdir(parents=True)
        (input_dir / "song.wav").write_bytes(b"audio")
        (input_dir / "clip.mp4").write_bytes(b"video with audio")
        (input_dir / "clip.mp4:Zone.Identifier").write_text("download metadata", encoding="utf-8")
        (input_dir / ".gitkeep").write_text("", encoding="utf-8")
        (nested_dir / "download.bin").write_bytes(b"unclassified media")

        self.assertEqual(_input_file_count(input_dir, self.root), 3)


class DeploymentBoundaryTests(unittest.TestCase):
    def test_archive_parent_traversal_is_rejected(self):
        with self.assertRaises(DeploymentError):
            _archive_parts("ffmpeg/bin/../../outside")

    def test_archive_drive_path_is_rejected(self):
        with self.assertRaises(DeploymentError):
            _archive_parts("C:/outside/ffmpeg.exe")

    def test_archive_backslash_path_is_rejected(self):
        with self.assertRaises(DeploymentError):
            _archive_parts(r"..\outside\ffmpeg.exe")

    @unittest.skipUnless(platform.system() == "Linux", "requires Linux symlink behavior")
    def test_project_path_rejects_symlink_to_outside_root(self):
        root = Path(tempfile.mkdtemp(prefix="bootstrap-test-", dir=PROJECT_ROOT / "cache"))
        self.addCleanup(shutil.rmtree, root)
        outside = root.parent / (root.name + "-outside")
        outside.mkdir()
        self.addCleanup(shutil.rmtree, outside)
        (root / "linked").symlink_to(outside, target_is_directory=True)

        with self.assertRaises(DeploymentError):
            project_path(root / "linked" / "child", root)

    @unittest.skipUnless(platform.system() == "Linux", "requires Linux symlink behavior")
    def test_tar_extracts_internal_relative_link_and_rejects_escape(self):
        root = Path(tempfile.mkdtemp(prefix="archive-test-", dir=PROJECT_ROOT / "cache"))
        self.addCleanup(shutil.rmtree, root)
        archive = root / "fixture.tar.xz"
        destination = root / "tooling" / "ffmpeg"
        destination.mkdir(parents=True)
        with tarfile.open(archive, mode="w:xz") as bundle:
            payload = b"library contents"
            file_entry = tarfile.TarInfo("ffmpeg-fixture/lib/libsample.so.1")
            file_entry.size = len(payload)
            bundle.addfile(file_entry, io.BytesIO(payload))
            link_entry = tarfile.TarInfo("ffmpeg-fixture/lib/libsample.so")
            link_entry.type = tarfile.SYMTYPE
            link_entry.linkname = "libsample.so.1"
            bundle.addfile(link_entry)
            escape_entry = tarfile.TarInfo("ffmpeg-fixture/lib/libescape.so")
            escape_entry.type = tarfile.SYMTYPE
            escape_entry.linkname = "../../../../outside"
            bundle.addfile(escape_entry)

        with self.assertRaises(DeploymentError):
            _extract_tar(archive, destination, root)
        link = destination / "lib" / "libsample.so"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.read_bytes(), b"library contents")
        self.assertFalse((destination.parent / "outside").exists())

    def test_zip_extracts_from_ffmpeg_distribution_root(self):
        root = Path(tempfile.mkdtemp(prefix="zip-archive-test-", dir=PROJECT_ROOT / "cache"))
        self.addCleanup(shutil.rmtree, root)
        archive = root / "fixture.zip"
        destination = root / "tooling" / "ffmpeg" / "windows-x86_64"
        destination.mkdir(parents=True)
        with zipfile.ZipFile(archive, mode="w") as bundle:
            bundle.writestr("ffmpeg-n9.0-fixture/", "")
            bundle.writestr("ffmpeg-n9.0-fixture/bin/ffmpeg.exe", b"ffmpeg fixture")
            bundle.writestr("ffmpeg-n9.0-fixture/bin/ffprobe.exe", b"ffprobe fixture")

        _extract_zip(archive, destination, root)
        self.assertEqual((destination / "bin" / "ffmpeg.exe").read_bytes(), b"ffmpeg fixture")
        self.assertEqual((destination / "bin" / "ffprobe.exe").read_bytes(), b"ffprobe fixture")


if __name__ == "__main__":
    unittest.main()
