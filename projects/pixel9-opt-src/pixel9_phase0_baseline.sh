#!/usr/bin/env bash
# Pixel 9 Phase 0 ベースライン計測・設定バックアップスクリプト（改訂版 / 非root ADB / デフォルト読み取り専用・機微情報マスク既定）
#
# 改訂ポイント (P9O-02 / P9O-04 / P9O-08 / P9O-09):
#   - 2026-12-21実機確定パッケージID一式（com.facebook.aura / Gmail / OCN / サキヨミ両 等）を標準監視対象へ収録
#   - デフォルトで SSID / BSSID / MAC / IP / android_id / メール / シリアル番号等をマスク出力
#   - summary.txt へ Data Saver whitelist (ds_white) と Doze whitelist (doze_white) 突合列および Doze監査結果を追加
#
# 使い方:
#   ./pixel9_phase0_baseline.sh
#   ./pixel9_phase0_baseline.sh --reset-batterystats
#   ./pixel9_phase0_baseline.sh --serial <SERIAL> --out-dir <DIR> --extra-package <PKG>

set -euo pipefail

SERIAL=""
OUT_DIR=""
RESET_BATTERYSTATS=0
INCLUDE_RAW_SENSITIVE=0
EXTRA_PACKAGES=()
EXTRA_EXCLUDED=()

usage() {
  cat <<'EOF'
Usage: pixel9_phase0_baseline.sh [options]
  --serial <SERIAL>          複数端末接続時に対象のADBシリアルを指定
  --out-dir <DIR>            出力先ディレクトリ（省略時: ./pixel9_baseline_YYYYMMDD_HHMMSS）
  --extra-package <PKG>      追加で状態確認するパッケージ名（複数回指定可）
  --extra-excluded <PKG>     muse|sakiyomi 自動検出から除外する凍結アプリ等のパッケージ名（複数回指定可）
  --reset-batterystats       全取得完了後に dumpsys batterystats --reset を実行
  --include-raw-sensitive    マスク前生ダンプを <OUT_DIR>/raw_local_only へ追加保存（共有厳禁）
  -h, --help                 このヘルプを表示
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --serial)
      SERIAL="${2:?--serial requires a value}"
      shift 2
      ;;
    --out-dir)
      OUT_DIR="${2:?--out-dir requires a value}"
      shift 2
      ;;
    --extra-package)
      EXTRA_PACKAGES+=("${2:?--extra-package requires a value}")
      shift 2
      ;;
    --extra-excluded)
      EXTRA_EXCLUDED+=("${2:?--extra-excluded requires a value}")
      shift 2
      ;;
    --reset-batterystats)
      RESET_BATTERYSTATS=1
      shift
      ;;
    --include-raw-sensitive)
      INCLUDE_RAW_SENSITIVE=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

# --- 機微情報マスク関数 (P9O-04) ---
# stdin -> stdout, arg1=mode (generic|settings|wifi_networks), arg2=serial
mask_sensitive_stream() {
  local mode="${1:-generic}"
  local dev_serial="${2:-}"
  local py_bin=""
  if command -v python3 >/dev/null 2>&1; then
    py_bin="python3"
  elif command -v python >/dev/null 2>&1; then
    py_bin="python"
  fi
  if [[ -n "$py_bin" ]]; then
    MASK_MODE="$mode" MASK_SERIAL="$dev_serial" "$py_bin" -c '
import os, re, sys

mode = os.environ.get("MASK_MODE", "generic")
serial = os.environ.get("MASK_SERIAL", "")
text = sys.stdin.read()

if serial:
    text = text.replace(serial, "[REDACTED_SERIAL]")

if mode == "settings":
    text = re.sub(
        r"(?im)^(android_id|bluetooth_address|bluetooth_name|device_name|advertising_id|lock_screen_owner_info[^\s=]*|wifi_[^\s=]*(?:ssid|pass|key|mac)[^\s=]*|[^\s=]*(?:token|secret|password|passwd|auth_key|api_key|account)[^\s=]*)=.*$",
        r"\1=[REDACTED]",
        text,
    )

if mode == "wifi_networks":
    out = []
    for line in text.splitlines():
        m1 = re.match(r"^\s*\"[^\"]+\"\s+(true|false)\b(.*)$", line)
        m2 = re.match(r"^\s*(?!===|#|Restrict|No\s)\S+\s+(true|false)\b(.*)$", line)
        if m1:
            out.append("\"[REDACTED_SSID]\" " + m1.group(1) + m1.group(2))
        elif m2:
            out.append("[REDACTED_SSID] " + m2.group(1) + m2.group(2))
        else:
            out.append(line)
    text = "\n".join(out) + ("\n" if text.endswith("\n") else "")

text = re.sub(r"(?i)(\bSSID:\s*)\"[^\"]*\"", r"\1\"[REDACTED_SSID]\"", text)
text = re.sub(r"(?i)(\bSSID:\s*)([^\s,\"]+)", r"\1[REDACTED_SSID]", text)
text = re.sub(r"(?i)\b(wifiNetworkKey|networkId|ssid)=(\"[^\"]*\"|[^\s,}\]]+)", r"\1=[REDACTED_SSID]", text)
text = re.sub(r"(?i)(\bextra:\s*)\"[^\"]*\"", r"\1\"[REDACTED_SSID]\"", text)
text = re.sub(r"(?i)\b(subscriberId|imsi|iccid)=(\"[^\"]*\"|[^\s,}\]]+)", r"\1=[REDACTED_SUBSCRIBER_ID]", text)
text = re.sub(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b", "[REDACTED_MAC]", text)
text = re.sub(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "[REDACTED_EMAIL]", text)

def _mask_ipv4(m):
    ip = m.group(0)
    if ip in ("0.0.0.0", "127.0.0.1", "8.8.8.8", "8.8.4.4", "1.1.1.1") or re.match(r"^172\.19\.0\.\d+$", ip):
        return ip
    return "[REDACTED_IPV4]"

def _mask_ipv6(m):
    v6 = m.group(0)
    if v6 in ("::/0", "::1", "::"):
        return v6
    return "[REDACTED_IPV6]"

text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", _mask_ipv4, text)
text = re.sub(r"(?<![0-9A-Fa-f:])(?:(?:[0-9A-Fa-f]{1,4}:){3,7}[0-9A-Fa-f]{1,4}|[0-9A-Fa-f:]*::[0-9A-Fa-f:]*)(?:/\d{1,3})?(?![0-9A-Fa-f:])", _mask_ipv6, text)

sys.stdout.write(text)
'
  else
    # python3 が無い環境向け sed フォールバック
    local sed_script='
      s/\([0-9A-Fa-f]\{2\}:\)\{5\}[0-9A-Fa-f]\{2\}/[REDACTED_MAC]/g;
      s/\(SSID:[[:space:]]*\)"[^"]*"/\1"[REDACTED_SSID]"/g;
      s/\(SSID:[[:space:]]*\)[^[:space:],"]\+/\1[REDACTED_SSID]/g;
      s/\(wifiNetworkKey\|networkId\|ssid\)=[^[:space:],}\]]\+/\1=[REDACTED_SSID]/g;
      s/\(subscriberId\|imsi\|iccid\)=[^[:space:],}\]]\+/\1=[REDACTED_SUBSCRIBER_ID]/g;
      s/[A-Za-z0-9._%+-]\+@[A-Za-z0-9.-]\+\.[A-Za-z]\{2,\}/[REDACTED_EMAIL]/g
    '
    if [[ "$mode" == "settings" ]]; then
      sed_script+="; s/^\(android_id\|bluetooth_address\|bluetooth_name\|device_name\|advertising_id\|lock_screen_owner_info[^=]*\)=.*$/\1=[REDACTED]/"
    elif [[ "$mode" == "wifi_networks" ]]; then
      sed_script+='; s/^[[:space:]]*"[^"]*"[[:space:]]\+\(true\|false\)/"[REDACTED_SSID]" \1/'
    fi
    if [[ -n "$dev_serial" ]]; then
      sed -e "$sed_script" -e "s/${dev_serial}/[REDACTED_SERIAL]/g"
    else
      sed -e "$sed_script"
    fi
  fi
}

# --- 1. adb 存在・端末接続チェック ---
if ! command -v adb >/dev/null 2>&1; then
  echo "エラー: adb が見つかりません。Android Platform-Tools をインストールしてください。" >&2
  exit 1
fi

mapfile -t ONLINE_DEVICES < <(adb devices | awk 'NR>1 && $2=="device" {print $1}')

if [[ -z "$SERIAL" ]]; then
  if [[ ${#ONLINE_DEVICES[@]} -eq 0 ]]; then
    echo "エラー: 接続済みの Android 端末が見つかりません。USBデバッグの許可状態を確認してください。" >&2
    adb devices >&2
    exit 1
  elif [[ ${#ONLINE_DEVICES[@]} -gt 1 ]]; then
    echo "エラー: 複数端末が接続されています (${ONLINE_DEVICES[*]})。--serial で指定してください。" >&2
    exit 1
  fi
  SERIAL="${ONLINE_DEVICES[0]}"
else
  found=0
  for d in "${ONLINE_DEVICES[@]}"; do
    if [[ "$d" == "$SERIAL" ]]; then
      found=1
      break
    fi
  done
  if [[ $found -eq 0 ]]; then
    echo "エラー: 指定シリアル '$SERIAL' はオンラインではありません (接続中: ${ONLINE_DEVICES[*]:-none})。" >&2
    exit 1
  fi
fi

adb_cmd() {
  adb -s "$SERIAL" "$@"
}

# --- 2. 出力ディレクトリ作成 ---
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
if [[ -z "$OUT_DIR" ]]; then
  OUT_DIR="./pixel9_baseline_${TIMESTAMP}"
fi
mkdir -p "$OUT_DIR"

RAW_DIR=""
if [[ $INCLUDE_RAW_SENSITIVE -eq 1 ]]; then
  RAW_DIR="$OUT_DIR/raw_local_only"
  mkdir -p "$RAW_DIR"
fi

save_shell() {
  local outfile="$1"
  local cmd="$2"
  local header="${3:-$cmd}"
  local mask_mode="${4:-generic}"
  local tmp_out rc masked_out
  set +e
  tmp_out="$(adb_cmd shell "$cmd" 2>&1)"
  rc=$?
  set -e

  if [[ -n "$RAW_DIR" ]]; then
    {
      printf '# %s (RAW LOCAL ONLY)\n' "$header"
      printf '# cmd: adb shell %s\n' "$cmd"
      printf '# exit_code: %d\n' "$rc"
      printf '# ----------------------------------------\n'
      printf '%s\n' "$tmp_out"
    } > "$RAW_DIR/$(basename "$outfile")"
  fi

  if [[ "$mask_mode" == "none" ]]; then
    masked_out="$tmp_out"
  else
    masked_out="$(printf '%s\n' "$tmp_out" | mask_sensitive_stream "$mask_mode" "$SERIAL")"
  fi

  {
    printf '# %s\n' "$header"
    printf '# cmd: adb shell %s\n' "$cmd"
    printf '# exit_code: %d\n' "$rc"
    printf '# mask_mode: %s\n' "$mask_mode"
    printf '# ----------------------------------------\n'
    printf '%s\n' "$masked_out"
  } > "$outfile"
  return 0
}

echo "[Phase 0] 対象端末: $SERIAL"
echo "[Phase 0] 出力先  : $OUT_DIR"
echo "[Phase 0] マスク  : 有効（SSID/MAC/IP/android_id/シリアルを自動マスク）"
if [[ $INCLUDE_RAW_SENSITIVE -eq 1 ]]; then
  echo "警告: --include-raw-sensitive 指定により生ダンプを $RAW_DIR へ保存します。公開リポジトリへ置かないでください。" >&2
fi
if [[ $RESET_BATTERYSTATS -eq 1 ]]; then
  echo "[Phase 0] モード  : 読み取り + 最後に batterystats リセット"
else
  echo "[Phase 0] モード  : 完全読み取り専用（変更なし）"
fi

# --- 3. 端末基本情報 ---
echo "[1/9] 端末情報を取得中..."
MODEL="$(adb_cmd shell getprop ro.product.model | tr -d '\r')"
DEVICE="$(adb_cmd shell getprop ro.product.device | tr -d '\r')"
ANDROID_VER="$(adb_cmd shell getprop ro.build.version.release | tr -d '\r')"
SDK_VER="$(adb_cmd shell getprop ro.build.version.sdk | tr -d '\r')"
SEC_PATCH="$(adb_cmd shell getprop ro.build.version.security_patch | tr -d '\r')"
BUILD_ID="$(adb_cmd shell getprop ro.build.display.id | tr -d '\r')"
UPTIME="$(adb_cmd shell uptime | tr -d '\r')"
CAPTURED_AT="$(date -Iseconds)"

{
  printf 'captured_at_local: %s\n' "$CAPTURED_AT"
  printf 'adb_serial: [REDACTED_SERIAL]\n'
  printf 'model: %s\n' "$MODEL"
  printf 'device: %s\n' "$DEVICE"
  printf 'android_release: %s\n' "$ANDROID_VER"
  printf 'sdk_int: %s\n' "$SDK_VER"
  printf 'security_patch: %s\n' "$SEC_PATCH"
  printf 'build_id: %s\n' "$BUILD_ID"
  printf 'uptime: %s\n\n' "$UPTIME"
  printf -- '--- dumpsys battery ---\n'
  (adb_cmd shell dumpsys battery 2>&1 || true) | mask_sensitive_stream "generic" "$SERIAL"
} > "$OUT_DIR/00_device_info.txt"

# --- 4. Settings バックアップ ---
echo "[2/9] settings (global / system / secure) をバックアップ中..."
save_shell "$OUT_DIR/01_settings_global.txt" "settings list global" "settings list global" "settings"
save_shell "$OUT_DIR/01_settings_system.txt" "settings list system" "settings list system" "settings"
save_shell "$OUT_DIR/01_settings_secure.txt" "settings list secure" "settings list secure" "settings"

# --- 5. NetPolicy ---
echo "[3/9] cmd netpolicy 状態を取得中..."
NP_RESTRICT="$(adb_cmd shell cmd netpolicy get restrict-background 2>&1 | tr -d '\r' || true)"
NP_WHITE="$(adb_cmd shell cmd netpolicy list restrict-background-whitelist 2>&1 | tr -d '\r' || true)"
NP_BLACK="$(adb_cmd shell cmd netpolicy list restrict-background-blacklist 2>&1 | tr -d '\r' || true)"
NP_WIFI_RAW="$(adb_cmd shell cmd netpolicy list wifi-networks 2>&1 | tr -d '\r' || true)"
NP_WIFI_MASKED="$(printf '%s\n' "$NP_WIFI_RAW" | mask_sensitive_stream "wifi_networks" "$SERIAL")"

{
  printf '=== cmd netpolicy get restrict-background ===\n%s\n\n' "$NP_RESTRICT"
  printf '=== cmd netpolicy list restrict-background-whitelist ===\n%s\n\n' "$NP_WHITE"
  printf '=== cmd netpolicy list restrict-background-blacklist ===\n%s\n\n' "$NP_BLACK"
  printf '=== cmd netpolicy list wifi-networks [SSID MASKED] ===\n%s\n' "$NP_WIFI_MASKED"
} > "$OUT_DIR/02_netpolicy.txt"

if [[ -n "$RAW_DIR" ]]; then
  printf '%s\n' "$NP_WIFI_RAW" > "$RAW_DIR/02_netpolicy_wifi_networks_raw.txt"
fi

# Data Saver ホワイトリスト UID セット構築 (P9O-09)
declare -A DS_WHITE_UIDS=()
for tok in $NP_WHITE; do
  if [[ "$tok" =~ ^[0-9]+$ ]]; then
    DS_WHITE_UIDS["$tok"]=1
  fi
done

# --- 6. Doze / DeviceIdle ホワイトリスト ---
echo "[4/9] deviceidle ホワイトリストを取得中..."
save_shell "$OUT_DIR/03_deviceidle_whitelist.txt" "dumpsys deviceidle whitelist" "dumpsys deviceidle whitelist" "none"

declare -A DOZE_MAP=()
DOZE_USER_LIST=()
while IFS= read -r line; do
  line="${line%$'\r'}"
  if [[ "$line" =~ ^(user|system-ex|system),([^,[:space:]]+)(,[0-9]+)?$ ]]; then
    dtype="${BASH_REMATCH[1]}"
    dpkg="${BASH_REMATCH[2]}"
    if [[ -z "${DOZE_MAP[$dpkg]:-}" || "$dtype" == "user" ]]; then
      DOZE_MAP["$dpkg"]="$dtype"
    fi
    if [[ "$dtype" == "user" ]]; then
      DOZE_USER_LIST+=("$dpkg")
    fi
  fi
done < "$OUT_DIR/03_deviceidle_whitelist.txt"

# --- 7. パッケージ一覧・UID マッピング ---
echo "[5/9] パッケージ・UID一覧を取得中..."
save_shell "$OUT_DIR/04_packages_uids.txt" "pm list packages -U" "pm list packages -U" "none"
save_shell "$OUT_DIR/04_packages_disabled.txt" "pm list packages -d" "pm list packages -d" "none"

declare -A PKG_UID_MAP=()
while IFS= read -r line; do
  line="${line%$'\r'}"
  if [[ "$line" =~ ^package:([^[:space:]]+)[[:space:]]+uid:([0-9]+) ]]; then
    PKG_UID_MAP["${BASH_REMATCH[1]}"]="${BASH_REMATCH[2]}"
  fi
done < "$OUT_DIR/04_packages_uids.txt"

# 2026-12-21実機確定パッケージID一式 (P9O-02)
BASE_PACKAGES=(
  "app.muse.bandlimiter"
  "app.muse.puddingeq"
  "app.muse.sakiyomi"
  "app.sakiyomi.mobile"
  "com.facebook.aura"
  "com.google.android.gm"
  "com.ntt.ocnmobileone"
  "com.spotify.music"
  "jp.naver.line.android"
  "com.brave.browser"
  "com.google.android.youtube"
  "com.twitter.android"
)

declare -A DOZE_PROHIBITED=(
  ["app.muse.bandlimiter"]=1
  ["app.muse.puddingeq"]=1
  ["app.muse.sakiyomi"]=1
  ["app.sakiyomi.mobile"]=1
  ["com.spotify.music"]=1
  ["com.facebook.aura"]=1
  ["com.ntt.ocnmobileone"]=1
)

# 自動検出から除外する凍結アプリ等 (DRY-02)
EXCLUDED_AUTO_PROTECT=(
  "app.muse.keibamonitor"
)
declare -A EXCLUDED_SET=()
for p in "${EXCLUDED_AUTO_PROTECT[@]}" "${EXTRA_EXCLUDED[@]}"; do
  [[ -n "$p" ]] && EXCLUDED_SET["$p"]=1
done

# 重複排除しつつ muse / sakiyomi 系を自動追加（除外リスト対象はスキップ）
declare -A SEEN_PKGS=()
TARGET_PACKAGES=()
add_pkg() {
  local p="$1"
  if [[ -n "$p" && -z "${SEEN_PKGS[$p]:-}" ]]; then
    SEEN_PKGS["$p"]=1
    TARGET_PACKAGES+=("$p")
  fi
}

for p in "${BASE_PACKAGES[@]}"; do add_pkg "$p"; done
for p in "${!PKG_UID_MAP[@]}"; do
  if [[ "$p" =~ muse|sakiyomi ]]; then
    if [[ -n "${EXCLUDED_SET[$p]:-}" ]]; then
      echo "[Phase 0 / Exclude] 除外リスト対象のため自動監視から除外: $p"
      continue
    fi
    add_pkg "$p"
  fi
done
for p in "${EXTRA_PACKAGES[@]}"; do add_pkg "$p"; done

echo "[6/9] 対象アプリの Standby Bucket / AppOps を取得中..."
SUMMARY_APP_LINES=""
{
  for pkg in "${TARGET_PACKAGES[@]}"; do
    uid="${PKG_UID_MAP[$pkg]:-NOT_INSTALLED}"
    printf '============================================================\n'
    printf 'PACKAGE: %s (uid=%s)\n' "$pkg" "$uid"
    if [[ "$uid" == "NOT_INSTALLED" ]]; then
      printf 'status: not installed\n'
      SUMMARY_APP_LINES+="$(printf '  - %-28s uid=%s' "$pkg" "$uid")"$'\n'
      continue
    fi

    ds_white="no"
    [[ -n "${DS_WHITE_UIDS[$uid]:-}" ]] && ds_white="yes"
    doze_white="${DOZE_MAP[$pkg]:-no}"

    bucket="$(adb_cmd shell am get-standby-bucket "$pkg" 2>&1 | tr -d '\r' | awk 'NF{print $1; exit}' || true)"
    [[ -z "$bucket" ]] && bucket="(empty)"
    appops="$(adb_cmd shell cmd appops get "$pkg" 2>&1 | tr -d '\r' || true)"

    printf 'ds_white: %s | doze_white: %s\n' "$ds_white" "$doze_white"
    printf 'standby_bucket: %s\n' "$bucket"
    printf -- '--- cmd appops get %s ---\n%s\n' "$pkg" "$appops"

    bg_ops="$(printf '%s\n' "$appops" | grep -E 'RUN_ANY_IN_BACKGROUND|RUN_IN_BACKGROUND' | paste -sd ';' - || true)"
    [[ -z "$bg_ops" ]] && bg_ops="(default/unset)"
    SUMMARY_APP_LINES+="$(printf '  - %-28s uid=%-7s bucket=%-6s ds_white=%-3s doze_white=%-9s bg_ops=%s' "$pkg" "$uid" "$bucket" "$ds_white" "$doze_white" "$bg_ops")"$'\n'
  done
} > "$OUT_DIR/05_target_apps_state.txt"

# --- 8. ネットワーク・VPN・ルーティング ---
echo "[7/9] ネットワーク・VPN状態を取得中..."
NET_RAW_CONTENT="$({
  printf '=== ip route ===\n'
  adb_cmd shell ip route 2>&1 || true
  printf '\n=== ip -6 route ===\n'
  adb_cmd shell ip -6 route 2>&1 || true
  printf '\n=== dumpsys connectivity ===\n'
  adb_cmd shell dumpsys connectivity 2>&1 || true
})"
if [[ -n "$RAW_DIR" ]]; then
  printf '%s\n' "$NET_RAW_CONTENT" > "$RAW_DIR/06_network_vpn.txt"
fi
printf '%s\n' "$NET_RAW_CONTENT" | mask_sensitive_stream "generic" "$SERIAL" > "$OUT_DIR/06_network_vpn.txt"

# --- 9. ベースライン計測 (batterystats / netstats / meminfo / thermal) ---
echo "[8/9] batterystats / netstats を取得中（数秒かかります）..."
save_shell "$OUT_DIR/07_batterystats_full.txt" "dumpsys batterystats" "dumpsys batterystats" "generic"
save_shell "$OUT_DIR/07_batterystats_bandlimiter.txt" "dumpsys batterystats app.muse.bandlimiter" "dumpsys batterystats app.muse.bandlimiter" "generic"
save_shell "$OUT_DIR/08_netstats.txt" "dumpsys netstats" "dumpsys netstats" "generic"

echo "[9/9] meminfo / thermalservice を取得中..."
{
  printf '=== dumpsys thermalservice ===\n'
  adb_cmd shell dumpsys thermalservice 2>&1 || true
  printf '\n=== dumpsys meminfo ===\n'
  adb_cmd shell dumpsys meminfo 2>&1 || true
} | mask_sensitive_stream "generic" "$SERIAL" > "$OUT_DIR/09_meminfo_thermal.txt"

# --- 10. サマリー作成 (P9O-04, P9O-09) ---
BL_EXCERPT="$(head -n 45 "$OUT_DIR/07_batterystats_bandlimiter.txt" | tr -d '\r')"
if [[ ${#DOZE_USER_LIST[@]} -gt 0 ]]; then
  DOZE_USER_LINE="$(printf '%s\n' "${DOZE_USER_LIST[@]}" | sort -u | paste -sd ', ' -)"
else
  DOZE_USER_LINE="(none)"
fi

DOZE_VIOLATIONS=()
for p in "${DOZE_USER_LIST[@]}"; do
  if [[ -n "${DOZE_PROHIBITED[$p]:-}" ]]; then
    DOZE_VIOLATIONS+=("$p")
  fi
done
if [[ ${#DOZE_VIOLATIONS[@]} -gt 0 ]]; then
  DOZE_AUDIT_NOTE="WARNING: Doze免除禁止対象が user whitelist に含まれています -> $(printf '%s\n' "${DOZE_VIOLATIONS[@]}" | sort -u | paste -sd ', ' -)"
else
  DOZE_AUDIT_NOTE="OK（自作アプリ・Spotify・aura・OCNは user whitelist に未登録）"
fi

{
  printf 'Pixel 9 Phase 0 ベースラインサマリー（機微情報マスク済み）\n'
  printf '============================================================\n'
  printf '取得日時      : %s\n' "$CAPTURED_AT"
  printf 'モデル        : %s (%s)\n' "$MODEL" "$DEVICE"
  printf 'Android / SDK : %s (SDK %s) / Patch %s\n' "$ANDROID_VER" "$SDK_VER" "$SEC_PATCH"
  printf 'Build ID      : %s\n' "$BUILD_ID"
  printf 'Uptime        : %s\n\n' "$UPTIME"
  printf '[Data Saver / NetPolicy]\n%s\n\n' "$NP_RESTRICT"
  printf '[Doze User Whitelist 監査（確定方針: 自作アプリ/Spotify等は追加禁止）]\n'
  printf 'user_whitelist: %s\n' "$DOZE_USER_LINE"
  printf 'audit_status  : %s\n\n' "$DOZE_AUDIT_NOTE"
  printf '[対象・保護アプリの UID / Standby Bucket / Data Saver / Doze / AppOps]\n%s\n' "$SUMMARY_APP_LINES"
  printf '[BandLimiter batterystats 先頭抜粋 (全量は 07_batterystats_bandlimiter.txt)]\n%s\n' "$BL_EXCERPT"
} > "$OUT_DIR/summary.txt"

# --- 11. オプション: batterystats リセット ---
if [[ $RESET_BATTERYSTATS -eq 1 ]]; then
  echo "[オプション] dumpsys batterystats --reset を実行中..."
  if adb_cmd shell dumpsys batterystats --reset; then
    echo "[完了] batterystats をリセットしました。ここから24時間ベースライン計測を開始できます。"
  else
    echo "警告: batterystats リセットに失敗しました。" >&2
  fi
fi

echo ""
echo "Phase 0 スナップショット取得が完了しました。"
echo "出力ディレクトリ: $OUT_DIR"
echo "[注意] 公開リポジトリへバックアップフォルダ丸ごとをコミットしないでください。共有は内容確認済みの summary.txt に限定してください。"
