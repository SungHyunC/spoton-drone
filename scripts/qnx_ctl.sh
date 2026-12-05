#!/usr/bin/env bash
# Start, stop and inspect the SpotOn processes on the QNX guest.
#
# Usage: scripts/qnx_ctl.sh start [slm|sup] [-- extra options, see below]
#        scripts/qnx_ctl.sh stop | restart [slm|sup] | status | log | threads
#
#   slm (default)  the QNX System Launch and Monitor with qnx/slm/spoton-slm.xml
#   sup            qnx/tools/spotsup, our own small supervisor (same order, same
#                  restart behaviour); also the way to pass experiment options:
#        SPOTON_SCHED_ARGS="-p 20"       executor priority override (design ablation E4)
#        SPOTON_BRIDGE_ARGS="-D fifo:55" det_rx as plain FIFO (design ablation E5)
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/qnx_env.sh"

BIN="$GUEST_DIR/bin"
CONF="$GUEST_DIR/spoton.conf"
IDS_BOOM="-U 801:801 -g 802"       # boom: uid 801, group spray (801); events group spraylog (802)
IDS_SCHED="-U 802:801"             # spraysched: group spray, may drive the valves
IDS_BRIDGE="-U 803:802"            # bridge: group spraylog, may only read the edge stream

stop_all() {
  gssh "slay -f -Q slm-spoton spotsup 2>/dev/null; slay -f -Q bridge spraysched 2>/dev/null; sleep 1; slay -f -Q boom 2>/dev/null; true"
}

start_all() {
  local how="${1:-slm}"
  stop_all
  if [ "$how" = slm ]; then
    # A second slm instance with its own access point and its own process name, so the
    # image's own slm is neither reconfigured nor stopped by "qnx_ctl.sh stop".
    gssh "cd $GUEST_DIR && cp \$(command -v slm) $BIN/slm-spoton && \
          nohup $BIN/slm-spoton -V -n /dev/slm-spoton -R 30/min $GUEST_DIR/spoton-slm.xml \
          > $GUEST_DIR/spoton.log 2>&1 &"
  else
    gssh "cd $GUEST_DIR && nohup $BIN/spotsup -d $BIN -c $CONF \
          -B '$IDS_BOOM' -S '$IDS_SCHED ${SPOTON_SCHED_ARGS:-}' -R '$IDS_BRIDGE ${SPOTON_BRIDGE_ARGS:-}' \
          > $GUEST_DIR/spoton.log 2>&1 &"
  fi
  sleep 2
  gssh "pidin -p boom -p spraysched -p bridge 2>/dev/null | head -20; tail -8 $GUEST_DIR/spoton.log"
}

case "${1:-}" in
  start)   start_all "${2:-slm}" ;;
  restart) start_all "${2:-slm}" ;;
  stop)    stop_all ;;
  status)  gssh "$BIN/boomctl state; ls -l /dev/boom; pidin -p boom -p spraysched -p bridge | head -20" ;;
  threads) gssh "pidin -F '%a %b %N %p %J' -p spraysched -p bridge -p boom" ;;
  log)     gssh "tail -40 $GUEST_DIR/spoton.log" ;;
  *) echo "usage: $0 start [slm|sup] | stop | restart [slm|sup] | status | threads | log" >&2; exit 1 ;;
esac
