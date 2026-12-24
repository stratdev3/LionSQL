"""Source-build integrity regressions. No downloads or real compilers are used."""

import argparse
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import build_wiredtiger as builder


class SourceBuildTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.manifest = {
            "repository": "https://github.com/wiredtiger/wiredtiger.git",
            "version": "11.3.1",
            "commit": "05c56015a42154ac8145366678a4f8eb419b5933",
        }
        manifest_path = self.root / "manifest.json"
        manifest_path.write_text(json.dumps(self.manifest), encoding="utf-8")
        for patch in (mock.patch.object(builder, "ROOT", self.root),
                      mock.patch.object(builder, "MANIFEST", manifest_path),
                      mock.patch.dict(os.environ, {}, clear=True)):
            patch.start()
            self.addCleanup(patch.stop)
        self.commands = []
        self.missing_header = False
        self.wrong_commit = False
        self.compile_fails = False

    def fake_run(self, args, cwd=None, capture=False):
        args = [str(arg) for arg in args]
        self.commands.append(args)
        if args[:2] == ["git", "clone"]:
            Path(args[-1]).mkdir(parents=True)
        if "rev-parse" in args:
            return "0" * 40 if self.wrong_commit else self.manifest["commit"]
        if args[:2] == ["cmake", "-S"]:
            source = Path(args[2])
            self.binary_dir = Path(args[args.index("-B") + 1])
            self.binary_dir.mkdir()
            extension = source / "src/include/wiredtiger_ext.h"
            extension.parent.mkdir(parents=True)
            extension.write_text("extension header", encoding="utf-8")
        if args[:2] == ["cmake", "--build"]:
            if self.compile_fails:
                raise subprocess.CalledProcessError(1, args)
            (self.binary_dir / "libwiredtiger.a").write_bytes(b"new archive")
            if not self.missing_header:
                (self.binary_dir / "include").mkdir()
                (self.binary_dir / "include/wiredtiger.h").write_text("new header", encoding="utf-8")

    def build(self, source_dir=None):
        args = argparse.Namespace(source_dir=source_dir, jobs=2)
        with mock.patch.object(builder, "host_target", return_value=("linux", "amd64")), \
             mock.patch.object(builder.shutil, "which", return_value="available"), \
             mock.patch.object(builder, "prepare_source"), \
             mock.patch.object(builder, "run", side_effect=self.fake_run):
            builder.build(args)

    @property
    def output(self):
        return self.root / "pkg/storage/wiredtiger/lib/linux_amd64"

    def test_build_fetches_exact_commit_and_produces_complete_bundle(self):
        self.build()
        fetches = [args for args in self.commands if "fetch" in args]
        self.assertEqual(len(fetches), 1)
        self.assertEqual(fetches[0][-2:], [self.manifest["repository"], self.manifest["commit"]])
        self.assertEqual((self.output / "libwiredtiger.a").read_bytes(), b"new archive")
        builder.check_output("linux_amd64")

    def test_wrong_revision_stops_before_cmake(self):
        self.wrong_commit = True
        with self.assertRaisesRegex(RuntimeError, "revision"):
            self.build()
        self.assertFalse(any(args[0] == "cmake" for args in self.commands))
        self.assertFalse(self.output.exists())

    def test_failed_compile_removes_stale_bundle(self):
        self.output.mkdir(parents=True)
        (self.output / "libwiredtiger.a").write_bytes(b"old archive")
        self.compile_fails = True
        with self.assertRaises(subprocess.CalledProcessError):
            self.build()
        self.assertFalse(self.output.exists())

    def test_missing_header_does_not_publish_partial_library(self):
        self.missing_header = True
        with self.assertRaisesRegex(RuntimeError, "Expected build output"):
            self.build()
        self.assertFalse(self.output.exists())

    def test_local_checkout_mode_never_fetches(self):
        source = self.root / "existing-source"
        source.mkdir()
        sentinel = source / "uncommitted.txt"
        sentinel.write_text("leave untouched", encoding="utf-8")
        self.build(source)
        self.assertFalse(any("fetch" in args for args in self.commands))
        self.assertTrue(any(args[:2] == ["git", "clone"] for args in self.commands))
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "leave untouched")

    def test_cleanup_refuses_directory_outside_generated_target(self):
        protected = self.root / "important"
        protected.mkdir()
        sentinel = protected / "keep.txt"
        sentinel.write_text("keep", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "unexpected output"):
            builder.clean_output(protected)
        self.assertTrue(sentinel.is_file())

    def test_cross_target_is_rejected(self):
        with mock.patch.object(builder.platform, "system", return_value="Linux"), \
             mock.patch.object(builder.platform, "machine", return_value="x86_64"), \
             mock.patch.dict(os.environ, {"GOARCH": "arm64"}):
            with self.assertRaisesRegex(RuntimeError, "GOARCH"):
                builder.host_target()

    def test_stale_source_metadata_is_rejected(self):
        self.build()
        metadata = {**self.manifest, "commit": "0" * 40, "target": "linux_amd64"}
        (self.output / "SOURCE.json").write_text(json.dumps(metadata), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "does not match"):
            builder.check_output("linux_amd64")

    def test_missing_or_ambiguous_patch_is_rejected_without_writing(self):
        config = self.root / "config.cmake"
        for contents in ("unrelated", "needle\nneedle"):
            config.write_text(contents, encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "exactly one"):
                builder.replace_once(config, "needle", "replacement")
            self.assertEqual(config.read_text(encoding="utf-8"), contents)

    def test_upstream_patches_do_not_modify_engine_sources(self):
        base = self.root / "cmake/configs/base.cmake"
        base.parent.mkdir(parents=True)
        base.write_text("source_python3_package(python_libs python_version python_executable)",
                        encoding="utf-8")
        config = self.root / "cmake/configs/x86/windows/config.cmake"
        config.parent.mkdir(parents=True)
        config.write_text('set(ENABLE_STATIC ON CACHE BOOL "" FORCE)\n'
                          'set(ENABLE_SHARED OFF CACHE BOOL "" FORCE)', encoding="utf-8")
        engine = self.root / "src/engine.c"
        engine.parent.mkdir()
        engine.write_bytes(b"unchanged engine")
        builder.prepare_source(self.root, "windows")
        self.assertEqual(engine.read_bytes(), b"unchanged engine")
        self.assertIn("COMPONENTS Interpreter REQUIRED", base.read_text(encoding="utf-8"))
        self.assertIn('ENABLE_SHARED ON', config.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
