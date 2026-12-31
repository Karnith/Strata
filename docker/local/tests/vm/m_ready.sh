# VOL=<data volume> (default strata-qwen4-main-data, image e2's; strata-qwen4-0247-data for the 0.2.47 test), PORT=<port> (default 8091; ${PORT:-8091} for the 0.2.47 test)
case ${PORT:-8091} in 8093) gw=10.89.6.1;; *) gw=10.89.5.1;; esac   # each Compose project's network gateway (8091: e2's network, which strata_qwen4_0248 joined)
K=$(grep '^STRATA_API_KEY=' /mnt/d/Strata/.env | cut -d= -f2- | tr -d '"'"'"'\r')
for i in $(seq 1 90); do
  c=$(curl -s -o /dev/null -w '%{http_code}' -m 20 http://$gw:${PORT:-8091}/v1/chat/completions -H "Authorization: Bearer $K" -H 'Content-Type: application/json' -d '{"model":"m","messages":[{"role":"user","content":"hi"}],"max_tokens":2,"reasoning_effort":"none"}')
  [ "$c" = 200 ] && { echo "ready after ${i}x5s"; exit 0; }
  sleep 5
done; echo "not ready ($c)"
