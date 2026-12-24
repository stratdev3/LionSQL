#!/usr/bin/env bash
set -euo pipefail

# Native builds share the same implementation as CI, Docker and macOS.
# For another architecture, run in a container/runner for that architecture.
if [ "$(uname -s)" != "Linux" ]; then
    echo "Run this script on Linux, or use scripts/build_wiredtiger.py for the host platform." >&2
    exit 1
fi
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "${SCRIPT_DIR}/build_wiredtiger.py" "$@"
