#!/usr/bin/env python3
"""Build LionSQL's native WiredTiger dependency from the reviewed source revision.

Uses Python's standard library only. Requires Git, CMake, Ninja and a native C/C++
toolchain; it never installs tools or falls back to precompiled libraries.
"""

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
MANIFEST = Path(__file__).with_name("wiredtiger-source.json")
TARGETS = ("linux_amd64", "linux_arm64", "darwin_amd64", "darwin_arm64", "windows_amd64")


def run(args, cwd=None, capture=False):
    args = [str(arg) for arg in args]
    print("+ " + " ".join(args), flush=True)
    result = subprocess.run(
        args, cwd=cwd, check=True, text=True,
        stdout=subprocess.PIPE if capture else None,
    )
    return result.stdout.strip() if capture else None


def host_target():
    system = {"Linux": "linux", "Darwin": "darwin", "Windows": "windows"}.get(
        platform.system()
    )
    arch = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(
        platform.machine().lower()
    )
    if system is None or arch is None or (system == "windows" and arch != "amd64"):
        raise RuntimeError("Supported native targets: Linux/macOS amd64/arm64 and Windows amd64")
    for key, actual in (("GOOS", system), ("GOARCH", arch)):
        if os.environ.get(key, actual) != actual:
            raise RuntimeError(f"{key} does not match this host; build WiredTiger on the target platform")
    return system, arch


def replace_once(path, old, new):
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise RuntimeError(f"Expected exactly one patch location in {path}")
    path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def prepare_source(source, system):
    # The C library does not use Python's C API. Upstream 11.3.1 unconditionally
    # requires Python development libraries even with ENABLE_PYTHON=OFF.
    replace_once(
        source / "cmake/configs/base.cmake",
        "source_python3_package(python_libs python_version python_executable)",
        "find_package(Python3 COMPONENTS Interpreter REQUIRED)\n"
        "set(python_version ${Python3_VERSION})\n"
        "set(python_executable ${Python3_EXECUTABLE})",
    )
    if system == "windows":
        # Upstream forces a static MSVC build. LionSQL loads a DLL dynamically.
        config = source / "cmake/configs/x86/windows/config.cmake"
        replace_once(config, 'set(ENABLE_STATIC ON CACHE BOOL "" FORCE)',
                     'set(ENABLE_STATIC OFF CACHE BOOL "" FORCE)')
        replace_once(config, 'set(ENABLE_SHARED OFF CACHE BOOL "" FORCE)',
                     'set(ENABLE_SHARED ON CACHE BOOL "" FORCE)')


def clean_output(destination):
    # Only remove the generated target directory inside this checkout.
    root = ROOT.resolve()
    resolved = destination.resolve()
    expected_parent = root / "pkg/storage/wiredtiger/lib"
    if resolved.parent != expected_parent or destination.is_symlink():
        raise RuntimeError(f"Refusing to remove unexpected output directory: {destination}")
    if destination.exists():
        shutil.rmtree(destination)


def load_manifest():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    commit = manifest["commit"]
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise RuntimeError("The WiredTiger source manifest must contain a full commit ID")
    if manifest["repository"] != "https://github.com/wiredtiger/wiredtiger.git":
        raise RuntimeError("Unexpected WiredTiger repository in source manifest")
    return manifest


def check_output(target):
    manifest = load_manifest()
    directory = ROOT / "pkg/storage/wiredtiger/lib" / target
    metadata = json.loads((directory / "SOURCE.json").read_text(encoding="utf-8"))
    if metadata != {**manifest, "target": target}:
        raise RuntimeError(f"Source build metadata for {target} does not match the manifest")
    library = "wiredtiger.dll" if target.startswith("windows_") else "libwiredtiger.a"
    for relative in (library, "include/wiredtiger.h", "include/wiredtiger_ext.h"):
        path = directory / relative
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"Missing source build output: {path}")
    print(f"Source build bundle available: {target} ({manifest['commit']})")


def build(args):
    manifest = load_manifest()
    commit = manifest["commit"]
    system, arch = host_target()
    destination = ROOT / "pkg/storage/wiredtiger/lib" / f"{system}_{arch}"
    # A failed rebuild must not leave the previous library available to go build.
    clean_output(destination)
    for tool in ("git", "cmake", "ninja") + (("cl",) if system == "windows" else ()):
        if shutil.which(tool) is None:
            raise RuntimeError(f"Missing required tool: {tool}. See doc/BUILD_FROM_SOURCE.md")

    workspace = ROOT / "build/wiredtiger"
    workspace.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"{system}_{arch}-", dir=workspace,
                                     ignore_cleanup_errors=True) as work:
        work = Path(work)
        source, binary_dir = work / "source", work / "build"
        if args.source_dir:
            local = args.source_dir.resolve(strict=True)
            # Copy committed files into a separate checkout; never patch the caller's tree.
            run(["git", "clone", "--no-hardlinks", "--no-checkout", "--", local, source])
        else:
            source.mkdir()
            run(["git", "init", source])
            run(["git", "-C", source, "fetch", "--depth", "1", manifest["repository"], commit])
        run(["git", "-C", source, "checkout", "--detach", commit])
        if run(["git", "-C", source, "rev-parse", "HEAD"], capture=True) != commit:
            raise RuntimeError("WiredTiger source revision does not match the manifest")
        prepare_source(source, system)

        flags = [
            "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_POLICY_VERSION_MINIMUM=3.10",
            f"-DWT_ARCH={'x86' if arch == 'amd64' else 'aarch64'}", f"-DWT_OS={system}",
            f"-DENABLE_STATIC={'OFF' if system == 'windows' else 'ON'}",
            f"-DENABLE_SHARED={'ON' if system == 'windows' else 'OFF'}",
            "-DWITH_PIC=ON", "-DENABLE_STRICT=OFF", "-DHAVE_ATTACH=OFF",
            "-DHAVE_UNITTEST=OFF", "-DHAVE_UNITTEST_ASSERTS=OFF",
            "-DFETCHCONTENT_FULLY_DISCONNECTED=ON", f"-DPython3_EXECUTABLE={sys.executable}",
        ]
        # Disable optional integrations, including those that download other projects.
        flags += [f"-DENABLE_{name}=OFF" for name in (
            "PYTHON", "SNAPPY", "LZ4", "ZLIB", "ZSTD", "IAA", "SODIUM", "MEMKIND",
            "S3", "GCP", "AZURE", "LAZYFS", "CPPSUITE", "MODEL", "LLVM", "ANTITHESIS",
        )]
        if system == "windows":
            flags += [
                f"-DCMAKE_TOOLCHAIN_FILE={source / 'cmake/toolchains/cl.cmake'}",
                "-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded", "-DDYNAMIC_CRT=OFF",
                f"-DCMAKE_SHARED_LINKER_FLAGS=/DEF:\"{source / 'cmake/configs/wiredtiger.def'}\"",
            ]
        run(["cmake", "-S", source, "-B", binary_dir, "-G", "Ninja", *flags])
        target = "wiredtiger_shared" if system == "windows" else "wiredtiger_static"
        run(["cmake", "--build", binary_dir, "--config", "Release", "--target", target,
             "--parallel", str(args.jobs)])

        library = "wiredtiger.dll" if system == "windows" else "libwiredtiger.a"
        outputs = {
            library: binary_dir / library,
            "include/wiredtiger.h": binary_dir / "include/wiredtiger.h",
            "include/wiredtiger_ext.h": source / "src/include/wiredtiger_ext.h",
        }
        for path in outputs.values():
            if not path.is_file() or path.stat().st_size == 0:
                raise RuntimeError(f"Expected build output not found: {path}")
        # Stage a complete bundle before making it available to the Go build.
        staged = work / "bundle"
        for relative, path in outputs.items():
            output = staged / relative
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, output)
        (staged / "SOURCE.json").write_text(
            json.dumps({**manifest, "target": f"{system}_{arch}"}, indent=2) + "\n",
            encoding="utf-8",
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staged), str(destination))
    print(f"Built WiredTiger {manifest['version']} ({commit}) from source: {destination}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path,
                        help="Existing WiredTiger Git checkout containing the pinned commit (no network)")
    parser.add_argument("--jobs", type=int, default=min(os.cpu_count() or 2, 8))
    parser.add_argument("--check-output", choices=TARGETS,
                        help="Check an existing source build bundle before cross-linking; do not build")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    try:
        if args.check_output:
            check_output(args.check_output)
        else:
            build(args)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"WiredTiger source build failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
