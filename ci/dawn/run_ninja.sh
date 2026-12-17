#!/bin/bash
# run_ninja.sh DIR DEADLINE_EPOCH LOG TARGET...   prints one word: done | running | failed
# Runs ninja -k 0 (build all that does not depend on a failure) until it ends or the deadline comes, then stops
# it with SIGTERM: ninja keeps every finished step, and the next job goes on from there. "failed" = at least one
# FAILED: line in the log, also when the deadline stopped ninja. After the first failure ninja gets GRACE more
# seconds (other failures show in the same run), not the hours that are left. Progress goes to stderr.
dir=$1; deadline=$2; log=$3; shift 3
rm -f "$dir/.deadline"
"${NINJA:-ninja}" -C "$dir" -j"${JOBS:-3}" -k 0 "$@" > "$log" 2>&1 & pid=$!
seen=0; polls=0
while kill -0 $pid 2>/dev/null; do
  now=$(date +%s)
  failed=$(grep -c '^FAILED:' "$log" || true)
  if [ "$failed" -gt "$seen" ]; then
    grep '^FAILED:' "$log" | tail -n +$((seen + 1)) | sed 's/^/::error::/' >&2
    seen=$failed
    if [ $((now + ${GRACE:-1200})) -lt "$deadline" ]; then deadline=$((now + ${GRACE:-1200})); fi
  fi
  if [ "$now" -ge "$deadline" ]; then touch "$dir/.deadline"; kill -TERM $pid 2>/dev/null; fi
  polls=$((polls + 1))
  if [ $((polls % ${EVERY:-10})) -eq 0 ]; then
    { tail -1 "$log" | cut -c1-200; sysctl -n vm.swapusage 2>/dev/null || true; } >&2
  fi
  sleep "${POLL:-30}"
done
wait $pid; rc=$?
if grep -q '^FAILED:' "$log"; then echo failed
elif [ $rc -eq 0 ]; then echo done
elif [ -e "$dir/.deadline" ]; then echo running
else echo failed; fi
