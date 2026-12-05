#!/usr/bin/env bash
# Collect the evidence for milestone M0 (docs/SPEC.md section 4.0): the toolchain builds
# a program, the guest runs it, and host and guest reach each other.
#
# Usage: scripts/m0_gate.sh            (the guest must be running: scripts/run_qnx_vm.sh start)
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/qnx_env.sh"

[ -f "$QNX_SDP/qnxsdp-env.sh" ] || { echo "QNX SDP 8.0 not found in $QNX_SDP" >&2; exit 1; }
# shellcheck disable=SC1091
set +u; . "$QNX_SDP/qnxsdp-env.sh" >/dev/null; set -u
IP="$(guest_ip)"
OUT="$ROOT/qnx/build"
mkdir -p "$OUT"

echo "== 1. toolchain"
echo "QNX_HOST=$QNX_HOST"
echo "QNX_TARGET=$QNX_TARGET"
{ qcc -V 2>&1 || true; } | grep -E 'gcc_ntox86_64([^_a-z0-9]|$)' | head -3
qcc -Vgcc_ntox86_64 -Wall -Wextra -Werror -o "$OUT/hello" "$ROOT/tests/qnx_hello/hello.c"
file "$OUT/hello" | sed "s|$ROOT/||"

echo "== 2. host -> guest ($IP)"
ping -c 3 -W 2 "$IP" | tail -2

echo "== 3. guest identity"
groot 'uname -a; pidin info'

echo "== 4. guest -> host ($HOST_IP)"
gssh "ping -c 3 $HOST_IP | tail -2"

echo "== 5. hello on the guest"
gput "$GUEST_DIR" "$OUT/hello"
gssh "$GUEST_DIR/hello"
