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
# The quick start image does not allow root logins over SSH. Its normal user (qnxuser,
# password qnxuser) may use sudo without a password, so the scripts log in as that user
# and run the root steps (starting the SpotOn processes, which attach their path names
# as root and then drop to their own IDs) with sudo. The image itself is not changed.
GUEST_USER="${SPOTON_GUEST_USER:-qnxuser}"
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

# gssh <command line>: run a command on the guest as $GUEST_USER. Uses sshpass when it
# is installed, otherwise plain ssh (your own key in the user's authorized_keys, or a
# prompt).
gssh() {
  local ip; ip="$(guest_ip)" || return 1
  if command -v sshpass >/dev/null; then
    sshpass -p "$GUEST_PASS" ssh "${SSH_OPTS[@]}" "$GUEST_USER@$ip" "$@"
  else
    ssh "${SSH_OPTS[@]}" "$GUEST_USER@$ip" "$@"
  fi
}

# groot <command line>: run a shell command line on the guest as root. Standard input
# is passed through, so "tar ... | groot 'tar -xf - -C DIR'" works.
groot() { gssh "sudo -n sh -c $(printf '%q' "$*")"; }

# gput <guest_dir> <local_file...>: copy files into a directory on the guest, owned by
# root.
gput() {
  local dest="$1" f args=()
  shift
  for f in "$@"; do args+=(-C "$(dirname "$f")" "$(basename "$f")"); done
  tar -cf - --format=ustar --owner=0 --group=0 --mode=u+rw,go-w "${args[@]}" |
    groot "mkdir -p $dest && tar -xmf - -C $dest"
}
