# Read-only: the picture reader files in llm-models (Qwen4's Vision.strata with its SHA-256; Flash-Next's mmproj files) and
# the vision setting of the Flash-Next run configs.
V=/var/lib/containers/storage/volumes
sha256sum $V/llm-models/_data/Qwen4-35B-A3B/Qwen4-35B-A3B-Vision.strata
find $V/llm-models/_data -iname "*mmproj*" -o -iname "*vision*" | xargs -r ls -la
grep -o '"vision"[^}]*}' $V/strata-data/_data/install/strata-iq3_xxs.json 2>/dev/null | cut -c1-200
find $V/strata-data/_data -iname "*mmproj*" -o -iname "*vision*.gguf" 2>/dev/null | xargs -r ls -la
