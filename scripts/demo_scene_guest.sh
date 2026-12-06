#!/usr/bin/env bash
# Video scenes 3 and 4 (docs/video/shots.md): the QNX side of a flight, for a second
# terminal next to the Rerun viewer.
#
# Prints the SpotOn processes and their threads (pidin), then follows the valve driver's
# edge stream (/dev/boom/events) until Ctrl-C. When the driver is killed in the faults
# scene the stream ends; it is opened again as soon as the restarted driver is there,
# from the first edge of the new driver (the valves it closes at its start).
#
# Usage: scripts/demo_scene_guest.sh
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/qnx_env.sh"
trap 'exit 0' INT TERM

"$ROOT/scripts/qnx_ctl.sh" threads
echo
echo "=== /dev/boom/events (Ctrl-C to stop)"

# The stream's connection gets a terminal on the guest (ssh -tt), so that the reader
# there ends together with the connection. Without one it would stay behind after
# Ctrl-C until the driver sends it the next edge. Standard input is not passed on:
# Ctrl-C has to reach this script, not the guest.
SSH_OPTS+=(-tt)
skip="-n"            # at the start, skip the edges that are already in the driver's ring
while true; do
  groot "$GUEST_DIR/bin/boomctl events $skip" < /dev/null || true
  echo "--- the edge stream ended: the valve driver went away. Opening it again."
  skip=""
  sleep 0.2
done
