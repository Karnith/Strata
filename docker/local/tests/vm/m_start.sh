# VOL=<data volume> (default strata-qwen4-main-data, image e2's; strata-qwen4-0247-data for the 0.2.47 test)
D=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata
E=$D/launch/docker.engine.log
n=$(grep -an 'strata generate\|strata serve' $E | tail -400 | head -1 | cut -d: -f1)
grep -a '^INFO logit_bias' $E | tail -1 | tr ' ' '\n' | grep -E 'batch_slots|slot_cache|batch_groups|slot_read|bt_logprobs|pin_evict|conversation_cache_mib|conversation_cache_slots|engine='
grep -a 'batch-mtp\|slot drafters' $E | tail -2
grep -a 'components/shapes' $E | tail -1 | grep -o '/opt/strata/components/shapes/q4_lite/engine/[^/]*/strata'
