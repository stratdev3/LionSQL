# Building LionSQL and WiredTiger from source

Production builds compile the native WiredTiger library before compiling LionSQL.
No WiredTiger DLL, static archive or generated header is stored in this repository.
The Go build deliberately fails if the native library has not been built.
The pure-Go build remains available without this native dependency.

## Source revision

`scripts/wiredtiger-source.json` identifies the official upstream repository and
the full commit for WiredTiger 11.3.1. `scripts/build_wiredtiger.py` fetches that
commit into a fresh temporary checkout, verifies HEAD, builds only the library
target and copies the resulting library and headers into the ignored directory
`pkg/storage/wiredtiger/lib/<os>_<arch>/`. It also writes `SOURCE.json` there.
The builder has no third-party Python dependencies and does not install tools.

The build disables optional compression, encryption, cloud storage, Python API
and test integrations. In particular it does not fetch Catch2 or cloud SDKs.
Two explicit configuration adjustments are applied to the temporary upstream
checkout: require only the Python interpreter, and enable the Windows shared
library instead of the upstream forced static library. No database engine source
files are patched. An unexpected patch location stops the build.

This establishes a build from source, not a claim of bit-for-bit reproducibility.
Compilers, system libraries and container base images are prerequisites; they are
not bootstrapped from source by this project.

## Linux and macOS

Install/approve these prerequisites through your usual package policy:

- Go 1.26 or newer, Git, Python 3.10 or newer, CMake and Ninja.
- A native C/C++ toolchain: GCC/build-essential on Linux or Xcode Command Line
  Tools on macOS.

Do not install a WiredTiger binary package from apt or Homebrew for this build.

```sh
python3 scripts/build_wiredtiger.py
CGO_ENABLED=1 go build -tags wiredtiger -buildvcs=false -o bin/lionsql ./cmd/lionsql
CGO_ENABLED=1 go test -tags wiredtiger -count=1 ./pkg/storage/wiredtiger/...
```

Both amd64 and arm64 are supported natively. Build each architecture on a matching
host, runner or container; setting GOARCH alone is not sufficient for native C
code. The macOS executable links the freshly built static archive and does not
depend on a Homebrew WiredTiger dylib at runtime.

The old Linux shell entry point delegates to the same builder. Its former
`[version] [architecture]` arguments are replaced by the shared command options;
change the source manifest to update WiredTiger.

## Windows amd64

Use an x64 Visual Studio developer shell with MSVC, plus Git, Python 3.10+, CMake
and Ninja on PATH. Go's cgo integration additionally needs a compatible GCC
toolchain, for example the MinGW installation already used by the CI runners.

```powershell
python scripts/build_wiredtiger.py
if ($LASTEXITCODE -ne 0) { throw 'WiredTiger source build failed' }
$env:CGO_ENABLED = '1'
$env:CC = 'gcc'
go build -tags wiredtiger -buildvcs=false -o bin/lionsql.exe ./cmd/lionsql
if ($LASTEXITCODE -ne 0) { throw 'LionSQL build failed' }
```

MSVC builds `wiredtiger.dll` with the static CRT. The Go executable embeds this
newly built DLL. No MinGW import library is needed because LionSQL resolves the
WiredTiger entry points dynamically. The Windows ZIP contains only the executable;
users do not need to supply a separate DLL. At startup, the executable extracts
the embedded library to `%LOCALAPPDATA%\LionSQL\bin\wiredtiger.dll` when needed,
then loads it from disk. This is a single-file distribution, not an in-memory DLL
loader. CI checks extraction from the EXE in a fresh directory/cache and compares
the extracted DLL with the one compiled from source. It also requires the native
WiredTiger storage diagnostic to pass using that standalone executable.
Windows ARM64 and cross-compilation of WiredTiger from Unix are not supported by
this builder. Use the native Windows CI job for Windows release artifacts.

## Docker and CI

The Dockerfile compiles WiredTiger in its builder stage before building LionSQL.
`.dockerignore` excludes local native outputs so a copied precompiled library
cannot overwrite the one just built inside the image. Multi-platform builds run
the source compilation separately for each platform.

All workflows using `-tags wiredtiger` first invoke the shared local action
`.github/actions/build-wiredtiger`. The source-build verification workflow builds
and exercises the storage backend on Linux, macOS and Windows. It uploads build
outputs as artifacts; it never commits generated libraries or pushes to `main`.

After a successful job, open its workflow run and use the download link in the
job summary or the **Artifacts** section. GitHub sign-in is required. Artifact
names include the version from `pkg/config/version.go` and the target platform,
for example `lionsql-v0.98.0-windows-amd64.zip`. The executable inside also carries
that name and version (`lionsql-v0.98.0-windows-amd64.exe`). Windows downloads contain
only that executable, with WiredTiger already embedded inside.
Linux/macOS downloads contain a versioned `.tar.gz`; extract it to preserve the
executable permission. Build artifacts are uploaded only after the storage tests
pass, and remain available for the repository's configured retention period.

The legacy multi-platform `scripts/release.sh` requires source-built native
bundles for its cross targets. It checks their source revision and expected files
with `--check-output <os>_<arch>` before linking. These local metadata checks are
not signatures or independent attestations. Prefer the native jobs in
`release.yml`; the local script does not download precompiled libraries when a
target bundle is missing.

### Publishing a versioned release

Use **Release Multi-Platform Binaries with WiredTiger** to build and publish the
three native executables (Linux amd64, macOS arm64, Windows amd64), the Debian
package and Docker images. For a manual run, select the branch containing the
changes and enter `tag_name`, for example `v0.99.2`. The version is resolved once:
the explicit input takes priority, then a selected Git tag, then `Version` in
`pkg/config/version.go`. A branch name is never used as a version.

All jobs check out the same resolved commit and inject the same version, commit
and UTC build time. An existing release tag must point to that commit; otherwise
the workflow fails before building. A new release tag is created on the compiled
commit, including when a feature branch was selected for the manual run.

For `v0.99.2`, artifact names are `lionsql-v0.99.2-linux-amd64`,
`lionsql-v0.99.2-darwin-arm64` and `lionsql-v0.99.2-windows-amd64`. Executable names
match, with `.exe` on Windows; the Windows release archive is
`lionsql-v0.99.2-windows-amd64.zip` and the Debian package is
`lionsql_0.99.2_amd64.deb`. The executable's `version` output is checked before
upload. Homebrew URLs and Docker tags use the same release version. Docker
replaces `+` in SemVer build metadata with `_` to form a valid image tag.
Prereleases do not update Homebrew or Docker's `latest`/major-minor tags; draft
releases do not publish Docker images.

## Existing source checkout / offline build

```sh
python3 scripts/build_wiredtiger.py --source-dir /path/to/wiredtiger
```

The supplied directory must be a Git checkout containing the manifest's commit.
The builder creates a separate checkout of that exact commit; local modifications
are neither used nor changed. No network fetch is performed in this mode.
Use `--jobs N` to limit compilation parallelism.

Run the builder's regression tests without downloading or compiling anything:

```sh
python3 -m unittest discover -s scripts -p 'test_build_wiredtiger.py' -v
```
