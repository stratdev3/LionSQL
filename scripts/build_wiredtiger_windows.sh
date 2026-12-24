#!/usr/bin/env bash
set -euo pipefail

# Keep the previous entry point, but do not cross-build a different WT variant.
case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*)
        SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
        exec python "${SCRIPT_DIR}/build_wiredtiger.py" "$@"
        ;;
    *)
        echo "Build Windows WiredTiger on Windows with MSVC; see doc/BUILD_FROM_SOURCE.md." >&2
        exit 1
        ;;
esac
