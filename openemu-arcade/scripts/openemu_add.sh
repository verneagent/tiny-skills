#!/usr/bin/env bash
# openemu_add.sh — add MAME arcade romsets to OpenEmu on minici32g (user sharedmini).
# Runs ON the mini. Requires the Surge proxy (China network) to reach archive.org.
#
#   bash openemu_add.sh --find <keyword>     # list matching romset zips in the split set
#   bash openemu_add.sh <rom1> [rom2 ...]    # download (retry+resume) + import + verify
set -uo pipefail

PROXY="http://127.0.0.1:6152"
ITEM="mame-0.250-roms-split_202212"
BASE="https://archive.org/download/${ITEM}/MAME%200.250%20ROMs%20%28split%29"
META="https://archive.org/metadata/${ITEM}"
ARCADE="$HOME/Library/Application Support/OpenEmu/Game Library/roms/Arcade"
DB="$HOME/Library/Application Support/OpenEmu/Game Library/Library.storedata"
DEST="$HOME/Downloads/rom_import"
mkdir -p "$DEST"

find_rom() {
  local kw="$1"
  curl -sSL --retry 3 --max-time 90 -x "$PROXY" "$META" | python3 -c "
import sys,json
kw='''$kw'''.lower()
d=json.load(sys.stdin)
hits=[(f['name'].split('/')[-1], f.get('size')) for f in d['files'] if kw in f['name'].lower() and f['name'].lower().endswith('.zip')]
[print(n, s) for n,s in sorted(hits)]
print('(%d matches)'%len(hits))
"
}

verify_db() {
  local rom="$1"
  sqlite3 "$DB" "SELECT COALESCE(NULLIF(g.ZGAMETITLE,''),'(title pending)'), r.ZLOCATION FROM ZGAME g JOIN ZROM r ON r.ZGAME=g.Z_PK WHERE r.ZLOCATION LIKE '%${rom}.zip%';"
}

add_rom() {
  local rom="$1" f="$1.zip"
  if [ -f "$ARCADE/$f" ]; then
    echo "[$rom] already imported: $(verify_db "$rom")"
    return 0
  fi
  local ok=0 i
  for i in $(seq 1 12); do
    echo "[$rom] download try $i ..."
    if curl -sSL -C - --max-time 240 -x "$PROXY" -o "$DEST/$f" "$BASE/$f" \
       && unzip -tqq "$DEST/$f" >/dev/null 2>&1; then ok=1; break; fi
    sleep 2
  done
  if [ "$ok" != 1 ]; then echo "[$rom] DOWNLOAD FAILED"; return 1; fi
  echo "[$rom] downloaded $(stat -f%z "$DEST/$f") bytes, importing ..."
  open -a OpenEmu "$DEST/$f"
  return 0
}

main() {
  [ $# -ge 1 ] || { echo "usage: openemu_add.sh --find <kw> | <rom> [rom...]"; exit 2; }
  if [ "$1" = "--find" ]; then shift; find_rom "${1:?need keyword}"; exit 0; fi

  local roms=("$@") rc=0 r
  for r in "${roms[@]}"; do add_rom "$r" || rc=1; done
  echo "=== waiting for OpenEmu to write the library ..."
  sleep 12
  echo "=== library entries ==="
  for r in "${roms[@]}"; do
    local out; out="$(verify_db "$r")"
    [ -n "$out" ] && echo "OK  $r -> $out" || echo "??  $r : not in DB yet (retry verify shortly)"
  done
  exit $rc
}
main "$@"
