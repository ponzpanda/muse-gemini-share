#!/bin/bash
# usage: transfer2.sh <local-file> <pc-file-name>
# Sends a file to the PC kit folder as base64 chunks inside command arguments
# (stdin streaming through the tunnel is unreliable; short calls are not).
LOCAL="$1"; NAME="$2"
PCDIR='C:\Users\jshos\Muse\sf6-session-kit'
ssh_pc() {
  ssh -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=no \
      -o UserKnownHostsFile=/dev/null -o ConnectTimeout=15 \
      -o ProxyCommand="python3 /home/hatch/workspace/router/tunnel.py %h %p" \
      -i /home/hatch/.ssh/id_ed25519 jshos@192.168.1.160 "$@"
}
B64=$(base64 -w0 "$LOCAL")
TOTAL=${#B64}; CHUNK=6000; i=0; first=1
while [ $i -lt $TOTAL ]; do
  part=${B64:$i:$CHUNK}
  if [ $first -eq 1 ]; then MODE=Create; first=0; else MODE=Append; fi
  ssh_pc "powershell -NoProfile -Command \"\$b=[Convert]::FromBase64String('$part'); \$fs=[IO.File]::Open('$PCDIR\\$NAME',[IO.FileMode]::$MODE,[IO.FileAccess]::Write); \$fs.Write(\$b,0,\$b.Length); \$fs.Close(); 'ok'\"" | grep -q ok || { echo "CHUNK FAILED at $i"; exit 1; }
  i=$((i+CHUNK))
done
LOCALSIZE=$(stat -c %s "$LOCAL")
PCSIZE=$(ssh_pc "powershell -NoProfile -Command \"(Get-Item '$PCDIR\\$NAME').Length\"")
echo "$NAME local=$LOCALSIZE pc=$PCSIZE"
