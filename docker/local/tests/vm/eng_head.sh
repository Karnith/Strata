# Read-only: size and first lines of a volume's engine log.   VOL=<volume> sh eng_head.sh [BYTES]
E=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/launch/docker.engine.log
ls -la "$E"; head -c ${1:-3000} "$E" | cut -c1-300
