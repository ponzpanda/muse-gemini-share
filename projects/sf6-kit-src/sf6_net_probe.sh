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

# Safety caps (2026-12-17 incident: a probe whose stop never ran filled
# the router /tmp tmpfs with a 238.7MB router_sqm.log). The worker now
# self-terminates after MAX_RUNTIME_SEC and keeps each log under
# MAX_LOG_BYTES by truncating to the newest quarter. Env overrides exist
# only for testing.
MAX_RUNTIME_SEC="${SF6_PROBE_MAX_RUNTIME_SEC:-21600}"
MAX_LOG_BYTES="${SF6_PROBE_MAX_LOG_BYTES:-10485760}"

cleanup_stale_probes() {
  # Kill and remove probe dirs from earlier sessions (any dir but ours).
  for d in /tmp/sf6_probe_*; do
    [ -d "$d" ] || continue
    [ "$d" = "$PROBE_DIR" ] && continue
    for pf in "$d/ping.pid" "$d/probe.pid"; do
      if [ -f "$pf" ]; then
        pid=$(cat "$pf" 2>/dev/null)
        [ -n "$pid" ] && kill "$pid" 2>/dev/null
      fi
    done
    rm -rf "$d"
  done
}

start_probe() {
  cleanup_stale_probes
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

    START_TS=$(date +%s)
    ITER=0
    while true; do
      TS=$(date +%s)
      if [ $((TS - START_TS)) -ge "$MAX_RUNTIME_SEC" ]; then
        echo "probe self-terminated: max runtime ${MAX_RUNTIME_SEC}s reached" >> "${PROBE_DIR}/router_meta.txt"
        [ -n "$PING_PID" ] && kill "$PING_PID" 2>/dev/null
        exit 0
      fi
      LOAD=$(cut -d ' ' -f1-3 /proc/loadavg 2>/dev/null)
      {
        echo "=== TS:${TS} LOAD:${LOAD} ==="
        tc -s qdisc show dev wan 2>/dev/null
        tc -s qdisc show dev ifb4wan 2>/dev/null
      } >> "${PROBE_DIR}/router_sqm.log"
      ITER=$((ITER + 1))
      if [ $((ITER % 30)) -eq 0 ]; then
        for logf in "${PROBE_DIR}/router_sqm.log" "${PROBE_DIR}/router_ping.log"; do
          SZ=$(wc -c < "$logf" 2>/dev/null || echo 0)
          if [ "$SZ" -gt "$MAX_LOG_BYTES" ]; then
            tail -c $((MAX_LOG_BYTES / 4)) "$logf" > "${logf}.tmp" 2>/dev/null && mv "${logf}.tmp" "$logf"
            echo "log truncated: $logf was ${SZ} bytes (cap ${MAX_LOG_BYTES})" >> "${PROBE_DIR}/router_meta.txt"
          fi
        done
      fi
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
