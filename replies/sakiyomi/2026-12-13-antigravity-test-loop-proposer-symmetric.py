#!/usr/bin/env python3
"""loop.py / proposer.py 対称ルール (symmetric: true) 連動の単体テスト。

使い方 (Python 3 + numpy 環境):
  SCORER_DIR=/path/to/patched/discovery-loop \
    python3 2026-12-13-antigravity-test-loop-proposer-symmetric.py

注意:
- 本番データ・manifest・本番 results.jsonl には一切触れない (一時ディレクトリのみで検証)。
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_DIR = os.path.normpath(
    os.path.join(_HERE, "..", "..", "projects", "sakiyomi-src", "discovery-loop")
)
_DIR = os.environ.get("SCORER_DIR", _DEFAULT_DIR)
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)

import scorer as S
import loop as L
import proposer as P


def _make_two_month_feats():
    """2026-01 と 2026-02 の境界を跨ぐ連続1分足合成データ (n=1500)。"""
    # 2026-01-31 12:00:00 UTC (ms): 2026-01-31T12:00:00Z = 1769860800000
    # 720分後 (index 720) がちょうど 2026-02-01 00:00:00 UTC
    start_ms = 1769860800000
    n = 1500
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


class TestLoopProposerSymmetric(unittest.TestCase):

    def test_monthly_breakdown_preserves_symmetric(self):
        feats = _make_two_month_feats()
        # 1月 (e=310): 正側 (売り勝ち)
        feats["clv"][310] = 0.95
        feats["ret1m"][310] = 0.0020
        feats["close"][315] = feats["close"][310] - 100.0
        # 2月 (e=750): ミラー側 (買い勝ち)
        feats["clv"][750] = -0.95
        feats["ret1m"][750] = -0.0020
        feats["close"][755] = feats["close"][750] + 100.0

        rd_sym = {
            "tf": "5m",
            "symmetric": True,
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [
                {"feature": "clv", "op": ">=", "value": 0.9},
                {"feature": "ret1m", "op": ">=", "value": 0.0015},
            ],
        }
        mb_sym = L.monthly_breakdown(feats, rd_sym)
        self.assertIn("01月:1件/100%", mb_sym)
        self.assertIn("02月:1件/100%", mb_sym)

        # 非対称なら2月のミラー側は発火しない
        rd_one = dict(rd_sym)
        del rd_one["symmetric"]
        mb_one = L.monthly_breakdown(feats, rd_one)
        self.assertIn("01月:1件/100%", mb_one)
        self.assertNotIn("02月", mb_one)

    def test_build_state_and_prompt_display_symmetric_flag(self):
        feats = _make_two_month_feats()
        feats["clv"][310] = 0.95
        feats["ret1m"][310] = 0.0020
        feats["close"][315] = feats["close"][310] - 100.0
        feats["clv"][750] = -0.95
        feats["ret1m"][750] = -0.0020
        feats["close"][755] = feats["close"][750] + 100.0

        results = [
            {
                "rule_id": "R-SYM-1",
                "tf": "5m",
                "symmetric": True,
                "verdict": "discovery_pass",
                "n": 110,
                "winrate": 0.70,
                "rule": {
                    "tf": "5m",
                    "symmetric": True,
                    "direction": {"source": "feature", "feature": "clv", "invert": True},
                    "conditions": [
                        {"feature": "clv", "op": ">=", "value": 0.9},
                        {"feature": "ret1m", "op": ">=", "value": 0.0015},
                    ],
                },
            },
            {
                "rule_id": "R-LEG-1",
                "tf": "1m",
                "verdict": "fail",
                "n": 120,
                "winrate": 0.58,
                "rule": {
                    "tf": "1m",
                    "direction": {"source": "model1m"},
                    "conditions": [{"feature": "w1", "op": ">=", "value": 57.5}],
                },
            },
        ]
        state = L.build_state(results, ["教訓1"], parentless_cap=3, feats=feats)
        self.assertTrue(state["top_rules"][0]["symmetric"])
        self.assertFalse(state["top_rules"][1]["symmetric"])
        self.assertIn("02月:1件/100%", state["top_rules"][0]["monthly"])

        prompt = P.build_prompt(state, n_rules=5)
        self.assertIn("対称ルール (symmetric):", prompt)
        self.assertIn('"symmetric": true', prompt)
        self.assertIn("id=R-SYM-1 parent候補, tf=5m, 勝率=0.700, n=110, symmetric=True,", prompt)
        self.assertIn("R-SYM-1 [対称]: discovery_pass", prompt)
        self.assertIn("R-LEG-1: fail", prompt)
        self.assertNotIn("R-LEG-1 [対称]", prompt)

    def test_parse_rules_preserves_symmetric_field(self):
        raw = """```json
        [
          {
            "id": "R-2000",
            "parent": null,
            "tf": "5m",
            "symmetric": true,
            "direction": {"source": "feature", "feature": "clv", "invert": true},
            "conditions": [
              {"feature": "clv", "op": ">=", "value": 0.9},
              {"feature": "ret1m", "op": ">=", "value": 0.0015}
            ],
            "why": "行き過ぎ反発の対称評価"
          }
        ]
        ```"""
        rules = P.parse_rules(raw)
        self.assertEqual(len(rules), 1)
        self.assertIs(rules[0].get("symmetric"), True)

    def test_end_to_end_loop_persists_symmetric_and_dedups_mirror(self):
        feats = _make_two_month_feats()
        # 10バー間隔で 110回発火 (売り55・買い55、各40勝15敗 -> 80/110 = 72.7%)
        for k in range(110):
            e = 310 + k * 10
            is_pos = (k % 2 == 0)
            win = (k // 2) < 40
            if is_pos:
                feats["clv"][e] = 0.95
                feats["ret1m"][e] = 0.0020
                feats["close"][e + 5] = feats["close"][e] + (-100.0 if win else 100.0)
            else:
                feats["clv"][e] = -0.95
                feats["ret1m"][e] = -0.0020
                feats["close"][e + 5] = feats["close"][e] + (100.0 if win else -100.0)

        proposed = [
            {
                "id": "R-E2E-1",
                "parent": None,
                "tf": "5m",
                "symmetric": True,
                "direction": {"source": "feature", "feature": "clv", "invert": True},
                "conditions": [
                    {"feature": "clv", "op": ">=", "value": 0.9},
                    {"feature": "ret1m", "op": ">=", "value": 0.0015},
                ],
                "why": "正側指定の対称平均回帰",
            },
            {
                "id": "R-E2E-2",
                "parent": None,
                "tf": "5m",
                "symmetric": True,
                "direction": {"source": "feature", "feature": "clv", "invert": True},
                "conditions": [
                    {"feature": "clv", "op": "<=", "value": -0.9},
                    {"feature": "ret1m", "op": "<=", "value": -0.0015},
                ],
                "why": "ミラー記述の重複テスト",
            },
        ]

        with tempfile.TemporaryDirectory() as td:
            res_path = os.path.join(td, "results.jsonl")
            les_path = os.path.join(td, "lessons.jsonl")
            with (
                mock.patch.object(S, "RESULTS", res_path),
                mock.patch.object(L, "LESSONS", les_path),
                mock.patch.object(S, "verify_manifest", return_value={}),
                mock.patch.object(S, "load_discovery_feats", return_value=feats),
                mock.patch.object(P, "propose", return_value=proposed),
                mock.patch.object(sys, "argv", ["loop.py", "--rounds", "1", "--rules-per-round", "2"]),
            ):
                L.main()

            with open(res_path, encoding="utf-8") as f:
                rows = [json.loads(line) for line in f]
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["verdict"], "discovery_pass")
            self.assertIs(rows[0].get("symmetric"), True)
            self.assertIs(rows[0]["rule"].get("symmetric"), True)
            self.assertEqual(rows[0]["n"], 110)
            self.assertEqual(rows[0]["wins"], 80)
            # 2件目はミラー重複として precheck 棄却されること
            self.assertEqual(rows[1]["verdict"], "rejected_precheck")
            self.assertTrue(any("duplicate" in e for e in rows[1]["errors"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
