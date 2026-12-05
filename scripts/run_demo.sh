#!/usr/bin/env bash
# One complete SpotOn flight: PX4 SIH -> relay -> perception -> QNX guest -> recorder
# -> mission -> evaluation. Prints the metrics summary and the run directory.
#
# Usage: scripts/run_demo.sh --profile const5 [--guest-ip IP] [--rerun connect|save|serve]
#        scripts/run_demo.sh --profile const5 --target refsched   # host reference, no guest
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="${SPOTON_VENV:-$ROOT/host/.venv}"
[ -x "$VENV/bin/python" ] || { echo "no Python venv at $VENV: run scripts/setup_host.sh" >&2; exit 1; }

# On WSL keep run data on the Linux filesystem unless told otherwise.
export SPOTON_LOG_DIR="${SPOTON_LOG_DIR:-$ROOT/logs}"
cd "$ROOT"
PYTHONPATH="$ROOT/host" exec "$VENV/bin/python" -m spoton.runner "$@"
