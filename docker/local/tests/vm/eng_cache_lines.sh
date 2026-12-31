# Read-only: since the engine's last start (SEG=k: the k-th last start to the next one), the conversation cache's size line
# and counts of its park / restore / evict events (numbers only).   VOL=<volume> [SEG=k] sh eng_cache_lines.sh
E=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/launch/docker.engine.log
k=${SEG:-1}; a=$(grep -an 'engine started:' "$E" | tail -$k | head -1 | cut -d: -f1); b=$(grep -an 'engine started:' "$E" | tail -$k | sed -n 2p | cut -d: -f1)
[ -n "$b" ] && seg() { sed -n "${a},$((b-1))p" "$E"; } || seg() { tail -n +"$a" "$E"; }
seg | grep -a 'sized from the free RAM' | sed -E 's/\(--conversation.*//' | head -2
for p in 'parked [0-9]+ tokens in' 'restored [0-9]+ tokens \(checkpoint\)' 'restored [0-9]+ tokens \(live\)' 'borrowed' 'evicted from RAM' 'spilled' 'read [0-9]+ tokens back from the SSD' 'skip parking' 'not parked' 'prompt [0-9]+ tokens = '; do
  printf '%6s  %s\n' "$(seg | grep -acE "$p")" "$p"; done
seg | grep -aoE 'skip parking \([0-9]+ tokens, below the [0-9]+ minimum' | sed -E 's/[0-9]+ tokens/N tokens/' | sort | uniq -c | head -3
seg | grep -aoE 'parked=[0-9]+ bytes=[0-9]+' | tail -1
