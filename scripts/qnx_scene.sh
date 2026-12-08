#!/usr/bin/env bash
# Switch the QNX guest between SpotOn's two scenes. The binaries are the same; only the
# configuration differs: regenerate spoton.conf from the scene's YAML, copy it to the
# guest, and restart the three processes there so that they read it.
#
#   drone    config/spoton.yaml   4 spray nozzles, PX4 SIH over a field
#   sorter   config/sorter.yaml   8 air jets, the belt simulator (docs/SORTER.md)
#
# Usage: scripts/qnx_scene.sh drone|sorter [slm|sup]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

case "${1:-}" in
  drone)  CONFIG="$ROOT/config/spoton.yaml" ;;
  sorter) CONFIG="$ROOT/config/sorter.yaml" ;;
  *) echo "usage: $0 drone|sorter [slm|sup]" >&2; exit 2 ;;
esac

SPOTON_CONFIG="$CONFIG" "$ROOT/scripts/deploy_qnx.sh" --conf-only
"$ROOT/scripts/qnx_ctl.sh" restart "${2:-slm}"
echo "guest scene: $1 ($CONFIG)"
