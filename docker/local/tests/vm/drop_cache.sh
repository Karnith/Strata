# Clears the VM's clean file cache before a container start (2026-12-31, the user's OK: "Clear it before starts").
# Why: the WSL VM (52 GB limit) keeps stale file cache, so a Strata start fills the VM and leaves Windows 1-4 GB free.
# Only clean cache is dropped (sync first); no data is lost. The next start reads its model files from disk again.
#   MSYS_NO_PATHCONV=1 wsl -d podman-machine-default -u root -- sh /mnt/d/Strata/docker/local/tests/vm/drop_cache.sh
before=$(awk '/^MemAvailable:/ {a=int($2/1024)} /^Cached:/ {c=int($2/1024)} /^MemFree:/ {f=int($2/1024)} END {print "free " f " MB, cache " c " MB, available " a " MB"}' /proc/meminfo)
sync; echo 1 > /proc/sys/vm/drop_caches
after=$(awk '/^MemAvailable:/ {a=int($2/1024)} /^Cached:/ {c=int($2/1024)} /^MemFree:/ {f=int($2/1024)} END {print "free " f " MB, cache " c " MB, available " a " MB"}' /proc/meminfo)
echo "before: $before"; echo "after:  $after"
