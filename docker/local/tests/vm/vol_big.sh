# Read-only: a volume's files over 50 MB (real files and symlinks, where links point), and its total size.
#   VOL=<volume> sh vol_big.sh
V=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data
cd "$V" || exit 2
echo "== symlinks to model files:"; find . -type l -printf '%p -> %l\n' | grep -i "models\|\.strata\|\.gguf" | sed 's#^\./##' | head -20
echo "== real files over 50 MB:"; find . -type f -size +50M -printf '%s %p\n' | awk '{printf "%7.2f GB  %s\n", $1/1073741824, $2}' | sed 's#  \./#  #' | sort -k3
echo "== total:"; du -sh . | cut -f1
