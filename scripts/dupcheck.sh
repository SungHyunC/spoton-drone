#!/usr/bin/env bash
# Daily duplicate check for SpotOn Drone.
# Searches public GitHub repos created since the hackathon started whose name,
# description or README match spray / weed / agriculture keywords together with
# QNX or drone terms, and prints only repos not seen in an earlier run.
#
# Requires: gh (logged in: `gh auth login`). Read-only: it only runs searches.
# Usage: scripts/dupcheck.sh            # normal run
#        SINCE=2026-12-01 scripts/dupcheck.sh
set -euo pipefail

SINCE="${SINCE:-2026-11-01}"
STATE_DIR="${STATE_DIR:-.dupcheck}"      # git-ignored; holds seen.tsv / latest.tsv
mkdir -p "$STATE_DIR"
LATEST="$STATE_DIR/latest.tsv"
SEEN="$STATE_DIR/seen.tsv"
touch "$SEEN"

queries=(
  "qnx spray"
  "qnx sprayer"
  "qnx weed"
  "qnx nozzle"
  "qnx agriculture"
  "qnx agricultural"
  "qnx crop"
  "qnx farm"
  "qnx drone spray"
  "spot spray drone"
  "spot spraying"
  "weed spraying drone"
  "precision spraying drone"
  "px4 sprayer"
)

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

for q in "${queries[@]}"; do
  if ! gh search repos "$q" --created ">=$SINCE" --match name,description,readme \
      --limit 50 --json fullName,createdAt,url,description \
      --jq '.[] | [.fullName, .createdAt[0:10], .url, ((.description // "") | gsub("[\t\r\n]"; " "))] | @tsv' \
      >> "$tmp"; then
    echo "warn: search failed for: $q" >&2
  fi
  sleep 3   # GitHub search API allows about 30 requests per minute
done

sort -u "$tmp" > "$LATEST"
total="$(wc -l < "$LATEST" | tr -d ' ')"
echo "== $total matching repos created since $SINCE =="

# FILENAME test (not NR==FNR) so an empty seen.tsv on the first run still works.
new="$(awk -F'\t' 'FILENAME == ARGV[1] { seen[$1] = 1; next } !($1 in seen)' "$SEEN" "$LATEST")"
if [ -n "$new" ]; then
  echo "== NEW since the last run (read each README before judging overlap) =="
  printf '%s\n' "$new" | awk -F'\t' '{ printf "%s  %s  %s\n    %s\n", $2, $1, $3, $4 }'
else
  echo "== no new repos =="
fi

cat "$LATEST" >> "$SEEN"
sort -u -o "$SEEN" "$SEEN"

cat <<'EOF'

Manual checks (cannot be automated):
  - Devpost project gallery: https://qnx.devpost.com/project-gallery
  - Devpost search:          https://devpost.com/software/search?query=qnx%20spray
EOF
