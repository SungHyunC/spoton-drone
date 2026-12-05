#!/usr/bin/env bash
# Create the host Python environment and build the host-side C tests and library.
#
# The venv goes to $SPOTON_VENV if set, otherwise host/.venv. On WSL keep it on
# the Linux filesystem (for example ~/.venvs/spoton): venvs on /mnt/c are slow.
#
# Usage: scripts/setup_host.sh [--gpu]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="${SPOTON_VENV:-$ROOT/host/.venv}"

if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install -q --upgrade pip
fi
"$VENV/bin/pip" install -q -r "$ROOT/host/requirements.txt"
if [ "${1:-}" = "--gpu" ]; then
  "$VENV/bin/pip" install -q -r "$ROOT/host/requirements-gpu.txt"
fi
"$VENV/bin/python" -c "import pymavlink, mavsdk, cv2, numpy, rerun, yaml; print('python deps ok:', 'rerun', rerun.__version__, 'opencv', cv2.__version__)"

make -C "$ROOT/tests" all
