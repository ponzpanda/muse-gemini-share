#!/usr/bin/env python3
"""サキヨミ探索ループ用 Pre-OOS 分割ゲート / Jaccard・夜間純増評価 / 3x3 閾値プラトー /
決定的グリッド＋GA 探索モジュール (Python 3 + numpy 単体動作)。

2026-12-10 設計見直し採択事項を、既存 scorer.py (symmetric: true 対応パッチ含む)
を改変せず・ホールドアウトに触れずに差し込める独立モジュールとして実装する。

主な構成:
1. Pre-OOS 内部検証ゲート (Train 2026-01..06 / 1日 Embargo / Pre-Val 2026-07..08):
   - 既定基準 (12/10 受領合意): Train >=65% & n>=70 & permutation_p95 通過 -> Pre-Val >=62% & n>=20
   - UTC 月別発火内訳・発火月数 (active_months)・最大月集中度も同時算出
2. 3x3 閾値プラトー感度チェック:
   - 連続数値条件の閾値を +/-10% 摂動したグリッドで min/mean 勝率を算出し、一点スパイク過学習を棄却
3. Jaccard 重複度 & 19:00-24:00 JST (10:00-15:00 UTC) 夜間純増発火スコアラー:
   - 基準ルール (既定: 現行ベースライン w1>=56, w5>=53, dir_agree==1, exhausted==0) に対する
     バー一致 Jaccard、クールダウン窓 Jaccard、純増発火数、19-24 JST 日次純増発火数を厳密算出
4. 決定的グリッド＋遺伝的アルゴリズム (GA) 探索器:
   - ALLOWED_FEATURES の AND 最大 1..4 条件、signed/unit 特徴量使用時の symmetric: true 自動付与、
     regime_id == 0/1/2 対応、results.jsonl と canonical_hash 重複排除を共有
   - 進化適応度は既定で Train 窓のみ (Pre-Val リーク防止) とし、上位候補に Pre-OOS＋プラトー＋夜間純増を適用

使い方:
  python3 2026-12-13-antigravity-preoos-ga.py --help
  python3 2026-12-13-antigravity-preoos-ga.py --dry-run
  python3 2026-12-13-antigravity-preoos-ga.py --synthetic-test
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
import itertools
import json
import math
import os
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

# ---------------------------------------------------------------------------
# 定数・既定値
# ---------------------------------------------------------------------------

MS_PER_MIN = 60_000
MS_PER_HOUR = 3_600_000
MS_PER_DAY = 86_400_000

# 19:00-24:00 JST == 10:00-15:00 UTC (日本に夏時間なし)
NIGHT_UTC_START_MS = 10 * MS_PER_HOUR
NIGHT_UTC_END_MS = 15 * MS_PER_HOUR

# 発見窓 (2026-01..08) の既定 Pre-OOS 分割境界 (UTC epoch ms)
DEFAULT_TRAIN_START_MS = 1767225600000  # 2026-01-01T00:00:00Z
DEFAULT_TRAIN_END_MS = 1782864000000    # 2026-07-01T00:00:00Z
DEFAULT_EMBARGO_MS = MS_PER_DAY         # 1日 (1440分: regime_id の 24h 窓とも完全に分離)
DEFAULT_VAL_END_MS = 1788220800000      # 2026-09-01T00:00:00Z (holdout 開始直前)

# 2026-12-13-antigravity-scorer-symmetric.patch と同一の3分割
FALLBACK_SYMMETRIC_SIGN_FEATURES: Set[str] = {
    "clv", "ret1m", "ret_3m", "ret_5m", "bb_z20",
    "taker_z300", "basis_z60", "oi_chg60", "oi_z300",
    "tt_ls_z300", "taker_ls_z300", "acct_ls_z300",
    "funding_bps", "funding_z300",
}
FALLBACK_SYMMETRIC_UNIT_FEATURES: Set[str] = {"taker_ratio", "dir1_up", "dir5_up"}
FALLBACK_SYMMETRIC_INVARIANT_FEATURES: Set[str] = {
    "w1", "w5", "exhausted", "dir_agree", "sustained",
    "trades_ratio60", "ats_ratio300", "vol_ratio", "regime_id",
}

DISCRETE_FEATURES: Set[str] = {
    "regime_id", "exhausted", "dir_agree", "sustained", "dir1_up", "dir5_up",
}

# 中心相対摂動 (perturb_mode="centered") 用の基準中心値
FEATURE_NEUTRAL_CENTER: Dict[str, float] = {
    "w1": 50.0,
    "w5": 50.0,
    "taker_ratio": 0.5,
    "trades_ratio60": 1.0,
    "ats_ratio300": 1.0,
    "vol_ratio": 1.0,
}

# threshold == 0.0 のときの最小フォールバック摂動幅
ZERO_FALLBACK_STEP: Dict[str, float] = {
    "clv": 0.05,
    "ret1m": 0.0002,
    "ret_3m": 0.0003,
    "ret_5m": 0.0005,
    "bb_z20": 0.15,
    "taker_z300": 0.15,
    "basis_z60": 0.15,
    "oi_chg60": 0.001,
    "oi_z300": 0.15,
    "tt_ls_z300": 0.15,
    "taker_ls_z300": 0.15,
    "acct_ls_z300": 0.15,
    "funding_bps": 0.1,
    "funding_z300": 0.15,
}

# 現行ベースライン参照ルール (Jaccard / 夜間純増の既定比較対象)
BASELINE_RULE: Dict[str, Any] = {
    "id": "BASELINE_1M",
    "parent": None,
    "tf": "1m",
    "direction": {"source": "model1m"},
    "conditions": [
        {"feature": "w1", "op": ">=", "value": 56.0},
        {"feature": "w5", "op": ">=", "value": 53.0},
        {"feature": "dir_agree", "op": "==", "value": 1},
        {"feature": "exhausted", "op": "==", "value": 0},
    ],
}

# 決定的グリッド＋GA 探索用の既定特徴量候補空間
DEFAULT_FEATURE_GRID: Dict[str, Tuple[Tuple[str, ...], Tuple[float, ...]]] = {
    # 本番モデル出力・状態フラグ
    "w1": ((">=",), (53.0, 54.5, 56.0, 57.5, 59.0)),
    "w5": ((">=",), (52.0, 53.0, 54.0, 55.5, 57.0)),
    "dir1_up": (("==",), (0, 1)),
    "dir5_up": (("==",), (0, 1)),
    "dir_agree": (("==",), (0, 1)),
    "exhausted": (("==",), (0, 1)),
    "sustained": (("==",), (0, 1)),
    "regime_id": (("==",), (0, 1, 2)),
    # 価格・ボラ内部量
    "clv": ((">=", "<="), (-0.95, -0.9, -0.8, -0.7, 0.7, 0.8, 0.9, 0.95)),
    "ret1m": ((">=", "<="), (-0.003, -0.0022, -0.0015, -0.001, 0.001, 0.0015, 0.0022, 0.003)),
    "ret_3m": ((">=", "<="), (-0.005, -0.003, -0.002, -0.001, 0.001, 0.002, 0.003, 0.005)),
    "ret_5m": ((">=", "<="), (-0.006, -0.004, -0.0025, -0.0015, 0.0015, 0.0025, 0.004, 0.006)),
    "bb_z20": ((">=", "<="), (-2.5, -2.0, -1.5, -1.0, 1.0, 1.5, 2.0, 2.5)),
    "vol_ratio": ((">=", "<="), (0.6, 0.8, 1.2, 1.5, 2.0)),
    # 第1フェーズ: 出来高・約定・乖離
    "taker_ratio": ((">=", "<="), (0.25, 0.3, 0.35, 0.65, 0.7, 0.75)),
    "taker_z300": ((">=", "<="), (-2.5, -2.0, -1.5, -1.0, 1.0, 1.5, 2.0, 2.5)),
    "trades_ratio60": ((">=", "<="), (0.5, 0.7, 1.5, 2.0, 3.0)),
    "ats_ratio300": ((">=", "<="), (0.6, 0.8, 1.5, 2.0, 2.5)),
    "basis_z60": ((">=", "<="), (-2.5, -2.0, -1.5, -1.0, 1.0, 1.5, 2.0, 2.5)),
    # 第2フェーズ: 先物 metrics
    "oi_chg60": ((">=", "<="), (-0.02, -0.01, -0.005, -0.002, 0.002, 0.005, 0.01, 0.02)),
    "oi_z300": ((">=", "<="), (-2.5, -2.0, -1.5, -1.0, 1.0, 1.5, 2.0, 2.5)),
    "tt_ls_z300": ((">=", "<="), (-2.5, -2.0, -1.5, -1.0, 1.0, 1.5, 2.0, 2.5)),
    "taker_ls_z300": ((">=", "<="), (-2.5, -2.0, -1.5, -1.0, 1.0, 1.5, 2.0, 2.5)),
    "acct_ls_z300": ((">=", "<="), (-2.5, -2.0, -1.5, -1.0, 1.0, 1.5, 2.0, 2.5)),
    "funding_bps": ((">=", "<="), (-2.0, -1.0, -0.5, 0.5, 1.0, 2.0)),
    "funding_z300": ((">=", "<="), (-2.5, -2.0, -1.5, -1.0, 1.0, 1.5, 2.0, 2.5)),
}


# ---------------------------------------------------------------------------
# scorer.py 動的ローダ & 互換ヘルパ
# ---------------------------------------------------------------------------


def resolve_scorer_dir(scorer_dir: Optional[str] = None) -> str:
    """scorer.py の配置ディレクトリを解決する。"""
    if scorer_dir:
        return os.path.abspath(scorer_dir)
    env_dir = os.environ.get("SCORER_DIR")
    if env_dir:
        return os.path.abspath(env_dir)
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        here,
        os.path.normpath(os.path.join(here, "..", "..", "projects", "sakiyomi-src", "discovery-loop")),
        os.path.normpath(os.path.join(os.getcwd(), "discovery-loop")),
    ]
    for cand in candidates:
        if os.path.exists(os.path.join(cand, "scorer.py")):
            return cand
    return candidates[1]


def load_scorer(scorer_dir: Optional[str] = None):
    """指定ディレクトリから scorer モジュールを読み込む。"""
    sdir = resolve_scorer_dir(scorer_dir)
    if sdir not in sys.path:
        sys.path.insert(0, sdir)
    import scorer as scorer_mod  # type: ignore
    return scorer_mod


def supports_symmetric(scorer_mod: Any) -> bool:
    """読み込み済み scorer が symmetric: true パッチ適用済みかを返す。"""
    return (
        hasattr(scorer_mod, "SYMMETRIC_SIGN_FEATURES")
        and hasattr(scorer_mod, "SYMMETRIC_UNIT_FEATURES")
        and hasattr(scorer_mod, "mirror_condition")
    )


def get_mirrorable_features(scorer_mod: Any) -> Set[str]:
    sign_f = getattr(scorer_mod, "SYMMETRIC_SIGN_FEATURES", FALLBACK_SYMMETRIC_SIGN_FEATURES)
    unit_f = getattr(scorer_mod, "SYMMETRIC_UNIT_FEATURES", FALLBACK_SYMMETRIC_UNIT_FEATURES)
    return set(sign_f) | set(unit_f)


def load_seen_hashes(results_path: Optional[str], scorer_mod: Any) -> Set[str]:
    """results.jsonl から既存評価済みハッシュ集合を読み込む (棄却分を除外)。"""
    seen: Set[str] = set()
    if not results_path or not os.path.exists(results_path):
        return seen
    exclude = getattr(scorer_mod, "SEEN_EXCLUDE_VERDICTS", {"rejected_precheck", "rejected_loop_cap"})
    with open(results_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("verdict") not in exclude and rec.get("rule_hash"):
                seen.add(str(rec["rule_hash"]))
    return seen


def parse_utc_iso_ms(text: str) -> int:
    """ISO-8601 UTC 文字列 (例: 2026-07-01T00:00:00Z) を UTC epoch ms に変換する。"""
    norm = text.strip()
    if norm.endswith("Z"):
        norm = norm[:-1] + "+00:00"
    dt = datetime.fromisoformat(norm)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return int(round(dt.timestamp() * 1000.0))


def _canon_val(v: float) -> Any:
    fv = round(float(v), 12)
    if fv == 0.0:
        fv = 0.0
    if fv.is_integer() and abs(fv) <= 1e9:
        return int(fv)
    return fv


# ---------------------------------------------------------------------------
# 1. Pre-OOS 内部検証分割ゲート & 月別分布
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PreOOSConfig:
    """Pre-OOS 内部検証ゲートの設定 (既定値は 2026-12-10 採択基準)。"""
    train_start_ms: int = DEFAULT_TRAIN_START_MS
    train_end_ms: int = DEFAULT_TRAIN_END_MS
    embargo_ms: int = DEFAULT_EMBARGO_MS
    val_end_ms: Optional[int] = DEFAULT_VAL_END_MS
    train_min_wr: float = 0.65
    train_min_n: int = 70
    require_perm_p95: bool = True
    val_min_wr: float = 0.62
    val_min_n: int = 20
    min_active_months: int = 0
    perm_seed: int = 42
    perm_iters: int = 500
    eval_preval_perm: bool = False
    eval_full_perm_on_pass: bool = True

    @property
    def val_start_ms(self) -> int:
        return self.train_end_ms + self.embargo_ms


def compute_monthly_stats(
    fire_t: np.ndarray,
    won: np.ndarray,
) -> Dict[str, Any]:
    """発火時刻配列と勝敗配列から UTC 月別内訳・発火月数・最大月集中度を算出する。"""
    n = int(len(fire_t))
    if n == 0:
        return {
            "monthly": {},
            "active_months": 0,
            "max_month_share": 0.0,
        }
    buckets: Dict[str, List[int]] = {}
    for ts, w in zip(fire_t, won):
        key = datetime.fromtimestamp(int(ts) / 1000.0, tz=timezone.utc).strftime("%Y-%m")
        entry = buckets.get(key)
        if entry is None:
            buckets[key] = [1, int(bool(w))]
        else:
            entry[0] += 1
            entry[1] += int(bool(w))
    monthly: Dict[str, Dict[str, Any]] = {}
    max_cnt = 0
    for key in sorted(buckets.keys()):
        cnt, wins = buckets[key]
        max_cnt = max(max_cnt, cnt)
        monthly[key] = {
            "n": cnt,
            "wins": wins,
            "losses": cnt - wins,
            "winrate": wins / cnt,
        }
    return {
        "monthly": monthly,
        "active_months": len(monthly),
        "max_month_share": max_cnt / n,
    }


def _summarize_window(
    fire_t: np.ndarray,
    up: np.ndarray,
    chg: np.ndarray,
    won: np.ndarray,
    scorer_mod: Any,
    run_perm: bool,
    perm_seed: int,
    perm_iters: int,
) -> Dict[str, Any]:
    n = int(len(fire_t))
    if n == 0:
        return {
            "n": 0,
            "wins": 0,
            "losses": 0,
            "winrate": None,
            "perm_p95": None,
            "perm_pass": False,
            "active_months": 0,
            "max_month_share": 0.0,
            "monthly": {},
        }
    wins = int(np.sum(won))
    wr = wins / n
    p95: Optional[float] = None
    perm_pass = False
    if run_perm and n >= 10:
        sub_res = {"n": n, "_up": up, "_chg": chg}
        p95 = scorer_mod.permutation_p95(sub_res, seed=perm_seed, iters=perm_iters)
        perm_pass = bool(p95 is not None and wr > p95)
    mstats = compute_monthly_stats(fire_t, won)
    return {
        "n": n,
        "wins": wins,
        "losses": n - wins,
        "winrate": wr,
        "perm_p95": p95,
        "perm_pass": perm_pass,
        "active_months": mstats["active_months"],
        "max_month_share": mstats["max_month_share"],
        "monthly": mstats["monthly"],
    }


def evaluate_preoos_from_result(
    res: Dict[str, Any],
    tf: str,
    scorer_mod: Any,
    config: Optional[PreOOSConfig] = None,
) -> Dict[str, Any]:
    """scorer.evaluate の返り値から Pre-OOS 分割ゲート判定を実行する。

    - Train:   train_start_ms <= t_fire < train_end_ms かつ t_exit <= val_start_ms
    - Embargo: train_end_ms <= t_fire < val_start_ms (厳密に Train/Pre-Val 両方から除外)
    - Pre-Val: val_start_ms <= t_fire (< val_end_ms if set)
    """
    cfg = config or PreOOSConfig()
    horizon_bars = int(scorer_mod.HORIZON[tf][0])
    horizon_ms = horizon_bars * MS_PER_MIN

    n_total = int(res.get("n", 0))
    if n_total == 0:
        empty_t = np.empty(0, dtype=np.int64)
        empty_b = np.empty(0, dtype=bool)
        empty_f = np.empty(0, dtype=float)
        train_s = _summarize_window(empty_t, empty_b, empty_f, empty_b, scorer_mod, False, cfg.perm_seed, cfg.perm_iters)
        val_s = _summarize_window(empty_t, empty_b, empty_f, empty_b, scorer_mod, False, cfg.perm_seed, cfg.perm_iters)
        full_s = _summarize_window(empty_t, empty_b, empty_f, empty_b, scorer_mod, False, cfg.perm_seed, cfg.perm_iters)
        return {
            "train": train_s,
            "embargo_n": 0,
            "preval": val_s,
            "full": full_s,
            "active_months": 0,
            "train_gate_pass": False,
            "preval_gate_pass": False,
            "preoos_pass": False,
            "verdict": "preoos_fail_train",
        }

    ft = np.asarray(res["_fire_t"], dtype=np.int64)
    up = np.asarray(res["_up"], dtype=bool)
    chg = np.asarray(res["_chg"], dtype=float)
    won = np.asarray(res["_won"], dtype=bool)

    val_start = cfg.val_start_ms
    # Train: 開始時刻以降・Train終了未満、かつ決済時刻が Pre-Val に侵入しないこと
    m_train = (ft >= cfg.train_start_ms) & (ft < cfg.train_end_ms) & ((ft + horizon_ms) <= val_start)
    # Embargo: [train_end_ms, val_start_ms) は厳密除外 (また Train 末尾で決済が Pre-Val 侵入した極端ケースも除外)
    m_embargo = (ft >= cfg.train_end_ms) & (ft < val_start)
    # Pre-Val: [val_start_ms, val_end_ms)
    if cfg.val_end_ms is not None:
        m_val = (ft >= val_start) & (ft < cfg.val_end_ms)
        m_full = (ft >= cfg.train_start_ms) & (ft < cfg.val_end_ms)
    else:
        m_val = ft >= val_start
        m_full = ft >= cfg.train_start_ms

    # Train 側の事前確認: n と勝率が基準未満なら permutation を省略して高速化できるが、
    # 基準通過または十分な件数がある場合に permutation_p95 を厳密実行する
    train_n_raw = int(np.sum(m_train))
    train_wr_raw = float(np.mean(won[m_train])) if train_n_raw > 0 else 0.0
    need_train_perm = cfg.require_perm_p95 and train_n_raw >= cfg.train_min_n and train_wr_raw >= cfg.train_min_wr

    train_s = _summarize_window(
        ft[m_train], up[m_train], chg[m_train], won[m_train],
        scorer_mod, run_perm=need_train_perm, perm_seed=cfg.perm_seed, perm_iters=cfg.perm_iters,
    )
    val_s = _summarize_window(
        ft[m_val], up[m_val], chg[m_val], won[m_val],
        scorer_mod, run_perm=cfg.eval_preval_perm, perm_seed=cfg.perm_seed + 1, perm_iters=cfg.perm_iters,
    )

    train_ok = (
        train_s["n"] >= cfg.train_min_n
        and train_s["winrate"] is not None
        and train_s["winrate"] >= cfg.train_min_wr
        and (not cfg.require_perm_p95 or train_s["perm_pass"])
    )
    val_ok = (
        val_s["n"] >= cfg.val_min_n
        and val_s["winrate"] is not None
        and val_s["winrate"] >= cfg.val_min_wr
    )
    run_full_perm = bool(cfg.eval_full_perm_on_pass and train_ok and val_ok)
    full_s = _summarize_window(
        ft[m_full], up[m_full], chg[m_full], won[m_full],
        scorer_mod, run_perm=run_full_perm, perm_seed=cfg.perm_seed, perm_iters=cfg.perm_iters,
    )
    criteria = getattr(scorer_mod, "CRITERIA", {"min_winrate": 0.65, "min_fires": 100, "perm_p95": True})
    full_s["discovery_pass"] = bool(
        full_s["n"] >= int(criteria["min_fires"])
        and full_s["winrate"] is not None
        and full_s["winrate"] >= float(criteria["min_winrate"])
        and (not bool(criteria.get("perm_p95", True)) or full_s["perm_pass"])
    )
    total_active_months = full_s["active_months"]
    months_ok = total_active_months >= cfg.min_active_months
    preoos_ok = bool(train_ok and val_ok and months_ok)

    if not train_ok:
        verdict = "preoos_fail_train"
    elif not val_ok:
        verdict = "preoos_fail_preval"
    elif not months_ok:
        verdict = "preoos_fail_months"
    else:
        verdict = "preoos_pass"

    return {
        "train": train_s,
        "embargo_n": int(np.sum(m_embargo)),
        "preval": val_s,
        "full": full_s,
        "active_months": total_active_months,
        "train_gate_pass": bool(train_ok),
        "preval_gate_pass": bool(val_ok),
        "preoos_pass": preoos_ok,
        "verdict": verdict,
    }


def evaluate_preoos(
    feats: Dict[str, np.ndarray],
    rule: Dict[str, Any],
    scorer_mod: Any,
    config: Optional[PreOOSConfig] = None,
    strict_time: bool = True,
) -> Dict[str, Any]:
    """ルールを scorer.evaluate で採点し、Pre-OOS 分割ゲート判定を返す。"""
    res = scorer_mod.evaluate(feats, rule, strict_time=strict_time)
    out = evaluate_preoos_from_result(res, rule["tf"], scorer_mod, config=config)
    out["rule_id"] = rule.get("id")
    out["rule_hash"] = scorer_mod.canonical_hash(rule)
    out["eval_n"] = res["n"]
    return out


# ---------------------------------------------------------------------------
# 2. 3x3 閾値プラトー感度チェック
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlateauConfig:
    """3x3 閾値プラトー感度チェックの設定。"""
    perturb_pct: float = 0.10
    perturb_mode: str = "relative"  # "relative" (v*(1+/-pct)) または "centered" (基準中心からの差を +/-pct)
    max_axes: int = 2               # 2 -> 最大 3x3 = 9 点グリッド
    min_cell_n: int = 10
    min_valid_ratio: float = 0.60   # 有効セル率の下限 (3x3 では 6/9 以上)
    min_plateau_wr: float = 0.60
    mean_plateau_wr: float = 0.62
    max_wr_drop: float = 0.06       # center_wr - min_wr の許容上限


def _is_perturbable_condition(cond: Dict[str, Any]) -> bool:
    feat = cond.get("feature")
    op = cond.get("op")
    val = cond.get("value")
    if feat in DISCRETE_FEATURES or op == "==":
        return False
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _perturbed_values(
    feat: str,
    val: float,
    pct: float,
    mode: str,
) -> Tuple[float, float, float]:
    fv = float(val)
    if mode == "centered" and feat in FEATURE_NEUTRAL_CENTER:
        center = FEATURE_NEUTRAL_CENTER[feat]
        delta = (fv - center) * pct
        if abs(delta) < 1e-12:
            delta = ZERO_FALLBACK_STEP.get(feat, 0.05)
        return (
            round(fv - delta, 12),
            round(fv, 12),
            round(fv + delta, 12),
        )
    if abs(fv) < 1e-12:
        step = ZERO_FALLBACK_STEP.get(feat, 0.05)
        return (round(-step, 12), 0.0, round(step, 12))
    lo = round(fv * (1.0 - pct), 12)
    hi = round(fv * (1.0 + pct), 12)
    return (lo, round(fv, 12), hi)


def check_threshold_plateau(
    feats: Dict[str, np.ndarray],
    rule: Dict[str, Any],
    scorer_mod: Any,
    config: Optional[PlateauConfig] = None,
    t_range: Optional[Tuple[int, Optional[int]]] = None,
    strict_time: bool = True,
) -> Dict[str, Any]:
    """数値閾値を +/-10% 摂動した 3x3 グリッドで勝率の平坦性 (プラトー) を検証する。

    t_range=(start_ms, end_ms) を指定すると、その時刻範囲 (例: Train 窓のみ) に限定して
    評価できるため、Pre-Val への情報リークを防ぎつつ一点スパイクを棄却できる。
    """
    cfg = config or PlateauConfig()
    conds = list(rule.get("conditions", []))
    perturb_indices = [i for i, c in enumerate(conds) if _is_perturbable_condition(c)]
    if cfg.max_axes is not None and len(perturb_indices) > cfg.max_axes:
        axes = perturb_indices[: cfg.max_axes]
    else:
        axes = perturb_indices

    def _eval_rule_window(r: Dict[str, Any]) -> Tuple[int, int, Optional[float]]:
        res = scorer_mod.evaluate(feats, r, strict_time=strict_time)
        if res["n"] == 0:
            return 0, 0, None
        if t_range is None:
            return int(res["n"]), int(res["wins"]), float(res["winrate"])
        t0, t1 = t_range
        ft = np.asarray(res["_fire_t"], dtype=np.int64)
        won = np.asarray(res["_won"], dtype=bool)
        mask = ft >= t0
        if t1 is not None:
            mask &= ft < t1
        cnt = int(np.sum(mask))
        if cnt == 0:
            return 0, 0, None
        wins = int(np.sum(won[mask]))
        return cnt, wins, wins / cnt

    # 摂動対象なし (離散フラグのみのルール)
    if not axes:
        cn, cw, cwr = _eval_rule_window(rule)
        ok = cn >= cfg.min_cell_n and cwr is not None and cwr >= cfg.min_plateau_wr
        return {
            "axes": [],
            "grid_size": 1,
            "valid_cells": 1 if cn >= cfg.min_cell_n else 0,
            "center_n": cn,
            "center_winrate": cwr,
            "min_winrate": cwr if cn >= cfg.min_cell_n else None,
            "mean_winrate": cwr if cn >= cfg.min_cell_n else None,
            "max_drop": 0.0 if cwr is not None else None,
            "plateau_pass": bool(ok),
            "cells": [{"factors": (), "thresholds": {}, "n": cn, "wins": cw, "losses": cn - cw, "winrate": cwr}],
        }

    factor_labels = (-cfg.perturb_pct, 0.0, cfg.perturb_pct)
    axis_triplets = [
        _perturbed_values(conds[idx]["feature"], float(conds[idx]["value"]), cfg.perturb_pct, cfg.perturb_mode)
        for idx in axes
    ]

    cells: List[Dict[str, Any]] = []
    center_n = 0
    center_wr: Optional[float] = None

    for combo in itertools.product((0, 1, 2), repeat=len(axes)):
        new_conds = [dict(c) for c in conds]
        thresh_map: Dict[str, float] = {}
        factors = tuple(factor_labels[pos] for pos in combo)
        for axis_k, pos in enumerate(combo):
            c_idx = axes[axis_k]
            new_v = axis_triplets[axis_k][pos]
            new_conds[c_idx]["value"] = new_v
            thresh_map[f"{c_idx}:{new_conds[c_idx]['feature']}"] = new_v
        cand_rule = dict(rule)
        cand_rule["conditions"] = new_conds
        cn, cw, cwr = _eval_rule_window(cand_rule)
        if all(pos == 1 for pos in combo):
            center_n = cn
            center_wr = cwr
        cells.append({
            "factors": factors,
            "thresholds": thresh_map,
            "n": cn,
            "wins": cw,
            "losses": cn - cw,
            "winrate": cwr,
        })

    valid_wrs = [float(c["winrate"]) for c in cells if c["n"] >= cfg.min_cell_n and c["winrate"] is not None]
    grid_size = len(cells)
    valid_cells = len(valid_wrs)
    min_required = max(1, int(math.ceil(grid_size * cfg.min_valid_ratio)))
    min_wr = min(valid_wrs) if valid_wrs else None
    mean_wr = (sum(valid_wrs) / len(valid_wrs)) if valid_wrs else None
    max_drop = (center_wr - min_wr) if (center_wr is not None and min_wr is not None) else None

    plateau_ok = (
        center_n >= cfg.min_cell_n
        and center_wr is not None
        and valid_cells >= min_required
        and min_wr is not None
        and mean_wr is not None
        and max_drop is not None
        and min_wr >= cfg.min_plateau_wr
        and mean_wr >= cfg.mean_plateau_wr
        and max_drop <= cfg.max_wr_drop
    )

    return {
        "axes": [conds[i]["feature"] for i in axes],
        "grid_size": grid_size,
        "valid_cells": valid_cells,
        "min_required_cells": min_required,
        "center_n": center_n,
        "center_winrate": center_wr,
        "min_winrate": min_wr,
        "mean_winrate": mean_wr,
        "max_drop": max_drop,
        "plateau_pass": bool(plateau_ok),
        "cells": cells,
    }


# ---------------------------------------------------------------------------
# 3. Jaccard 重複度 & 19:00-24:00 JST 夜間純増発火スコアラー
# ---------------------------------------------------------------------------


def is_night_jst(timestamps_ms: np.ndarray) -> np.ndarray:
    """UTC epoch ms 配列の各要素が 19:00-24:00 JST (10:00-15:00 UTC) 内かの bool 配列を返す。"""
    ts = np.asarray(timestamps_ms, dtype=np.int64)
    mod_day = np.mod(ts, MS_PER_DAY)
    return (mod_day >= NIGHT_UTC_START_MS) & (mod_day < NIGHT_UTC_END_MS)


def _expand_cooldown_minutes(fire_t_ms: np.ndarray, cooldown_min: int) -> Set[int]:
    """各発火時刻 t から [t, t + (cooldown_min-1)m] の占有分スタンプ集合を展開する。"""
    if len(fire_t_ms) == 0 or cooldown_min <= 0:
        return set()
    mins = np.unique(np.asarray(fire_t_ms, dtype=np.int64) // MS_PER_MIN)
    if cooldown_min == 1:
        return {int(m) for m in mins}
    offsets = np.arange(cooldown_min, dtype=np.int64)
    expanded = (mins[:, None] + offsets[None, :]).ravel()
    return {int(m) for m in np.unique(expanded)}


def _unique_outside_cooldown(
    cand_t_ms: np.ndarray,
    ref_t_ms: np.ndarray,
    cooldown_min: int,
) -> np.ndarray:
    """cand_t_ms のうち、ref_t_ms のいずれからも cooldown_min 分以上離れた発火の bool マスク。"""
    cand = np.asarray(cand_t_ms, dtype=np.int64)
    if len(cand) == 0:
        return np.empty(0, dtype=bool)
    ref = np.sort(np.unique(np.asarray(ref_t_ms, dtype=np.int64)))
    if len(ref) == 0:
        return np.ones(len(cand), dtype=bool)
    tol_ms = int(cooldown_min) * MS_PER_MIN
    idx = np.searchsorted(ref, cand)
    near_left = np.zeros(len(cand), dtype=bool)
    has_left = idx > 0
    if np.any(has_left):
        near_left[has_left] = (cand[has_left] - ref[idx[has_left] - 1]) < tol_ms
    near_right = np.zeros(len(cand), dtype=bool)
    has_right = idx < len(ref)
    if np.any(has_right):
        near_right[has_right] = (ref[idx[has_right]] - cand[has_right]) < tol_ms
    return ~(near_left | near_right)


def compute_overlap_and_night_metrics(
    cand_fire_t: Sequence[int] | np.ndarray,
    ref_fire_t: Sequence[int] | np.ndarray,
    cooldown_min: int = 4,
    all_timestamps: Optional[np.ndarray] = None,
    total_days: Optional[float] = None,
    twin_jaccard_threshold: float = 0.70,
) -> Dict[str, Any]:
    """候補ルール発火時刻と参照ルール発火時刻の Jaccard 重複度および
    19:00-24:00 JST (10:00-15:00 UTC) の日次純増発火数を厳密算出する。

    - bar-level Jaccard: 発火時刻集合の完全一致 |A∩B| / |A∪B|
    - cooldown-window Jaccard: 各発火が占有する cooldown_min 分区間の和集合の Jaccard
      (cooldown_min == 1 のとき bar-level Jaccard と厳密一致)
    - marginal_unique_cooldown: 参照発火から前後 cooldown_min 分未満に重ならない純増発火数
    """
    if cooldown_min < 1:
        raise ValueError("cooldown_min must be >= 1")

    cand_arr = np.unique(np.asarray(cand_fire_t, dtype=np.int64))
    ref_arr = np.unique(np.asarray(ref_fire_t, dtype=np.int64))

    cand_set = {int(x) for x in cand_arr}
    ref_set = {int(x) for x in ref_arr}

    inter_bar = len(cand_set & ref_set)
    union_bar = len(cand_set | ref_set)
    jaccard_bar = (inter_bar / union_bar) if union_bar > 0 else 0.0
    unique_bar_set = cand_set - ref_set
    marginal_unique_bar = len(unique_bar_set)

    # クールダウン窓 Jaccard
    cand_cd_occ = _expand_cooldown_minutes(cand_arr, cooldown_min)
    ref_cd_occ = _expand_cooldown_minutes(ref_arr, cooldown_min)
    inter_cd = len(cand_cd_occ & ref_cd_occ)
    union_cd = len(cand_cd_occ | ref_cd_occ)
    jaccard_cd = (inter_cd / union_cd) if union_cd > 0 else 0.0

    # クールダウン窓外の純増発火
    uniq_cd_mask = _unique_outside_cooldown(cand_arr, ref_arr, cooldown_min)
    uniq_cd_t = cand_arr[uniq_cd_mask]
    marginal_unique_cd = int(len(uniq_cd_t))

    # 19:00-24:00 JST (10:00-15:00 UTC) 集計
    cand_night_mask = is_night_jst(cand_arr)
    ref_night_mask = is_night_jst(ref_arr)
    cand_night_n = int(np.sum(cand_night_mask))
    ref_night_n = int(np.sum(ref_night_mask))

    uniq_bar_arr = np.array(sorted(unique_bar_set), dtype=np.int64) if unique_bar_set else np.empty(0, dtype=np.int64)
    marg_night_bar = int(np.sum(is_night_jst(uniq_bar_arr))) if len(uniq_bar_arr) > 0 else 0
    marg_night_cd = int(np.sum(is_night_jst(uniq_cd_t))) if len(uniq_cd_t) > 0 else 0

    # 日数分母の決定 (前提を days_basis として明示)
    if total_days is not None:
        days = max(float(total_days), 1e-9)
        days_basis = "explicit"
    elif all_timestamps is not None and len(all_timestamps) > 0:
        ts_all = np.asarray(all_timestamps, dtype=np.int64)
        days = float(len(np.unique(ts_all // MS_PER_DAY)))
        days_basis = "dataset_utc_days"
    else:
        combined = np.concatenate([cand_arr, ref_arr]) if (len(cand_arr) + len(ref_arr)) > 0 else np.empty(0, dtype=np.int64)
        days = float(len(np.unique(combined // MS_PER_DAY))) if len(combined) > 0 else 1.0
        days_basis = "fire_utc_days"

    return {
        "cand_fires": int(len(cand_arr)),
        "ref_fires": int(len(ref_arr)),
        "intersection_bar": inter_bar,
        "union_bar": union_bar,
        "jaccard_bar": jaccard_bar,
        "marginal_unique_bar": marginal_unique_bar,
        "cooldown_min": int(cooldown_min),
        "jaccard_cooldown": jaccard_cd,
        "marginal_unique_cooldown": marginal_unique_cd,
        "cand_night_fires": cand_night_n,
        "ref_night_fires": ref_night_n,
        "marginal_night_unique_bar": marg_night_bar,
        "marginal_night_unique_cooldown": marg_night_cd,
        "total_days": days,
        "days_basis": days_basis,
        "cand_night_fires_per_day": cand_night_n / days,
        "marginal_night_bar_per_day": marg_night_bar / days,
        "marginal_night_cooldown_per_day": marg_night_cd / days,
        "is_twin": bool(jaccard_cd >= twin_jaccard_threshold),
    }


def evaluate_rule_overlap(
    feats: Dict[str, np.ndarray],
    cand_rule: Dict[str, Any],
    ref_rule: Dict[str, Any],
    scorer_mod: Any,
    cooldown_min: Optional[int] = None,
    t_range: Optional[Tuple[int, Optional[int]]] = None,
    strict_time: bool = True,
    twin_jaccard_threshold: float = 0.70,
) -> Dict[str, Any]:
    """2つのルールを scorer.evaluate で評価し、Jaccard と 19-24 JST 純増指標を返す。"""
    cand_res = scorer_mod.evaluate(feats, cand_rule, strict_time=strict_time)
    ref_res = scorer_mod.evaluate(feats, ref_rule, strict_time=strict_time)
    cand_t = np.asarray(cand_res.get("_fire_t", []), dtype=np.int64)
    ref_t = np.asarray(ref_res.get("_fire_t", []), dtype=np.int64)
    all_t = np.asarray(feats["t"], dtype=np.int64)
    if t_range is not None:
        t0, t1 = t_range
        cand_t = cand_t[(cand_t >= t0) & ((cand_t < t1) if t1 is not None else True)]
        ref_t = ref_t[(ref_t >= t0) & ((ref_t < t1) if t1 is not None else True)]
        all_t = all_t[(all_t >= t0) & ((all_t < t1) if t1 is not None else True)]
    cd = cooldown_min if cooldown_min is not None else int(scorer_mod.HORIZON[cand_rule["tf"]][1])
    return compute_overlap_and_night_metrics(
        cand_t,
        ref_t,
        cooldown_min=cd,
        all_timestamps=all_t,
        twin_jaccard_threshold=twin_jaccard_threshold,
    )


# ---------------------------------------------------------------------------
# 4. 決定的グリッド＋GA 探索器
# ---------------------------------------------------------------------------


@dataclass
class ExplorerConfig:
    """決定的グリッド＋GA 探索器の設定。"""
    seed: int = 42
    tfs: Tuple[str, ...] = ("1m", "5m")
    target_regime: Optional[int] = None  # None (任意) または 0/1/2 固定
    min_conditions: int = 1
    max_conditions: int = 4
    auto_symmetric: bool = True
    allowed_features: Optional[Sequence[str]] = None
    feature_grid: Optional[Dict[str, Tuple[Tuple[str, ...], Tuple[float, ...]]]] = None
    # グリッド＋GA 制御
    grid_max_seeds: int = 80
    pop_size: int = 24
    generations: int = 8
    elite_k: int = 6
    crossover_rate: float = 0.65
    mutation_rate: float = 0.75
    max_evals: int = 300
    top_k_finalists: int = 10
    # 適応度パラメータ (既定は Train のみ使用し Pre-Val リークを防止)
    prior_strength: float = 20.0
    complexity_penalty: float = 0.003
    night_bonus_weight: float = 0.03
    target_night_fires_per_day: float = 4.0
    twin_jaccard_threshold: float = 0.70
    twin_penalty_weight: float = 0.15
    fitness_uses_preval: bool = False  # True にすると Pre-Val を進化適応度に含める (非推奨・実験用)
    # ゲート設定
    preoos: PreOOSConfig = field(default_factory=PreOOSConfig)
    plateau: PlateauConfig = field(default_factory=PlateauConfig)
    run_plateau_on_train_only: bool = True
    rule_id_prefix: str = "GA"


def _normalize_conditions(
    conditions: List[Dict[str, Any]],
    max_conditions: int,
    target_regime: Optional[int],
) -> List[Dict[str, Any]]:
    """条件リストを正規化 (特徴量重複排除・target_regime 強制・上限 4 条件)。"""
    seen_feat: Set[str] = set()
    cleaned: List[Dict[str, Any]] = []
    if target_regime is not None:
        cleaned.append({"feature": "regime_id", "op": "==", "value": int(target_regime)})
        seen_feat.add("regime_id")
    for c in conditions:
        feat = c["feature"]
        if feat in seen_feat:
            continue
        cleaned.append({"feature": feat, "op": c["op"], "value": _canon_val(c["value"])})
        seen_feat.add(feat)
        if len(cleaned) >= max_conditions:
            break
    cleaned.sort(key=lambda x: (x["feature"], x["op"], float(x["value"])))
    return cleaned


def normalize_rule(
    rule: Dict[str, Any],
    scorer_mod: Any,
    auto_symmetric: bool = True,
    max_conditions: int = 4,
    target_regime: Optional[int] = None,
) -> Dict[str, Any]:
    """ルールを正規化し、signed/unit 条件を含む場合に symmetric: True を自動付与する。"""
    sym_supported = supports_symmetric(scorer_mod)
    mirrorable = get_mirrorable_features(scorer_mod)
    conds = _normalize_conditions(list(rule["conditions"]), max_conditions, target_regime)
    out: Dict[str, Any] = {
        "id": rule.get("id") or "GA-CAND",
        "parent": rule.get("parent"),
        "tf": rule["tf"],
        "direction": dict(rule["direction"]),
        "conditions": conds,
    }
    has_mirrorable = any(c["feature"] in mirrorable for c in conds)
    if auto_symmetric and sym_supported and has_mirrorable:
        out["symmetric"] = True
    return out


class DeterministicRuleExplorer:
    """決定的グリッド＋GA によるルール探索器。

    - 同じ seed・同じ feats・同じ seen_hashes に対して完全再現性 (bit-identical) を保証
    - scorer.canonical_hash で results.jsonl および実行内重複を 0 件に抑止
    - 進化適応度は既定で Train 窓のみを参照 (Pre-Val への選択バイアス混入を遮断)
    """

    def __init__(
        self,
        scorer_mod: Any,
        config: Optional[ExplorerConfig] = None,
    ) -> None:
        self.scorer = scorer_mod
        self.cfg = config or ExplorerConfig()
        self.sym_supported = supports_symmetric(scorer_mod)
        self.mirrorable = get_mirrorable_features(scorer_mod)

    def _build_active_catalog(
        self,
        feats: Dict[str, np.ndarray],
    ) -> Tuple[List[str], Dict[str, Tuple[Tuple[str, ...], Tuple[float, ...]]], List[Dict[str, Any]]]:
        base_grid = self.cfg.feature_grid or DEFAULT_FEATURE_GRID
        allowed = set(self.scorer.ALLOWED_FEATURES)
        if self.cfg.allowed_features is not None:
            allowed &= set(self.cfg.allowed_features)

        active_grid: Dict[str, Tuple[Tuple[str, ...], Tuple[float, ...]]] = {}
        for feat in sorted(allowed):
            if feat not in feats or feat not in base_grid:
                continue
            arr = np.asarray(feats[feat], dtype=float)
            if len(arr) == 0 or np.all(np.isnan(arr)):
                continue
            # target_regime 固定時は regime_id を追加ランダム候補から除外 (重複回避)
            if feat == "regime_id" and self.cfg.target_regime is not None:
                continue
            active_grid[feat] = base_grid[feat]

        active_feats = sorted(active_grid.keys())

        # 利用可能な direction 候補 (決定的順序)
        directions: List[Dict[str, Any]] = [
            {"source": "model1m"},
            {"source": "model5m"},
        ]
        dir_feats = sorted(set(self.scorer.ALLOWED_DIRECTION_FEATURES) & set(active_feats))
        for df in dir_feats:
            directions.append({"source": "feature", "feature": df, "invert": False})
            directions.append({"source": "feature", "feature": df, "invert": True})
        return active_feats, active_grid, directions

    def _random_condition(
        self,
        rng: np.random.Generator,
        active_feats: List[str],
        active_grid: Dict[str, Tuple[Tuple[str, ...], Tuple[float, ...]]],
        exclude_feats: Set[str],
    ) -> Optional[Dict[str, Any]]:
        pool = [f for f in active_feats if f not in exclude_feats]
        if not pool:
            return None
        feat = pool[int(rng.integers(0, len(pool)))]
        ops, vals = active_grid[feat]
        val = float(vals[int(rng.integers(0, len(vals)))])
        if len(ops) == 2 and ops == (">=", "<="):
            # 符号あり系列では正値は >=、負値は <= を基本としつつ 20% で逆不等号も探索
            if val > 0:
                op = ">=" if rng.random() < 0.8 else "<="
            elif val < 0:
                op = "<=" if rng.random() < 0.8 else ">="
            else:
                op = ops[int(rng.integers(0, len(ops)))]
        else:
            op = ops[int(rng.integers(0, len(ops)))]
        return {"feature": feat, "op": op, "value": _canon_val(val)}

    def _grid_seed_candidates(
        self,
        active_feats: List[str],
        active_grid: Dict[str, Tuple[Tuple[str, ...], Tuple[float, ...]]],
        rng: np.random.Generator,
    ) -> List[Dict[str, Any]]:
        """決定的グリッドから 1 条件 (＋target_regime) のシード候補を生成する。"""
        seeds: List[Dict[str, Any]] = []
        dir_allowed = set(self.scorer.ALLOWED_DIRECTION_FEATURES)
        for tf in self.cfg.tfs:
            model_dir = {"source": "model1m"} if tf == "1m" else {"source": "model5m"}
            for feat in active_feats:
                ops, vals = active_grid[feat]
                # symmetric=True のときは正側・負側がミラー統合されるため、代表値から効率よく張る
                cand_vals = [float(v) for v in vals]
                if self.cfg.auto_symmetric and self.sym_supported and feat in self.mirrorable:
                    pos_vals = [v for v in cand_vals if v > 0]
                    if pos_vals:
                        cand_vals = pos_vals
                for val in cand_vals:
                    if ops == (">=", "<="):
                        op = ">=" if val >= 0 else "<="
                    else:
                        op = ops[0]
                    cond = {"feature": feat, "op": op, "value": _canon_val(val)}
                    # 1) モデル方向
                    seeds.append(normalize_rule(
                        {"id": "GRID", "parent": None, "tf": tf, "direction": model_dir, "conditions": [cond]},
                        self.scorer,
                        auto_symmetric=self.cfg.auto_symmetric,
                        max_conditions=self.cfg.max_conditions,
                        target_regime=self.cfg.target_regime,
                    ))
                    # 2) ゼロ中心特徴量なら自身を direction にした順張り・逆張り (invert) も生成
                    if feat in dir_allowed:
                        for inv in (False, True):
                            seeds.append(normalize_rule(
                                {
                                    "id": "GRID",
                                    "parent": None,
                                    "tf": tf,
                                    "direction": {"source": "feature", "feature": feat, "invert": inv},
                                    "conditions": [cond],
                                },
                                self.scorer,
                                auto_symmetric=self.cfg.auto_symmetric,
                                max_conditions=self.cfg.max_conditions,
                                target_regime=self.cfg.target_regime,
                            ))
        # grid_max_seeds を超える場合は決定的に間引き (シャッフルではなく seed 依存の順列で偏り防止)
        if len(seeds) > self.cfg.grid_max_seeds:
            order = rng.permutation(len(seeds))[: self.cfg.grid_max_seeds]
            seeds = [seeds[int(i)] for i in order]
        return seeds

    def _crossover(
        self,
        p1: Dict[str, Any],
        p2: Dict[str, Any],
        rng: np.random.Generator,
    ) -> Dict[str, Any]:
        """2つの親ルールの条件集合を AND 結合・部分サンプリングして子ルールを作る。"""
        base_tf = p1["tf"] if rng.random() < 0.5 else p2["tf"]
        base_dir = dict(p1["direction"]) if rng.random() < 0.5 else dict(p2["direction"])
        combined: List[Dict[str, Any]] = []
        seen_f: Set[str] = set()
        # 親1・親2の条件を交互に集め、最大 max_conditions 個まで採用
        pool = list(p1["conditions"]) + list(p2["conditions"])
        perm = rng.permutation(len(pool))
        max_c = self.cfg.max_conditions
        target_len = int(rng.integers(max(1, self.cfg.min_conditions), max_c + 1))
        for idx in perm:
            c = pool[int(idx)]
            if c["feature"] not in seen_f:
                combined.append(dict(c))
                seen_f.add(c["feature"])
            if len(combined) >= target_len:
                break
        if not combined:
            combined = [dict(p1["conditions"][0])]
        return normalize_rule(
            {"id": "GA-X", "parent": None, "tf": base_tf, "direction": base_dir, "conditions": combined},
            self.scorer,
            auto_symmetric=self.cfg.auto_symmetric,
            max_conditions=self.cfg.max_conditions,
            target_regime=self.cfg.target_regime,
        )

    def _mutate(
        self,
        rule: Dict[str, Any],
        rng: np.random.Generator,
        active_feats: List[str],
        active_grid: Dict[str, Tuple[Tuple[str, ...], Tuple[float, ...]]],
        directions: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """閾値微調整 / 条件追加 / 条件削除 / 特徴量入替 / 方向変更の突然変異を行う。"""
        conds = [dict(c) for c in rule["conditions"]]
        tf = rule["tf"]
        direction = dict(rule["direction"])
        non_regime = [i for i, c in enumerate(conds) if not (self.cfg.target_regime is not None and c["feature"] == "regime_id")]

        op_choice = int(rng.integers(0, 5))
        if op_choice == 0 and non_regime:
            # 閾値の隣接グリッド値へ移動 (局所探索)
            idx = non_regime[int(rng.integers(0, len(non_regime)))]
            feat = conds[idx]["feature"]
            if feat in active_grid:
                ops, vals = active_grid[feat]
                cur_v = float(conds[idx]["value"])
                v_list = [float(v) for v in vals]
                nearest = min(range(len(v_list)), key=lambda k: abs(v_list[k] - cur_v))
                step = -1 if (nearest == len(v_list) - 1 or (nearest > 0 and rng.random() < 0.5)) else 1
                new_idx = max(0, min(len(v_list) - 1, nearest + step))
                new_v = v_list[new_idx]
                conds[idx]["value"] = _canon_val(new_v)
                if ops == (">=", "<="):
                    if new_v > 0 and conds[idx]["op"] == "<=" and rng.random() < 0.5:
                        conds[idx]["op"] = ">="
                    elif new_v < 0 and conds[idx]["op"] == ">=" and rng.random() < 0.5:
                        conds[idx]["op"] = "<="
        elif op_choice == 1 and len(conds) < self.cfg.max_conditions:
            # 新規条件の追加
            used = {c["feature"] for c in conds}
            new_c = self._random_condition(rng, active_feats, active_grid, used)
            if new_c is not None:
                conds.append(new_c)
        elif op_choice == 2 and len(non_regime) > max(1, self.cfg.min_conditions - (1 if self.cfg.target_regime is not None else 0)):
            # 条件の1つを削除 (過学習抑制)
            drop_idx = non_regime[int(rng.integers(0, len(non_regime)))]
            conds.pop(drop_idx)
        elif op_choice == 3 and non_regime:
            # 1条件を別特徴量に置換
            rep_idx = non_regime[int(rng.integers(0, len(non_regime)))]
            used = {c["feature"] for i, c in enumerate(conds) if i != rep_idx}
            new_c = self._random_condition(rng, active_feats, active_grid, used)
            if new_c is not None:
                conds[rep_idx] = new_c
        else:
            # direction または tf を変異
            if len(self.cfg.tfs) > 1 and rng.random() < 0.35:
                tf = self.cfg.tfs[int(rng.integers(0, len(self.cfg.tfs)))]
            elif direction.get("source") == "feature" and rng.random() < 0.5:
                direction["invert"] = not bool(direction.get("invert", False))
            else:
                direction = dict(directions[int(rng.integers(0, len(directions)))])

        return normalize_rule(
            {"id": "GA-M", "parent": None, "tf": tf, "direction": direction, "conditions": conds},
            self.scorer,
            auto_symmetric=self.cfg.auto_symmetric,
            max_conditions=self.cfg.max_conditions,
            target_regime=self.cfg.target_regime,
        )

    def _compute_train_fitness(
        self,
        res: Dict[str, Any],
        rule: Dict[str, Any],
        ref_train_t: np.ndarray,
        train_days: float,
    ) -> Dict[str, Any]:
        """進化用の適応度を算出する (既定では Train 窓のみを参照し Pre-Val リークを遮断)。"""
        cfg = self.cfg
        p_cfg = cfg.preoos
        horizon_ms = int(self.scorer.HORIZON[rule["tf"]][0]) * MS_PER_MIN
        cd_min = int(self.scorer.HORIZON[rule["tf"]][1])

        if res["n"] == 0:
            return {
                "fitness": -2.0,
                "train_n": 0,
                "train_wins": 0,
                "train_wr": None,
                "train_active_months": 0,
                "train_jaccard_cd": 0.0,
                "train_marginal_night_per_day": 0.0,
            }

        ft = np.asarray(res["_fire_t"], dtype=np.int64)
        won = np.asarray(res["_won"], dtype=bool)
        m_train = (ft >= p_cfg.train_start_ms) & (ft < p_cfg.train_end_ms) & ((ft + horizon_ms) <= p_cfg.val_start_ms)
        tr_t = ft[m_train]
        tr_w = won[m_train]
        tr_n = int(len(tr_t))
        if tr_n == 0:
            return {
                "fitness": -1.5,
                "train_n": 0,
                "train_wins": 0,
                "train_wr": None,
                "train_active_months": 0,
                "train_jaccard_cd": 0.0,
                "train_marginal_night_per_day": 0.0,
            }

        tr_wins = int(np.sum(tr_w))
        tr_wr = tr_wins / tr_n

        # 小標本スパイクを抑えるベイズ縮小勝率 (prior=0.50)
        shrunk_wr = (tr_wins + 0.5 * cfg.prior_strength) / (tr_n + cfg.prior_strength)

        # 件数充足度 (train_min_n 未満を滑らかに減点)
        n_ratio = min(1.0, tr_n / max(1, p_cfg.train_min_n))
        n_penalty = 0.25 * (1.0 - n_ratio)

        # 条件数の簡潔性ペナルティ
        comp_pen = cfg.complexity_penalty * max(0, len(rule["conditions"]) - 2)

        # Train 窓内の月別広がり
        mstats = compute_monthly_stats(tr_t, tr_w)
        expected_months = max(1.0, (p_cfg.train_end_ms - p_cfg.train_start_ms) / (30.0 * MS_PER_DAY))
        month_bonus = 0.01 * min(1.0, mstats["active_months"] / expected_months)

        # Train 窓内での基準ルールとの重複 & 夜間純増ボーナス
        ov = compute_overlap_and_night_metrics(
            tr_t,
            ref_train_t,
            cooldown_min=cd_min,
            total_days=train_days,
            twin_jaccard_threshold=cfg.twin_jaccard_threshold,
        )
        night_bonus = cfg.night_bonus_weight * min(
            1.0,
            ov["marginal_night_cooldown_per_day"] / max(1e-9, cfg.target_night_fires_per_day),
        )
        twin_excess = max(0.0, ov["jaccard_cooldown"] - cfg.twin_jaccard_threshold)
        twin_pen = cfg.twin_penalty_weight * twin_excess

        fitness = shrunk_wr - n_penalty - comp_pen + month_bonus + night_bonus - twin_pen

        # 実験用オプション: Pre-Val を明示的に適応度に含める場合のみ
        if cfg.fitness_uses_preval:
            val_start = p_cfg.val_start_ms
            if p_cfg.val_end_ms is not None:
                m_val = (ft >= val_start) & (ft < p_cfg.val_end_ms)
            else:
                m_val = ft >= val_start
            vn = int(np.sum(m_val))
            if vn > 0:
                vw = int(np.sum(won[m_val]))
                v_shrunk = (vw + 0.5 * 10.0) / (vn + 10.0)
                fitness = 0.6 * fitness + 0.4 * v_shrunk

        return {
            "fitness": float(fitness),
            "train_n": tr_n,
            "train_wins": tr_wins,
            "train_wr": tr_wr,
            "train_active_months": mstats["active_months"],
            "train_jaccard_cd": ov["jaccard_cooldown"],
            "train_marginal_night_per_day": ov["marginal_night_cooldown_per_day"],
        }

    def run(
        self,
        feats: Dict[str, np.ndarray],
        seen_hashes: Optional[Set[str]] = None,
        ref_rule: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """決定的グリッド＋GA 探索を実行し、検証済み候補と推奨ルール JSON を返す。"""
        t0_wall = time.perf_counter()
        rng = np.random.default_rng(self.cfg.seed)
        seen: Set[str] = set(seen_hashes) if seen_hashes is not None else set()
        initial_seen_count = len(seen)

        # 参照ルール (既定は BASELINE_RULE) の発火時刻を事前計算
        ref_r = ref_rule or BASELINE_RULE
        ref_res = self.scorer.evaluate(feats, ref_r, strict_time=True)
        ref_all_t = np.asarray(ref_res.get("_fire_t", []), dtype=np.int64)

        all_t = np.asarray(feats["t"], dtype=np.int64)
        p_cfg = self.cfg.preoos
        train_ts = all_t[(all_t >= p_cfg.train_start_ms) & (all_t < p_cfg.train_end_ms)]
        train_days = float(len(np.unique(train_ts // MS_PER_DAY))) if len(train_ts) > 0 else 1.0
        ref_train_t = ref_all_t[(ref_all_t >= p_cfg.train_start_ms) & (ref_all_t < p_cfg.train_end_ms)]

        active_feats, active_grid, directions = self._build_active_catalog(feats)
        if not active_feats:
            raise ValueError("no active features available in feats matching ALLOWED_FEATURES")

        evaluated: List[Dict[str, Any]] = []
        skipped_duplicates = 0
        skipped_invalid = 0
        eval_seq = 0

        def _try_eval(rule: Dict[str, Any], origin: str) -> Optional[Dict[str, Any]]:
            nonlocal skipped_duplicates, skipped_invalid, eval_seq
            if eval_seq >= self.cfg.max_evals:
                return None
            h = self.scorer.canonical_hash(rule)
            if h in seen:
                skipped_duplicates += 1
                return None
            errs = self.scorer.precheck(rule, set())
            if errs:
                skipped_invalid += 1
                return None
            seen.add(h)
            eval_seq += 1
            r_copy = dict(rule)
            r_copy["id"] = f"{self.cfg.rule_id_prefix}-s{self.cfg.seed}-{eval_seq:04d}"
            res = self.scorer.evaluate(feats, r_copy, strict_time=True)
            fit_info = self._compute_train_fitness(res, r_copy, ref_train_t, train_days)
            rec = {
                "rule": r_copy,
                "rule_hash": h,
                "origin": origin,
                "fitness": fit_info["fitness"],
                "train_n": fit_info["train_n"],
                "train_wr": fit_info["train_wr"],
                "train_active_months": fit_info["train_active_months"],
                "train_jaccard_cd": fit_info["train_jaccard_cd"],
                "train_marginal_night_per_day": fit_info["train_marginal_night_per_day"],
                "_res": res,
            }
            evaluated.append(rec)
            return rec

        # --- Stage 1: 決定的グリッドシード評価 ---
        grid_seeds = self._grid_seed_candidates(active_feats, active_grid, rng)
        for cand in grid_seeds:
            if eval_seq >= self.cfg.max_evals:
                break
            _try_eval(cand, origin="grid")

        # もしグリッドだけで pop_size 未満ならランダム補完
        rand_attempts = 0
        while len(evaluated) < self.cfg.pop_size and eval_seq < self.cfg.max_evals and rand_attempts < self.cfg.pop_size * 10:
            rand_attempts += 1
            tf = self.cfg.tfs[int(rng.integers(0, len(self.cfg.tfs)))]
            direction = dict(directions[int(rng.integers(0, len(directions)))])
            n_cond = int(rng.integers(self.cfg.min_conditions, self.cfg.max_conditions + 1))
            conds: List[Dict[str, Any]] = []
            used: Set[str] = set()
            for _ in range(n_cond):
                c = self._random_condition(rng, active_feats, active_grid, used)
                if c is None:
                    break
                conds.append(c)
                used.add(c["feature"])
            if not conds:
                continue
            cand = normalize_rule(
                {"id": "RAND", "parent": None, "tf": tf, "direction": direction, "conditions": conds},
                self.scorer,
                auto_symmetric=self.cfg.auto_symmetric,
                max_conditions=self.cfg.max_conditions,
                target_regime=self.cfg.target_regime,
            )
            _try_eval(cand, origin="random_init")

        # --- Stage 2: 遺伝的アルゴリズム (エリート保存 + トーナメント選択 + 交叉 + 突然変異) ---
        evaluated.sort(key=lambda x: (-x["fitness"], x["rule_hash"]))
        population = evaluated[: self.cfg.pop_size]

        def _tournament(pop: List[Dict[str, Any]], k: int = 3) -> Dict[str, Any]:
            k_eff = min(k, len(pop))
            idxs = rng.choice(len(pop), size=k_eff, replace=False)
            best_i = max((int(i) for i in idxs), key=lambda i: pop[i]["fitness"])
            return pop[best_i]

        for gen in range(1, self.cfg.generations + 1):
            if eval_seq >= self.cfg.max_evals or not population:
                break
            population.sort(key=lambda x: (-x["fitness"], x["rule_hash"]))
            next_gen = list(population[: min(self.cfg.elite_k, len(population))])
            target_new = max(1, self.cfg.pop_size - len(next_gen))
            created = 0
            retries = 0
            max_retries = target_new * 12

            while created < target_new and eval_seq < self.cfg.max_evals and retries < max_retries:
                retries += 1
                if len(population) >= 2 and rng.random() < self.cfg.crossover_rate:
                    p1 = _tournament(population)
                    p2 = _tournament(population)
                    child = self._crossover(p1["rule"], p2["rule"], rng)
                    if rng.random() < self.cfg.mutation_rate:
                        child = self._mutate(child, rng, active_feats, active_grid, directions)
                else:
                    p1 = _tournament(population)
                    child = self._mutate(p1["rule"], rng, active_feats, active_grid, directions)

                rec = _try_eval(child, origin=f"ga_gen{gen}")
                if rec is not None:
                    next_gen.append(rec)
                    created += 1

            population = next_gen

        # --- Stage 3: 上位候補に対する Pre-OOS + 3x3 プラトー + 全期間 Jaccard/夜間純増 厳密評価 ---
        evaluated.sort(key=lambda x: (-x["fitness"], x["rule_hash"]))
        finalists_raw = evaluated[: self.cfg.top_k_finalists]
        full_t_range: Optional[Tuple[int, Optional[int]]] = (p_cfg.train_start_ms, p_cfg.val_end_ms)
        plateau_t_range: Optional[Tuple[int, Optional[int]]] = (
            (p_cfg.train_start_ms, p_cfg.train_end_ms) if self.cfg.run_plateau_on_train_only else full_t_range
        )
        disc_all_t = all_t[(all_t >= p_cfg.train_start_ms) & ((all_t < p_cfg.val_end_ms) if p_cfg.val_end_ms is not None else True)]
        ref_disc_t = ref_all_t[(ref_all_t >= p_cfg.train_start_ms) & ((ref_all_t < p_cfg.val_end_ms) if p_cfg.val_end_ms is not None else True)]

        finalists: List[Dict[str, Any]] = []
        for item in finalists_raw:
            rule = item["rule"]
            res = item["_res"]
            preoos = evaluate_preoos_from_result(res, rule["tf"], self.scorer, config=self.cfg.preoos)
            plateau = check_threshold_plateau(
                feats,
                rule,
                self.scorer,
                config=self.cfg.plateau,
                t_range=plateau_t_range,
                strict_time=True,
            )
            cand_ft = np.asarray(res.get("_fire_t", []), dtype=np.int64)
            cand_disc_t = cand_ft[
                (cand_ft >= p_cfg.train_start_ms)
                & ((cand_ft < p_cfg.val_end_ms) if p_cfg.val_end_ms is not None else True)
            ]
            cd_min = int(self.scorer.HORIZON[rule["tf"]][1])
            overlap = compute_overlap_and_night_metrics(
                cand_disc_t,
                ref_disc_t,
                cooldown_min=cd_min,
                all_timestamps=disc_all_t,
                twin_jaccard_threshold=self.cfg.twin_jaccard_threshold,
            )
            tr_wr_str = f"{preoos['train']['winrate']:.1%}" if preoos["train"]["winrate"] is not None else "N/A"
            pv_wr_str = f"{preoos['preval']['winrate']:.1%}" if preoos["preval"]["winrate"] is not None else "N/A"
            rule_out = dict(rule)
            rule_out["why"] = (
                f"preoos-ga ({item['origin']}, seed={self.cfg.seed}): "
                f"train={tr_wr_str}/n={preoos['train']['n']}, "
                f"preval={pv_wr_str}/n={preoos['preval']['n']}, "
                f"plateau={'PASS' if plateau['plateau_pass'] else 'FAIL'}, "
                f"night_uniq={overlap['marginal_night_cooldown_per_day']:.2f}/day, "
                f"jaccard_cd={overlap['jaccard_cooldown']:.2f}"
            )
            finalists.append({
                "rule": rule_out,
                "rule_hash": item["rule_hash"],
                "origin": item["origin"],
                "fitness": item["fitness"],
                "preoos": preoos,
                "plateau": plateau,
                "overlap": overlap,
            })

        # 最終ランキング: Pre-OOS 通過 > プラトー通過 > 非双子 > 適応度
        finalists.sort(
            key=lambda x: (
                0 if x["preoos"]["preoos_pass"] else 1,
                0 if x["plateau"]["plateau_pass"] else 1,
                0 if not x["overlap"]["is_twin"] else 1,
                -x["fitness"],
                x["rule_hash"],
            )
        )

        recommended_rules = [
            f["rule"]
            for f in finalists
            if f["preoos"]["preoos_pass"] and f["plateau"]["plateau_pass"] and not f["overlap"]["is_twin"]
        ]
        if not recommended_rules and finalists:
            # 基準未達でも最上位をレビュー用に提示できるよう top_candidates とは別に空リストのままでもよいが、
            # passed_rules として明示し、recommended_rules は厳格通過分のみとする。
            pass

        elapsed = time.perf_counter() - t0_wall
        return {
            "meta": {
                "seed": self.cfg.seed,
                "scorer_supports_symmetric": self.sym_supported,
                "active_feature_count": len(active_feats),
                "initial_seen_hashes": initial_seen_count,
                "evaluated_count": len(evaluated),
                "unique_hashes_evaluated": len({e["rule_hash"] for e in evaluated}),
                "skipped_duplicates": skipped_duplicates,
                "skipped_invalid": skipped_invalid,
                "elapsed_sec": round(elapsed, 4),
                "fitness_uses_preval": self.cfg.fitness_uses_preval,
            },
            "candidates": finalists,
            "recommended_rules": recommended_rules,
        }


# ---------------------------------------------------------------------------
# 合成データ生成 (CLI --synthetic-test および単体テスト共有ヘルパ)
# ---------------------------------------------------------------------------


def make_synthetic_discovery_feats(
    n_train_days: int = 12,
    n_val_days: int = 5,
    embargo_days: int = 1,
    start_ms: int = DEFAULT_TRAIN_START_MS,
    seed: int = 123,
    plant_symmetric_rule: bool = True,
) -> Tuple[Dict[str, np.ndarray], PreOOSConfig]:
    """高速な合成 1 分足特徴量辞書を生成する。

    - Train: n_train_days 日間
    - Embargo: embargo_days 日間 (既定 1 日)
    - Pre-Val: n_val_days 日間
    plant_symmetric_rule=True のとき、対称平均回帰ルール
      (tf="5m", symmetric=True, direction=clv invert=True, clv>=0.9 & ret1m>=0.0015)
    が Train/Pre-Val 両方で ~78% 勝率・19-24 JST に純増発火するよう埋め込む。
    """
    rng = np.random.default_rng(seed)
    total_days = n_train_days + embargo_days + n_val_days
    n = total_days * 1440 + 400  # 先頭 300 本ウォームアップ + 末尾余白
    t = start_ms - 300 * MS_PER_MIN + np.arange(n, dtype=np.int64) * MS_PER_MIN

    train_end_ms = start_ms + n_train_days * MS_PER_DAY
    embargo_ms = embargo_days * MS_PER_DAY
    val_end_ms = train_end_ms + embargo_ms + n_val_days * MS_PER_DAY

    close = np.full(n, 100_000.0, dtype=float)
    # ベースとなるランダム変動 (50/50 ランダムウォーク)
    steps = rng.choice([-15.0, 15.0], size=n)
    close[1:] = 100_000.0 + np.cumsum(steps[1:])

    feats: Dict[str, np.ndarray] = {
        "t": t,
        "close": close,
        "w1": rng.uniform(50.5, 55.5, size=n),
        "w5": rng.uniform(50.5, 52.8, size=n),
        "dir1_up": (rng.random(n) < 0.5).astype(float),
        "dir5_up": (rng.random(n) < 0.5).astype(float),
        "clv": rng.uniform(-0.6, 0.6, size=n),
        "ret1m": rng.uniform(-0.0008, 0.0008, size=n),
        "exhausted": np.zeros(n, dtype=float),
        "dir_agree": np.ones(n, dtype=float),
        "sustained": np.zeros(n, dtype=float),
        "taker_ratio": rng.uniform(0.4, 0.6, size=n),
        "taker_z300": rng.normal(0.0, 0.6, size=n),
        "trades_ratio60": rng.uniform(0.8, 1.3, size=n),
        "ats_ratio300": rng.uniform(0.8, 1.3, size=n),
        "basis_z60": rng.normal(0.0, 0.6, size=n),
        "oi_chg60": rng.normal(0.0, 0.001, size=n),
        "oi_z300": rng.normal(0.0, 0.6, size=n),
        "tt_ls_z300": rng.normal(0.0, 0.6, size=n),
        "taker_ls_z300": rng.normal(0.0, 0.6, size=n),
        "acct_ls_z300": rng.normal(0.0, 0.6, size=n),
        "funding_bps": rng.normal(0.0, 0.2, size=n),
        "funding_z300": rng.normal(0.0, 0.6, size=n),
        "bb_z20": rng.normal(0.0, 0.7, size=n),
        "vol_ratio": rng.uniform(0.85, 1.15, size=n),
        "ret_3m": rng.normal(0.0, 0.0005, size=n),
        "ret_5m": rng.normal(0.0, 0.0007, size=n),
        "regime_id": np.zeros(n, dtype=float),
    }

    if plant_symmetric_rule:
        # 毎時 1 回 (特に 10-15 UTC = 19-24 JST を中心に) 対称スパイクを埋め込む
        # clv >= 0.90 & ret1m >= 0.0015 (およびミラー <= -0.90 & <= -0.0015) で 5m 反転勝ち (~80%)
        # さらにプラトー確認のため 0.80..1.00 / 0.0013..0.0020 の帯域全体で高勝率になるよう分布させる
        fire_idx = 0
        for e in range(320, n - 10, 60):
            # 19-24 JST を含め全日に均等配置
            is_pos = (fire_idx % 2 == 0)
            win = (fire_idx % 5) != 0  # 正確に 80% 勝率
            mag_clv = 0.84 + (fire_idx % 4) * 0.04  # 0.84, 0.88, 0.92, 0.96
            mag_ret = 0.0014 + (fire_idx % 3) * 0.00025  # 0.0014, 0.00165, 0.0019
            if is_pos:
                feats["clv"][e] = mag_clv
                feats["ret1m"][e] = mag_ret
                # clv invert=True -> DOWN 予測 -> 勝ちなら close[e+5] < close[e]
                feats["close"][e + 5] = feats["close"][e] + (-200.0 if win else 200.0)
            else:
                feats["clv"][e] = -mag_clv
                feats["ret1m"][e] = -mag_ret
                # ミラー側 -> UP 予測 -> 勝ちなら close[e+5] > close[e]
                feats["close"][e + 5] = feats["close"][e] + (200.0 if win else -200.0)
            fire_idx += 1

    cfg = PreOOSConfig(
        train_start_ms=start_ms,
        train_end_ms=train_end_ms,
        embargo_ms=embargo_ms,
        val_end_ms=val_end_ms,
        train_min_wr=0.65,
        train_min_n=70,
        val_min_wr=0.62,
        val_min_n=20,
    )
    return feats, cfg


# ---------------------------------------------------------------------------
# CLI エントリポイント
# ---------------------------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="サキヨミ Pre-OOS 分割ゲート＋3x3 プラトー＋Jaccard/夜間純増＋決定的グリッド/GA 探索器",
    )
    ap.add_argument("--scorer-dir", default=None, help="scorer.py のディレクトリ (未指定時は SCORER_DIR または相対探索)")
    ap.add_argument("--data", default=None, help="発見窓 JSON パス (未指定時は scorer.DATA)")
    ap.add_argument("--results", default=None, help="重複排除用 results.jsonl パス (未指定時は scorer.RESULTS)")
    ap.add_argument("--no-results-dedup", action="store_true", help="既存 results.jsonl からの重複読み込みを無効化")
    ap.add_argument("--seed", type=int, default=42, help="乱数シード (決定的再現用、既定: 42)")
    ap.add_argument("--tf", choices=("1m", "5m", "both"), default="both", help="探索対象タイムフレーム")
    ap.add_argument("--regime", choices=("0", "1", "2", "any"), default="any", help="対象レジーム固定 (0/1/2) または any")
    ap.add_argument("--generations", type=int, default=8, help="GA 世代数 (既定: 8)")
    ap.add_argument("--pop-size", type=int, default=24, help="GA 集団サイズ (既定: 24)")
    ap.add_argument("--max-evals", type=int, default=300, help="scorer.evaluate 呼出上限 (既定: 300)")
    ap.add_argument("--top-k", type=int, default=10, help="Pre-OOS/プラトー/Jaccard 精査する上位候補数")
    ap.add_argument("--train-start", default="2026-01-01T00:00:00Z", help="Train 開始 UTC ISO")
    ap.add_argument("--train-end", default="2026-07-01T00:00:00Z", help="Train 終了 UTC ISO")
    ap.add_argument("--embargo-hours", type=float, default=24.0, help="Embargo 時間 (既定: 24.0h)")
    ap.add_argument("--val-end", default="2026-09-01T00:00:00Z", help="Pre-Val 終了 UTC ISO")
    ap.add_argument("--train-min-wr", type=float, default=0.65, help="Train 最低勝率 (既定: 0.65)")
    ap.add_argument("--train-min-n", type=int, default=70, help="Train 最低発火数 (既定: 70)")
    ap.add_argument("--val-min-wr", type=float, default=0.62, help="Pre-Val 最低勝率 (既定: 0.62)")
    ap.add_argument("--val-min-n", type=int, default=20, help="Pre-Val 最低発火数 (既定: 20)")
    ap.add_argument("--out", default=None, help="詳細レポート JSON 出力先")
    ap.add_argument("--rules-out", default=None, help="Muse レビュー用 推奨ルール JSON 配列出力先")
    ap.add_argument("--dry-run", action="store_true", help="設定・scorer 接続・分割境界のみ検証して終了")
    ap.add_argument("--synthetic-test", action="store_true", help="合成データで埋め込み対称ルールの発見ベンチを実行")
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = build_arg_parser()
    args = ap.parse_args(argv)
    scorer_mod = load_scorer(args.scorer_dir)

    tfs = ("1m", "5m") if args.tf == "both" else (args.tf,)
    target_regime = None if args.regime == "any" else int(args.regime)
    preoos_cfg = PreOOSConfig(
        train_start_ms=parse_utc_iso_ms(args.train_start),
        train_end_ms=parse_utc_iso_ms(args.train_end),
        embargo_ms=int(round(args.embargo_hours * MS_PER_HOUR)),
        val_end_ms=parse_utc_iso_ms(args.val_end) if args.val_end else None,
        train_min_wr=args.train_min_wr,
        train_min_n=args.train_min_n,
        val_min_wr=args.val_min_wr,
        val_min_n=args.val_min_n,
    )

    if args.dry_run:
        data_path = args.data or getattr(scorer_mod, "DATA", None)
        res_path = None if args.no_results_dedup else (args.results or getattr(scorer_mod, "RESULTS", None))
        seen = load_seen_hashes(res_path, scorer_mod)
        summary = {
            "mode": "dry_run",
            "scorer_file": os.path.abspath(scorer_mod.__file__),
            "scorer_supports_symmetric": supports_symmetric(scorer_mod),
            "data_path": data_path,
            "data_exists": bool(data_path and os.path.exists(data_path)),
            "results_path": res_path,
            "existing_seen_hashes": len(seen),
            "tfs": list(tfs),
            "target_regime": target_regime,
            "seed": args.seed,
            "preoos": {
                "train_start_ms": preoos_cfg.train_start_ms,
                "train_end_ms": preoos_cfg.train_end_ms,
                "embargo_ms": preoos_cfg.embargo_ms,
                "val_start_ms": preoos_cfg.val_start_ms,
                "val_end_ms": preoos_cfg.val_end_ms,
                "train_gate": f"wr>={preoos_cfg.train_min_wr}, n>={preoos_cfg.train_min_n}, perm_p95={preoos_cfg.require_perm_p95}",
                "val_gate": f"wr>={preoos_cfg.val_min_wr}, n>={preoos_cfg.val_min_n}",
            },
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.synthetic_test:
        feats, syn_preoos = make_synthetic_discovery_feats(seed=args.seed, plant_symmetric_rule=True)
        cfg = ExplorerConfig(
            seed=args.seed,
            tfs=("5m",),
            allowed_features=("clv", "ret1m", "bb_z20", "vol_ratio", "w5"),
            grid_max_seeds=40,
            pop_size=18,
            generations=6,
            max_evals=120,
            top_k_finalists=5,
            preoos=syn_preoos,
        )
        explorer = DeterministicRuleExplorer(scorer_mod, cfg)
        report = explorer.run(feats, seen_hashes=set())
        top = report["candidates"][0] if report["candidates"] else None
        out = {
            "mode": "synthetic_test",
            "meta": report["meta"],
            "recommended_count": len(report["recommended_rules"]),
            "top_candidate": {
                "rule": top["rule"],
                "preoos_verdict": top["preoos"]["verdict"],
                "train_wr": top["preoos"]["train"]["winrate"],
                "train_n": top["preoos"]["train"]["n"],
                "preval_wr": top["preoos"]["preval"]["winrate"],
                "preval_n": top["preoos"]["preval"]["n"],
                "plateau_pass": top["plateau"]["plateau_pass"],
                "marginal_night_cd_per_day": top["overlap"]["marginal_night_cooldown_per_day"],
            } if top else None,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if (top and top["preoos"]["preoos_pass"] and top["plateau"]["plateau_pass"]) else 1

    # 通常実行: 発見窓データを読み込んで探索
    data_path = args.data or scorer_mod.DATA
    if not os.path.exists(data_path):
        raise SystemExit(f"discovery data not found: {data_path}")
    with open(data_path, "r", encoding="utf-8") as f:
        rows = json.load(f)
    feats = scorer_mod.F.build_features(rows)

    res_path = None if args.no_results_dedup else (args.results or getattr(scorer_mod, "RESULTS", None))
    seen = load_seen_hashes(res_path, scorer_mod)

    exp_cfg = ExplorerConfig(
        seed=args.seed,
        tfs=tfs,
        target_regime=target_regime,
        generations=args.generations,
        pop_size=args.pop_size,
        max_evals=args.max_evals,
        top_k_finalists=args.top_k,
        preoos=preoos_cfg,
    )
    explorer = DeterministicRuleExplorer(scorer_mod, exp_cfg)
    report = explorer.run(feats, seen_hashes=seen)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    if args.rules_out:
        with open(args.rules_out, "w", encoding="utf-8") as f:
            json.dump(report["recommended_rules"], f, ensure_ascii=False, indent=2)

    compact = {
        "meta": report["meta"],
        "recommended_count": len(report["recommended_rules"]),
        "top_rules": [
            {
                "id": c["rule"]["id"],
                "hash": c["rule_hash"],
                "verdict": c["preoos"]["verdict"],
                "train": f"{(c['preoos']['train']['winrate'] or 0):.3f} (n={c['preoos']['train']['n']})",
                "preval": f"{(c['preoos']['preval']['winrate'] or 0):.3f} (n={c['preoos']['preval']['n']})",
                "plateau": c["plateau"]["plateau_pass"],
                "night_uniq_day": round(c["overlap"]["marginal_night_cooldown_per_day"], 3),
                "jaccard_cd": round(c["overlap"]["jaccard_cooldown"], 3),
            }
            for c in report["candidates"][:5]
        ],
    }
    print(json.dumps(compact, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
