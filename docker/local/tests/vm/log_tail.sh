# Read-only: the newest [strata] notes and other lines of a volume's server log, minus progress, trace, done and
# "thinking limited" lines, cut at W chars.   VOL=<volume> sh log_tail.sh [N]
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
tail -n ${M:-600} "$L" | grep -av 'thinking: \|answering: \|reading the prompt\|^\[strata\] trace:\|^\[strata\] done:\|thinking limited' | cut -c1-${W:-300} | tail -${1:-30}
