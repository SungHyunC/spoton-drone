#!/usr/bin/env bash
# Video scene 3 (docs/video/shots.md): one flight that brakes from 7 to 3 m/s inside
# every lane, shown live in the Rerun viewer.
#
# Before: start the viewer (`rerun`) and, in a second terminal, scripts/demo_scene_guest.sh.
# Usage:  scripts/demo_scene_run.sh [run_demo.sh options]
#         scripts/demo_scene_run.sh --rerun save     # no viewer: recordings in the run directory
#
# The flights of the video scenes go to experiments/runs_video/ (not committed). They are
# material for the video and not part of the results.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

exec "$ROOT/scripts/run_demo.sh" --profile step7to3 --rerun connect \
  --runs-dir "$ROOT/experiments/runs_video" --label scene-run "$@"
