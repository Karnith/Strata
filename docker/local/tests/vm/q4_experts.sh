# VOL=<data volume> (default strata-qwen4-main-data, image e2's). Read-only: the last engine start's lines about where the
# experts live (on the card / in RAM) and the card's memory, and the picture reader file's size.
V=/var/lib/containers/storage/volumes
E=$V/${VOL:-strata-qwen4-main-data}/_data/state/strata/launch/docker.engine.log
n=$(grep -an "engine started" $E | tail -1 | cut -d: -f1)
tail -n +$((n > 300 ? n - 300 : 1)) $E | grep -aiE "expert|vram|resident|hot set|on gpu|in ram|pool|budget" | grep -avi "conversation cache" | cut -c1-220 | head -30
ls -la $V/llm-models/_data/Qwen4-35B-A3B/
