#!/usr/bin/env bash
# Pixel 9 Phase 0 ベースライン計測・設定バックアップスクリプト（非root ADB / デフォルト読み取り専用）
#
# 使い方:
#   ./pixel9_phase0_baseline.sh
#   ./pixel9_phase0_baseline.sh --reset-batterystats
#   ./pixel9_phase0_baseline.sh --serial <SERIAL> --out-dir <DIR> --extra-package <PKG>
#
# デフォルトでは端末設定を一切変更しません（100% 読み取り専用）。
# --reset-batterystats を明示指定した場合のみ、全バックアップ完了後に
# `adb shell dumpsys batterystats --reset` を実行します。

set -euo pipefail

SERIAL=""
OUT_DIR=""
RESET_BATTERYSTATS=0
EXTRA_PACKAGES=()

usage() {
  cat <<'EOF'
Usage: pixel9_phase0_baseline.sh [options]
  --serial <SERIAL>          複数端末接続時に対象のADBシリアルを指定
  --out-dir <DIR>            出力先ディレクトリ（省略時: ./pixel9_baseline_YYYYMMDD_HHMMSS）
  --extra-package <PKG>      追加で状態確認するパッケージ名（複数回指定可）
  --reset-batterystats       全取得完了後に dumpsys batterystats --reset を実行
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
    --reset-batterystats)
      RESET_BATTERYSTATS=1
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

save_shell() {
  local outfile="$1"
  local cmd="$2"
  local header="${3:-$cmd}"
  local tmp_out rc
  set +e
  tmp_out="$(adb_cmd shell "$cmd" 2>&1)"
  rc=$?
  set -e
  {
    printf '# %s\n' "$header"
    printf '# cmd: adb shell %s\n' "$cmd"
    printf '# exit_code: %d\n' "$rc"
    printf '# ----------------------------------------\n'
    printf '%s\n' "$tmp_out"
  } > "$outfile"
  return 0
}

# --- 2. 出力ディレクトリ作成 ---
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
if [[ -z "$OUT_DIR" ]]; then
  OUT_DIR="./pixel9_baseline_${TIMESTAMP}"
fi
mkdir -p "$OUT_DIR"

echo "[Phase 0] 対象端末: $SERIAL"
echo "[Phase 0] 出力先  : $OUT_DIR"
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
  printf 'adb_serial: %s\n' "$SERIAL"
  printf 'model: %s\n' "$MODEL"
  printf 'device: %s\n' "$DEVICE"
  printf 'android_release: %s\n' "$ANDROID_VER"
  printf 'sdk_int: %s\n' "$SDK_VER"
  printf 'security_patch: %s\n' "$SEC_PATCH"
  printf 'build_id: %s\n' "$BUILD_ID"
  printf 'uptime: %s\n\n' "$UPTIME"
  printf -- '--- dumpsys battery ---\n'
  adb_cmd shell dumpsys battery 2>&1 || true
} > "$OUT_DIR/00_device_info.txt"

# --- 4. Settings バックアップ ---
echo "[2/9] settings (global / system / secure) をバックアップ中..."
save_shell "$OUT_DIR/01_settings_global.txt" "settings list global" "settings list global"
save_shell "$OUT_DIR/01_settings_system.txt" "settings list system" "settings list system"
save_shell "$OUT_DIR/01_settings_secure.txt" "settings list secure" "settings list secure"

# --- 5. NetPolicy ---
echo "[3/9] cmd netpolicy 状態を取得中..."
NP_RESTRICT="$(adb_cmd shell cmd netpolicy get restrict-background 2>&1 | tr -d '\r' || true)"
{
  printf '=== cmd netpolicy get restrict-background ===\n%s\n\n' "$NP_RESTRICT"
  printf '=== cmd netpolicy list restrict-background-whitelist ===\n'
  adb_cmd shell cmd netpolicy list restrict-background-whitelist 2>&1 || true
  printf '\n=== cmd netpolicy list restrict-background-blacklist ===\n'
  adb_cmd shell cmd netpolicy list restrict-background-blacklist 2>&1 || true
  printf '\n=== cmd netpolicy list wifi-networks ===\n'
  adb_cmd shell cmd netpolicy list wifi-networks 2>&1 || true
} > "$OUT_DIR/02_netpolicy.txt"

# --- 6. Doze / DeviceIdle ホワイトリスト ---
echo "[4/9] deviceidle ホワイトリストを取得中..."
save_shell "$OUT_DIR/03_deviceidle_whitelist.txt" "dumpsys deviceidle whitelist" "dumpsys deviceidle whitelist"

# --- 7. パッケージ一覧・UID マッピング ---
echo "[5/9] パッケージ・UID一覧を取得中..."
save_shell "$OUT_DIR/04_packages_uids.txt" "pm list packages -U" "pm list packages -U"
save_shell "$OUT_DIR/04_packages_disabled.txt" "pm list packages -d" "pm list packages -d"

declare -A PKG_UID_MAP=()
while IFS= read -r line; do
  line="${line%$'\r'}"
  if [[ "$line" =~ ^package:([^[:space:]]+)[[:space:]]+uid:([0-9]+) ]]; then
    PKG_UID_MAP["${BASH_REMATCH[1]}"]="${BASH_REMATCH[2]}"
  fi
done < "$OUT_DIR/04_packages_uids.txt"

BASE_PACKAGES=(
  "app.muse.bandlimiter"
  "com.brave.browser"
  "com.google.android.youtube"
  "com.twitter.android"
  "com.spotify.music"
  "jp.naver.line.android"
  "app.muse.puddingeq"
)

# 重複排除しつつ muse / sakiyomi 系を自動追加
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
      SUMMARY_APP_LINES+="$(printf '  - %-30s uid=%s\n' "$pkg" "$uid")"$'\n'
      continue
    fi

    bucket="$(adb_cmd shell am get-standby-bucket "$pkg" 2>&1 | tr -d '\r' | head -n 1 || true)"
    [[ -z "$bucket" ]] && bucket="(empty)"
    appops="$(adb_cmd shell cmd appops get "$pkg" 2>&1 | tr -d '\r' || true)"

    printf 'standby_bucket: %s\n' "$bucket"
    printf -- '--- cmd appops get %s ---\n%s\n' "$pkg" "$appops"

    bg_ops="$(printf '%s\n' "$appops" | grep -E 'RUN_ANY_IN_BACKGROUND|RUN_IN_BACKGROUND' | paste -sd ';' - || true)"
    [[ -z "$bg_ops" ]] && bg_ops="(default/unset)"
    SUMMARY_APP_LINES+="$(printf '  - %-30s uid=%-7s bucket=%-12s bg_ops=%s' "$pkg" "$uid" "$bucket" "$bg_ops")"$'\n'
  done
} > "$OUT_DIR/05_target_apps_state.txt"

# --- 8. ネットワーク・VPN・ルーティング ---
echo "[7/9] ネットワーク・VPN状態を取得中..."
{
  printf '=== ip route ===\n'
  adb_cmd shell ip route 2>&1 || true
  printf '\n=== ip -6 route ===\n'
  adb_cmd shell ip -6 route 2>&1 || true
  printf '\n=== dumpsys connectivity ===\n'
  adb_cmd shell dumpsys connectivity 2>&1 || true
} > "$OUT_DIR/06_network_vpn.txt"

# --- 9. ベースライン計測 (batterystats / netstats / meminfo / thermal) ---
echo "[8/9] batterystats / netstats を取得中（数秒かかります）..."
save_shell "$OUT_DIR/07_batterystats_full.txt" "dumpsys batterystats" "dumpsys batterystats"
save_shell "$OUT_DIR/07_batterystats_bandlimiter.txt" "dumpsys batterystats app.muse.bandlimiter" "dumpsys batterystats app.muse.bandlimiter"
save_shell "$OUT_DIR/08_netstats.txt" "dumpsys netstats" "dumpsys netstats"

echo "[9/9] meminfo / thermalservice を取得中..."
{
  printf '=== dumpsys thermalservice ===\n'
  adb_cmd shell dumpsys thermalservice 2>&1 || true
  printf '\n=== dumpsys meminfo ===\n'
  adb_cmd shell dumpsys meminfo 2>&1 || true
} > "$OUT_DIR/09_meminfo_thermal.txt"

# --- 10. サマリー作成 ---
BL_EXCERPT="$(head -n 45 "$OUT_DIR/07_batterystats_bandlimiter.txt" | tr -d '\r')"
{
  printf 'Pixel 9 Phase 0 ベースラインサマリー\n'
  printf '============================================================\n'
  printf '取得日時      : %s\n' "$CAPTURED_AT"
  printf 'モデル        : %s (%s)\n' "$MODEL" "$DEVICE"
  printf 'Android / SDK : %s (SDK %s) / Patch %s\n' "$ANDROID_VER" "$SDK_VER" "$SEC_PATCH"
  printf 'Build ID      : %s\n' "$BUILD_ID"
  printf 'Uptime        : %s\n\n' "$UPTIME"
  printf '[Data Saver / NetPolicy]\n%s\n\n' "$NP_RESTRICT"
  printf '[対象・保護アプリの UID / Standby Bucket / バックグラウンド AppOps]\n%s\n' "$SUMMARY_APP_LINES"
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
echo "まず summary.txt を確認してください。"
