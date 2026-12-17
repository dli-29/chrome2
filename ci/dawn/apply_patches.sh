#!/bin/bash
# apply_patches.sh SRC PATCH_DIR ORIG_DIR
# Brings SRC to "pristine source + every *.patch in PATCH_DIR" (all -p1 from SRC). It can run any number of times:
# a file gets a new mtime only when its patched content changed, so ninja recompiles only what a new or changed
# patch touches. A file whose patch was removed goes back to its first content. The first content of each
# patched file is kept in ORIG_DIR (outside SRC: no build script may find the copies).
set -euo pipefail
src=$(cd "$1" && pwd); pdir=$(cd "$2" && pwd); mkdir -p "$3"; orig=$(cd "$3" && pwd)
tmp=$(mktemp -d); list="$orig/.files"; touch "$list"
now=$(cat "$pdir"/*.patch | sed -n 's|^+++ b/\([^[:space:]]*\).*|\1|p' | sort -u)
all=$(printf '%s\n%s\n' "$now" "$(cat "$list")" | sort -u)
for f in $all; do
  o="$orig/$f"
  if [ ! -e "$o" ] && [ ! -e "$o.absent" ]; then
    mkdir -p "$(dirname "$o")"
    if [ -e "$src/$f" ]; then cp -p "$src/$f" "$o"; else : > "$o.absent"; fi
  fi
  mkdir -p "$tmp/$(dirname "$f")"
  if [ -e "$o" ]; then cp "$o" "$tmp/$f"; fi
done
for p in "$pdir"/*.patch; do patch -s -p1 -d "$tmp" < "$p"; done
for f in $all; do
  if [ ! -e "$tmp/$f" ]; then rm -f "$src/$f"; continue; fi
  if ! cmp -s "$tmp/$f" "$src/$f"; then
    mkdir -p "$(dirname "$src/$f")"; cp "$tmp/$f" "$src/$f"; echo "patched: $f"
  fi
done
printf '%s\n' "$now" > "$list"; rm -rf "$tmp"
