#!/usr/bin/env bash
# verify.sh <video.mp4> <out dir>: check a render of the film.
# Prints the stream facts, black frames and frozen stretches, and writes three contact
# sheets to <out dir>: the middle of every scene (sheet_mid.png), 0.1 s on each side of
# every cut (sheet_seams.png), and the scene middles 360 px wide, about what a phone held
# upright shows (sheet_phone.png). Scene times come from SCENES in build_captions.py.
# Needs ffmpeg, ffprobe and Python 3.
set -eu
MP4=${1:?usage: verify.sh <video.mp4> <out dir>}
OUT=${2:?usage: verify.sh <video.mp4> <out dir>}
HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PYTHON:-python3}
command -v "$PY" >/dev/null 2>&1 || PY=python
mkdir -p "$OUT"
rm -f "$OUT"/mid_*.png "$OUT"/seam_*.png

# line 1: the middle of each scene; line 2: 0.1 s before and after each cut
TIMES=$("$PY" - "$HERE" <<'PYEOF'
import sys

sys.path.insert(0, sys.argv[1])
from build_captions import SCENES

print(" ".join(f"{start + dur / 2:g}" for _, start, dur in SCENES))
print(" ".join(f"{t:g}" for _, start, _ in SCENES[1:] for t in (start - 0.1, start + 0.1)))
PYEOF
)
MIDS=$(echo "$TIMES" | sed -n 1p | tr -d '\r')
SEAMS=$(echo "$TIMES" | sed -n 2p | tr -d '\r')

frames() {  # frames <name> <seconds>...: one PNG per moment, <name>_00.png, <name>_01.png, ...
  local name=$1 i=0 t
  shift
  for t in "$@"; do
    ffmpeg -hide_banner -loglevel error -ss "$t" -i "$MP4" -frames:v 1 -y "$OUT/${name}_$(printf %02d "$i").png"
    i=$((i + 1))
  done
}

sheet() {  # sheet <name> <count> <columns> <width> <file>: tile the PNGs of <name>
  local rows=$((($2 + $3 - 1) / $3))
  ffmpeg -hide_banner -loglevel error -i "$OUT/${1}_%02d.png" \
    -vf "scale=$4:-1,tile=${3}x${rows}:padding=6:color=0x303030" -frames:v 1 -y "$OUT/$5"
}

echo "== stream"
ffprobe -v error -count_frames -select_streams v:0 \
  -show_entries stream=codec_name,profile,width,height,r_frame_rate,avg_frame_rate,nb_read_frames,pix_fmt,color_space,color_primaries,color_transfer \
  -show_entries format=duration,size,bit_rate -of default=nw=1 "$MP4"
echo "streams: $(ffprobe -v error -show_entries stream=codec_type -of csv=p=0 "$MP4" | tr -d '\r' | tr '\n' ' ')"

echo "== black frames (at least 0.1 s; at pic_th 0.98 this also flags the film's dark ground)"
ffmpeg -hide_banner -nostats -i "$MP4" -vf "blackdetect=d=0.1:pic_th=0.98" -an -f null - 2>&1 |
  grep -o "black_start:[0-9.]* black_end:[0-9.]* black_duration:[0-9.]*" || echo "none"

echo "== frozen stretches (at least 3 s)"
ffmpeg -hide_banner -nostats -i "$MP4" -vf "freezedetect=n=0.001:d=3" -an -f null - 2>&1 |
  grep -o "lavfi.freezedetect.freeze_[a-z]*: [0-9.]*" || echo "none"

# shellcheck disable=SC2086  # the lists of seconds are meant to split into words
frames mid $MIDS
# shellcheck disable=SC2086
frames seam $SEAMS
NMID=$(echo $MIDS | wc -w)
NSEAM=$(echo $SEAMS | wc -w)
sheet mid "$NMID" 3 640 sheet_mid.png
sheet seam "$NSEAM" 4 480 sheet_seams.png
sheet mid "$NMID" 4 360 sheet_phone.png
echo "== contact sheets: $OUT/sheet_mid.png ($NMID scene middles), sheet_seams.png ($NSEAM frames at the cuts), sheet_phone.png"
