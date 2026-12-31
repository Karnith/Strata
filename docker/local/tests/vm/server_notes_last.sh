# Read-only: like server_notes.sh, but only since the last engine start (the current run).   VOL=<volume> sh server_notes_last.sh [N]
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
n=$(grep -an 'starting the engine' "$L" | tail -1 | cut -d: -f1)
echo "lines since the last start: $(tail -n +"$n" "$L" | wc -l)"
tail -n +"$n" "$L" | grep -a '^\[strata\]' | grep -av '^\[strata\] trace:' | sed -E 's/[0-9]+(\.[0-9]+)?/N/g' | cut -c1-150 | sort | uniq -c | sort -rn | head -${1:-40}
