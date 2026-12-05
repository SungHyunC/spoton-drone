#!/usr/bin/env bash
# Build PX4 SITL with the SIH (simulation-in-hardware) quadrotor, headless.
#
# Source build of a pinned tag (docs/SPEC.md section 4.0, method A):
#   https://docs.px4.io/main/en/sim_sih/
# The Python build requirements go into their own venv, so nothing is installed
# system-wide. System packages needed: build-essential cmake ninja-build python3-venv git.
#
# Usage: scripts/px4_build.sh            # clones to ~/PX4-Autopilot if missing
#        PX4_DIR=/path PX4_TAG=v1.18.0 scripts/px4_build.sh
set -euo pipefail

PX4_DIR="${PX4_DIR:-$HOME/PX4-Autopilot}"
PX4_TAG="${PX4_TAG:-v1.18.0}"
PX4_VENV="${PX4_VENV:-$HOME/.venvs/px4}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ ! -d "$PX4_DIR/.git" ]; then
  git clone --depth 1 --branch "$PX4_TAG" --recursive --shallow-submodules -j8 \
    https://github.com/PX4/PX4-Autopilot.git "$PX4_DIR"
fi

if [ ! -x "$PX4_VENV/bin/python" ]; then
  python3 -m venv "$PX4_VENV"
  "$PX4_VENV/bin/pip" install -q --upgrade pip
  "$PX4_VENV/bin/pip" install -q -r "$PX4_DIR/Tools/setup/requirements.txt"
fi

# Keep the build PATH short: on WSL the inherited Windows PATH has spaces and
# parentheses that break some build steps.
export PATH="$PX4_VENV/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
# Build with PX4's Python packages whatever environment the caller has activated. CMake
# takes the interpreter of an active environment (VIRTUAL_ENV, CONDA_PREFIX) before the
# one on PATH. This repository's venv has no kconfiglib, so the configuration would
# fail, and PX4's Makefile deletes the build directory when it does.
export VIRTUAL_ENV="$PX4_VENV"
unset CONDA_PREFIX PYTHONPATH PYTHONHOME

cd "$PX4_DIR"
echo "PX4 $(git describe --tags) in $PX4_DIR"

# SpotOn patches (each file explains itself in its header):
#   hil_state_time_usec.patch      one-line backport from PX4 main: timestamp the ground truth
#   sih_rtk_grade_sensors.patch    assumption: RTK-grade GNSS and a vibration-isolated IMU
#   sih_realtime_pacing.patch      keep the simulated clock in step with real time
PATCHES="hil_state_time_usec sih_rtk_grade_sensors sih_realtime_pacing"
applied() { patch -p1 -R --dry-run -s < "$ROOT/third_party/px4/$1.patch" > /dev/null 2>&1; }
all_applied=1
for p in $PATCHES; do applied "$p" || all_applied=0; done
if [ "$all_applied" = 1 ]; then
  echo "SpotOn patches: already applied"
else
  # Start again from the tag's files, so that a patch that has changed replaces its
  # older version.
  for p in $PATCHES; do sed -n 's|^+++ b/||p' "$ROOT/third_party/px4/$p.patch"; done |
    sort -u | xargs git checkout -q --
  for p in $PATCHES; do
    patch -p1 -s < "$ROOT/third_party/px4/$p.patch"
    echo "patch $p: applied"
  done
fi
make px4_sitl_sih
ls -la build/px4_sitl_sih/bin/px4
