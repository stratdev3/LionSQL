#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 3 ]; then
    echo "usage: $0 <version> <darwin_arm64_sha256> <linux_amd64_sha256> [out_path] [asset_prefix] [repository]" >&2
    exit 2
fi

VER="${1#v}"
DARWIN_SHA="$2"
LINUX_SHA="$3"
OUT_PATH="${4:-Formula/lionsql.rb}"
# Keep the legacy local release script compatible with unversioned assets.
ASSET_PREFIX="${5:-lionsql}"
REPOSITORY="${6:-MaroShim/LionSQL}"

mkdir -p "$(dirname "${OUT_PATH}")"
TMP_PATH="${OUT_PATH}.tmp"

cat > "${TMP_PATH}" <<EOF
class Lionsql < Formula
  desc "Autonomous high-concurrency embedded OLTP database engine (PGWire & TDS)"
  homepage "https://github.com/${REPOSITORY}"
  version "${VER}"
  license "Apache-2.0"

  on_macos do
    on_arm do
      url "https://github.com/${REPOSITORY}/releases/download/v${VER}/${ASSET_PREFIX}-darwin-arm64"
      sha256 "${DARWIN_SHA}"

      def install
        bin.install "${ASSET_PREFIX}-darwin-arm64" => "lionsql"
      end
    end
  end

  on_linux do
    on_intel do
      url "https://github.com/${REPOSITORY}/releases/download/v${VER}/${ASSET_PREFIX}-linux-amd64"
      sha256 "${LINUX_SHA}"

      def install
        bin.install "${ASSET_PREFIX}-linux-amd64" => "lionsql"
      end
    end
  end

  def post_install
    (var/"lionsql").mkpath
  end

  service do
    run [opt_bin/"lionsql", "-data-dir", var/"lionsql", "-pg", ":5433", "-tds", ":1433", "-http", ":8090"]
    keep_alive true
    working_dir var/"lionsql"
    log_path var/"log/lionsql.log"
    error_log_path var/"log/lionsql.log"
  end

  test do
    assert_match "v#{version}", shell_output("#{bin}/lionsql version")
  end
end
EOF

mv "${TMP_PATH}" "${OUT_PATH}"
echo "Generated ${OUT_PATH} (v${VER})"
