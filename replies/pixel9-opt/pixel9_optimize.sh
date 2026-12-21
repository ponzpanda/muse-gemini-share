#!/usr/bin/env bash
# Pixel 9 Phase 1〜3 段階的最適化・ロールバックスクリプト（非root ADB / デフォルト dry-run）
#
# 先行事例（android-ai-optimizer / android-adb-debloat）の安全設計を採用:
#   - デフォルトは完全な dry-run（コマンドのプレビューのみ、端末変更ゼロ）
#   - --apply 指定時のみ適用し、直前に無害キーで書き込み→削除の往復テストを実施
#   - ハードブロックリスト＆保護アプリ（BandLimiter / Spotify / LINE / Pudding EQ / サキヨミ等）への制限を拒否
#   - 変更前の現在値を記録した実行可能なロールバックスクリプトを自動生成（--undo で1コマンド復元）
#
# 使い方:
#   ./pixel9_optimize.sh --phase 1                  # dry-run（確認のみ）
#   ./pixel9_optimize.sh --phase 1 --apply          # 実機適用
#   ./pixel9_optimize.sh --undo ./pixel9_opt_logs/rollback_phase1_YYYYMMDD_HHMMSS.sh

set -euo pipefail

PHASE=0
APPLY=0
UNDO_FILE=""
SERIAL=""
LOG_DIR="./pixel9_opt_logs"
SKIP_ROUNDTRIP=0
EXTRA_PROTECTED=()

usage() {
  cat <<'EOF'
Usage: pixel9_optimize.sh [options]
  --phase <1|2|3>            対象フェーズ (1: NetPolicy, 2: Battery/AppOps, 3: ART/Animation)
  --apply                    実機へ適用（省略時は dry-run プレビューのみ）
  --undo <rollback_script>   生成されたロールバックスクリプトを実行して元に戻す
  --serial <SERIAL>          複数端末接続時に対象ADBシリアルを指定
  --log-dir <DIR>            ロールバックログ保存先（既定: ./pixel9_opt_logs）
  --extra-protected <PKG>    追加で保護するパッケージ名（複数回指定可）
  --skip-roundtrip-test      事前往復テストをスキップ（非推奨）
  -h, --help                 このヘルプを表示
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --phase) PHASE="${2:?--phase requires 1, 2, or 3}"; shift 2 ;;
    --apply) APPLY=1; shift ;;
    --undo) UNDO_FILE="${2:?--undo requires a path}"; shift 2 ;;
    --serial) SERIAL="${2:?--serial requires a value}"; shift 2 ;;
    --log-dir) LOG_DIR="${2:?--log-dir requires a value}"; shift 2 ;;
    --extra-protected) EXTRA_PROTECTED+=("${2:?--extra-protected requires a value}"); shift 2 ;;
    --skip-roundtrip-test) SKIP_ROUNDTRIP=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
done

# --- ハードブロックリスト（制限・無効化禁止） ---
HARD_BLOCKLIST=(
  "android"
  "com.android.systemui"
  "com.android.phone"
  "com.android.providers.telephony"
  "com.android.settings"
  "com.android.settings.intelligence"
  "com.android.captiveportallogin"
  "com.android.cellbroadcastreceiver"
  "com.google.android.ims"
  "com.google.android.webview"
  "com.google.android.inputmethod.latin"
  "com.google.android.gms"
  "com.google.android.gsf"
  "com.google.android.as"
)

PROTECTED_BASE=(
  "app.muse.bandlimiter"
  "com.spotify.music"
  "jp.naver.line.android"
  "app.muse.puddingeq"
)

PHASE3_COMPILE_APPS=(
  "app.muse.bandlimiter"
  "com.brave.browser"
  "com.spotify.music"
  "jp.naver.line.android"
)

# --- ADB 接続チェック ---
ensure_adb_device() {
  if ! command -v adb >/dev/null 2>&1; then
    echo "エラー: adb が見つかりません。" >&2
    exit 1
  fi
  mapfile -t ONLINE < <(adb devices | awk 'NR>1 && $2=="device" {print $1}')
  if [[ -z "$SERIAL" ]]; then
    if [[ ${#ONLINE[@]} -eq 0 ]]; then
      echo "エラー: 接続済みの Android 端末が見つかりません。" >&2
      exit 1
    elif [[ ${#ONLINE[@]} -gt 1 ]]; then
      echo "エラー: 複数端末が接続されています (${ONLINE[*]})。--serial で指定してください。" >&2
      exit 1
    fi
    SERIAL="${ONLINE[0]}"
  fi
}

adb_cmd() {
  adb -s "$SERIAL" "$@"
}

# --- 1クリックロールバック (--undo) ---
if [[ -n "$UNDO_FILE" ]]; then
  if [[ ! -f "$UNDO_FILE" ]]; then
    echo "エラー: ロールバックファイルが見つかりません: $UNDO_FILE" >&2
    exit 1
  fi
  ensure_adb_device
  echo "[Undo] 対象端末: $SERIAL / スクリプト: $UNDO_FILE"
  ADB_SERIAL="$SERIAL" bash "$UNDO_FILE"
  echo "[Undo] ロールバック完了。"
  exit 0
fi

if [[ "$PHASE" != "1" && "$PHASE" != "2" && "$PHASE" != "3" ]]; then
  usage
  exit 0
fi

ensure_adb_device

# --- 事前往復テスト ---
roundtrip_self_test() {
  echo "[Safety] ロールバック往復テストを実行中..."
  local key="pixel9_opt_roundtrip_test"
  adb_cmd shell settings put global "$key" ok >/dev/null
  local got
  got="$(adb_cmd shell settings get global "$key" | tr -d '\r')"
  adb_cmd shell settings delete global "$key" >/dev/null
  local after
  after="$(adb_cmd shell settings get global "$key" | tr -d '\r')"
  if [[ "$got" != "ok" || ( "$after" != "null" && -n "$after" ) ]]; then
    echo "エラー: 往復テスト失敗 (got='$got', after='$after')。安全のため中止します。" >&2
    exit 1
  fi
  echo "[Safety] 往復テスト合格（書き込み→読取→削除の復元性を確認済み）"
}

# --- パッケージ・UID マップ構築 ---
declare -A PKG_UID=()
while IFS= read -r line; do
  line="${line%$'\r'}"
  if [[ "$line" =~ ^package:([^[:space:]]+)[[:space:]]+uid:([0-9]+) ]]; then
    PKG_UID["${BASH_REMATCH[1]}"]="${BASH_REMATCH[2]}"
  fi
done < <(adb_cmd shell pm list packages -U)

declare -A PROTECTED_SET=()
for p in "${PROTECTED_BASE[@]}" "${EXTRA_PROTECTED[@]}"; do PROTECTED_SET["$p"]=1; done
for p in "${!PKG_UID[@]}"; do
  if [[ "$p" =~ muse|sakiyomi ]]; then PROTECTED_SET["$p"]=1; fi
done

declare -A BLOCKED_SET=()
for p in "${HARD_BLOCKLIST[@]}"; do BLOCKED_SET["$p"]=1; done

MODEL="$(adb_cmd shell getprop ro.product.model | tr -d '\r')"
SDK_INT="$(adb_cmd shell getprop ro.build.version.sdk | tr -d '\r')"

echo "============================================================"
echo "Pixel 9 最適化 Phase $PHASE | 端末: $MODEL (SDK $SDK_INT / $SERIAL)"
if [[ $APPLY -eq 1 ]]; then
  echo "モード: APPLY（実機適用）"
else
  echo "モード: DRY-RUN（プレビューのみ・変更なし）"
fi
echo "============================================================"

ACTION_DESCS=()
ACTION_APPLY=()
ACTION_UNDO=()

add_action() {
  ACTION_DESCS+=("$1")
  ACTION_APPLY+=("$2")
  ACTION_UNDO+=("$3")
}

bucket_name_from_code() {
  case "$1" in
    10) echo "active" ;;
    20) echo "working_set" ;;
    30) echo "frequent" ;;
    40) echo "rare" ;;
    45) echo "restricted" ;;
    *)  echo "active" ;;
  esac
}

case "$PHASE" in
  1)
    CUR_RESTRICT="$(adb_cmd shell cmd netpolicy get restrict-background 2>&1 | tr -d '\r' || true)"
    CUR_WHITE="$(adb_cmd shell cmd netpolicy list restrict-background-whitelist 2>&1 | tr -d '\r' || true)"

    for pkg in "${!PROTECTED_SET[@]}"; do
      uid="${PKG_UID[$pkg]:-}"
      [[ -z "$uid" ]] && continue
      if grep -qw "$uid" <<< "$CUR_WHITE"; then
        echo "[Phase 1] 既にホワイトリスト済み: $pkg (uid=$uid)"
      else
        add_action \
          "データセーバー除外ホワイトリスト追加: $pkg (uid=$uid)" \
          "cmd netpolicy add restrict-background-whitelist $uid" \
          "cmd netpolicy remove restrict-background-whitelist $uid"
      fi
    done

    if [[ "$CUR_RESTRICT" == *"enabled"* ]]; then
      echo "[Phase 1] Data Saver (restrict-background) は既に有効です。"
    else
      add_action \
        "OS Data Saver (restrict-background) を有効化" \
        "cmd netpolicy set restrict-background true" \
        "cmd netpolicy set restrict-background false"
    fi

    echo ""
    echo "[補足] 5G→4G 固定はデュアルSIM (OCN + povo2.0) での VoLTE 不具合を防ぐため、"
    echo "       端末の『設定 → ネットワークとインターネット → SIM → 優先ネットワークの種類 → 4G』で設定してください。"
    ;;

  2)
    CUR_DOZE="$(adb_cmd shell dumpsys deviceidle whitelist 2>&1 | tr -d '\r' || true)"
    for pkg in "${PROTECTED_BASE[@]}"; do
      [[ -z "${PKG_UID[$pkg]:-}" ]] && continue
      if grep -q ",${pkg}," <<< "$CUR_DOZE"; then
        echo "[Phase 2] Doze 除外済み: $pkg"
      else
        add_action \
          "Doze バッテリー最適化から保護: $pkg" \
          "dumpsys deviceidle whitelist +$pkg" \
          "dumpsys deviceidle whitelist -$pkg"
      fi
    done

    # 形式: package:bucket:restrict_bg_op(1/0)
    TARGETS=(
      "com.google.android.youtube:rare:1"
      "com.twitter.android:rare:1"
      "com.brave.browser:working_set:0"
    )
    for entry in "${TARGETS[@]}"; do
      IFS=':' read -r pkg bucket restrict_op <<< "$entry"
      [[ -z "${PKG_UID[$pkg]:-}" ]] && { echo "[Phase 2] 未インストールのためスキップ: $pkg"; continue; }
      if [[ -n "${BLOCKED_SET[$pkg]:-}" || -n "${PROTECTED_SET[$pkg]:-}" ]]; then
        echo "[BLOCKED] 保護/禁止リストに該当するため拒否: $pkg" >&2
        continue
      fi

      cur_code="$(adb_cmd shell am get-standby-bucket "$pkg" 2>&1 | tr -d '\r' | head -n 1 || true)"
      prev_bucket="$(bucket_name_from_code "$cur_code")"
      add_action \
        "Standby Bucket 変更: $pkg ($prev_bucket -> $bucket)" \
        "am set-standby-bucket $pkg $bucket" \
        "am set-standby-bucket $pkg $prev_bucket"

      if [[ "$restrict_op" == "1" ]]; then
        cur_op="$(adb_cmd shell cmd appops get "$pkg" RUN_ANY_IN_BACKGROUND 2>&1 | tr -d '\r' || true)"
        prev_mode="allow"
        if [[ "$cur_op" =~ RUN_ANY_IN_BACKGROUND:[[:space:]]*([a-zA-Z]+) ]]; then
          prev_mode="${BASH_REMATCH[1]}"
        fi
        if [[ "$prev_mode" != "ignore" ]]; then
          add_action \
            "バックグラウンド実行制限 (AppOps): $pkg (RUN_ANY_IN_BACKGROUND: $prev_mode -> ignore)" \
            "cmd appops set $pkg RUN_ANY_IN_BACKGROUND ignore" \
            "cmd appops set $pkg RUN_ANY_IN_BACKGROUND $prev_mode"
        else
          echo "[Phase 2] 既に RUN_ANY_IN_BACKGROUND=ignore: $pkg"
        fi
      fi
    done
    ;;

  3)
    for key in window_animation_scale transition_animation_scale animator_duration_scale; do
      cur_val="$(adb_cmd shell settings get global "$key" | tr -d '\r')"
      undo_val="$cur_val"
      if [[ -z "$undo_val" || "$undo_val" == "null" ]]; then undo_val="1.0"; fi
      if [[ "$cur_val" != "0.5" ]]; then
        add_action \
          "アニメーション速度調整: $key ($undo_val -> 0.5)" \
          "settings put global $key 0.5" \
          "settings put global $key $undo_val"
      else
        echo "[Phase 3] 既に 0.5: $key"
      fi
    done

    for pkg in "${PHASE3_COMPILE_APPS[@]}"; do
      [[ -z "${PKG_UID[$pkg]:-}" ]] && continue
      add_action \
        "ART プロファイル最適化 (speed-profile): $pkg" \
        "cmd package compile -m speed-profile -f $pkg" \
        ""
    done

    FREEZER="$(adb_cmd shell device_config get activity_manager_native_boot use_freezer 2>&1 | tr -d '\r' || true)"
    echo "[Phase 3] 現在の Cached Apps Freezer 状態 (use_freezer): $FREEZER"
    ;;
esac

echo ""
if [[ ${#ACTION_DESCS[@]} -eq 0 ]]; then
  echo "Phase $PHASE で新たに適用すべき変更はありませんでした。"
  exit 0
fi

echo "実行予定アクション (${#ACTION_DESCS[@]} 件):"
for idx in "${!ACTION_DESCS[@]}"; do
  printf '  %d. %s\n' "$((idx + 1))" "${ACTION_DESCS[$idx]}"
  printf '     APPLY: adb shell %s\n' "${ACTION_APPLY[$idx]}"
  if [[ -n "${ACTION_UNDO[$idx]}" ]]; then
    printf '     UNDO : adb shell %s\n' "${ACTION_UNDO[$idx]}"
  fi
done

if [[ $APPLY -eq 0 ]]; then
  echo ""
  echo "[DRY-RUN 完了] 端末への変更は一切行っていません。"
  echo "内容に問題がなければ、以下で実機適用してください:"
  echo "  ./pixel9_optimize.sh --phase $PHASE --apply"
  exit 0
fi

# --- 本番適用 (--apply) ---
if [[ $SKIP_ROUNDTRIP -eq 0 ]]; then
  roundtrip_self_test
fi

mkdir -p "$LOG_DIR"
TS="$(date +%Y%m%d_%H%M%S)"
ROLLBACK_SH="$LOG_DIR/rollback_phase${PHASE}_${TS}.sh"

{
  printf '#!/usr/bin/env bash\n'
  printf '# Auto-generated rollback script for Pixel 9 Phase %s (%s)\n' "$PHASE" "$TS"
  printf 'set -euo pipefail\n'
  printf 'SERIAL="${ADB_SERIAL:-%s}"\n' "$SERIAL"
} > "$ROLLBACK_SH"

# 逆順にロールバック行を書き出すため配列に積む
UNDO_LINES=()
for idx in "${!ACTION_DESCS[@]}"; do
  echo "[APPLY] ${ACTION_DESCS[$idx]}"
  set +e
  adb_cmd shell "${ACTION_APPLY[$idx]}"
  rc=$?
  set -e
  if [[ $rc -ne 0 ]]; then
    echo "警告: コマンドが非0で終了 (exit=$rc): ${ACTION_APPLY[$idx]}" >&2
  fi
  if [[ -n "${ACTION_UNDO[$idx]}" ]]; then
    UNDO_LINES+=("echo '[UNDO] ${ACTION_DESCS[$idx]}'"$'\n'"adb -s \"\$SERIAL\" shell ${ACTION_UNDO[$idx]}")
  fi
done

for (( i=${#UNDO_LINES[@]}-1; i>=0; i-- )); do
  printf '%s\n' "${UNDO_LINES[$i]}" >> "$ROLLBACK_SH"
done
chmod +x "$ROLLBACK_SH"

echo ""
echo "Phase $PHASE の適用が完了しました。"
echo "ロールバックスクリプト: $ROLLBACK_SH"
echo "元に戻すには次を実行してください:"
echo "  ./pixel9_optimize.sh --undo \"$ROLLBACK_SH\""
