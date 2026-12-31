# Read-only: the VM's available memory, file cache and dirty pages (MB), one line.   sh mem_cache.sh
awk '/^MemAvailable:/ {a=int($2/1024)} /^Cached:/ {c=int($2/1024)} /^Dirty:/ {d=int($2/1024)} END {print "available " a " MB, cache " c " MB, dirty " d " MB"}' /proc/meminfo
