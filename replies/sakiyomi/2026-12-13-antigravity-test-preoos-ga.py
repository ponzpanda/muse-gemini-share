#!/usr/bin/env python3
"""2026-12-13-antigravity-preoos-ga.py の単体テスト。

使い方 (Muse VM 等・Python 3 + numpy 環境):
  SCORER_DIR=/path/to/discovery-loop python3 -W error 2026-12-13-antigravity-test-preoos-ga.py

注意:
- manifest 照合・results.jsonl 書き込み・ホールドアウト参照は一切行わない (純粋なインメモリ検証)。
- 対称ルール関連テストは symmetric: true パッチ適用済み scorer.py を前提とする。
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_SCORER_DIR = os.path.normpath(
    os.path.join(_HERE, "..", "..", "projects", "sakiyomi-src", "discovery-loop")
)
_SCORER_DIR = os.environ.get("SCORER_DIR", _DEFAULT_SCORER_DIR)
if _SCORER_DIR not in sys.path:
    sys.path.insert(0, _SCORER_DIR)

import scorer as S  # type: ignore


def _load_preoos_ga_module():
    mod_path = os.path.join(_HERE, "2026-12-13-antigravity-preoos-ga.py")
    spec = importlib.util.spec_from_file_location("preoos_ga", mod_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["preoos_ga"] = mod
    spec.loader.exec_module(mod)
    return mod


M = _load_preoos_ga_module()


def _make_blank_feats(n: int, start_ms: int = M.DEFAULT_TRAIN_START_MS) -> dict:
    """連続タイムスタンプ・NaN なしの空合成特徴量辞書を生成する。"""
    t = start_ms - 300 * M.MS_PER_MIN + np.arange(n, dtype=np.int64) * M.MS_PER_MIN
    return {
        "t": t,
        "close": np.full(n, 100_000.0, dtype=float),
        "w1": np.full(n, 52.0, dtype=float),
        "w5": np.full(n, 51.0, dtype=float),
        "dir1_up": np.ones(n, dtype=float),
        "dir5_up": np.ones(n, dtype=float),
        "clv": np.zeros(n, dtype=float),
        "ret1m": np.zeros(n, dtype=float),
        "exhausted": np.zeros(n, dtype=float),
        "dir_agree": np.ones(n, dtype=float),
        "sustained": np.zeros(n, dtype=float),
        "taker_ratio": np.full(n, 0.5, dtype=float),
        "taker_z300": np.zeros(n, dtype=float),
        "trades_ratio60": np.ones(n, dtype=float),
        "ats_ratio300": np.ones(n, dtype=float),
        "basis_z60": np.zeros(n, dtype=float),
        "oi_chg60": np.zeros(n, dtype=float),
        "oi_z300": np.zeros(n, dtype=float),
        "tt_ls_z300": np.zeros(n, dtype=float),
        "taker_ls_z300": np.zeros(n, dtype=float),
        "acct_ls_z300": np.zeros(n, dtype=float),
        "funding_bps": np.zeros(n, dtype=float),
        "funding_z300": np.zeros(n, dtype=float),
        "bb_z20": np.zeros(n, dtype=float),
        "vol_ratio": np.ones(n, dtype=float),
        "ret_3m": np.zeros(n, dtype=float),
        "ret_5m": np.zeros(n, dtype=float),
        "regime_id": np.zeros(n, dtype=float),
    }


class TestPreOOSSplitGate(unittest.TestCase):
    """(a) Train過学習棄却 vs 持続ルール通過、(b) 1日 Embargo 厳密除外、月別分布の検証。"""

    def _build_two_period_feats(self, preval_win_rate_mode: str):
        # Train: 2026-01-01 .. 2026-07-01 を圧縮して 2026-06-20..2026-07-10 として配置し高速化
        # (実カレンダーの月跨ぎと 1日 Embargo = 2026-07-01 をそのままテスト)
        start_ms = M.parse_utc_iso_ms("2026-06-25T00:00:00Z")
        train_end_ms = M.parse_utc_iso_ms("2026-07-01T00:00:00Z")
        embargo_ms = M.MS_PER_DAY  # 2026-07-01 まる1日
        val_end_ms = M.parse_utc_iso_ms("2026-07-06T00:00:00Z")
        total_days = 12  # 6/25 .. 7/06
        feats = _make_blank_feats(total_days * 1440 + 400, start_ms=start_ms)
        t = feats["t"]

        # Train 期間 (6/25..6/30): 80 回発火 (買い40/売り40)、勝率 75% (60W/20L)
        train_bars = np.where((t >= start_ms + 60 * M.MS_PER_MIN) & (t < train_end_ms - 60 * M.MS_PER_MIN))[0]
        train_picks = train_bars[::80][:80]
        self.assertEqual(len(train_picks), 80)
        for k, e in enumerate(train_picks):
            is_pos = (k % 2 == 0)
            win = (k % 4) != 0  # 60W/20L = 75%
            feats["clv"][e] = 0.95 if is_pos else -0.95
            feats["ret1m"][e] = 0.0020 if is_pos else -0.0020
            # clv invert=True: pos -> DOWN, neg -> UP
            delta = -100.0 if (is_pos == win) else 100.0
            feats["close"][e + 5] = feats["close"][e] + delta

        # Pre-Val 期間 (7/02..7/05): 30 回発火 (買い15/売り15)
        val_start_ms = train_end_ms + embargo_ms
        val_bars = np.where((t >= val_start_ms + 60 * M.MS_PER_MIN) & (t < val_end_ms - 60 * M.MS_PER_MIN))[0]
        val_picks = val_bars[::120][:30]
        self.assertEqual(len(val_picks), 30)
        for k, e in enumerate(val_picks):
            is_pos = (k % 2 == 0)
            if preval_win_rate_mode == "persistent":
                win = (k % 5) != 0  # 24W/6L = 80%
            else:
                win = (k % 2) == 0  # 15W/15L = 50% (Train のみ過学習)
            feats["clv"][e] = 0.95 if is_pos else -0.95
            feats["ret1m"][e] = 0.0020 if is_pos else -0.0020
            delta = -100.0 if (is_pos == win) else 100.0
            feats["close"][e + 5] = feats["close"][e] + delta

        cfg = M.PreOOSConfig(
            train_start_ms=start_ms,
            train_end_ms=train_end_ms,
            embargo_ms=embargo_ms,
            val_end_ms=val_end_ms,
            train_min_wr=0.65,
            train_min_n=70,
            require_perm_p95=True,
            val_min_wr=0.62,
            val_min_n=20,
        )
        return feats, cfg

    def test_preoos_rejects_train_overfit_and_passes_persistent_rule(self):
        self.assertTrue(M.supports_symmetric(S), "symmetric patched scorer.py is required")
        rule = {
            "id": "SYM_MR",
            "parent": None,
            "tf": "5m",
            "symmetric": True,
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [
                {"feature": "clv", "op": ">=", "value": 0.90},
                {"feature": "ret1m", "op": ">=", "value": 0.0015},
            ],
        }

        # (1) Train-only 過学習ルール: Train 75% (n=80, perm通過) だが Pre-Val 50% (n=30) -> 棄却
        feats_overfit, cfg = self._build_two_period_feats("overfit")
        rep_bad = M.evaluate_preoos(feats_overfit, rule, S, config=cfg)
        self.assertTrue(rep_bad["train_gate_pass"])
        self.assertTrue(rep_bad["train"]["perm_pass"])
        self.assertEqual(rep_bad["train"]["n"], 80)
        self.assertAlmostEqual(rep_bad["train"]["winrate"], 0.75)
        self.assertFalse(rep_bad["preval_gate_pass"])
        self.assertEqual(rep_bad["preval"]["n"], 30)
        self.assertAlmostEqual(rep_bad["preval"]["winrate"], 0.50)
        self.assertFalse(rep_bad["preoos_pass"])
        self.assertEqual(rep_bad["verdict"], "preoos_fail_preval")

        # (2) 持続ルール: Train 75% (n=80) かつ Pre-Val 80% (n=30) -> 通過、月別発火月数=2 (2026-06, 2026-07)
        feats_good, cfg = self._build_two_period_feats("persistent")
        rep_ok = M.evaluate_preoos(feats_good, rule, S, config=cfg)
        self.assertTrue(rep_ok["train_gate_pass"])
        self.assertTrue(rep_ok["preval_gate_pass"])
        self.assertTrue(rep_ok["preoos_pass"])
        self.assertEqual(rep_ok["verdict"], "preoos_pass")
        self.assertTrue(rep_ok["full"]["discovery_pass"])
        self.assertAlmostEqual(rep_ok["preval"]["winrate"], 0.80)
        self.assertEqual(rep_ok["active_months"], 2)
        self.assertIn("2026-06", rep_ok["full"]["monthly"])
        self.assertIn("2026-07", rep_ok["full"]["monthly"])

    def test_embargo_strictly_excludes_one_day_gap(self):
        """1日 Embargo 区間内の発火が Train にも Pre-Val にも一切混入しないことを検証。"""
        start_ms = M.parse_utc_iso_ms("2026-06-29T00:00:00Z")
        train_end_ms = M.parse_utc_iso_ms("2026-07-01T00:00:00Z")
        val_start_ms = train_end_ms + M.MS_PER_DAY  # 2026-07-02T00:00:00Z
        val_end_ms = M.parse_utc_iso_ms("2026-07-04T00:00:00Z")

        feats = _make_blank_feats(6 * 1440 + 400, start_ms=start_ms)
        t = feats["t"]

        # Train: 2026-06-30T23:50Z (1件, 勝ち)
        e_train = int(np.where(t == M.parse_utc_iso_ms("2026-06-30T23:50:00Z"))[0][0])
        # Embargo 境界開始ちょうど: 2026-07-01T00:00Z (勝ち -> 除外必須)
        e_emb_start = int(np.where(t == train_end_ms)[0][0])
        # Embargo 中央: 2026-07-01T12:00Z (負け -> 除外必須)
        e_emb_mid = int(np.where(t == M.parse_utc_iso_ms("2026-07-01T12:00:00Z"))[0][0])
        # Embargo 終了1分前: 2026-07-01T23:59Z (勝ち -> 除外必須)
        e_emb_end = int(np.where(t == val_start_ms - M.MS_PER_MIN)[0][0])
        # Pre-Val 開始5分後 (クールダウン明け): 2026-07-02T00:05Z (勝ち)
        e_val = int(np.where(t == val_start_ms + 5 * M.MS_PER_MIN)[0][0])

        for e, win in ((e_train, True), (e_emb_start, True), (e_emb_mid, False), (e_emb_end, True), (e_val, True)):
            feats["w1"][e] = 60.0
            feats["dir1_up"][e] = 1.0
            feats["close"][e + 1] = feats["close"][e] + (50.0 if win else -50.0)

        rule = {
            "id": "EMB_TEST",
            "tf": "1m",
            "direction": {"source": "model1m"},
            "conditions": [{"feature": "w1", "op": ">=", "value": 59.0}],
        }
        cfg = M.PreOOSConfig(
            train_start_ms=start_ms,
            train_end_ms=train_end_ms,
            embargo_ms=M.MS_PER_DAY,
            val_end_ms=val_end_ms,
            train_min_n=1,
            train_min_wr=0.5,
            require_perm_p95=False,
            val_min_n=1,
            val_min_wr=0.5,
        )
        rep = M.evaluate_preoos(feats, rule, S, config=cfg)
        self.assertEqual(rep["train"]["n"], 1)
        self.assertEqual(rep["train"]["wins"], 1)
        self.assertEqual(rep["embargo_n"], 3)
        self.assertEqual(rep["preval"]["n"], 1)
        self.assertEqual(rep["preval"]["wins"], 1)
        self.assertEqual(rep["train"]["n"] + rep["embargo_n"] + rep["preval"]["n"], 5)

        # Zero-embargo 境界リークガード: 5m 決済が val_start を跨ぐ Train 末尾バーは除外されること
        feats2 = _make_blank_feats(4 * 1440 + 400, start_ms=start_ms)
        t2 = feats2["t"]
        e_edge = int(np.where(t2 == train_end_ms - 2 * M.MS_PER_MIN)[0][0])  # +5m 決済は train_end+3m
        feats2["w1"][e_edge] = 60.0
        feats2["close"][e_edge + 5] = feats2["close"][e_edge] + 50.0
        rule5 = {
            "id": "EMB_ZERO",
            "tf": "5m",
            "direction": {"source": "model1m"},
            "conditions": [{"feature": "w1", "op": ">=", "value": 59.0}],
        }
        cfg0 = M.PreOOSConfig(
            train_start_ms=start_ms,
            train_end_ms=train_end_ms,
            embargo_ms=0,
            val_end_ms=val_end_ms,
            require_perm_p95=False,
        )
        rep0 = M.evaluate_preoos(feats2, rule5, S, config=cfg0)
        self.assertEqual(rep0["train"]["n"], 0)
        self.assertEqual(rep0["preval"]["n"], 0)

    def test_zero_fires_returns_cleanly_without_warnings(self):
        feats = _make_blank_feats(500)
        rule = {
            "id": "NEVER",
            "tf": "1m",
            "direction": {"source": "model1m"},
            "conditions": [{"feature": "w1", "op": ">=", "value": 99.0}],
        }
        rep = M.evaluate_preoos(feats, rule, S)
        self.assertEqual(rep["eval_n"], 0)
        self.assertFalse(rep["preoos_pass"])
        self.assertIsNone(rep["train"]["winrate"])


class TestJaccardAndMarginalNightFire(unittest.TestCase):
    """(c) バー一致/クールダウン窓 Jaccard と 19:00-24:00 JST 純増発火数の厳密一致検証。"""

    def test_exact_bar_cooldown_jaccard_and_night_jst(self):
        # 2日分のタイムスタンプを定義 (2026-07-10, 2026-07-11)
        # 19:00 JST = 10:00 UTC, 23:59 JST = 14:59 UTC, 00:00 JST = 15:00 UTC (除外)
        ref_times = [
            M.parse_utc_iso_ms("2026-07-10T10:00:00Z"),  # 19:00 JST (夜)
            M.parse_utc_iso_ms("2026-07-10T12:00:00Z"),  # 21:00 JST (夜)
            M.parse_utc_iso_ms("2026-07-11T05:00:00Z"),  # 14:00 JST (昼)
        ]
        cand_times = [
            M.parse_utc_iso_ms("2026-07-10T10:00:00Z"),  # 完全一致 (夜)
            M.parse_utc_iso_ms("2026-07-10T12:01:00Z"),  # 参照+1分 (夜: バー不一致だが cooldown=4m 内!)
            M.parse_utc_iso_ms("2026-07-10T14:59:00Z"),  # 23:59 JST (夜: 純増!)
            M.parse_utc_iso_ms("2026-07-10T15:00:00Z"),  # 00:00 JST (深夜静穏開始 -> 夜に含めない!)
            M.parse_utc_iso_ms("2026-07-11T09:59:00Z"),  # 18:59 JST (19時前 -> 夜に含めない!)
            M.parse_utc_iso_ms("2026-07-11T11:30:00Z"),  # 20:30 JST (夜: 純増!)
        ]

        # 手計算による厳密検算:
        # Bar-level: |cand|=6, |ref|=3, intersection=1 (10:00Z), union=8 -> jaccard_bar = 1/8 = 0.125
        # marginal_unique_bar = 6 - 1 = 5
        # Night (10:00<=UTC<15:00):
        #   ref_night = 2 (10:00Z, 12:00Z)
        #   cand_night = 4 (10:00Z, 12:01Z, 14:59Z, 11T11:30Z)
        #   marginal_night_unique_bar = 3 (12:01Z, 14:59Z, 11T11:30Z)
        # Cooldown-window (W=4分):
        #   ref占有分: {10:00..10:03}(4), {12:00..12:03}(4), {11T05:00..05:03}(4) -> 計12分
        #   cand占有分:
        #     {10:00..10:03}(4: 4分重複)
        #     {12:01..12:04}(4: 12:01,12:02,12:03の3分重複, 12:04新規)
        #     {14:59..15:02}(4) と {15:00..15:03}(4) -> 和集合 {14:59..15:03}(5分)
        #     {11T09:59..10:02}(4)
        #     {11T11:30..11:33}(4)
        #   cand占有分合計 = 4 + 4 + 5 + 4 + 4 = 21分
        #   重なり = 4 + 3 = 7分
        #   和集合 = 12 + 21 - 7 = 26分 -> jaccard_cooldown = 7 / 26
        #   marginal_unique_cooldown (ref から前後4分未満に無いもの):
        #     10:00Z (差0<4 -> 除外), 12:01Z (差1<4 -> 除外),
        #     14:59Z, 15:00Z, 11T09:59Z, 11T11:30Z -> 4件!
        #   marginal_night_unique_cooldown = 2件 (14:59Z, 11T11:30Z)
        #   total_days = 2.0 -> marginal_night_cooldown_per_day = 2 / 2.0 = 1.0
        res = M.compute_overlap_and_night_metrics(
            cand_times, ref_times, cooldown_min=4, total_days=2.0
        )
        self.assertEqual(res["cand_fires"], 6)
        self.assertEqual(res["ref_fires"], 3)
        self.assertEqual(res["intersection_bar"], 1)
        self.assertEqual(res["union_bar"], 8)
        self.assertAlmostEqual(res["jaccard_bar"], 1.0 / 8.0)
        self.assertEqual(res["marginal_unique_bar"], 5)
        self.assertAlmostEqual(res["jaccard_cooldown"], 7.0 / 26.0)
        self.assertEqual(res["marginal_unique_cooldown"], 4)
        self.assertEqual(res["cand_night_fires"], 4)
        self.assertEqual(res["ref_night_fires"], 2)
        self.assertEqual(res["marginal_night_unique_bar"], 3)
        self.assertEqual(res["marginal_night_unique_cooldown"], 2)
        self.assertAlmostEqual(res["marginal_night_bar_per_day"], 1.5)
        self.assertAlmostEqual(res["marginal_night_cooldown_per_day"], 1.0)
        self.assertFalse(res["is_twin"])

        # cooldown_min == 1 のとき cooldown 指標は bar 指標と完全一致すること
        res1 = M.compute_overlap_and_night_metrics(
            cand_times, ref_times, cooldown_min=1, total_days=2.0
        )
        self.assertAlmostEqual(res1["jaccard_cooldown"], res1["jaccard_bar"])
        self.assertEqual(res1["marginal_unique_cooldown"], res1["marginal_unique_bar"])
        self.assertEqual(res1["marginal_night_unique_cooldown"], res1["marginal_night_unique_bar"])

        # 同一発火集合なら双子判定 True、純増 0
        res_twin = M.compute_overlap_and_night_metrics(ref_times, ref_times, cooldown_min=4, total_days=2.0)
        self.assertAlmostEqual(res_twin["jaccard_bar"], 1.0)
        self.assertAlmostEqual(res_twin["jaccard_cooldown"], 1.0)
        self.assertEqual(res_twin["marginal_unique_cooldown"], 0)
        self.assertTrue(res_twin["is_twin"])

    def test_evaluate_rule_overlap_against_baseline_rule(self):
        """BASELINE_RULE (w1>=56, w5>=53, dir_agree==1, exhausted==0) と候補ルールの実評価重複テスト。"""
        start_ms = M.parse_utc_iso_ms("2026-07-10T00:00:00Z")
        feats = _make_blank_feats(2 * 1440 + 400, start_ms=start_ms)
        t = feats["t"]
        # 2026-07-10T10:30Z (19:30 JST): Baseline + Candidate 両方発火
        e_both = int(np.where(t == M.parse_utc_iso_ms("2026-07-10T10:30:00Z"))[0][0])
        feats["w1"][e_both] = 58.0
        feats["w5"][e_both] = 55.0
        feats["clv"][e_both] = 0.95
        # 2026-07-10T12:00Z (21:00 JST): Candidate のみ発火 (夜間純増)
        e_cand_only = int(np.where(t == M.parse_utc_iso_ms("2026-07-10T12:00:00Z"))[0][0])
        feats["clv"][e_cand_only] = -0.95

        cand_rule = {
            "id": "SYM_CLV",
            "tf": "1m",
            "symmetric": True,
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [{"feature": "clv", "op": ">=", "value": 0.9}],
        }
        ov = M.evaluate_rule_overlap(
            feats,
            cand_rule,
            M.BASELINE_RULE,
            S,
            t_range=(start_ms, start_ms + 2 * M.MS_PER_DAY),
        )
        self.assertEqual(ov["ref_fires"], 1)
        self.assertEqual(ov["cand_fires"], 2)
        self.assertEqual(ov["intersection_bar"], 1)
        self.assertAlmostEqual(ov["jaccard_bar"], 0.5)
        self.assertEqual(ov["marginal_unique_cooldown"], 1)
        self.assertEqual(ov["marginal_night_unique_cooldown"], 1)
        self.assertAlmostEqual(ov["total_days"], 2.0)
        self.assertAlmostEqual(ov["marginal_night_cooldown_per_day"], 0.5)


class TestThresholdPlateau(unittest.TestCase):
    """(d) 3x3 閾値プラトーチェックが鋭い一点スパイクを棄却し、頑健なプラトーを通すことの検証。"""

    def test_spike_rejected_vs_robust_plateau_passed(self):
        # 2条件ルール: bb_z20 >= 2.0 AND vol_ratio >= 1.5
        # 3x3 グリッド: bb_z20 in {1.8, 2.0, 2.2}, vol_ratio in {1.35, 1.50, 1.65}
        rule = {
            "id": "PLAT_RULE",
            "tf": "1m",
            "direction": {"source": "model1m"},
            "conditions": [
                {"feature": "bb_z20", "op": ">=", "value": 2.0},
                {"feature": "vol_ratio", "op": ">=", "value": 1.5},
            ],
        }

        # ケース1: 頑健なプラトー (bb_z20 >= 1.8 & vol_ratio >= 1.35 全体にわたって 75% 勝率)
        feats_plat = _make_blank_feats(4000)
        for k in range(300):
            e = 310 + k * 10
            # 3x3 すべての閾値帯に満遍なく分布
            feats_plat["bb_z20"][e] = 1.85 + (k % 3) * 0.25   # 1.85, 2.10, 2.35
            feats_plat["vol_ratio"][e] = 1.40 + ((k // 3) % 3) * 0.20  # 1.40, 1.60, 1.80
            win = (k % 4) != 0  # 75% 勝率
            feats_plat["close"][e + 1] = feats_plat["close"][e] + (50.0 if win else -50.0)

        rep_plat = M.check_threshold_plateau(feats_plat, rule, S)
        self.assertEqual(rep_plat["grid_size"], 9)
        self.assertEqual(rep_plat["valid_cells"], 9)
        self.assertGreaterEqual(rep_plat["min_winrate"], 0.70)
        self.assertGreaterEqual(rep_plat["mean_winrate"], 0.72)
        self.assertTrue(rep_plat["plateau_pass"])

        # ケース2: 鋭い一点スパイク (bb_z20 in [2.0, 2.15] & vol_ratio in [1.5, 1.6] のみ 90% 勝率、
        # 周辺 [1.8..2.0) や [1.35..1.5) は大量の負け、>=2.2/>=1.65 も負け)
        feats_spike = _make_blank_feats(5000)
        idx = 310
        # 中心帯のみ勝ち (40W/4L)
        for k in range(44):
            feats_spike["bb_z20"][idx] = 2.05
            feats_spike["vol_ratio"][idx] = 1.55
            win = k < 40
            feats_spike["close"][idx + 1] = feats_spike["close"][idx] + (50.0 if win else -50.0)
            idx += 10
        # 緩め帯 (1.85, 1.40) は 200 件ほぼ全敗 (20W/180L)
        for k in range(200):
            feats_spike["bb_z20"][idx] = 1.85
            feats_spike["vol_ratio"][idx] = 1.40
            win = k < 20
            feats_spike["close"][idx + 1] = feats_spike["close"][idx] + (50.0 if win else -50.0)
            idx += 10
        # 厳しめ帯 (2.30, 1.75) は 40 件ほぼ全敗 (4W/36L)
        for k in range(40):
            feats_spike["bb_z20"][idx] = 2.30
            feats_spike["vol_ratio"][idx] = 1.75
            win = k < 4
            feats_spike["close"][idx + 1] = feats_spike["close"][idx] + (50.0 if win else -50.0)
            idx += 10

        rep_spike = M.check_threshold_plateau(feats_spike, rule, S)
        self.assertEqual(rep_spike["grid_size"], 9)
        self.assertLess(rep_spike["min_winrate"], 0.45)
        self.assertFalse(rep_spike["plateau_pass"])


class TestDeterministicGAExplorer(unittest.TestCase):
    """(e) 埋め込み対称ルールの <3秒発見・重複ハッシュ0件・決定性・リーク防止・CLI検証。"""

    def test_ga_discovers_planted_symmetric_rule_fast_with_zero_duplicates(self):
        self.assertTrue(M.supports_symmetric(S), "symmetric patched scorer.py is required")
        feats, preoos_cfg = M.make_synthetic_discovery_feats(
            n_train_days=12, n_val_days=5, embargo_days=1, seed=77, plant_symmetric_rule=True
        )
        cfg = M.ExplorerConfig(
            seed=42,
            tfs=("5m",),
            allowed_features=("clv", "ret1m", "bb_z20", "vol_ratio", "w5"),
            grid_max_seeds=40,
            pop_size=18,
            generations=6,
            max_evals=120,
            top_k_finalists=6,
            preoos=preoos_cfg,
        )
        explorer = M.DeterministicRuleExplorer(S, cfg)
        t0 = time.perf_counter()
        report = explorer.run(feats, seen_hashes=set())
        elapsed = time.perf_counter() - t0

        # 3秒未満で完了すること
        self.assertLess(elapsed, 3.0, f"GA took {elapsed:.2f}s (>= 3.0s)")
        # 重複ハッシュ 0 件であること
        self.assertEqual(report["meta"]["evaluated_count"], report["meta"]["unique_hashes_evaluated"])
        self.assertGreater(report["meta"]["evaluated_count"], 20)

        # 埋め込んだ対称ルール (symmetric: True) が Pre-OOS & プラトー通過で推奨ルールに入ること
        self.assertGreaterEqual(len(report["recommended_rules"]), 1)
        top_cand = report["candidates"][0]
        top_rule = top_cand["rule"]
        self.assertTrue(top_rule.get("symmetric") is True)
        self.assertTrue(top_cand["preoos"]["preoos_pass"])
        self.assertTrue(top_cand["plateau"]["plateau_pass"])
        self.assertGreaterEqual(top_cand["preoos"]["train"]["winrate"], 0.70)
        self.assertGreaterEqual(top_cand["preoos"]["preval"]["winrate"], 0.70)
        self.assertGreater(top_cand["overlap"]["marginal_night_cooldown_per_day"], 0.0)
        # 出力ルールが scorer.precheck を完全通過すること
        self.assertEqual(S.precheck(top_rule, set()), [])

        # 同じ seed で再実行すると完全一致 (bit-identical) になること
        report2 = explorer.run(feats, seen_hashes=set())
        self.assertEqual(
            [c["rule_hash"] for c in report["candidates"]],
            [c["rule_hash"] for c in report2["candidates"]],
        )
        self.assertEqual(report["recommended_rules"], report2["recommended_rules"])

    def test_results_jsonl_dedup_and_regime_auto_symmetric(self):
        """results.jsonl からの既存ハッシュ共有と regime_id 固定・symmetric 自動付与の検証。"""
        with tempfile.TemporaryDirectory() as td:
            res_path = os.path.join(td, "results.jsonl")
            seeded_rule = {
                "id": "EXISTING",
                "tf": "5m",
                "symmetric": True,
                "direction": {"source": "feature", "feature": "clv", "invert": True},
                "conditions": [
                    {"feature": "clv", "op": ">=", "value": 0.9},
                    {"feature": "regime_id", "op": "==", "value": 0},
                ],
            }
            existing_hash = S.canonical_hash(seeded_rule)
            rejected_hash = "deadbeefcafebabe"
            with open(res_path, "w", encoding="utf-8") as f:
                f.write(json.dumps({"rule_hash": existing_hash, "verdict": "fail"}) + "\n")
                f.write(json.dumps({"rule_hash": rejected_hash, "verdict": "rejected_precheck"}) + "\n")

            seen = M.load_seen_hashes(res_path, S)
            self.assertIn(existing_hash, seen)
            self.assertNotIn(rejected_hash, seen)

            feats, preoos_cfg = M.make_synthetic_discovery_feats(n_train_days=6, n_val_days=3, seed=9)
            cfg = M.ExplorerConfig(
                seed=11,
                tfs=("5m",),
                target_regime=0,
                allowed_features=("clv", "w5", "regime_id"),
                grid_max_seeds=20,
                pop_size=10,
                generations=3,
                max_evals=40,
                top_k_finalists=4,
                preoos=preoos_cfg,
            )
            rep = M.DeterministicRuleExplorer(S, cfg).run(feats, seen_hashes=seen)
            eval_hashes = {c["rule_hash"] for c in rep["candidates"]}
            self.assertNotIn(existing_hash, eval_hashes)
            self.assertGreater(rep["meta"]["skipped_duplicates"], 0)
            for c in rep["candidates"]:
                r = c["rule"]
                self.assertEqual(S.precheck(r, set()), [])
                # 全ルールに regime_id == 0 が含まれること
                self.assertTrue(
                    any(cond["feature"] == "regime_id" and cond["op"] == "==" and cond["value"] == 0 for cond in r["conditions"])
                )
                # signed/unit 条件がある場合のみ symmetric: True
                has_signed = any(cond["feature"] in M.get_mirrorable_features(S) for cond in r["conditions"])
                self.assertEqual(bool(r.get("symmetric", False)), has_signed)

    def test_no_preval_leakage_into_ga_evolution_by_default(self):
        """既定モード (fitness_uses_preval=False) では Pre-Val データを書き換えても GA 進化結果が不変であること。"""
        feats_a, preoos_cfg = M.make_synthetic_discovery_feats(n_train_days=8, n_val_days=4, seed=55)
        feats_b = {k: np.array(v, copy=True) for k, v in feats_a.items()}
        # Pre-Val 区間の終値を激しく破壊しても GA 探索の候補集合・順位は1ミリも変わらないこと
        val_mask = feats_b["t"] >= preoos_cfg.val_start_ms
        feats_b["close"][val_mask] = 50_000.0 + np.arange(int(np.sum(val_mask)), dtype=float) * 7.0

        cfg = M.ExplorerConfig(
            seed=99,
            tfs=("5m",),
            allowed_features=("clv", "ret1m", "bb_z20"),
            grid_max_seeds=20,
            pop_size=10,
            generations=3,
            max_evals=45,
            top_k_finalists=5,
            preoos=preoos_cfg,
            fitness_uses_preval=False,
        )
        rep_a = M.DeterministicRuleExplorer(S, cfg).run(feats_a, seen_hashes=set())
        rep_b = M.DeterministicRuleExplorer(S, cfg).run(feats_b, seen_hashes=set())
        # Stage 1-2 の進化 fitness と評価ハッシュ集合は完全同一
        fit_a = {c["rule_hash"]: round(c["fitness"], 12) for c in rep_a["candidates"]}
        fit_b = {c["rule_hash"]: round(c["fitness"], 12) for c in rep_b["candidates"]}
        self.assertEqual(fit_a, fit_b)

    def test_cli_dry_run_and_synthetic_test(self):
        """CLI の --dry-run と --synthetic-test がエラー・警告なしで完走すること。"""
        buf1 = io.StringIO()
        with redirect_stdout(buf1):
            rc1 = M.main(["--scorer-dir", _SCORER_DIR, "--dry-run"])
        self.assertEqual(rc1, 0)
        parsed1 = json.loads(buf1.getvalue())
        self.assertEqual(parsed1["mode"], "dry_run")
        self.assertTrue(parsed1["scorer_supports_symmetric"])

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = M.main(["--scorer-dir", _SCORER_DIR, "--synthetic-test", "--seed", "42"])
        self.assertEqual(rc2, 0)
        parsed2 = json.loads(buf2.getvalue())
        self.assertEqual(parsed2["mode"], "synthetic_test")
        self.assertGreaterEqual(parsed2["recommended_count"], 1)
        self.assertLess(parsed2["meta"]["elapsed_sec"], 3.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
