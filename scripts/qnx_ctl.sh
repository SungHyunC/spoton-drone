#!/usr/bin/env bash
# Start, stop and inspect the SpotOn processes on the QNX guest.
#
# Usage: scripts/qnx_ctl.sh start [slm|sup]
#        scripts/qnx_ctl.sh stop | restart [slm|sup] | status | threads | log [lines] | conf
#
#   conf           print the guest's spoton.conf (what the processes read when they start)
#
#   slm (default)  the QNX System Launch and Monitor with qnx/slm/spoton-slm.xml
#   sup            qnx/tools/spotsup, our own small supervisor (same order, same
#                  restart behaviour); also the way to pass experiment options:
#        SPOTON_SCHED_ARGS="-p 12"       executor priority override (design ablation E4)
#        SPOTON_BRIDGE_ARGS="-D fifo:55" det_rx as plain FIFO (design ablation E5)
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/qnx_env.sh"

BIN="$GUEST_DIR/bin"
CONF="$GUEST_DIR/spoton.conf"
LOG="$GUEST_DIR/spoton.log"
SLM_NAME=/dev/slm-spoton
IDS_BOOM="-U 801:801 -g 802"       # boom: uid 801, group spray (801); events group spraylog (802)
IDS_SCHED="-U 802:801"             # spraysched: group spray, may drive the valves
IDS_BRIDGE="-U 803:802"            # bridge: group spraylog, may only read the edge stream

# pidin_all <format>: pidin for the three processes (it takes one -p per call), with a
# single header line.
pidin_all() {
  groot "for p in boom spraysched bridge; do pidin -p \$p -F '$1'; done |
         awk 'NR == 1 || \$1 != \"pid\"'"
}

stop_all() {
  groot "slay -f -Q slm-spoton spotsup 2>/dev/null; slay -f -Q bridge spraysched 2>/dev/null
         sleep 1; slay -f -Q boom 2>/dev/null; true"
}

start_all() {
  local how="${1:-slm}"
  stop_all
  if [ "$how" = slm ]; then
    # A second slm instance with its own interface and its own process name, so the
    # image's own slm is neither reconfigured nor stopped by "qnx_ctl.sh stop".
    groot "cd $GUEST_DIR && cp \$(command -v slm) $BIN/slm-spoton || exit 1
           nohup $BIN/slm-spoton -V -n $SLM_NAME -R 30/min $GUEST_DIR/spoton-slm.xml \
             > $LOG 2>&1 < /dev/null &"
  else
    # Not "cd && nohup ... &": that leaves a waiting subshell which keeps the ssh
    # session open for as long as the supervisor runs.
    groot "cd $GUEST_DIR || exit 1
           nohup $BIN/spotsup -d $BIN -c $CONF \
             -B '$IDS_BOOM' -S '$IDS_SCHED ${SPOTON_SCHED_ARGS:-}' \
             -R '$IDS_BRIDGE ${SPOTON_BRIDGE_ARGS:-}' > $LOG 2>&1 < /dev/null &"
  fi
  sleep 2
  pidin_all '%a %N %U %V %T'
  groot "tail -n 8 $LOG"
}

case "${1:-}" in
  start)   start_all "${2:-slm}" ;;
  restart) start_all "${2:-slm}" ;;
  stop)    stop_all ;;
  status)
    groot "$BIN/boomctl state; ls -l /dev/boom"
    pidin_all '%a %N %U %V %T'
    groot "[ -e $SLM_NAME ] && slmctl -n $SLM_NAME 'listall -v'; true"
    ;;
  threads) pidin_all '%a %b %N %h %p %J %B' ;;
  log)     groot "tail -n ${2:-40} $LOG" ;;
  conf)    gssh "cat $CONF" ;;
  *) echo "usage: $0 start [slm|sup] | stop | restart [slm|sup] | status | threads | log [lines] | conf" >&2; exit 1 ;;
esac
