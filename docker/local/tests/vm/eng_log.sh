# Read-only: lines of a volume's engine log.   VOL=<volume> sh eng_log.sh PATTERN [N]   (the newest N matches, cut at 400 chars)
E=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/launch/docker.engine.log
grep -a -- "$1" $E | tail -${2:-5} | cut -c1-${W:-400}
