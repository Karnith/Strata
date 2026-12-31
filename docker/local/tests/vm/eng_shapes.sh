# Read-only: the shapes of engine log lines matching PATTERN (extended regex) since the engine's last start, digits
# folded to N, with counts.   VOL=<volume> sh eng_shapes.sh PATTERN [N]
E=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/launch/docker.engine.log
n=$(grep -an 'engine started:' "$E" | tail -${SEG:-1} | head -1 | cut -d: -f1); [ -n "$n" ] || n=1
[ -n "$ALL" ] && n=1
tail -n +"$n" "$E" | grep -aiE -- "$1" | sed -E 's/[0-9a-f]{8,}/ID/g; s/[0-9]+(\.[0-9]+)?/N/g' | cut -c1-220 | sort | uniq -c | sort -rn | head -${2:-25}
