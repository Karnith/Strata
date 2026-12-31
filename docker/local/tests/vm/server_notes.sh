# Read-only: the kinds of [strata] notes in a volume's server log, numbers folded to N, with counts (no request content).
#   VOL=<volume> sh server_notes.sh [N]
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
echo "lines: $(wc -l < "$L")"
grep -a '^\[strata\]' "$L" | sed -E 's/[0-9]+(\.[0-9]+)?/N/g' | cut -c1-120 | sort | uniq -c | sort -rn | head -${1:-40}
