# Read-only: greps a volume's launch logs.   VOL=<volume> sh grep_vol.sh PATTERN [FILE under state/strata/launch, default *.log]
D=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/launch
grep -a -- "$1" $D/${2:-*.log} 2>/dev/null | tail -${N:-5} | cut -c1-260
