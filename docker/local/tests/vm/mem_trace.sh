# Read-only: records the VM's memory every second through an engine start, to know how low free RAM dips before it settles
# (2026-12-31: the user sees it drop under 1 GB at a first start, then settle at 4-6 GB or more).
#   sh mem_trace.sh TAG [MAX_S]       start it, then start the container; it ends by itself
# Every second: seconds since start, MemAvailable, MemFree, swap used (MB), and the biggest process (RSS MB, name).
# Settled: at least 120 s in, at least 30 s past the lowest point, and the last 60 readings within 300 MB of each other.
# Writes /mnt/d/Strata/docker/local/logs/mem-TAG.txt (per second) and prints the summary (also appended to that file).
tag=${1:?TAG}; max=${2:-1800}
out=/mnt/d/Strata/docker/local/logs/mem-$tag.txt
mkdir -p "$(dirname "$out")"
echo "# s available_mb free_mb swap_used_mb top_rss_mb top_name   ($(date '+%Y-%m-%d %H:%M:%S'))" > "$out"
t0=$(date +%s); low=999999; low_t=0; low_top=""; settled=""
while :; do
  now=$(( $(date +%s) - t0 ))
  set -- $(awk '/^MemAvailable:/ {a=int($2/1024)} /^MemFree:/ {f=int($2/1024)} /^SwapTotal:/ {st=$2} /^SwapFree:/ {sf=$2}
               END {print a, f, int((st-sf)/1024)}' /proc/meminfo)
  a=$1; f=$2; sw=$3
  top=$(ps -eo rss=,comm= --sort=-rss | head -1 | awk '{printf "%d %s", $1/1024, $2}')
  echo "$now $a $f $sw $top" >> "$out"
  if [ "$a" -lt "$low" ]; then low=$a; low_t=$now; low_top=$top; fi
  if [ "$now" -ge 120 ] && [ $(( now - low_t )) -ge 30 ]; then
    span=$(tail -n 60 "$out" | awk '$1 ~ /^[0-9]+$/ {if (mn == "" || $2 < mn) mn = $2; if ($2 > mx) mx = $2} END {print mx - mn}')
    [ "${span:-999999}" -le 300 ] && { settled=$a; break; }
  fi
  [ "$now" -ge "$max" ] && break
  sleep 1
done
first=$(awk 'NR == 2 {print $2}' "$out")
sum="# $tag: before ${first} MB available; lowest ${low} MB at ${low_t} s (biggest process then: ${low_top#* }, ${low_top%% *} MB); "
if [ -n "$settled" ]; then sum="${sum}settled at ${settled} MB after ${now} s"; else sum="${sum}not settled after ${now} s (last ${a} MB)"; fi
sum="$sum; swap used at the end ${sw} MB"
echo "$sum" | tee -a "$out"
