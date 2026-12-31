# Read-only: the engine's per-request lines with at least MIN generated tokens, newest N.   VOL=<volume> sh gen_lines.sh [MIN] [N]
E=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/launch/docker.engine.log
grep -a "^strata serve: prompt .* generated in" "$E" | awk -v m=${1:-200} '{for(i=1;i<=NF;i++) if($(i+1)=="generated" && $(i+2)=="in") g=$i; if (g+0 >= m) print}' \
  | tail -${2:-12} | sed 's/strata serve: //; s/ tokens = / = /; s/ checkpoints\?//' | cut -c1-200
