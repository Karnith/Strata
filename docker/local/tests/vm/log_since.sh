# Read-only: [strata] notes in a volume's server log after the first "done:" line at or after TIME (YYYY-MM-DD HH:MM),
# minus progress and trace lines, cut at W chars.   VOL=<volume> T="2026-12-31 19:47" sh log_since.sh [PATTERN, commas for or]
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
n=$(grep -an "^\[strata\] done:.*${T:?T}" "$L" | head -1 | cut -d: -f1); [ -n "$n" ] || { echo "no done line at $T"; exit 0; }
tail -n +"$((n-60))" "$L" | grep -av 'thinking: \|answering: \|reading the prompt\|^\[strata\] trace:\|^\[strata\] done:' | grep -aiE -- "$(echo "${1:-.}" | tr , "|")" | cut -c1-${W:-300} | tail -${N:-20}
