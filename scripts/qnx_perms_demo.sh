#!/usr/bin/env bash
# Show who may do what with /dev/boom on the QNX guest (docs/SPEC.md section 4.3).
#
#   boom        uid 801, gid 801 "spray"     owns ctl and the nozzle files (mode 0660)
#   spraysched  uid 802, gid 801 "spray"     may drive the valves
#   bridge      uid 803, gid 802 "spraylog"  may only read /dev/boom/events (mode 0640)
#   anybody else                             nothing
#
# Every line is one attempt, made with the IDs of that process ("on -u uid:gid"), and
# what the valve driver answered. Nozzle 3 is opened and closed once, by hand, and the
# two edges are printed from the driver's edge stream.
#
# Needs the SpotOn processes (scripts/qnx_ctl.sh start) and no flight in progress.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/qnx_env.sh"

groot "sh -s $GUEST_DIR/bin" <<'EOF'
BIN=$1
t() {   # t <who> <uid:gid> <what> <command line>
  if on -u "$2" sh -c "$4" > /dev/null 2>&1; then r=allowed; else r=DENIED; fi
  printf '%-24s %-22s %s\n' "$1" "$3" "$r"
}
ls -l /dev/boom
echo
"$BIN/boomctl" events -n &
events=$!
sleep 1
t "spraysched 802:801" 802:801 "open nozzle 3"   "echo 1 > /dev/boom/3"
t "spraysched 802:801" 802:801 "close nozzle 3"  "echo 0 > /dev/boom/3"
t "bridge 803:802"     803:802 "read edge stream" ": < /dev/boom/events"
t "bridge 803:802"     803:802 "open nozzle 3"   "echo 1 > /dev/boom/3"
t "bridge 803:802"     803:802 "all off (devctl)" "$BIN/boomctl alloff"
t "other user 1000:1000" 1000:1000 "read edge stream" ": < /dev/boom/events"
t "other user 1000:1000" 1000:1000 "read nozzle 3"  "cat /dev/boom/3"
t "other user 1000:1000" 1000:1000 "open nozzle 3"  "echo 1 > /dev/boom/3"
sleep 1
kill $events
echo
"$BIN/boomctl" state
EOF
