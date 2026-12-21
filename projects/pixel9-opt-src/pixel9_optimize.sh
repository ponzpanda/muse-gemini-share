#!/usr/bin/env bash
# Pixel 9 Phase 1〜3 段階的最適化・ロールバックスクリプト（改訂版 / 非root ADB / デフォルト dry-run）
#
# 確定方針（projects/pixel9-opt.md）および安全審査指摘（P9O-01..10）を反映:
#   - デフォルトは完全な dry-run（変更コマンドのプレビューのみ、端末変更ゼロ）
#   - --apply 指定時のみ適用し、直前に無害キー往復テスト＋フェーズ別読み取り権限疎通を実施 (P9O-10)
#   - ハードブロックリスト（com.facebook.aura 含む）＆2026-12-21実機確定保護リストへの制限を拒否 (P9O-02)
#   - Phase 2 で deviceidle whitelist（Doze完全免除）への追加は行わない（読み取り監査＋自作アプリ standby active 維持）(P9O-01)
#   - Standby Bucket 冪等化・厳密コード変換 (5..50)・AppOps 未設定時の default 復元 (P9O-03, P9O-07)
#   - 適用成功 (rc=0) した変更のみロールバックスクリプトへ記録し、保護ホワイトリスト追加の誤巻き戻しを防止 (P9O-05, P9O-06)
#
# 使い方:
#   ./pixel9_optimize.sh --phase 1                  # dry-run（確認のみ）
#   ./pixel9_optimize.sh --phase 2 --apply          # 実機適用
#   ./pixel9_optimize.sh --undo ./pixel9_opt_logs/rollback_phase2_YYYYMMDD_HHMMSS.sh

set -euo pipefail

PHASE=0
APPLY=0
UNDO_FILE=""
SERIAL=""
LOG_DIR="./pixel9_opt_logs"
SKIP_ROUNDTRIP=0
INCLUDE_BRAVE=0
UNDO_PROTECTED_WHITELIST=0
EXTRA_PROTECTED=()
EXTRA_EXCLUDED=()
EXTRA_COMPILE=()

usage() {
  cat <<'EOF'
Usage: pixel9_optimize.sh [options]
  --phase <1|2|3>              対象フェーズ (1: NetPolicy, 2: Battery/AppOps, 3: ART/Animation)
  --apply                      実機へ適用（省略時は dry-run プレビューのみ）
  --undo <rollback_script>     生成されたロールバックスクリプトを実行して元に戻す
  --serial <SERIAL>            複数端末接続時に対象ADBシリアルを指定
  --log-dir <DIR>              ロールバックログ保存先（既定: ./pixel9_opt_logs）
  --extra-protected <PKG>      追加で保護するパッケージ名（複数回指定可）
  --extra-excluded <PKG>       自動保護から除外する凍結アプリ等のパッケージ名（複数回指定可）
  --extra-compile <PKG>        Phase 3 で追加コンパイルするパッケージ名（複数回指定可）
  --include-brave              Phase 2 で Brave の working_set 変更を含める（既定: オフ）
  --undo-protected-whitelist   Phase 1 新規追加の保護ホワイトリストも undo 対象に含める（既定: オフ）
  --skip-roundtrip-test        事前往復テストをスキップ（非推奨）
  -h, --help                   このヘルプを表示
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
    --extra-excluded) EXTRA_EXCLUDED+=("${2:?--extra-excluded requires a value}"); shift 2 ;;
    --extra-compile) EXTRA_COMPILE+=("${2:?--extra-compile requires a value}"); shift 2 ;;
    --include-brave) INCLUDE_BRAVE=1; shift ;;
    --undo-protected-whitelist) UNDO_PROTECTED_WHITELIST=1; shift ;;
    --skip-roundtrip-test) SKIP_ROUNDTRIP=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
done

# --- ハードブロックリスト（制限・無効化禁止 + Claude/Muse本体）(P9O-02) ---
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
  "com.facebook.aura"
)

# --- ユーザー保護アプリ（2026-12-21実機確定パッケージID一式）(P9O-02) ---
PROTECTED_BASE=(
  "app.muse.bandlimiter"
  "app.muse.puddingeq"
  "app.muse.sakiyomi"
  "app.sakiyomi.mobile"
  "com.facebook.aura"
  "com.google.android.gm"
  "com.ntt.ocnmobileone"
  "com.spotify.music"
  "jp.naver.line.android"
)

# --- 自動保護対象から除外する凍結アプリ等 (DRY-02) ---
# muse|sakiyomi 自動検出および保護リスト・standby active 維持から除外し、現状（例: restricted）を維持する
EXCLUDED_AUTO_PROTECT=(
  "app.muse.keibamonitor"
)

# --- 自作アプリ群（standby active 維持、deviceidle whitelist 禁止）(P9O-01) ---
SELF_MADE_ACTIVE_BASE=(
  "app.muse.bandlimiter"
  "app.muse.puddingeq"
  "app.muse.sakiyomi"
  "app.sakiyomi.mobile"
)

# --- Doze 完全免除禁止対象（読み取り監査用）(P9O-01) ---
declare -A DOZE_PROHIBITED=(
  ["app.muse.bandlimiter"]=1
  ["app.muse.puddingeq"]=1
  ["app.muse.sakiyomi"]=1
  ["app.sakiyomi.mobile"]=1
  ["com.spotify.music"]=1
  ["com.facebook.aura"]=1
  ["com.ntt.ocnmobileone"]=1
  ["com.google.android.youtube"]=1
  ["com.twitter.android"]=1
  ["com.brave.browser"]=1
)

# --- Phase 3 ART speed-profile 対象 (P9O-10) ---
PHASE3_COMPILE_APPS=(
  "app.muse.bandlimiter"
  "com.brave.browser"
  "com.spotify.music"
  "jp.naver.line.android"
  "com.facebook.aura"
)

# --- Standby Bucket 厳密変換 (P9O-03) ---
bucket_name_from_code() {
  local code
  code="$(printf '%s\n' "$1" | tr -d '\r' | awk 'NF{print $1; exit}')"
  case "$code" in
    5)  echo "exempted" ;;
    10) echo "active" ;;
    20) echo "working_set" ;;
    30) echo "frequent" ;;
    40) echo "rare" ;;
    45) echo "restricted" ;;
    50) echo "never" ;;
    *)  return 1 ;;
  esac
}

# --- AppOps RUN_ANY_IN_BACKGROUND 厳密パース (P9O-07) ---
resolve_run_any_bg_mode() {
  local out="$1"
  if [[ "$out" =~ RUN_ANY_IN_BACKGROUND:[[:space:]]*(allow|ignore|deny|default|foreground)([^a-zA-Z]|$) ]]; then
    printf '%s\n' "${BASH_REMATCH[1],,}"
    return 0
  fi
  if [[ "${out,,}" == *"no operations."* ]]; then
    printf 'default\n'
    return 0
  fi
  return 1
}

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
  else
    local found=0
    for d in "${ONLINE[@]}"; do
      if [[ "$d" == "$SERIAL" ]]; then found=1; break; fi
    done
    if [[ $found -eq 0 ]]; then
      echo "エラー: 指定シリアル '$SERIAL' はオンラインではありません。" >&2
      exit 1
    fi
  fi
}

adb_cmd() {
  adb -s "$SERIAL" "$@"
}

# --- 1コマンドロールバック (--undo) ---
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

# --- 事前往復テスト + フェーズ別読み取り疎通確認 (P9O-10) ---
roundtrip_self_test() {
  echo "[Safety] ロールバック往復テストを実行中..."
  local key="pixel9_opt_roundtrip_test"
  if ! adb_cmd shell settings put global "$key" ok >/dev/null; then
    echo "エラー: 往復テスト失敗 (settings put 拒否)。安全のため中止します。" >&2
    exit 1
  fi
  local got
  got="$(adb_cmd shell settings get global "$key" | tr -d '\r')"
  if ! adb_cmd shell settings delete global "$key" >/dev/null; then
    echo "エラー: 往復テスト失敗 (settings delete 失敗)。安全のため中止します。" >&2
    exit 1
  fi
  local after
  after="$(adb_cmd shell settings get global "$key" | tr -d '\r')"
  if [[ "$got" != "ok" || ( "$after" != "null" && -n "$after" ) ]]; then
    echo "エラー: 往復テスト失敗 (got='$got', after='$after')。安全のため中止します。" >&2
    exit 1
  fi

  case "$PHASE" in
    1)
      if ! adb_cmd shell cmd netpolicy get restrict-background >/dev/null 2>&1; then
        echo "エラー: 事前疎通失敗 (cmd netpolicy get)。中止します。" >&2
        exit 1
      fi
      ;;
    2)
      if ! adb_cmd shell am get-standby-bucket android >/dev/null 2>&1 || \
         ! adb_cmd shell cmd appops get app.muse.bandlimiter RUN_ANY_IN_BACKGROUND >/dev/null 2>&1; then
        echo "エラー: 事前疎通失敗 (am/appops 読み取り)。中止します。" >&2
        exit 1
      fi
      ;;
    3)
      if ! adb_cmd shell settings get global window_animation_scale >/dev/null 2>&1; then
        echo "エラー: 事前疎通失敗 (settings get window_animation_scale)。中止します。" >&2
        exit 1
      fi
      ;;
  esac
  echo "[Safety] 往復テスト＋Phase $PHASE 疎通チェック合格"
}

# --- パッケージ・UID マップ構築 ---
declare -A PKG_UID=()
while IFS= read -r line; do
  line="${line%$'\r'}"
  if [[ "$line" =~ ^package:([^[:space:]]+)[[:space:]]+uid:([0-9]+) ]]; then
    PKG_UID["${BASH_REMATCH[1]}"]="${BASH_REMATCH[2]}"
  fi
done < <(adb_cmd shell pm list packages -U)

declare -A EXCLUDED_SET=()
for p in "${EXCLUDED_AUTO_PROTECT[@]}" "${EXTRA_EXCLUDED[@]}"; do
  [[ -n "$p" ]] && EXCLUDED_SET["$p"]=1
done

declare -A PROTECTED_SET=()
for p in "${PROTECTED_BASE[@]}" "${EXTRA_PROTECTED[@]}"; do
  [[ -n "${EXCLUDED_SET[$p]:-}" ]] && continue
  PROTECTED_SET["$p"]=1
done
declare -A SELF_MADE_SET=()
for p in "${SELF_MADE_ACTIVE_BASE[@]}"; do
  [[ -n "${EXCLUDED_SET[$p]:-}" ]] && continue
  SELF_MADE_SET["$p"]=1
done
for p in "${!PKG_UID[@]}"; do
  if [[ "$p" =~ muse|sakiyomi ]]; then
    if [[ -n "${EXCLUDED_SET[$p]:-}" ]]; then
      echo "[Exclude] 除外リスト対象のため自動保護をスキップ: $p"
      continue
    fi
    PROTECTED_SET["$p"]=1
    SELF_MADE_SET["$p"]=1
  fi
done

declare -A BLOCKED_SET=()
for p in "${HARD_BLOCKLIST[@]}"; do BLOCKED_SET["$p"]=1; done

MODEL="$(adb_cmd shell getprop ro.product.model | tr -d '\r')"
SDK_INT="$(adb_cmd shell getprop ro.build.version.sdk | tr -d '\r')"

echo "============================================================"
echo "Pixel 9 最適化 Phase $PHASE (改訂版) | 端末: $MODEL (SDK $SDK_INT / $SERIAL)"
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

case "$PHASE" in
  1)
    # Phase 1: Data Saver + 保護ホワイトリスト (P9O-02, P9O-05)
    set +e
    CUR_RESTRICT="$(adb_cmd shell cmd netpolicy get restrict-background 2>&1 | tr -d '\r')"
    rc_r=$?
    CUR_WHITE="$(adb_cmd shell cmd netpolicy list restrict-background-whitelist 2>&1 | tr -d '\r')"
    rc_w=$?
    set -e
    if [[ $rc_r -ne 0 || $rc_w -ne 0 ]]; then
      echo "エラー: cmd netpolicy 状態の読み取りに失敗しました (restrict=$rc_r, whitelist=$rc_w)。安全のため中止します。" >&2
      exit 1
    fi

    declare -A CUR_WHITE_UIDS=()
    for tok in $CUR_WHITE; do
      if [[ "$tok" =~ ^[0-9]+$ ]]; then
        CUR_WHITE_UIDS["$tok"]=1
      fi
    done

    mapfile -t SORTED_PROTECTED < <(printf '%s\n' "${!PROTECTED_SET[@]}" | sort)
    for pkg in "${SORTED_PROTECTED[@]}"; do
      uid="${PKG_UID[$pkg]:-}"
      [[ -z "$uid" ]] && continue
      if [[ -n "${CUR_WHITE_UIDS[$uid]:-}" ]]; then
        echo "[Phase 1] 既にホワイトリスト済み: $pkg (uid=$uid)"
      else
        undo_wl=""
        undo_note=" [保護設定のため既定undo対象外]"
        if [[ $UNDO_PROTECTED_WHITELIST -eq 1 ]]; then
          undo_wl="cmd netpolicy remove restrict-background-whitelist $uid"
          undo_note=""
        fi
        add_action \
          "データセーバー除外ホワイトリスト追加: $pkg (uid=$uid)${undo_note}" \
          "cmd netpolicy add restrict-background-whitelist $uid" \
          "$undo_wl"
      fi
    done

    if [[ "${CUR_RESTRICT,,}" =~ (^|[^a-z])enabled([^a-z]|$) ]]; then
      echo "[Phase 1] Data Saver (restrict-background) は既に有効です。"
    elif [[ "${CUR_RESTRICT,,}" =~ (^|[^a-z])disabled([^a-z]|$) ]]; then
      add_action \
        "OS Data Saver (restrict-background) を有効化" \
        "cmd netpolicy set restrict-background true" \
        "cmd netpolicy set restrict-background false"
    else
      echo "警告: restrict-background の現在値が判定不能 ('$CUR_RESTRICT') のため変更をスキップします。" >&2
    fi

    echo ""
    echo "[補足] 5G→4G 固定はデュアルSIM (OCN + povo2.0) での VoLTE 不具合を防ぐため、"
    echo "       端末の『設定 → ネットワークとインターネット → SIM → 優先ネットワークの種類 → 4G』で設定してください。"
    ;;

  2)
    # Phase 2: Doze読み取り監査のみ + 自作アプリ standby active 維持 + 制限対象調整 (P9O-01, P9O-03, P9O-07)
    set +e
    CUR_DOZE="$(adb_cmd shell dumpsys deviceidle whitelist 2>&1 | tr -d '\r')"
    rc_doze=$?
    set -e
    if [[ $rc_doze -eq 0 ]]; then
      USER_DOZE_PKGS=()
      DOZE_VIOLATIONS=()
      while IFS= read -r line; do
        if [[ "$line" =~ ^user,([^,[:space:]]+)(,[0-9]+)?$ ]]; then
          dpkg="${BASH_REMATCH[1]}"
          USER_DOZE_PKGS+=("$dpkg")
          if [[ -n "${DOZE_PROHIBITED[$dpkg]:-}" ]]; then
            DOZE_VIOLATIONS+=("$dpkg")
          fi
        fi
      done <<< "$CUR_DOZE"
      if [[ ${#USER_DOZE_PKGS[@]} -gt 0 ]]; then
        echo "[Phase 2 / Doze監査(読取専用)] 現行 user whitelist: $(printf '%s\n' "${USER_DOZE_PKGS[@]}" | sort -u | paste -sd ', ' -)"
      else
        echo "[Phase 2 / Doze監査(読取専用)] 現行 user whitelist: (none)"
      fi
      if [[ ${#DOZE_VIOLATIONS[@]} -gt 0 ]]; then
        echo "警告: 確定方針で Doze 免除禁止のアプリが user whitelist に含まれています: $(printf '%s\n' "${DOZE_VIOLATIONS[@]}" | sort -u | paste -sd ', ' -)（自動変更は行いません）" >&2
      else
        echo "[Phase 2 / Doze監査] OK（確定方針どおり deviceidle whitelist への追加は行いません）"
      fi
    else
      echo "警告: dumpsys deviceidle whitelist の読み取りに失敗しました。" >&2
    fi

    # 自作アプリ群の standby active (10) 維持確認 (P9O-01)
    mapfile -t SORTED_SELF_MADE < <(printf '%s\n' "${!SELF_MADE_SET[@]}" | sort)
    for pkg in "${SORTED_SELF_MADE[@]}"; do
      [[ -z "${PKG_UID[$pkg]:-}" ]] && continue
      set +e
      cur_code="$(adb_cmd shell am get-standby-bucket "$pkg" 2>&1 | tr -d '\r')"
      rc_b=$?
      set -e
      if [[ $rc_b -ne 0 ]]; then
        echo "警告: standby-bucket 取得失敗のためスキップ: $pkg ($cur_code)" >&2
        continue
      fi
      if ! prev_bucket="$(bucket_name_from_code "$cur_code")"; then
        echo "警告: standby-bucket 値不明 ('$cur_code') のためスキップ: $pkg" >&2
        continue
      fi
      if [[ "$prev_bucket" == "active" ]]; then
        echo "[Phase 2] 自作アプリ standby active 維持済み: $pkg"
      elif [[ "$prev_bucket" == "exempted" ]]; then
        echo "[Phase 2] 自作アプリ exempted のため変更スキップ: $pkg"
      else
        add_action \
          "自作アプリ Standby Bucket を active へ維持: $pkg ($prev_bucket -> active)" \
          "am set-standby-bucket $pkg active" \
          "am set-standby-bucket $pkg $prev_bucket"
      fi
    done

    # 形式: package:bucket:restrict_bg_op(1/0):optional(1/0)
    TARGETS=(
      "com.google.android.youtube:rare:1:0"
      "com.twitter.android:rare:1:0"
      "com.brave.browser:working_set:0:1"
    )
    for entry in "${TARGETS[@]}"; do
      IFS=':' read -r pkg bucket restrict_op is_opt <<< "$entry"
      if [[ "$is_opt" == "1" && $INCLUDE_BRAVE -eq 0 ]]; then
        echo "[Phase 2] オプション対象のため既定スキップ: $pkg（working_set 変更を含める場合は --include-brave を指定）"
        continue
      fi
      [[ -z "${PKG_UID[$pkg]:-}" ]] && { echo "[Phase 2] 未インストールのためスキップ: $pkg"; continue; }
      if [[ -n "${BLOCKED_SET[$pkg]:-}" || -n "${PROTECTED_SET[$pkg]:-}" ]]; then
        echo "[BLOCKED] 保護/禁止リストに該当するため拒否: $pkg" >&2
        continue
      fi

      set +e
      cur_code="$(adb_cmd shell am get-standby-bucket "$pkg" 2>&1 | tr -d '\r')"
      rc_b=$?
      set -e
      if [[ $rc_b -ne 0 ]]; then
        echo "警告: standby-bucket 取得失敗のためスキップ: $pkg ($cur_code)" >&2
      elif ! prev_bucket="$(bucket_name_from_code "$cur_code")"; then
        echo "警告: standby-bucket 値不明 ('$cur_code') のためスキップ: $pkg" >&2
      elif [[ "$prev_bucket" == "exempted" ]]; then
        echo "警告: exempted のため変更スキップ: $pkg" >&2
      elif [[ "$prev_bucket" == "$bucket" ]]; then
        echo "[Phase 2] 既に Standby Bucket=$bucket: $pkg"
      else
        add_action \
          "Standby Bucket 変更: $pkg ($prev_bucket -> $bucket)" \
          "am set-standby-bucket $pkg $bucket" \
          "am set-standby-bucket $pkg $prev_bucket"
      fi

      if [[ "$restrict_op" == "1" ]]; then
        set +e
        cur_op="$(adb_cmd shell cmd appops get "$pkg" RUN_ANY_IN_BACKGROUND 2>&1 | tr -d '\r')"
        rc_op=$?
        set -e
        if [[ $rc_op -ne 0 ]]; then
          echo "警告: appops 取得失敗のためスキップ: $pkg ($cur_op)" >&2
          continue
        fi
        if ! prev_mode="$(resolve_run_any_bg_mode "$cur_op")"; then
          echo "警告: RUN_ANY_IN_BACKGROUND 状態不明 ('$cur_op') のためスキップ: $pkg" >&2
          continue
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
    # Phase 3: アニメーション 0.5x + 常用アプリ ART speed-profile (P9O-10)
    for key in window_animation_scale transition_animation_scale animator_duration_scale; do
      set +e
      cur_val="$(adb_cmd shell settings get global "$key" 2>&1 | tr -d '\r')"
      rc_k=$?
      set -e
      if [[ $rc_k -ne 0 ]]; then
        echo "警告: $key の読み取りに失敗したためスキップ。" >&2
        continue
      fi
      is_half="$(awk -v v="$cur_val" 'BEGIN{ if (v ~ /^[0-9]+(\.[0-9]+)?$/ && (v+0 >= 0.4999 && v+0 <= 0.5001)) print 1; else print 0 }')"
      if [[ "$is_half" == "1" ]]; then
        echo "[Phase 3] 既に 0.5: $key ($cur_val)"
      else
        if [[ -z "$cur_val" || "$cur_val" == "null" ]]; then
          undo_anim="settings delete global $key"
          disp_prev="default(unset)"
        else
          undo_anim="settings put global $key $cur_val"
          disp_prev="$cur_val"
        fi
        add_action \
          "アニメーション速度調整: $key ($disp_prev -> 0.5)" \
          "settings put global $key 0.5" \
          "$undo_anim"
      fi
    done

    declare -A COMPILE_SEEN=()
    for pkg in "${PHASE3_COMPILE_APPS[@]}" "${EXTRA_COMPILE[@]}"; do
      [[ -z "$pkg" || -n "${COMPILE_SEEN[$pkg]:-}" ]] && continue
      COMPILE_SEEN["$pkg"]=1
      [[ -z "${PKG_UID[$pkg]:-}" ]] && continue
      add_action \
        "ART プロファイル最適化 (speed-profile): $pkg" \
        "cmd package compile -m speed-profile -f $pkg" \
        ""
    done

    FREEZER="$(adb_cmd shell device_config get activity_manager_native_boot use_freezer 2>&1 | tr -d '\r' || true)"
    echo "[Phase 3] 現在の Cached Apps Freezer 状態 (use_freezer / 読取専用): $FREEZER"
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
  printf 'SERIAL="${ADB_SERIAL:-}"\n'
  printf 'if [[ -z "$SERIAL" ]]; then\n'
  printf '  mapfile -t _ON < <(adb devices | awk '\''NR>1 && $2=="device" {print $1}'\'')\n'
  printf '  if [[ ${#_ON[@]} -ne 1 ]]; then echo "ADB_SERIAL を指定してください" >&2; exit 1; fi\n'
  printf '  SERIAL="${_ON[0]}"\n'
  printf 'fi\n'
} > "$ROLLBACK_SH"

# 適用成功 (rc=0) した項目のみ逆順ロールバックへ積む (P9O-06)
UNDO_LINES=()
for idx in "${!ACTION_DESCS[@]}"; do
  echo "[APPLY] ${ACTION_DESCS[$idx]}"
  set +e
  adb_cmd shell "${ACTION_APPLY[$idx]}"
  rc=$?
  set -e
  if [[ $rc -ne 0 ]]; then
    echo "警告: コマンドが非0で終了 (exit=$rc)。ロールバック対象から除外します: ${ACTION_APPLY[$idx]}" >&2
    printf '# SKIPPED UNDO (apply failed rc=%d): %s\n' "$rc" "${ACTION_APPLY[$idx]}" >> "$ROLLBACK_SH"
    continue
  fi
  if [[ -n "${ACTION_UNDO[$idx]}" ]]; then
    escaped_desc="$(printf '%q' "[UNDO] ${ACTION_DESCS[$idx]}")"
    escaped_undo="$(printf '%q' "${ACTION_UNDO[$idx]}")"
    UNDO_LINES+=("printf '%s\\n' ${escaped_desc}"$'\n'"adb -s \"\$SERIAL\" shell ${escaped_undo}")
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
