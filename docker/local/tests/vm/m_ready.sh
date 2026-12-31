K=$(grep '^STRATA_API_KEY=' /mnt/d/Strata/.env | cut -d= -f2- | tr -d '"'"'"'\r')
for i in $(seq 1 90); do
  c=$(curl -s -o /dev/null -w '%{http_code}' -m 20 http://10.89.5.1:8091/v1/chat/completions -H "Authorization: Bearer $K" -H 'Content-Type: application/json' -d '{"model":"m","messages":[{"role":"user","content":"hi"}],"max_tokens":2,"reasoning_effort":"none"}')
  [ "$c" = 200 ] && { echo "ready after ${i}x5s"; exit 0; }
  sleep 5
done; echo "not ready ($c)"
