# VOL=<data volume> (default strata-qwen4-main-data, image e2's; strata-qwen4-0247-data for the 0.2.47 test)
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/launch/docker.engine.log
T=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
n=$(grep -n "engine started" $L | tail -1 | cut -d: -f1)
echo "engine start line $n: $(sed -n ${n}p $L | cut -c1-40) $(sed -n ${n}p $L | grep -o -- '--conversation-cache-slots [0-9]*\|--prompt-cache-root [0-9]*\|--prefill-yield-tokens [0-9]*\|INFO.*pin_evict=1' | tr '\n' ' ')"
tail -n +$n $L | grep -o "conversation cache: [a-z ]*" | sort | uniq -c | sort -rn | head -8
tail -n +$n $L | grep "conversation cache: parked" | tail -1 | grep -o "parked=[0-9]* bytes=[0-9]* evictions=[0-9]*"
echo "pinned left lines: $(tail -n +$n $L | grep -c "pinned conversation.* left to make room")"; tail -n +$n $L | grep "pinned conversation.* left" | tail -1 | grep -o "[0-9]* so far"
echo "last trace: $(tail -1 $T | cut -c1-60)"; date
