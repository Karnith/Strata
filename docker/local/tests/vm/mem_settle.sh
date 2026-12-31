# Read-only: waits until the VM's available memory settles before a model loads (2026-12-31, the user's rule).
# Settled: three readings 10 s apart within 200 MB of each other. Prints the readings and the biggest processes.
prev=""; same=0
for i in $(seq 1 60); do
  a=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
  echo "$(date +%H:%M:%S) available ${a} MB"
  if [ -n "$prev" ] && [ $((a - prev)) -lt 200 ] && [ $((prev - a)) -lt 200 ]; then same=$((same + 1)); else same=0; fi
  prev=$a
  [ $same -ge 2 ] && { echo "settled: ${a} MB available of $(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo) MB"; ps -eo rss,comm --sort=-rss | head -6; exit 0; }
  sleep 10
done
echo "not settled after 10 min"; exit 1
