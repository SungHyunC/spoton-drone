#!/usr/bin/env bash
# Install QNX Software Center, QNX SDP 8.0 and the QEMU quick start target image into
# the home directory of the current user. This follows QNX's documented procedure
# ("Unattended installation on Linux or macOS" in the QNX Software Center guide for
# large organisations) with the qnxsoftwarecenter_clt command line tool.
#
# You need your own myQNX account with a QNX SDP 8.0 licence deployed to it. No QNX
# file and no credential is stored in this repository.
#
# Usage:
#   qnx_sdp_install.sh login                      ask for the myQNX e-mail and password
#   qnx_sdp_install.sh qsc INSTALLER.run --accept-eula [--md5 SUM]
#                                                 install QNX Software Center
#   qnx_sdp_install.sh license                    fetch and activate the account's licence keys
#   qnx_sdp_install.sh mirror                     fetch the package lists (once, before sdp)
#   qnx_sdp_install.sh sdp                        install the SDP 8.0 baseline into $QNX_SDP
#   qnx_sdp_install.sh image                      install and unpack the QEMU target image
#   qnx_sdp_install.sh list [PATTERN]             list the packages the account can install
#   qnx_sdp_install.sh status                     show what is installed
#   qnx_sdp_install.sh logout                     delete the stored password
#
# "login" stores the credentials in $QNX_CRED (mode 600). They are passed to the tool as
# an options file, which is the way the QNX documentation recommends because a password
# on the command line ends up in the tool's log. Run "logout" when the installation is
# done. QNX Software Center also keeps the login in its own settings after the first
# successful call.
set -euo pipefail

QSC_PARENT="${QSC_PARENT:-$HOME/qnx}"                 # QNX Software Center goes below this
QSC_DIR="${QSC_DIR:-$QSC_PARENT/qnxsoftwarecenter}"
QNX_SDP="${QNX_SDP:-$HOME/qnx800}"
QNX_CRED="${QNX_CRED:-$HOME/.qnx/myqnx.opts}"
BASELINE="${QNX_BASELINE:-com.qnx.qnx800}"
BASELINE_ID="${QNX_BASELINE_ID:-qnx800}"            # short name used by -mirrorBaseline
IMAGE_PKG="${QNX_IMAGE_PKG:-com.qnx.qnx800.quickstart.qemu}"
CLT="$QSC_DIR/qnxsoftwarecenter_clt"

die() { echo "qnx_sdp_install: $*" >&2; exit 1; }

need_clt() { [ -x "$CLT" ] || die "QNX Software Center not found in $QSC_DIR (run the qsc step first)"; }
need_cred() { [ -s "$QNX_CRED" ] || die "no stored login (run: $0 login)"; }

# Run the command line tool with the stored login. The password never appears in the
# argument list.
clt() { need_clt; need_cred; (cd "$QSC_DIR" && ./qnxsoftwarecenter_clt "$@" "@$QNX_CRED"); }

case "${1:-}" in
  login)
    mkdir -p "$(dirname "$QNX_CRED")"
    printf 'myQNX e-mail: ' >&2
    IFS= read -r user
    printf 'myQNX password (not shown): ' >&2
    IFS= read -r -s pass
    echo >&2
    [ -n "$user" ] && [ -n "$pass" ] || die "empty e-mail or password"
    # One argument per line, option and value on separate lines. Checked with dummy
    # values on QNX Software Center 2.0.4: in this form the tool's log shows the
    # password as "******"; in the form "-myqnx.password=VALUE" it logs the value.
    (umask 077; printf -- '-myqnx.user\n%s\n-myqnx.password\n%s\n' "$user" "$pass" > "$QNX_CRED")
    chmod 600 "$QNX_CRED"
    echo "stored in $QNX_CRED (mode 600); delete it with: $0 logout"
    ;;
  logout)
    if [ -f "$QNX_CRED" ]; then
      command -v shred >/dev/null && shred -u "$QNX_CRED" || rm -f "$QNX_CRED"
      echo "deleted $QNX_CRED"
    else
      echo "nothing stored"
    fi
    ;;
  qsc)
    run="${2:-}"; shift 2 || die "usage: $0 qsc INSTALLER.run --accept-eula [--md5 SUM]"
    accept=0; md5=""
    while [ $# -gt 0 ]; do
      case "$1" in
        --accept-eula) accept=1 ;;
        --md5) md5="${2:?}"; shift ;;
        *) die "unknown option $1" ;;
      esac
      shift
    done
    [ -f "$run" ] || die "no installer file $run"
    if [ -n "$md5" ]; then
      got="$(md5sum "$run" | cut -d' ' -f1)"
      [ "$got" = "$md5" ] || die "checksum mismatch: file $got, expected $md5"
      echo "checksum ok ($got)"
    fi
    # The installer's unattended mode accepts its licence agreement, so ask for an
    # explicit flag instead of doing that silently.
    [ "$accept" = 1 ] || die "the installer's unattended mode accepts the QNX Software Center licence agreement; pass --accept-eula to confirm"
    mkdir -p "$HOME/.qnx" "$QSC_PARENT"
    chmod a+x "$run"
    "$run" force-override disable-auto-start agree-to-license-terms "$QSC_PARENT"
    [ -x "$CLT" ] || die "installer finished but $CLT is missing"
    echo "QNX Software Center installed in $QSC_DIR"
    (cd "$QSC_DIR" && ./qnxsoftwarecenter_clt -version) || true
    ;;
  license)
    clt -syncLicenseKeys -activateAll -listLicenseKeys
    ;;
  mirror)
    clt -mirrorBaseline "$BASELINE_ID"
    ;;
  sdp)
    [ ! -e "$QNX_SDP/qnxsdp-env.sh" ] || die "$QNX_SDP already holds an SDP installation"
    clt -destination "$QNX_SDP" -installBaseline "$BASELINE"
    [ -f "$QNX_SDP/qnxsdp-env.sh" ] || die "installation finished but $QNX_SDP/qnxsdp-env.sh is missing"
    echo "QNX SDP installed in $QNX_SDP"
    ;;
  image)
    [ -f "$QNX_SDP/qnxsdp-env.sh" ] || die "no SDP in $QNX_SDP (run the sdp step first)"
    clt -destination "$QNX_SDP" -installPackage "$IMAGE_PKG"
    unpack="$(find "$QNX_SDP/images" -maxdepth 3 -name 'unpack_qemu_image.sh' 2>/dev/null | head -1)"
    [ -n "$unpack" ] || die "package installed but unpack_qemu_image.sh was not found below $QNX_SDP/images"
    echo "unpacking with $unpack"
    # shellcheck disable=SC1091
    (set +u; . "$QNX_SDP/qnxsdp-env.sh" >/dev/null; cd "$(dirname "$unpack")" && bash ./unpack_qemu_image.sh)
    ;;
  list)
    if [ -n "${2:-}" ]; then clt -listAccessible | grep -i -- "$2"; else clt -listAccessible; fi
    ;;
  status)
    echo "Software Center: $([ -x "$CLT" ] && echo "$QSC_DIR" || echo missing)"
    echo "SDP:             $([ -f "$QNX_SDP/qnxsdp-env.sh" ] && echo "$QNX_SDP" || echo missing)"
    echo "licence files:   $(ls "$HOME/.qnx/license" 2>/dev/null | tr '\n' ' ')"
    echo "target images:   $(ls "$QNX_SDP/images" 2>/dev/null | tr '\n' ' ')"
    echo "stored login:    $([ -s "$QNX_CRED" ] && echo yes || echo no)"
    if [ -f "$QNX_SDP/qnxsdp-env.sh" ]; then
      # shellcheck disable=SC1091
      (set +u; . "$QNX_SDP/qnxsdp-env.sh" >/dev/null; qcc -V 2>&1 | head -8) || true
    fi
    ;;
  *)
    sed -n '2,24p' "$0" >&2
    exit 1
    ;;
esac
