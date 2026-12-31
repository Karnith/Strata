# Read-only: the shape of [strata] trace lines since the last start (digits folded to N, ids cut), so we see which fields they carry.
#   VOL=<volume> [ALL=1] sh trace_shape.sh [N]   (ALL=1: the whole log, not just since the last start)
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
n=1; [ -n "$ALL" ] || n=$(grep -an 'starting the engine' "$L" | tail -1 | cut -d: -f1)
tail -n +"$n" "$L" | grep -a '^\[strata\] trace:' | sed -E 's/[0-9a-f]{6,}/ID/g; s/[0-9]+(\.[0-9]+)?/N/g' | cut -c1-400 | sort | uniq -c | sort -rn | head -${1:-12}
