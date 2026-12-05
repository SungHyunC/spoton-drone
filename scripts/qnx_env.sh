#!/usr/bin/env bash
# Shared settings for the QNX guest scripts. Source it, do not run it.
#
# Local overrides go in .spoton.env at the repository root (not committed), e.g.
#   SPOTON_GUEST_IP=192.168.122.57
#   SPOTON_GUEST_USER=root  SPOTON_GUEST_PASS=root
#   QNX_IMAGE_DIR=$HOME/qnx800/images/qemu/qemu
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$ROOT/.spoton.env" ] && . "$ROOT/.spoton.env"

QNX_SDP="${QNX_SDP:-$HOME/qnx800}"
QNX_IMAGE_DIR="${QNX_IMAGE_DIR:-$QNX_SDP/images/qemu/qemu}"
GUEST_USER="${SPOTON_GUEST_USER:-root}"
GUEST_PASS="${SPOTON_GUEST_PASS:-$GUEST_USER}"      # QNX images: password = user name
GUEST_DIR="${SPOTON_GUEST_DIR:-/data/spoton}"
HOST_IP="${SPOTON_HOST_IP:-192.168.122.1}"
SSH_OPTS=(-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR
          -o ConnectTimeout=5)

guest_ip() {
  if [ -n "${SPOTON_GUEST_IP:-}" ]; then echo "$SPOTON_GUEST_IP"
  elif [ -f "$ROOT/.guest_ip" ]; then cat "$ROOT/.guest_ip"
  else echo "guest IP unknown: run scripts/run_qnx_vm.sh ip, or set SPOTON_GUEST_IP" >&2; return 1
  fi
}

# gssh <command...>: run a command on the guest. Uses sshpass when it is installed,
# otherwise plain ssh (a key installed with mkqnximage --ssh-ident, or a prompt).
gssh() {
  local ip; ip="$(guest_ip)" || return 1
  if command -v sshpass >/dev/null; then
    sshpass -p "$GUEST_PASS" ssh "${SSH_OPTS[@]}" "$GUEST_USER@$ip" "$@"
  else
    ssh "${SSH_OPTS[@]}" "$GUEST_USER@$ip" "$@"
  fi
}

# gscp <local...> <guest_dir>
gscp() {
  local ip; ip="$(guest_ip)" || return 1
  local dest="${*: -1}"
  if command -v sshpass >/dev/null; then
    sshpass -p "$GUEST_PASS" scp "${SSH_OPTS[@]}" "${@:1:$#-1}" "$GUEST_USER@$ip:$dest"
  else
    scp "${SSH_OPTS[@]}" "${@:1:$#-1}" "$GUEST_USER@$ip:$dest"
  fi
}
