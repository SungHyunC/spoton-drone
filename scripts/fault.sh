#!/usr/bin/env bash
# Fault injection for the SpotOn experiments (docs/SPEC.md section 10.1). Used as a
# mission hook, for example:  --hook "1:0.5:scripts/fault.sh slay boom"
#
#   fault.sh slay boom|spraysched|bridge     kill a guest process (the supervisor restarts it)
#   fault.sh slay-open boom|spraysched [NOZZLES [SECONDS]]
#                                            kill it when NOZZLES (default 2) nozzles are open
#   fault.sh hang-open [SECONDS [NOZZLES]]   freeze the scheduler for SECONDS (default 0.3)
#                                            when NOZZLES (default 2) nozzles are open
#   fault.sh cpuhog [-n N] [-p PRIO] [-d S]  CPU load on the guest for S seconds (max 60)
#   fault.sh perception-kill                 kill the host detector (E7)
#   fault.sh tel-drop MS                     cut telemetry to the guest for MS milliseconds (E10)
#   fault.sh tel-drop-open MS [NOZZLES]      the same cut, at the moment NOZZLES (default 2) nozzles
#                                            are open together (E10, variant over-weed)
#   fault.sh detflood SECONDS [RATE]         flood the guest with detections (E5)
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/qnx_env.sh"
VENV="${SPOTON_VENV:-$ROOT/host/.venv}"

case "${1:-}" in
  slay)
    case "${2:-}" in boom|spraysched|bridge) ;; *) echo "slay boom|spraysched|bridge" >&2; exit 1 ;; esac
    groot "slay -f -s SIGKILL $2; [ \$? -ge 1 ]"     # slay returns the number of processes it hit
    ;;
  slay-open)
    # The same kill, at the moment NOZZLES nozzles of the SpotOn bank are open together,
    # so that every repetition has spray flowing when the process dies.
    case "${2:-}" in boom|spraysched) ;; *) echo "slay-open boom|spraysched" >&2; exit 1 ;; esac
    groot "$GUEST_DIR/bin/boomctl waitopen ${3:-2} ${4:-30} || exit 1
           slay -f -s SIGKILL $2; [ \$? -ge 1 ]"
    ;;
  hang-open)
    # Freeze the scheduler (SIGSTOP, then SIGCONT) while spray is flowing. It stays alive
    # and keeps its connection to the valve driver, but sends nothing: the case the
    # driver's dead-man watchdog is for.
    groot "$GUEST_DIR/bin/boomctl waitopen ${3:-2} 30 || exit 1
           slay -f -h spraysched; [ \$? -ge 1 ] || exit 1
           sleep ${2:-0.3}
           slay -f -u spraysched; [ \$? -ge 1 ]"
    ;;
  cpuhog)
    shift
    gssh "$GUEST_DIR/bin/cpuhog $*"       # as the normal user: no ability to raise priority
    ;;
  perception-kill)
    # SIGKILL: the detector dies in the middle of what it is doing. (SIGTERM is its
    # orderly stop at the end of a flight, which finishes its files.)
    pkill -KILL -f 'spoton\.perception' || true
    ;;
  tel-drop)
    printf 'drop %s' "${2:?milliseconds}" > /dev/udp/127.0.0.1/14599
    ;;
  tel-drop-open)
    # E10 over a weed: wait until spray is flowing on the guest, then cut the telemetry.
    groot "$GUEST_DIR/bin/boomctl waitopen ${3:-2} 30" || exit 1
    printf 'drop %s' "${2:?milliseconds}" > /dev/udp/127.0.0.1/14599
    ;;
  detflood)
    PYTHONPATH="$ROOT/host" "$VENV/bin/python" -m spoton.detflood --seconds "${2:?seconds}" \
      --rate "${3:-20000}"
    ;;
  *)
    sed -n '2,14p' "$0" >&2
    exit 1
    ;;
esac
