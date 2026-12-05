#!/usr/bin/env bash
# Fault injection for the SpotOn experiments (docs/SPEC.md section 10.1). Used as a
# mission hook, for example:  --hook "1:0.5:scripts/fault.sh slay boom"
#
#   fault.sh slay boom|spraysched|bridge     kill a guest process (the supervisor restarts it)
#   fault.sh cpuhog [-n N] [-p PRIO] [-d S]  CPU load on the guest for S seconds (max 60)
#   fault.sh perception-kill                 stop the host detector (E7)
#   fault.sh tel-drop MS                     cut telemetry to the guest for MS milliseconds (E10)
#   fault.sh detflood SECONDS [RATE]         flood the guest with detections (E5)
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/qnx_env.sh"
VENV="${SPOTON_VENV:-$ROOT/host/.venv}"

case "${1:-}" in
  slay)
    case "${2:-}" in boom|spraysched|bridge) ;; *) echo "slay boom|spraysched|bridge" >&2; exit 1 ;; esac
    groot "slay -f -s SIGKILL $2; [ \$? -ge 1 ]"     # slay returns the number of processes it hit
    ;;
  cpuhog)
    shift
    gssh "$GUEST_DIR/bin/cpuhog $*"       # as the normal user: no ability to raise priority
    ;;
  perception-kill)
    pkill -f 'spoton\.perception' || true
    ;;
  tel-drop)
    printf 'drop %s' "${2:?milliseconds}" > /dev/udp/127.0.0.1/14599
    ;;
  detflood)
    PYTHONPATH="$ROOT/host" "$VENV/bin/python" -m spoton.detflood --seconds "${2:?seconds}" \
      --rate "${3:-20000}"
    ;;
  *)
    sed -n '2,10p' "$0" >&2
    exit 1
    ;;
esac
