#!/usr/bin/env bash
# Fetch the MAVLink C library v2 (header only) used by qnx/bridge/tel_parse.c.
# The headers are generated code under the MIT license (github.com/mavlink/mavlink,
# COPYING). They are pinned to one commit and not committed to this repository.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="$ROOT/third_party/mavlink/c_library_v2"
COMMIT=1a82fdbcbb05c6b6004056fec99c99d700e079b6

if [ -f "$DEST/common/mavlink.h" ] && [ "$(git -C "$DEST" rev-parse HEAD 2>/dev/null)" = "$COMMIT" ]; then
  echo "mavlink c_library_v2 already at $COMMIT"
  exit 0
fi
rm -rf "$DEST"
mkdir -p "$DEST"
git -C "$DEST" init -q
git -C "$DEST" remote add origin https://github.com/mavlink/c_library_v2.git
git -C "$DEST" fetch -q --depth 1 origin "$COMMIT"
git -C "$DEST" checkout -q FETCH_HEAD
echo "mavlink c_library_v2 at $(git -C "$DEST" rev-parse HEAD) in $DEST"
