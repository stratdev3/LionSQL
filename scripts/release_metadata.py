#!/usr/bin/env python3
"""Resolve one validated release identity for every job (standard library only)."""

import datetime
import os
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-(?P<prerelease>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)


def resolve_metadata(root, env):
    candidate = env.get("INPUT_TAG_NAME", "").strip()
    if not candidate and env.get("GITHUB_REF_TYPE") == "tag":
        candidate = env.get("GITHUB_REF_NAME", "")
    if not candidate:
        source = (root / "pkg/config/version.go").read_text(encoding="utf-8")
        match = re.search(r'^var Version = "([^"]+)"', source, re.MULTILINE)
        if not match:
            raise ValueError("Cannot read Version from pkg/config/version.go")
        candidate = match[1]

    version = candidate.removeprefix("v")
    match = SEMVER.fullmatch(version)
    if not match:
        raise ValueError(f"Invalid release version: {candidate!r}; expected vX.Y.Z or X.Y.Z")
    prerelease = match["prerelease"]
    if prerelease and any(part.isdigit() and len(part) > 1 and part[0] == "0"
                          for part in prerelease.split(".")):
        raise ValueError("Numeric prerelease identifiers must not have leading zeroes")
    if len(version) > 128:
        raise ValueError("Release version exceeds Docker's 128-character tag limit")

    tag = f"v{version}"
    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=root, text=True,
    ).strip()
    existing = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}"],
        cwd=root, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if existing.returncode not in (0, 1):
        raise RuntimeError(f"Cannot inspect release tag {tag}: {existing.stderr.strip()}")
    if existing.returncode == 0 and existing.stdout.strip() != commit:
        raise ValueError(
            f"Tag {tag} points to another commit. Select that tag as the workflow ref "
            "or choose a new release version for this branch."
        )

    is_prerelease = bool(prerelease) or env.get("INPUT_PRERELEASE") == "true"
    return {
        "tag": tag,
        "version": version,
        "commit": commit,
        "build_date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "prerelease": str(is_prerelease).lower(),
        "stable": str(not is_prerelease and env.get("INPUT_DRAFT") != "true").lower(),
    }


def main():
    try:
        metadata = resolve_metadata(ROOT, os.environ)
        output = "".join(f"{key}={value}\n" for key, value in metadata.items())
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
                handle.write(output)
        print(output, end="")
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Release metadata failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
