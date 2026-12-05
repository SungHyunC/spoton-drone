#!/usr/bin/env bash
# Start or stop PX4 SITL with the SIH quadrotor (headless, no Gazebo).
#
# The launch command is the one the PX4 make target `px4_sitl_sih sihsim_quadx`
# runs: PX4_SIM_MODEL=sihsim_quadx PX4_SIMULATOR=sihsim bin/px4
# PX4 runs as a daemon (-d); its console output goes to logs/px4.log.
#
# Usage: scripts/px4_sih.sh start|stop|status
# Env:   PX4_DIR (default ~/PX4-Autopilot), SIH_WIND_N / SIH_WIND_E (m/s, optional)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PX4_DIR="${PX4_DIR:-$HOME/PX4-Autopilot}"
BUILD="$PX4_DIR/build/px4_sitl_sih"
LOG_DIR="${SPOTON_LOG_DIR:-$ROOT/logs}"
PIDFILE="$LOG_DIR/px4.pid"

is_running() { [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; }

case "${1:-}" in
  start)
    [ -x "$BUILD/bin/px4" ] || { echo "PX4 not built: run scripts/px4_build.sh" >&2; exit 1; }
    if is_running; then echo "PX4 already running (pid $(cat "$PIDFILE"))"; exit 0; fi
    mkdir -p "$LOG_DIR"
    cd "$BUILD/src/modules/simulation/simulator_sih"
    # Real-time factor must stay 1: the QNX guest runs on wall-clock time.
    PX4_SIM_MODEL=sihsim_quadx PX4_SIMULATOR=sihsim PX4_SIM_SPEED_FACTOR=1 \
      nohup "$BUILD/bin/px4" -d > "$LOG_DIR/px4.log" 2>&1 &
    echo $! > "$PIDFILE"
    for _ in $(seq 1 100); do
      if grep -q "Startup script returned successfully" "$LOG_DIR/px4.log" 2>/dev/null; then
        echo "PX4 SIH started (pid $(cat "$PIDFILE")), log $LOG_DIR/px4.log"
        exit 0
      fi
      is_running || { echo "PX4 exited during start-up:" >&2; tail -20 "$LOG_DIR/px4.log" >&2; exit 1; }
      sleep 0.2
    done
    echo "PX4 did not finish start-up in 20 s:" >&2; tail -20 "$LOG_DIR/px4.log" >&2; exit 1
    ;;
  stop)
    if is_running; then
      kill "$(cat "$PIDFILE")" 2>/dev/null || true
      for _ in $(seq 1 25); do is_running || break; sleep 0.2; done
      is_running && kill -9 "$(cat "$PIDFILE")" 2>/dev/null || true
    fi
    rm -f "$PIDFILE"
    echo "PX4 stopped"
    ;;
  status)
    if is_running; then echo "running (pid $(cat "$PIDFILE"))"; else echo "stopped"; exit 1; fi
    ;;
  *)
    echo "usage: $0 start|stop|status" >&2; exit 2 ;;
esac
