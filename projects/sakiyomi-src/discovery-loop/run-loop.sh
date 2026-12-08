#!/bin/bash
# サキヨミ探索ループの常駐ランナー。設計どおりに終了 (停止条件/周回上限) したら
# マーカーを残して正常終了し、異常終了のときだけ systemd に再起動させる。
cd /home/hatch/workspace/sakiyomi-btc-alert/discovery-loop || exit 1
rm -f loop-finished.txt
python3 loop.py --rounds 100000 --rules-per-round 5 --patience-min 40 >> loop-run.log 2>&1
code=$?
if [ $code -eq 0 ]; then
  echo "$(date -Is) finished normally" > loop-finished.txt
fi
exit $code
