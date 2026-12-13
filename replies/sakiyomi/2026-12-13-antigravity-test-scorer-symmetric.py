#!/usr/bin/env python3
"""scorer.py 対称ルール評価 (symmetric: true) の単体テスト。

使い方 (Muse VM 等・Python 3 + numpy 環境):
  SCORER_DIR=/path/to/discovery-loop python3 2026-12-13-antigravity-test-scorer-symmetric.py
  または
  SCORER_DIR=/path/to/discovery-loop python3 -m unittest 2026-12-13-antigravity-test-scorer-symmetric.py

注意:
- manifest 照合・results.jsonl 書き込みは一切行わない (純粋なインメモリ検証)。
- SCORER_DIR 未指定時は、このファイルから相対の ../../projects/sakiyomi-src/discovery-loop を参照する。
"""
import os
import sys
import unittest
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_SCORER_DIR = os.path.normpath(
    os.path.join(_HERE, "..", "..", "projects", "sakiyomi-src", "discovery-loop")
)
_SCORER_DIR = os.environ.get("SCORER_DIR", _DEFAULT_SCORER_DIR)
if _SCORER_DIR not in sys.path:
    sys.path.insert(0, _SCORER_DIR)

import scorer as S


def _make_base_feats(n=1200, start_ms=1767225600000):
    """合成1分足特徴量辞書を生成する (e=0..n-1 すべて連続時刻・NaNなし)。"""
    t = start_ms + np.arange(n, dtype=np.int64) * 60000
    return {
        "t": t,
        "close": np.full(n, 100000.0, dtype=float),
        "w1": np.full(n, 55.0, dtype=float),
        "w5": np.full(n, 53.0, dtype=float),
        "dir1_up": np.zeros(n, dtype=float),
        "dir5_up": np.zeros(n, dtype=float),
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
        "regime_id": np.ones(n, dtype=float),
    }


class TestSymmetricScorer(unittest.TestCase):

    def test_feature_partition_covers_allowed_features(self):
        union = (
            S.SYMMETRIC_SIGN_FEATURES
            | S.SYMMETRIC_UNIT_FEATURES
            | S.SYMMETRIC_INVARIANT_FEATURES
        )
        self.assertEqual(union, S.ALLOWED_FEATURES)
        self.assertFalse(S.SYMMETRIC_SIGN_FEATURES & S.SYMMETRIC_UNIT_FEATURES)
        self.assertFalse(S.SYMMETRIC_SIGN_FEATURES & S.SYMMETRIC_INVARIANT_FEATURES)
        self.assertFalse(S.SYMMETRIC_UNIT_FEATURES & S.SYMMETRIC_INVARIANT_FEATURES)

    def test_mirror_condition_involution(self):
        for feat in S.ALLOWED_FEATURES:
            for op in S.MIRROR_OP:
                for val in (0, 0.0, 0.7, 0.9, -0.0015, 1):
                    c = {"feature": feat, "op": op, "value": val}
                    c2 = S.mirror_condition(S.mirror_condition(c))
                    self.assertEqual(c2["feature"], feat)
                    self.assertEqual(c2["op"], op)
                    self.assertAlmostEqual(float(c2["value"]), float(val), places=11)

        self.assertEqual(
            S.mirror_condition({"feature": "clv", "op": ">=", "value": 0.9}),
            {"feature": "clv", "op": "<=", "value": -0.9},
        )
        self.assertEqual(
            S.mirror_condition({"feature": "taker_ratio", "op": ">=", "value": 0.7}),
            {"feature": "taker_ratio", "op": "<=", "value": 0.3},
        )
        self.assertEqual(
            S.mirror_condition({"feature": "dir1_up", "op": "==", "value": 1}),
            {"feature": "dir1_up", "op": "==", "value": 0.0},
        )
        self.assertEqual(
            S.mirror_condition({"feature": "regime_id", "op": "==", "value": 0}),
            {"feature": "regime_id", "op": "==", "value": 0},
        )

    def test_canonical_hash_backward_compatibility_and_symmetry_dedup(self):
        # 既存ルールのハッシュは1文字も変わらないこと
        self.assertEqual(S.canonical_hash(S.GOLD_RULE), "495372216e45f6b4")
        self.assertEqual(S.canonical_hash(S.EXP_GOLD_RULE), "efa2cf7212b78f5a")

        gold_sym_false = dict(S.GOLD_RULE, symmetric=False)
        self.assertEqual(S.canonical_hash(gold_sym_false), S.canonical_hash(S.GOLD_RULE))

        # 対称ルールのミラー記述は同一ハッシュになり重複排除される
        r_pos = {
            "id": "MR_POS", "tf": "5m", "symmetric": True,
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [
                {"feature": "clv", "op": ">=", "value": 0.9},
                {"feature": "ret1m", "op": ">=", "value": 0.0015},
            ],
        }
        r_neg = {
            "id": "MR_NEG", "tf": "5m", "symmetric": True,
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [
                {"feature": "clv", "op": "<=", "value": -0.9},
                {"feature": "ret1m", "op": "<=", "value": -0.0015},
            ],
        }
        r_one = {
            "id": "MR_ONE", "tf": "5m",
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [
                {"feature": "clv", "op": ">=", "value": 0.9},
                {"feature": "ret1m", "op": ">=", "value": 0.0015},
            ],
        }
        self.assertEqual(S.canonical_hash(r_pos), S.canonical_hash(r_neg))
        self.assertNotEqual(S.canonical_hash(r_pos), S.canonical_hash(r_one))

        # taker_ratio 0.7 vs 0.3 (浮動小数誤差 1-0.7=0.30000000000000004 回避確認)
        tr_pos = {
            "id": "TR1", "tf": "5m", "symmetric": True,
            "direction": {"source": "feature", "feature": "taker_z300", "invert": True},
            "conditions": [{"feature": "taker_ratio", "op": ">=", "value": 0.7}],
        }
        tr_neg = {
            "id": "TR2", "tf": "5m", "symmetric": True,
            "direction": {"source": "feature", "feature": "taker_z300", "invert": True},
            "conditions": [{"feature": "taker_ratio", "op": "<=", "value": 0.3}],
        }
        self.assertEqual(S.canonical_hash(tr_pos), S.canonical_hash(tr_neg))

    def test_precheck_validation(self):
        bad_bool = {
            "id": "BAD1", "tf": "5m", "symmetric": "yes",
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [{"feature": "clv", "op": ">=", "value": 0.9}],
        }
        self.assertTrue(any("boolean" in e for e in S.precheck(bad_bool, set())))

        # 方向性・符号のある条件が1つもないのに symmetric=True は拒否
        no_signed = {
            "id": "BAD2", "tf": "5m", "symmetric": True,
            "direction": {"source": "model5m"},
            "conditions": [
                {"feature": "w5", "op": ">=", "value": 58.0},
                {"feature": "regime_id", "op": "==", "value": 0},
            ],
        }
        self.assertTrue(any("directional/signed" in e for e in S.precheck(no_signed, set())))

        # 不正値 (非数値・未知演算子) でも score_rule がクラッシュせず rejected_precheck を返す
        malformed = {
            "id": "BAD3", "tf": "5m", "symmetric": True,
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [{"feature": "clv", "op": "BAD_OP", "value": "oops"}],
        }
        rec = S.score_rule(_make_base_feats(400), malformed, set())
        self.assertEqual(rec["verdict"], "rejected_precheck")

        # 対称ミラー重複は seen_hashes で弾かれる
        r_pos = {
            "id": "DUP1", "tf": "5m", "symmetric": True,
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [{"feature": "clv", "op": ">=", "value": 0.9}],
        }
        r_neg = {
            "id": "DUP2", "tf": "5m", "symmetric": True,
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [{"feature": "clv", "op": "<=", "value": -0.9}],
        }
        seen = {S.canonical_hash(r_pos)}
        self.assertTrue(any("duplicate" in e for e in S.precheck(r_neg, seen)))

    def test_one_sided_permutation_trap_vs_symmetric_pass(self):
        """片方向ルールは勝率70%でも perm_pass=False、対称ルールは discovery_pass になること。"""
        feats = _make_base_feats(n=1500)
        # 5m ホライズン (h=5, cd=6) で 10バー間隔に 110回発火させる (売り55回・買い55回)
        # 勝率は両側とも正確に 40/55 (72.7%) -> 合算 80/110 (72.7%)
        for k in range(110):
            e = 310 + k * 10
            is_up_spike = (k % 2 == 0)
            side_idx = k // 2  # 0..54
            win = side_idx < 40
            if is_up_spike:
                feats["clv"][e] = 0.95
                feats["ret1m"][e] = 0.0020
                # 反転売り (DOWN): 勝ちなら close[e+5] < close[e]
                feats["close"][e + 5] = feats["close"][e] + (-100.0 if win else 100.0)
            else:
                feats["clv"][e] = -0.95
                feats["ret1m"][e] = -0.0020
                # 反転買い (UP): 勝ちなら close[e+5] > close[e]
                feats["close"][e + 5] = feats["close"][e] + (100.0 if win else -100.0)

        one_sided = {
            "id": "MR_ONE_SIDED", "parent": None, "tf": "5m",
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [
                {"feature": "clv", "op": ">=", "value": 0.9},
                {"feature": "ret1m", "op": ">=", "value": 0.0015},
            ],
        }
        rec_one = S.score_rule(feats, one_sided, set())
        self.assertEqual(rec_one["n"], 55)
        self.assertAlmostEqual(rec_one["winrate"], 40 / 55)
        # 片方向ルールでは既存仕様どおり p95 == winrate で perm_pass=False
        self.assertAlmostEqual(rec_one["perm_p95"], rec_one["winrate"])
        self.assertFalse(rec_one["perm_pass"])
        self.assertEqual(rec_one["verdict"], "fail")

        symmetric_rule = dict(one_sided, id="MR_SYMMETRIC", symmetric=True)
        rec_sym = S.score_rule(feats, symmetric_rule, set())
        self.assertEqual(rec_sym["n"], 110)
        self.assertEqual(rec_sym["wins"], 80)
        self.assertEqual(rec_sym["losses"], 30)
        self.assertAlmostEqual(rec_sym["winrate"], 80 / 110)
        self.assertTrue(rec_sym["symmetric"])
        self.assertLess(rec_sym["perm_p95"], rec_sym["winrate"])
        self.assertTrue(rec_sym["perm_pass"])
        self.assertEqual(rec_sym["verdict"], "discovery_pass")

    def test_shared_cooldown_and_tie_is_loss(self):
        """正側発火後のクールダウン内に来たミラー条件は抑止され、同値は負けになること。"""
        feats = _make_base_feats(n=400)
        # 1m: h=1, cd=4
        # e=310: 正側発火 (DOWN)、同値 (close[311]==close[310]) -> LOSS
        feats["clv"][310] = 0.95
        feats["ret1m"][310] = 0.0020
        # e=312: クールダウン中 (310+4=314未満) のミラー条件 -> 抑止されるべき
        feats["clv"][312] = -0.95
        feats["ret1m"][312] = -0.0020
        feats["close"][313] = feats["close"][312] + 50.0
        # e=314: クールダウン明けのミラー条件 (UP)、close[315] > close[314] -> WIN
        feats["clv"][314] = -0.95
        feats["ret1m"][314] = -0.0020
        feats["close"][315] = feats["close"][314] + 50.0

        rule = {
            "id": "CD_TIE", "tf": "1m", "symmetric": True,
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [
                {"feature": "clv", "op": ">=", "value": 0.9},
                {"feature": "ret1m", "op": ">=", "value": 0.0015},
            ],
        }
        res = S.evaluate(feats, rule, strict_time=True)
        self.assertEqual(res["fires"], [310, 314])
        self.assertEqual(res["wins"], 1)
        self.assertEqual(res["losses"], 1)
        self.assertEqual(list(res["_up"]), [False, True])
        self.assertEqual(list(res["_won"]), [False, True])

    def test_zero_boundary_symmetry_and_model_direction(self):
        """direction.feature が 0.0 の境界でも正側・ミラー側が対称になり、model1m でも機能すること。"""
        feats = _make_base_feats(n=400)
        # feature=clv が 0.0 のバーで ret1m のみで正側・ミラー側を発火
        feats["clv"][310] = 0.0
        feats["ret1m"][310] = 0.0020
        feats["close"][311] = feats["close"][310] + 10.0  # UP 勝ち

        feats["clv"][320] = 0.0
        feats["ret1m"][320] = -0.0020
        feats["close"][321] = feats["close"][320] - 10.0  # DOWN 勝ち

        r_feat = {
            "id": "ZERO_BND", "tf": "1m", "symmetric": True,
            "direction": {"source": "feature", "feature": "clv", "invert": False},
            "conditions": [{"feature": "ret1m", "op": ">=", "value": 0.0015}],
        }
        res = S.evaluate(feats, r_feat, strict_time=True)
        self.assertEqual(res["fires"], [310, 320])
        self.assertEqual(list(res["_up"]), [True, False])
        self.assertEqual(res["wins"], 2)

        # model1m + dir1_up==1 + bb_z20>=2.0 の対称評価
        feats["dir1_up"][330] = 1.0
        feats["bb_z20"][330] = 2.5
        feats["close"][331] = feats["close"][330] + 10.0

        feats["dir1_up"][340] = 0.0
        feats["bb_z20"][340] = -2.5
        feats["close"][341] = feats["close"][340] - 10.0

        r_model = {
            "id": "MODEL_SYM", "tf": "1m", "symmetric": True,
            "direction": {"source": "model1m"},
            "conditions": [
                {"feature": "dir1_up", "op": "==", "value": 1},
                {"feature": "bb_z20", "op": ">=", "value": 2.0},
            ],
        }
        res_m = S.evaluate(feats, r_model, strict_time=True)
        self.assertEqual(res_m["fires"], [330, 340])
        self.assertEqual(list(res_m["_up"]), [True, False])
        self.assertEqual(res_m["wins"], 2)

    def test_strict_time_gap_and_nan_guards(self):
        """欠損足ガードと NaN ガードが対称ミラー側でも正しく機能すること。"""
        feats = _make_base_feats(n=400)
        # e=310: 決済バー欠損 (t[311] を 2分先にずらす) -> スキップ
        feats["clv"][310] = -0.95
        feats["ret1m"][310] = -0.0020
        feats["t"][311:] += 60000

        # e=320: NaN 混入 -> スキップ
        feats["clv"][320] = -0.95
        feats["ret1m"][320] = np.nan

        rule = {
            "id": "GUARD", "tf": "1m", "symmetric": True,
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [
                {"feature": "clv", "op": ">=", "value": 0.9},
                {"feature": "ret1m", "op": ">=", "value": 0.0015},
            ],
        }
        res = S.evaluate(feats, rule, strict_time=True)
        self.assertEqual(res["n"], 0)
        self.assertEqual(res["fires"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
