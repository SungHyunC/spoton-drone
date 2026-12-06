#!/usr/bin/env bash
# Video scene 4 (docs/video/shots.md): one flight at 5 m/s with three faults, each
# injected a third of the way into a lane.
#
#   lane 1  the scheduler is killed while two nozzles are open: the valve driver closes
#           the valves, SLM restarts the scheduler
#   lane 2  the valve driver is killed while two nozzles are open: SLM restarts it, and it
#           closes the valves it finds open
#   lane 3  the detector on the host is stopped: the scheduler finishes its windows and
#           stays closed (fallback "stop")
#
# Afterwards it prints what the supervisor and the processes on the guest logged during
# the flight.
#
# Before: start the viewer (`rerun`) and, in a second terminal, scripts/demo_scene_guest.sh.
# Usage:  scripts/demo_scene_faults.sh [run_demo.sh options]
#         scripts/demo_scene_faults.sh --rerun save  # no viewer: recordings in the run directory
#
# The flights of the video scenes go to experiments/runs_video/ (not committed). They are
# material for the video and not part of the results.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/qnx_env.sh"
FAULT="$ROOT/scripts/fault.sh"
LOG="$GUEST_DIR/spoton.log"

# The guest's log goes on from one flight to the next: remember where it is now.
before="$(groot "awk 'END { print NR }' $LOG")" ||
  { echo "no log on the guest: start the processes with scripts/qnx_ctl.sh start" >&2; exit 1; }

rc=0
"$ROOT/scripts/run_demo.sh" --profile const5 --rerun connect \
  --runs-dir "$ROOT/experiments/runs_video" --label scene-faults \
  --hook "0:0.35:$FAULT slay-open spraysched 2" \
  --hook "1:0.35:$FAULT slay-open boom 2" \
  --hook "2:0.35:$FAULT perception-kill" "$@" || rc=$?

echo
echo "=== the guest's log of this flight (SLM and the three processes)"
groot "awk 'NR > $before' $LOG"
exit "$rc"
