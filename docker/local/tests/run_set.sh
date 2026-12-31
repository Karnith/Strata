# storyaiapp's call shapes against one server, one after another (2026-12-31): m_mix, m_narr, m_slots, m_dstep 1 and 2.
# Run it in WSL Ubuntu, with the server up and memory settled:
#   MSYS_NO_PATHCONV=1 wsl -d Ubuntu -- sh /mnt/d/Strata/docker/local/tests/run_set.sh PORT TAG [SCRIPTS]
# SCRIPTS (default "m_mix.py m_narr.py m_slots.py m_dstep.py:1 m_dstep.py:2"; NAME:ARG passes one more argument).
# Appends to docker/local/logs/TAG-<date>.txt; m_mix.py's JSON goes to docker/local/logs/m_mix_TAG.json.
port=${1:?PORT}; tag=${2:?TAG}; scripts=${3:-"m_mix.py m_narr.py m_slots.py m_dstep.py:1 m_dstep.py:2"}
# Each Compose project has its own podman network, and its gateway is the address that reaches the published port from
# WSL Ubuntu (127.0.0.1 does not): e2's network strata-qwen4-main_default is 10.89.5.1, and strata_qwen4_0248 joined it on
# 8091 on 2026-12-31 (it was on its own network, 10.89.6.1, while it was tested on 8093). HOST overrides.
case $port in 8093) gw=10.89.6.1;; *) gw=10.89.5.1;; esac
T=/mnt/d/Strata/docker/local/tests; B=http://${HOST:-$gw}:$port; E=/mnt/d/Strata/.env
L=/mnt/d/Strata/docker/local/logs/$tag-$(date +%F).txt
cd /mnt/d/Strata/docker/local/logs || exit 2
for s in $scripts; do
  name=${s%%:*}; arg=""; [ "$name" != "$s" ] && arg=${s#*:}
  echo "=== $name $B $E $tag $arg ($(date +%H:%M:%S))" >> "$L"
  python3 -I "$T/$name" "$B" "$E" "$tag" $arg >> "$L" 2>&1
done
echo "=== done $(date +%H:%M:%S)" >> "$L"
tail -n 40 "$L" | grep -E "all  |no pin|pin:|round 2|first token|longest 0|done"
