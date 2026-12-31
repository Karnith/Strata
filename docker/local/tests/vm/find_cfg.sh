# Read-only: run configs and shared-settings files in a volume (names, sizes, times), and which of them carry
# "sampling", "repetition_penalty", "frequency_penalty", "presence_penalty" or "min_p" (counts only).   VOL=<volume> sh find_cfg.sh
D=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data
find "$D" -maxdepth 8 \( -name '*shared-settings*' -o -name 'strata-*.json' -o -name 'docker.json' -o -name 'config*.json' \) -size -2M 2>/dev/null \
  | grep -v '/models/\|/hf/\|node_modules' | head -30 | while read -r f; do
  printf '%s  %s  %s' "$(stat -c %y "$f" | cut -c1-16)" "$(stat -c %s "$f")" "${f#$D/}"
  for k in sampling repetition_penalty frequency_penalty presence_penalty min_p; do c=$(grep -c "\"$k\"" "$f"); [ "$c" -gt 0 ] && printf '  %s=%s' "$k" "$c"; done; echo; done
