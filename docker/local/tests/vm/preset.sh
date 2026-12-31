# Read-only: a volume's docker launch preset (the API key's value is hidden).   VOL=<volume> sh preset.sh
F=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/config/strata/launch-presets/docker.json
sed -E 's/("(api_key|key|token)[a-z_]*": *")[^"]*"/\1***"/g' "$F"
