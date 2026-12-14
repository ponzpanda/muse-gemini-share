#!/bin/sh
# /root/sf6_net_probe.sh
# OpenWrt 25.12.6 (Linksys WHW03 V2) SF6 Session Network Probe
# Usage: /root/sf6_net_probe.sh start <session_id> | stop <session_id>

ACTION="$1"
SESSION_ID="$2"

if [ -z "$ACTION" ] || [ -z "$SESSION_ID" ]; then
  echo "Usage: $0 {start|stop} <session_id>" >&2
  exit 1
fi

# Sanitize session_id to prevent path traversal
SAFE_ID=$(echo "$SESSION_ID" | tr -cd 'A-Za-z0-9_-')
PROBE_DIR="/tmp/sf6_probe_${SAFE_ID}"
PID_FILE="${PROBE_DIR}/probe.pid"

start_probe() {
  if [ -f "$PID_FILE" ]; then
    OLD_PID=$(cat "$PID_FILE")
    if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
      echo "Probe already running (PID: $OLD_PID)"
      exit 0
    fi
  fi
  mkdir -p "$PROBE_DIR"
  # Check if ping supports fractional interval (-i 0.5); fallback to 1s if BusyBox rejects 0.5
  PING_INTERVAL="0.5"
  if ! ping -c 1 -W 1 -i 0.5 127.0.0.1 >/dev/null 2>&1; then
    PING_INTERVAL="1"
  fi
  # Record initial router metadata (RAM /tmp only to protect NAND)
  {
    echo "session_id=${SAFE_ID}"
    echo "start_epoch=$(date +%s)"
    echo "start_iso=$(date -Iseconds 2>/dev/null || date)"
    echo "uptime=$(cat /proc/uptime)"
    echo "ping_interval=${PING_INTERVAL}"
    echo "--- sqm_uci ---"
    uci show sqm 2>/dev/null
    echo "--- tc_qdisc_init ---"
    tc -s qdisc show dev wan 2>/dev/null
    tc -s qdisc show dev ifb4wan 2>/dev/null
    echo "--- softnet_init ---"
    cat /proc/net/softnet_stat 2>/dev/null
  } > "${PROBE_DIR}/router_meta.txt"

  # Background worker detached from SSH session
  (
    PING_PID=""
    trap '[ -n "$PING_PID" ] && kill "$PING_PID" 2>/dev/null; exit 0' TERM INT

    ping -i "$PING_INTERVAL" -W 1 1.1.1.1 > "${PROBE_DIR}/router_ping.log" 2>&1 &
    PING_PID=$!
    echo "$PING_PID" > "${PROBE_DIR}/ping.pid"

    while true; do
      TS=$(date +%s)
      LOAD=$(cut -d ' ' -f1-3 /proc/loadavg 2>/dev/null)
      {
        echo "=== TS:${TS} LOAD:${LOAD} ==="
        tc -s qdisc show dev wan 2>/dev/null
        tc -s qdisc show dev ifb4wan 2>/dev/null
      } >> "${PROBE_DIR}/router_sqm.log"
      sleep 1 &
      wait $!
    done
  ) </dev/null >/dev/null 2>&1 &
  BG_PID=$!
  echo "$BG_PID" > "$PID_FILE"
  echo "Started SF6 net probe for ${SAFE_ID} (PID: ${BG_PID}, ping_interval: ${PING_INTERVAL}s)"
}

stop_probe() {
  # Review R2-003: absent probe dir means not running or already collected;
  # say so with a distinct exit code instead of fake success.
  if [ ! -d "$PROBE_DIR" ]; then
    echo "Probe dir not found for ${SAFE_ID} (not running or already collected)" >&2
    exit 3
  fi
  PIDS=""
  if [ -f "${PROBE_DIR}/ping.pid" ]; then
    PIDS="$PIDS $(cat "${PROBE_DIR}/ping.pid")"
    rm -f "${PROBE_DIR}/ping.pid"
  fi
  if [ -f "$PID_FILE" ]; then
    PIDS="$PIDS $(cat "$PID_FILE")"
    rm -f "$PID_FILE"
  fi
  for pid in $PIDS; do
    [ -n "$pid" ] && kill "$pid" 2>/dev/null
  done
  # Wait (max ~2s) for the processes to actually exit so the caller's scp
  # does not race appends to router_sqm.log. No unscoped pkill fallback:
  # pid files are authoritative, and killing every ping to 1.1.1.1 could
  # hit unrelated monitoring.
  DEADLINE=$(( $(date +%s) + 2 ))
  while [ "$(date +%s)" -lt "$DEADLINE" ]; do
    ALIVE=0
    for pid in $PIDS; do
      kill -0 "$pid" 2>/dev/null && ALIVE=1
    done
    [ "$ALIVE" -eq 0 ] && break
    sleep 1
  done

  {
    echo "end_epoch=$(date +%s)"
    echo "end_iso=$(date -Iseconds 2>/dev/null || date)"
    echo "uptime_end=$(cat /proc/uptime)"
    echo "--- softnet_end ---"
    cat /proc/net/softnet_stat 2>/dev/null
  } >> "${PROBE_DIR}/router_meta.txt"

  echo "Stopped SF6 net probe for ${SAFE_ID}"
}

case "$ACTION" in
  start)
    start_probe
    ;;
  stop)
    stop_probe
    ;;
  *)
    echo "Invalid action: $ACTION" >&2
    exit 1
    ;;
esac
