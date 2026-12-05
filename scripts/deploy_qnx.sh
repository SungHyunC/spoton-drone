#!/usr/bin/env bash
# Build the QNX programs and copy them, the generated spoton.conf and the SLM file
# to the guest.
#
# Usage: scripts/deploy_qnx.sh [guest_ip]      (default: the IP found by run_qnx_vm.sh)
#        scripts/deploy_qnx.sh --conf-only     only regenerate and copy spoton.conf
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/qnx_env.sh"

CONF_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --conf-only) CONF_ONLY=1 ;;
    *) export SPOTON_GUEST_IP="$arg" ;;
  esac
done
IP="$(guest_ip)"
VENV="${SPOTON_VENV:-$ROOT/host/.venv}"
OUT="$ROOT/qnx/build"

if [ "$CONF_ONLY" = 0 ]; then
  [ -f "$QNX_SDP/qnxsdp-env.sh" ] || { echo "QNX SDP 8.0 not found in $QNX_SDP" >&2; exit 1; }
  # shellcheck disable=SC1091
  set +u; . "$QNX_SDP/qnxsdp-env.sh" >/dev/null; set -u
  "$ROOT/scripts/fetch_mavlink.sh"
  make -C "$ROOT/qnx"
fi

mkdir -p "$OUT"
PYTHONPATH="$ROOT/host" "$VENV/bin/python" -m spoton.guestconf --guest-ip "$IP" \
  --host-ip "$HOST_IP" > "$OUT/spoton.conf"

gssh "mkdir -p $GUEST_DIR/bin"
gscp "$OUT/spoton.conf" "$ROOT/qnx/slm/spoton-slm.xml" "$GUEST_DIR/"
if [ "$CONF_ONLY" = 0 ]; then
  gscp "$OUT/boom" "$OUT/spraysched" "$OUT/bridge" "$OUT/boomctl" "$OUT/cpuhog" "$OUT/spotsup" \
       "$GUEST_DIR/bin/"
  gssh "chmod 755 $GUEST_DIR/bin/*"
fi
echo "deployed to $GUEST_USER@$IP:$GUEST_DIR"
