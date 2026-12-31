# Read-only: the time of the last few finished requests in a volume's server log (timestamps only), and the clock now.
#   VOL=<volume> sh last_activity.sh [N]
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
grep -a '^\[strata\] done:' "$L" | grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9:]{8}' | tail -${1:-3}
echo "now (UTC): $(date -u '+%Y-%m-%d %H:%M:%S')"
