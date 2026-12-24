"""Release identity regressions using temporary local Git repositories only."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import release_metadata as release


class ReleaseMetadataTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.version_file = self.root / "pkg/config/version.go"
        self.version_file.parent.mkdir(parents=True)
        self.version_file.write_text('package config\nvar Version = "0.99.0"\n', encoding="utf-8")
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-qm", "Initial source")
        self.commit = self.git("rev-parse", "HEAD")
        self.env = {"GITHUB_REF_TYPE": "branch", "GITHUB_REF_NAME": "build-wiredtiger-from-source"}

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Release Test", "-c", "user.email=test@example.invalid",
             "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false",
             "-c", "core.hooksPath=/dev/null", *args], cwd=self.root, text=True,
        ).strip()

    def resolve(self, **env):
        return release.resolve_metadata(self.root, {**self.env, **env})

    def test_manual_tag_overrides_feature_branch_and_source_version(self):
        result = self.resolve(INPUT_TAG_NAME="v0.99.2")
        self.assertEqual(result["tag"], "v0.99.2")
        self.assertEqual(result["version"], "0.99.2")
        self.assertEqual(result["commit"], self.commit)

    def test_manual_version_without_v_is_normalized(self):
        self.assertEqual(self.resolve(INPUT_TAG_NAME=" 0.99.2 ")["tag"], "v0.99.2")

    def test_tag_event_uses_tag_instead_of_source_version(self):
        self.git("tag", "v1.0.0")
        result = self.resolve(GITHUB_REF_TYPE="tag", GITHUB_REF_NAME="v1.0.0")
        self.assertEqual(result["version"], "1.0.0")

    def test_branch_without_input_uses_source_version_even_if_branch_looks_like_tag(self):
        for branch in ("main", "build-wiredtiger-from-source", "v7.8.9"):
            with self.subTest(branch=branch):
                self.assertEqual(self.resolve(GITHUB_REF_NAME=branch)["version"], "0.99.0")

    def test_invalid_or_injected_version_is_rejected(self):
        for value in ("feature/name", "v1.2", "v01.2.3", "v1.2.3-01", "v1.2.3-rc..1",
                      "v1.2.3\nextra=value", "v1.2.3;exit 0", "v1.2.3-$(echo injected)"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.resolve(INPUT_TAG_NAME=value)

    def test_missing_source_version_fails_without_historical_fallback(self):
        self.version_file.write_text("package config\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Cannot read Version"):
            self.resolve()

    def test_existing_tag_on_another_commit_is_rejected(self):
        self.git("tag", "v0.99.2")
        self.git("commit", "--allow-empty", "-qm", "Different source")
        with self.assertRaisesRegex(ValueError, "another commit"):
            self.resolve(INPUT_TAG_NAME="v0.99.2")

    def test_annotated_tag_on_same_commit_is_accepted(self):
        self.git("tag", "-a", "v0.99.2", "-m", "Release")
        self.assertEqual(self.resolve(INPUT_TAG_NAME="v0.99.2")["commit"], self.commit)

    def test_any_semver_prerelease_disables_stable_publication(self):
        for version in ("1.0.0-preview.1", "1.0.0-rc.2", "1.0.0-0"):
            result = self.resolve(INPUT_TAG_NAME=version)
            self.assertEqual(result["prerelease"], "true")
            self.assertEqual(result["stable"], "false")

    def test_explicit_prerelease_or_draft_disables_stable_publication(self):
        self.assertEqual(self.resolve(INPUT_PRERELEASE="true")["prerelease"], "true")
        self.assertEqual(self.resolve(INPUT_PRERELEASE="true")["stable"], "false")
        self.assertEqual(self.resolve(INPUT_DRAFT="true")["stable"], "false")
        self.assertEqual(self.resolve()["stable"], "true")

    def test_build_metadata_is_preserved(self):
        result = self.resolve(INPUT_TAG_NAME="v1.2.3+build.5")
        self.assertEqual(result["version"], "1.2.3+build.5")
        self.assertEqual(result["tag"], "v1.2.3+build.5")
        self.assertEqual(result["prerelease"], "false")

    def test_cli_writes_shared_github_outputs(self):
        output = self.root / "github-output"
        with mock.patch.object(release, "ROOT", self.root), \
             mock.patch.object(release, "os", mock.Mock(environ={
                 **self.env, "INPUT_TAG_NAME": "v0.99.2", "GITHUB_OUTPUT": str(output),
             })):
            self.assertEqual(release.main(), 0)
        values = dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())
        self.assertEqual(values["version"], "0.99.2")
        self.assertEqual(values["tag"], "v0.99.2")
        self.assertEqual(values["commit"], self.commit)
        self.assertTrue(values["build_date"].endswith(" UTC"))


if __name__ == "__main__":
    unittest.main()
