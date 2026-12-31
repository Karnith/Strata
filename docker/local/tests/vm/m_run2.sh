# VOL=<data volume> (default strata-qwen4-main-data, image e2's; strata-qwen4-0247-data for the 0.2.47 test)
D=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/launch/docker.engine.log
m=$(grep -an 'trace:' $D | grep -a ' out=500 ' | grep -aE ' prompt=[0-9]{1,2} ' | tail -1 | cut -d: -f1)
tail -n +$((m+1)) $D | grep -a 'trace:' | sed -E 's/.*trace: //' > /tmp/tr.txt
echo "storyai trace lines after my last slot-test line ($m): $(wc -l < /tmp/tr.txt)"
awk '{p=0;r=0;d="";ws=0;sl=""; for(i=1;i<=NF;i++){ split($i,a,"="); if(a[1]=="prompt")p=a[2]; if(a[1]=="reused")r=a[2]; if(a[1]=="drafts")d=a[2]; if(a[1]=="wait_slot")ws=a[2]; if(a[1]=="slot")sl=a[2]; if(a[1]=="why")wy=a[2] }
  n++; P+=p; R+=r; if(d!=""){split(d,e,"/"); acc+=e[1]; off+=e[2]} if(ws>0.05){w++; W+=ws; if(ws>mw)mw=ws} s[sl]++; y[wy]++ }
  END{printf "requests %d: prompt tokens %d, reused %d (%.1f%%), new %.1f%%\n", n, P, R, 100*R/P, 100-100*R/P;
      printf "drafts accepted %d of %d (%.1f%%)\n", acc, off, off?100*acc/off:0;
      printf "waited for a slot > 0.05 s: %d, in all %.1f s, longest %.2f s\n", w, W, mw;
      printf "slots:"; for(k in s) printf " %s=%d", k, s[k]; printf "\nwhy:"; for(k in y) printf " %s=%d", k, y[k]; printf "\n"}' /tmp/tr.txt
n=$(grep -n "engine started" $L | tail -1 | cut -d: -f1)
echo "--- engine since its start (includes my 20 slot-test requests)"
tail -n +$n $L | grep -o "conversation cache: [a-z ]*" | sort | uniq -c | sort -rn | head -10
echo "pinned left lines: $(tail -n +$n $L | grep -c 'pinned conversation.* left to make room'), $(tail -n +$n $L | grep 'pinned conversation.* left' | tail -1 | grep -o '[0-9]* so far')"
tail -n +$n $L | grep "conversation cache: parked" | tail -1 | grep -o "parked=[0-9]* bytes=[0-9]* evictions=[0-9]*"
tail -n +$n $L | grep -o "skip parking ([a-zA-Z ]*" | sort | uniq -c
