# Read-only: the values of one key ("arch", "model_name", ...) in a volume's run configs (strata-*.json, docker.json; key-like names never printed).
#   VOL=<volume> K=<key> sh cfg_key.sh
D=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data
case "$K" in *key*|*token*|*secret*|*password*) echo "refused: $K"; exit 1;; esac
find "$D" -maxdepth 8 \( -name 'strata-*.json' -o -name 'docker.json' \) -size -2M 2>/dev/null | grep -v '/models/\|/hf/\|node_modules' | while read -r f; do
  v=$(grep -o "\"$K\": *[^,}]*" "$f" | sort -u | tr '\n' ' '); [ -n "$v" ] && echo "${f#$D/}: $v"; done
