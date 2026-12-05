#!/usr/bin/env bash
# Start, stop and find the QNX 8.0 guest (QEMU/KVM x86_64).
#
# The guest image is the QNX SDP 8.0 "Quick Start Target Image for QEMU" (QNX
# Software Center package com.qnx.qnx800.quickstart.qemu), unpacked with its
# unpack_qemu_image.sh into $QNX_IMAGE_DIR and run with the SDP's mkqnximage. No QNX
# file is part of this repository.
#
# Usage: scripts/run_qnx_vm.sh start|stop|ip|status|ssh [command...]
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/qnx_env.sh"

need_sdp() {
  [ -f "$QNX_SDP/qnxsdp-env.sh" ] || { echo "QNX SDP 8.0 not found in $QNX_SDP" >&2; exit 1; }
  [ -d "$QNX_IMAGE_DIR" ] || { echo "no guest image directory $QNX_IMAGE_DIR (unpack the QSTI QEMU package)" >&2; exit 1; }
  # shellcheck disable=SC1091
  set +u; . "$QNX_SDP/qnxsdp-env.sh" >/dev/null; set -u
}

case "${1:-}" in
  start)
    need_sdp
    [ -e /dev/kvm ] || { echo "/dev/kvm missing: KVM acceleration is required" >&2; exit 1; }
    grep -qs 'allow virbr0' /etc/qemu/bridge.conf ||
      echo "note: /etc/qemu/bridge.conf has no 'allow virbr0' line (needed for the bridged network)" >&2
    cd "$QNX_IMAGE_DIR"
    mkqnximage --run=-h            # headless; returns when the guest is running
    ip="$(mkqnximage --getip)"
    echo "$ip" > "$ROOT/.guest_ip"
    echo "QNX guest running at $ip"
    ;;
  stop)
    need_sdp
    cd "$QNX_IMAGE_DIR"
    mkqnximage --stop
    ;;
  ip)
    need_sdp
    cd "$QNX_IMAGE_DIR"
    ip="$(mkqnximage --getip)"
    echo "$ip" | tee "$ROOT/.guest_ip"
    ;;
  status)
    gssh 'uname -a; pidin info | head -5'
    ;;
  ssh)
    shift
    gssh "$@"
    ;;
  *)
    echo "usage: $0 start|stop|ip|status|ssh [command...]" >&2
    exit 1
    ;;
esac
