#!/usr/bin/env python3
"""build_metrics.py 因果自動正規化・価格中立 OI 拡張および features.py 独立特徴量追加の単体テスト。

使い方 (Python 3 + numpy 環境):
  SCORER_DIR=/path/to/patched/discovery-loop \
    python3 -W error 2026-12-13-antigravity-test-metrics-features-fix.py

注意:
- 本番データ・manifest・results.jsonl には一切触れない (一時ディレクトリと合成データのみで検証)。
- SCORER_DIR 未指定時は、このファイルから相対の ../../projects/sakiyomi-src/discovery-loop を参照する。
"""
import csv
import io
import json
import math
import os
import sys
import tempfile
import unittest
import zipfile
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_DIR = os.path.normpath(
    os.path.join(_HERE, "..", "..", "projects", "sakiyomi-src", "discovery-loop")
)
_DIR = os.environ.get("SCORER_DIR", _DEFAULT_DIR)
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)

import build_metrics as BM
import features as F
import scorer as S


def _ts_str(ms):
    return str(np.datetime64(int(ms), "ms")).replace("T", " ")[:19]


def _write_zip_text(zip_path, inner_name, text):
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(inner_name, text.encode("utf-8"))


def _make_synthetic_kline_and_metrics_env(tmpdir, include_ambiguous=False):
    """3日分 (Day1=PAST, Day2=FUTURE, Day3=PAST) の先物 1m klines・日次 metrics・funding を生成。"""
    fut_dir = os.path.join(tmpdir, "raw_futures")
    met_dir = os.path.join(tmpdir, "metrics")
    fnd_dir = os.path.join(tmpdir, "funding")
    os.makedirs(fut_dir, exist_ok=True)
    os.makedirs(met_dir, exist_ok=True)
    os.makedirs(fnd_dir, exist_ok=True)

    # 2026-06-30 00:00:00 UTC から 3日 + 前後バッファ分 (1m足)
    day0_ms = int(np.datetime64("2026-06-30T00:00:00", "ms").astype(np.int64))
    start_ms = day0_ms - 10 * BM.MINUTE_MS
    total_mins = 3 * 1440 + 25
    rng = np.random.default_rng(20261213)

    fut_t = start_ms + np.arange(total_mins, dtype=np.int64) * BM.MINUTE_MS
    fut_vol = rng.uniform(50.0, 250.0, size=total_mins)
    buy_frac = rng.uniform(0.15, 0.85, size=total_mins)
    fut_tbuy = fut_vol * buy_frac
    fut_close = 100000.0 + np.cumsum(rng.normal(0.0, 35.0, size=total_mins))

    # 先物 1m klines zip を書き出し (Binance 12列形式)
    kline_lines = [
        "open_time,open,high,low,close,volume,close_time,quote_volume,count,taker_buy_volume,taker_buy_quote_volume,ignore"
    ]
    for i in range(total_mins):
        c = fut_close[i]
        kline_lines.append(
            f"{fut_t[i]},{c:.2f},{c + 10:.2f},{c - 10:.2f},{c:.2f},"
            f"{fut_vol[i]:.6f},{fut_t[i] + 59999},{fut_vol[i] * c:.2f},100,"
            f"{fut_tbuy[i]:.6f},{fut_tbuy[i] * c:.2f},0"
        )
    _write_zip_text(
        os.path.join(fut_dir, "BTCUSDT-1m-2026-test.zip"),
        "BTCUSDT-1m-2026-test.csv",
        "\n".join(kline_lines) + "\n",
    )

    fut_lookup = {int(fut_t[i]): (float(fut_vol[i]), float(fut_tbuy[i]), float(fut_close[i])) for i in range(total_mins)}

    def _window_taker_ratio(win_start_ms):
        sb, ss = 0.0, 0.0
        for k in range(5):
            v, tb, _ = fut_lookup[win_start_ms + k * BM.MINUTE_MS]
            sb += tb
            ss += v - tb
        return sb / ss

    # 3日間の日次 metrics zip を作成:
    # Day 0 (2026-06-30): PAST   -> create_time = T, covers [T-5m, T)
    # Day 1 (2026-07-01): FUTURE -> create_time = T, covers [T, T+5m)
    # Day 2 (2026-07-02): PAST   -> create_time = T, covers [T-5m, T)
    day_specs = [
        ("2026-06-30", day0_ms, "PAST"),
        ("2026-07-01", day0_ms + 1440 * BM.MINUTE_MS, "FUTURE"),
        ("2026-07-02", day0_ms + 2 * 1440 * BM.MINUTE_MS, "PAST"),
    ]
    header = (
        "create_time,symbol,sum_open_interest,sum_open_interest_value,"
        "count_toptrader_long_short_ratio,sum_toptrader_long_short_ratio,"
        "count_long_short_ratio,sum_taker_long_short_vol_ratio"
    )
    expected_by_end = {}
    for date_str, d_start, mode in day_specs:
        lines = [header]
        for step in range(288):
            ct = d_start + step * BM.METRICS_WINDOW_MS
            win_start = ct - BM.METRICS_WINDOW_MS if mode == "PAST" else ct
            win_end = win_start + BM.METRICS_WINDOW_MS
            tk_ratio = _window_taker_ratio(win_start)
            oi_btc = 80000.0 + step * 10.0 + (1000.0 if mode == "FUTURE" else 0.0)
            _, _, px = fut_lookup[win_end - BM.MINUTE_MS]
            oi_val = oi_btc * px
            tt_ls = 1.2 + 0.001 * step
            ac_ls = 1.5 - 0.0005 * step
            expected_by_end[win_end] = (oi_val, tt_ls, tk_ratio, ac_ls, oi_btc)
            lines.append(
                f"{_ts_str(ct)},BTCUSDT,{oi_btc:.6f},{oi_val:.2f},"
                f"1.1000,{tt_ls:.6f},{ac_ls:.6f},{tk_ratio:.8f}"
            )
        _write_zip_text(
            os.path.join(met_dir, f"BTCUSDT-metrics-{date_str}.zip"),
            f"BTCUSDT-metrics-{date_str}.csv",
            "\n".join(lines) + "\n",
        )

    if include_ambiguous:
        # ランダムな taker ratio を持つ 4日目 (2026-07-03 -> 先物足も無く相関不能)
        d3_start = day0_ms + 3 * 1440 * BM.MINUTE_MS
        lines = [header]
        for step in range(60):
            ct = d3_start + step * BM.METRICS_WINDOW_MS
            lines.append(
                f"{_ts_str(ct)},BTCUSDT,81000.0,8100000000.0,1.0,1.1,1.2,{rng.uniform(0.5, 2.0):.6f}"
            )
        _write_zip_text(
            os.path.join(met_dir, "BTCUSDT-metrics-2026-07-03.zip"),
            "BTCUSDT-metrics-2026-07-03.csv",
            "\n".join(lines) + "\n",
        )

    # Funding zip (8h 刻み)
    f_lines = ["calc_time,funding_interval_hours,last_funding_rate"]
    for h_idx in range(9):
        ft = day0_ms + h_idx * 8 * 3600 * 1000
        rate = 0.0001 + 0.00005 * (h_idx - 4)
        f_lines.append(f"{ft},8,{rate:.8f}")
    _write_zip_text(
        os.path.join(fnd_dir, "BTCUSDT-fundingRate-2026-test.zip"),
        "BTCUSDT-fundingRate-2026-test.csv",
        "\n".join(f_lines) + "\n",
    )

    return fut_dir, met_dir, fnd_dir, day0_ms, expected_by_end


def _make_synthetic_rows(n=1200, cols=17, seed=123, start_ms=1767225600000, constant_oi_btc=False):
    """合成 kline+metrics 行データを生成する (5/6/11/16/17列に対応)。"""
    rng = np.random.default_rng(seed)
    t = start_ms + np.arange(n, dtype=np.int64) * 60000
    rets = rng.normal(0.0, 0.0008, size=n)
    c = 100000.0 * np.exp(np.cumsum(rets))
    o = np.empty(n, dtype=float)
    o[0] = c[0]
    o[1:] = c[:-1]
    spread_hi = np.abs(rng.normal(0.0, 30.0, size=n)) + 5.0
    spread_lo = np.abs(rng.normal(0.0, 30.0, size=n)) + 5.0
    h = np.maximum(o, c) + spread_hi
    l = np.minimum(o, c) - spread_lo
    vol = rng.uniform(10.0, 100.0, size=n)
    qvol = vol * c
    trades = rng.integers(50, 500, size=n).astype(float)
    tbuy = vol * rng.uniform(0.25, 0.75, size=n)
    tqvol = tbuy * c
    fut_c = c * (1.0 + rng.normal(0.0002, 0.0001, size=n))

    # 5分刻み metrics + 8h 刻み funding
    oi_btc = np.empty(n, dtype=float)
    tt_ls = np.empty(n, dtype=float)
    tk_ls = np.empty(n, dtype=float)
    ac_ls = np.empty(n, dtype=float)
    cur_oi = 90000.0
    cur_tt, cur_tk, cur_ac = 1.2, 1.0, 1.4
    for i in range(n):
        if i % 5 == 0:
            if not constant_oi_btc:
                cur_oi = max(1000.0, cur_oi + rng.normal(0.0, 150.0))
            cur_tt = float(np.clip(cur_tt + rng.normal(0.0, 0.03), 0.3, 4.0))
            cur_tk = float(np.exp(rng.normal(0.0, 0.45)))
            cur_ac = float(np.clip(cur_ac + rng.normal(0.0, 0.03), 0.3, 4.0))
        oi_btc[i] = cur_oi
        tt_ls[i] = cur_tt
        tk_ls[i] = cur_tk
        ac_ls[i] = cur_ac
    oi_val = oi_btc * c

    # 8時間ごとに distinct な funding rate
    fund = np.empty(n, dtype=float)
    n_slots = (n // 480) + 2
    slot_rates = rng.normal(0.0001, 0.00015, size=n_slots)
    for i in range(n):
        fund[i] = slot_rates[i // 480]

    full = [
        [
            int(t[i]), float(o[i]), float(h[i]), float(l[i]), float(c[i]),
            float(vol[i]), float(qvol[i]), int(trades[i]), float(tbuy[i]),
            float(tqvol[i]), float(fut_c[i]), float(oi_val[i]), float(tt_ls[i]),
            float(tk_ls[i]), float(ac_ls[i]), float(fund[i]), float(oi_btc[i]),
        ]
        for i in range(n)
    ]
    return [row[:cols] for row in full]


class TestBuildMetricsCausality(unittest.TestCase):

    def test_past_and_future_day_auto_normalization_and_zero_lookahead(self):
        with tempfile.TemporaryDirectory() as tmp:
            fut_dir, met_dir, fnd_dir, day0_ms, expected_by_end = (
                _make_synthetic_kline_and_metrics_env(tmp)
            )
            fut_klines = BM.load_futures_klines([fut_dir])
            m, report = BM.load_metrics(
                mdir=met_dir,
                fut_klines=fut_klines,
                pub_delay_ms=2 * BM.MINUTE_MS,
                on_ambiguous="raise",
                return_report=True,
            )
            self.assertEqual(len(m), 6)
            self.assertEqual([r["mode"] for r in report], ["PAST", "FUTURE", "PAST"])
            self.assertEqual([r["shift_min"] for r in report], [0, 5, 0])
            # PAST 日は r_past > 0.99、FUTURE 日は r_future > 0.99
            self.assertGreater(report[0]["r_past"], 0.999)
            self.assertLess(report[0]["r_future"], 0.30)
            self.assertGreater(report[1]["r_future"], 0.999)
            self.assertLess(report[1]["r_past"], 0.30)
            self.assertGreater(report[2]["r_past"], 0.999)

            mts, oi_val, tt, tk, ac, oi_btc = m
            # FUTURE 日 (2026-07-01) の物理窓 [12:00, 12:05) (create_time=12:00, win_end=12:05) を検証
            d1_1200 = day0_ms + (1440 + 12 * 60) * BM.MINUTE_MS
            win_end = d1_1200 + 5 * BM.MINUTE_MS  # 12:05
            prev_end = d1_1200                    # 12:00 (窓 [11:55, 12:00))
            exp_prev = expected_by_end[prev_end]
            exp_curr = expected_by_end[win_end]

            # delay=2m の下では 12:00..12:06 の全バーで [12:00, 12:05) は未公開 (未来リークゼロ!)
            probe_t = np.array([d1_1200 + k * BM.MINUTE_MS for k in range(10)], dtype=np.int64)
            joined_tk = BM.asof(mts, tk, probe_t)
            joined_oibtc = BM.asof(mts, oi_btc, probe_t)
            # 12:02..12:06 は直前窓 [11:55, 12:00) を参照し、[12:00, 12:05) は 12:07 で初めて可視
            for k in range(2, 7):
                self.assertAlmostEqual(joined_tk[k], exp_prev[2], places=6)
                self.assertAlmostEqual(joined_oibtc[k], exp_prev[4], places=6)
            for k in range(7, 10):
                self.assertAlmostEqual(joined_tk[k], exp_curr[2], places=6)
                self.assertAlmostEqual(joined_oibtc[k], exp_curr[4], places=6)

            # delay=0m の場合も FUTURE 日は +5m され、12:05 で初めて可視 (12:00..12:04 では見ない)
            m0 = BM.load_metrics(
                mdir=met_dir,
                fut_klines=fut_klines,
                pub_delay_ms=0,
                on_ambiguous="raise",
            )
            joined_tk0 = BM.asof(m0[0], m0[3], probe_t)
            for k in range(0, 5):
                self.assertAlmostEqual(joined_tk0[k], exp_prev[2], places=6)
            for k in range(5, 10):
                self.assertAlmostEqual(joined_tk0[k], exp_curr[2], places=6)

    def test_ambiguous_day_raise_warn_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            fut_dir, met_dir, _, _, _ = _make_synthetic_kline_and_metrics_env(
                tmp, include_ambiguous=True
            )
            fut_klines = BM.load_futures_klines([fut_dir])
            # 既定 on_ambiguous="raise" は必ず例外送出
            with self.assertRaises(ValueError):
                BM.load_metrics(mdir=met_dir, fut_klines=fut_klines, on_ambiguous="raise")

            # on_ambiguous="warn" は警告を出しつつ保守側 +5m シフトで取り込む
            with self.assertWarns(RuntimeWarning):
                m_warn, rep_warn = BM.load_metrics(
                    mdir=met_dir, fut_klines=fut_klines, on_ambiguous="warn", return_report=True
                )
            self.assertEqual(rep_warn[-1]["mode"], "AMBIGUOUS_CONSERVATIVE")
            self.assertEqual(rep_warn[-1]["shift_min"], 5)
            self.assertEqual(len(m_warn[0]), 288 * 3 + 60)

            # on_ambiguous="skip" は警告を出して該当日のレコードを除外
            with self.assertWarns(RuntimeWarning):
                m_skip, rep_skip = BM.load_metrics(
                    mdir=met_dir, fut_klines=fut_klines, on_ambiguous="skip", return_report=True
                )
            self.assertEqual(rep_skip[-1]["mode"], "AMBIGUOUS_SKIPPED")
            self.assertEqual(len(m_skip[0]), 288 * 3)

    def test_extend_col16_and_backward_compatibility_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            fut_dir, met_dir, fnd_dir, day0_ms, expected_by_end = (
                _make_synthetic_kline_and_metrics_env(tmp)
            )
            fut_klines = BM.load_futures_klines([fut_dir])
            m = BM.load_metrics(mdir=met_dir, fut_klines=fut_klines, pub_delay_ms=2 * BM.MINUTE_MS)
            f = BM.load_funding(fdir=fnd_dir)

            # 11列 JSON -> 17列へ拡張 (col 16 = oi_btc)
            rows11 = _make_synthetic_rows(n=120, cols=11, start_ms=day0_ms + 10 * BM.MINUTE_MS)
            p11 = os.path.join(tmp, "ds11.json")
            with open(p11, "w", encoding="utf-8") as fp:
                json.dump(rows11, fp)
            BM.extend(p11, m, f)
            with open(p11, "r", encoding="utf-8") as fp:
                out17 = json.load(fp)
            self.assertEqual(len(out17[0]), 17)
            # 先頭バー t = day0 + 10m -> delay=2m のため available_time <= day0 + 8m -> win_end = day0 + 5m
            exp = expected_by_end[day0_ms + 5 * BM.MINUTE_MS]
            self.assertAlmostEqual(out17[0][11], exp[0], places=2)   # oi_value
            self.assertAlmostEqual(out17[0][12], exp[1], places=6)   # tt_ls
            self.assertAlmostEqual(out17[0][13], exp[2], places=6)   # taker_ls
            self.assertAlmostEqual(out17[0][14], exp[3], places=6)   # acct_ls
            self.assertAlmostEqual(out17[0][15], 0.0001 - 4 * 0.00005, places=8)  # funding
            self.assertAlmostEqual(out17[0][16], exp[4], places=6)   # oi_btc (col 16)

            # 旧16列 JSON への上書き実行も綺麗に 17列へ更新され、再実行も冪等
            rows16 = [r[:16] for r in out17]
            p16 = os.path.join(tmp, "ds16.json")
            with open(p16, "w", encoding="utf-8") as fp:
                json.dump(rows16, fp)
            BM.extend(p16, m, f)
            BM.extend(p16, m, f)
            with open(p16, "r", encoding="utf-8") as fp:
                out16_upgraded = json.load(fp)
            self.assertEqual(len(out16_upgraded[0]), 17)
            self.assertEqual(out16_upgraded, out17)

            # 旧5タプル呼び出し後方互換
            p_leg = os.path.join(tmp, "ds_leg.json")
            with open(p_leg, "w", encoding="utf-8") as fp:
                json.dump(rows11, fp)
            BM.extend(p_leg, m[:5], f)
            with open(p_leg, "r", encoding="utf-8") as fp:
                out_leg = json.load(fp)
            self.assertEqual(len(out_leg[0]), 16)

    def test_cli_dry_run_and_report_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            # BASE 配下構造を tmp 内に構築し main(--dry-run) を検証
            data_dir = os.path.join(tmp, "data")
            os.makedirs(os.path.join(data_dir, "raw"), exist_ok=True)
            fut_dir, met_dir, fnd_dir, _, _ = _make_synthetic_kline_and_metrics_env(tmp)
            os.replace(fut_dir, os.path.join(data_dir, "raw", "futures"))
            os.replace(met_dir, os.path.join(data_dir, "metrics"))
            os.replace(fnd_dir, os.path.join(data_dir, "funding"))
            rep_path = os.path.join(tmp, "align_report.json")
            orig_base = BM.BASE
            try:
                BM.BASE = tmp
                BM.main(["--delay-min", "2", "--dry-run", "--report-json", rep_path])
            finally:
                BM.BASE = orig_base
            with open(rep_path, "r", encoding="utf-8") as fp:
                rep = json.load(fp)
            self.assertEqual(rep["delay_min"], 2.0)
            self.assertEqual(rep["counts"], {"PAST": 2, "FUTURE": 1})
            self.assertEqual(len(rep["days"]), 3)
            with self.assertRaises(ValueError):
                BM.load_metrics(mdir=os.path.join(data_dir, "metrics"), pub_delay_ms=-1)


class TestFeaturesUpgrade(unittest.TestCase):

    def test_oi_btc_price_neutral_col16_and_16col_fallback(self):
        # 契約数 oi_btc は完全一定 (90,000 BTC) だが価格が +20% 上昇する系列
        n = 500
        rows17 = _make_synthetic_rows(n=n, cols=17, seed=7, constant_oi_btc=True)
        for i in range(n):
            px = 100000.0 * (1.0 + 0.20 * i / n)
            rows17[i][1] = px - 5.0
            rows17[i][2] = px + 10.0
            rows17[i][3] = px - 10.0
            rows17[i][4] = px
            rows17[i][11] = 90000.0 * px  # USDT建て OI は価格に連動して +20%
            rows17[i][16] = 90000.0       # BTC建て OI は完全一定

        f17 = F.build_features(rows17)
        # 既存 USDT 建て oi_chg60 / oi_z300 は価格混入で大きく正になる
        self.assertGreater(f17["oi_chg60"][400], 0.015)
        self.assertGreater(f17["oi_z300"][400], 1.5)
        # 価格中立 oi_btc_chg60 / oi_btc_z300 は厳密に 0.0
        np.testing.assert_allclose(f17["oi_btc_chg60"][60:], 0.0, atol=1e-12)
        np.testing.assert_allclose(f17["oi_btc_z300"][299:], 0.0, atol=1e-12)

        # 16列入力 (col 16 無し) でも因果フォールバック oi_value / close で完全一致
        rows16 = [r[:16] for r in rows17]
        f16 = F.build_features(rows16)
        np.testing.assert_allclose(f16["oi_btc_chg60"][60:], 0.0, atol=1e-12)
        np.testing.assert_allclose(f16["oi_btc_z300"][299:], 0.0, atol=1e-12)

        # 17列で col 16 が全 None の場合もフォールバックが動作
        rows17_none = [r[:16] + [None] for r in rows17]
        f17_none = F.build_features(rows17_none)
        np.testing.assert_allclose(f17_none["oi_btc_chg60"][60:], 0.0, atol=1e-12)
        np.testing.assert_allclose(f17_none["oi_btc_z300"][299:], 0.0, atol=1e-12)

    def test_funding_event_zscore_nonzero_and_90_event_window(self):
        # 6日間 = 18 回の 8h 確定値 (各 480 本 = 計 8,640 本)
        n_prints = 18
        n = n_prints * 480
        start_ms = int(np.datetime64("2026-01-01T00:00:00", "ms").astype(np.int64))
        rows = _make_synthetic_rows(n=n, cols=17, seed=42, start_ms=start_ms)
        rates = [0.0001 + 0.00003 * math.sin(k * 0.7) + 0.00001 * k for k in range(n_prints)]
        # print #10 と #11 は意図的に同一値 (0.0001 クランプ連続の再現)
        rates[11] = rates[10]
        # print #12 は 1分遅れ (calc_time = 00:00:00.003 -> 00:01:00 で反映) を再現
        for i in range(n):
            slot = i // 480
            if slot == 12 and (i % 480) == 0:
                rows[i][15] = rates[11]
            else:
                rows[i][15] = rates[slot]

        feats = F.build_features(rows)
        # 既存 funding_z300 は 8h 窓の後半 180分 (300..479分目 = 37.5%) で 0 近傍へ崩壊する
        # (既存 _rolling_std_pop の cumsum 丸め誤差 ~1e-7 許容)
        late_bars = [s * 480 + 350 for s in range(3, n_prints)]
        np.testing.assert_allclose(feats["funding_z300"][late_bars], 0.0, atol=1e-5)

        # 新規 funding_z_events は 350分目でも崩壊せず厳密なイベント基準 Z スコアを維持
        for s in range(3, n_prints):
            idx = s * 480 + 350
            hist = np.asarray(rates[: s + 1], dtype=float)
            exp_z = (rates[s] - float(np.mean(hist))) / float(np.std(hist, ddof=0))
            exp_chg = rates[s] - rates[s - 1]
            self.assertAlmostEqual(feats["funding_z_events"][idx], exp_z, places=11)
            self.assertAlmostEqual(feats["funding_chg"][idx], exp_chg, places=12)
            if abs(rates[s] - float(np.mean(hist))) > 1e-9:
                self.assertNotAlmostEqual(feats["funding_z_events"][idx], 0.0, places=5)

        # print #12 の 1分遅れ反映でも二重計上されていないことを直接検証
        idx12 = 12 * 480 + 10
        hist12 = np.asarray(rates[:13], dtype=float)
        exp_z12 = (rates[12] - float(np.mean(hist12))) / float(np.std(hist12, ddof=0))
        self.assertAlmostEqual(feats["funding_z_events"][idx12], exp_z12, places=11)

        # 直接 _funding_event_features で 100 イベント (90イベント窓の古いイベント押し出し) を検証
        m_ev = 100
        t_ev = start_ms + np.arange(m_ev, dtype=np.int64) * F.FUNDING_INTERVAL_MS
        r_ev = np.array([0.0001 * (1.0 + 0.5 * math.sin(k)) + (0.005 if k < 5 else 0.0) for k in range(m_ev)])
        chg_ev, z_ev = F._funding_event_features(t_ev, r_ev, max_events=90, min_events=3)
        # k=99 では直近90件 (r_ev[10:100]) のみが使われ、冒頭5件の極端値 (0.005) は完全除外
        win90 = r_ev[10:100]
        exp_z99 = (r_ev[99] - float(np.mean(win90))) / float(np.std(win90, ddof=0))
        self.assertAlmostEqual(z_ev[99], exp_z99, places=12)
        self.assertAlmostEqual(chg_ev[99], r_ev[99] - r_ev[98], places=12)

    def test_log_taker_ls_z300_exact_symmetry_and_ret1m_z60(self):
        rows = _make_synthetic_rows(n=600, cols=17, seed=99)
        rows_inv = [list(r) for r in rows]
        for r in rows_inv:
            r[13] = 1.0 / r[13]  # 買い/売り比率を完全反転

        f_pos = F.build_features(rows)
        f_inv = F.build_features(rows_inv)
        # log_taker_ls_z300 は逆数変換で厳密に符号反転 (完全対称)
        np.testing.assert_allclose(
            f_pos["log_taker_ls_z300"][299:],
            -f_inv["log_taker_ls_z300"][299:],
            atol=1e-11,
        )
        # 対照: 従来の線形 taker_ls_z300 は非対称 (符号反転しない)
        max_asym = float(np.max(np.abs(f_pos["taker_ls_z300"][299:] + f_inv["taker_ls_z300"][299:])))
        self.assertGreater(max_asym, 0.2)

        # ret1m_z60 の手計算検算
        c = np.asarray([r[4] for r in rows], dtype=float)
        rets = (c[1:] - c[:-1]) / c[:-1]
        self.assertTrue(np.all(np.isnan(f_pos["ret1m_z60"][:60])))
        for e in (60, 150, 350, 599):
            sd60 = float(np.std(rets[e - 60 : e], ddof=1))
            exp = ((c[e] - c[e - 1]) / c[e - 1]) / sd60
            self.assertAlmostEqual(f_pos["ret1m_z60"][e], exp, places=11)

    def test_ohlcv_and_phase1_independent_features_accuracy(self):
        n = 400
        rows = _make_synthetic_rows(n=n, cols=11, seed=55)
        # 特定バーに典型ローソク足パターンを配置
        # e=310: 陽線丸坊主 (o=100, l=100, h=110, c=110) -> body_ratio=1.0, wick_asym=0.0
        rows[310][1:5] = [100000.0, 100100.0, 100000.0, 100100.0]
        # e=311: トンボ (o=c=h=100100, l=100000) -> body_ratio=0.0, wick_asym=+1.0
        rows[311][1:5] = [100100.0, 100100.0, 100000.0, 100100.0]
        # e=312: 塔婆 (o=c=l=100000, h=100100) -> body_ratio=0.0, wick_asym=-1.0
        rows[312][1:5] = [100000.0, 100100.0, 100000.0, 100000.0]
        # e=313: 値幅ゼロ (o=h=l=c) -> body_ratio=0.0, wick_asym=0.0 (警告なし)
        rows[313][1:5] = [100050.0, 100050.0, 100050.0, 100050.0]

        feats = F.build_features(rows)
        self.assertAlmostEqual(feats["body_ratio"][310], 1.0, places=12)
        self.assertAlmostEqual(feats["wick_asym"][310], 0.0, places=12)
        self.assertAlmostEqual(feats["body_ratio"][311], 0.0, places=12)
        self.assertAlmostEqual(feats["wick_asym"][311], 1.0, places=12)
        self.assertAlmostEqual(feats["body_ratio"][312], 0.0, places=12)
        self.assertAlmostEqual(feats["wick_asym"][312], -1.0, places=12)
        self.assertAlmostEqual(feats["body_ratio"][313], 0.0, places=12)
        self.assertAlmostEqual(feats["wick_asym"][313], 0.0, places=12)

        # Parkinson 比の厳密閉形式検証 (最初の45本は ln(h/l)=r、直近15本は ln(h/l)=2r -> ratio = 2/sqrt(1.75))
        rows_pk = _make_synthetic_rows(n=350, cols=6, seed=11)
        for i in range(350):
            base = 100000.0
            mult = math.exp(0.002) if i >= 335 else math.exp(0.001)
            rows_pk[i][1] = base
            rows_pk[i][3] = base
            rows_pk[i][2] = base * mult
            rows_pk[i][4] = base * math.sqrt(mult)
        f_pk = F.build_features(rows_pk)
        self.assertTrue(np.all(np.isnan(f_pk["parkinson_ratio"][:59])))
        self.assertAlmostEqual(f_pk["parkinson_ratio"][334], 1.0, places=10)
        self.assertAlmostEqual(f_pk["parkinson_ratio"][349], 2.0 / math.sqrt(1.75), places=10)

        # vol_rel20 & vwap_z20 の手計算検算 (6列 OHLCV = Coinbase Worker 互換)
        e = 340
        vols = np.array([r[5] for r in rows_pk[e - 19 : e + 1]], dtype=float)
        tps = np.array([(r[2] + r[3] + r[4]) / 3.0 for r in rows_pk[e - 19 : e + 1]], dtype=float)
        cs = np.array([r[4] for r in rows_pk[e - 19 : e + 1]], dtype=float)
        self.assertAlmostEqual(f_pk["vol_rel20"][e], vols[-1] / float(np.mean(vols)), places=11)
        vwap20 = float(np.sum(tps * vols) / np.sum(vols))
        std20 = float(np.std(cs, ddof=0))
        self.assertAlmostEqual(f_pk["vwap_z20"][e], (cs[-1] - vwap20) / std20, places=10)

        # dbasis_1m & cvd_div5m の検証
        self.assertAlmostEqual(
            feats["dbasis_1m"][350],
            feats["basis"][350] - feats["basis"][349],
            places=12,
        )
        # 吸収シナリオ: 直近5本で成行買い 98% なのに価格は横ばい/微落 -> cvd_div5m が大きく正
        rows_abs = _make_synthetic_rows(n=350, cols=11, seed=77)
        for i in range(345, 350):
            rows_abs[i][4] = rows_abs[344][4] * (1.0 - 0.0001 * (i - 344))
            rows_abs[i][2] = max(rows_abs[i][1], rows_abs[i][4]) + 10.0
            rows_abs[i][3] = min(rows_abs[i][1], rows_abs[i][4]) - 10.0
            rows_abs[i][5] = 200.0
            rows_abs[i][8] = 196.0  # taker_buy = 98%
        f_abs = F.build_features(rows_abs)
        self.assertGreater(f_abs["cvd_div5m"][349], 2.0)

        # 5列 (OHLC のみ = golden_test 形式) でも警告・例外ゼロで動作
        rows5 = [r[:5] for r in rows]
        f5 = F.build_features(rows5)
        self.assertIn("ret1m_z60", f5)
        self.assertIn("body_ratio", f5)
        self.assertIn("wick_asym", f5)
        self.assertIn("parkinson_ratio", f5)
        self.assertNotIn("vol_rel20", f5)
        self.assertNotIn("vwap_z20", f5)

    def test_strict_causality_suffix_perturbation_all_features(self):
        """任意の時刻 k より未来の全列を極端に改変しても、0..k の全特徴量が1ビットも変化しないこと。"""
        n = 1600
        base_rows = _make_synthetic_rows(n=n, cols=17, seed=31415)
        # 先頭30バーの col 16 を None にして leading-NaN の因果性も同時に検証
        for i in range(30):
            base_rows[i][16] = None
        f_base = F.build_features(base_rows)

        rng = np.random.default_rng(9999)
        for k in (350, 750, 1200):
            mod_rows = [list(r) for r in base_rows]
            for j in range(k + 1, n):
                mod_rows[j][1] *= 1.35
                mod_rows[j][2] *= 1.40
                mod_rows[j][3] *= 0.70
                mod_rows[j][4] *= 1.30
                mod_rows[j][5] *= 9.5
                mod_rows[j][6] *= 12.0
                mod_rows[j][7] = int(mod_rows[j][7] * 5 + 100)
                mod_rows[j][8] = mod_rows[j][5] * 0.95
                mod_rows[j][9] = mod_rows[j][6] * 0.95
                mod_rows[j][10] *= 1.33
                mod_rows[j][11] *= 2.5
                mod_rows[j][12] = 3.9
                mod_rows[j][13] = 4.2
                mod_rows[j][14] = 0.25
                mod_rows[j][15] = float(rng.uniform(-0.005, 0.005))
                mod_rows[j][16] = 250000.0

            f_mod = F.build_features(mod_rows)
            self.assertEqual(set(f_base.keys()), set(f_mod.keys()))
            for key in f_base:
                np.testing.assert_array_equal(
                    f_base[key][: k + 1],
                    f_mod[key][: k + 1],
                    err_msg=f"Lookahead leak detected in feature '{key}' at cutoff k={k}",
                )

    def test_col16_all_nan_prefix_perturbation_causality(self):
        """0..k で col 16 がすべて NaN の場合でも、k+1 以降の col 16 出現で 0..k が変わらないこと。"""
        n = 500
        r_a = _make_synthetic_rows(n=n, cols=17, seed=2718)
        for i in range(n):
            r_a[i][16] = None
        r_b = [list(r) for r in r_a]
        for j in range(351, n):
            r_b[j][16] = 123456.0
        fa = F.build_features(r_a)
        fb = F.build_features(r_b)
        for key in ("oi_btc_chg60", "oi_btc_z300"):
            np.testing.assert_array_equal(fa[key][:351], fb[key][:351])

    def test_production_model_and_legacy_keys_invariance_with_scorer(self):
        """本番モデル出力 (p1/p5) および既存特徴量・GOLD_RULE 採点が完全不変であること。"""
        rows17 = _make_synthetic_rows(n=700, cols=17, seed=2026)
        rows5 = [r[:5] for r in rows17]
        rows11 = [r[:11] for r in rows17]
        rows16 = [r[:16] for r in rows17]

        f5 = F.build_features(rows5)
        f11 = F.build_features(rows11)
        f16 = F.build_features(rows16)
        f17 = F.build_features(rows17)

        legacy_base = (
            "t", "close", "w1", "w5", "dir1_up", "dir5_up", "clv", "ret1m",
            "exhausted", "dir_agree", "sustained", "bb_z20", "vol_ratio",
            "ret_3m", "ret_5m", "regime_id",
        )
        for key in legacy_base:
            np.testing.assert_array_equal(f5[key], f11[key])
            np.testing.assert_array_equal(f5[key], f16[key])
            np.testing.assert_array_equal(f5[key], f17[key])

        legacy_p1 = ("taker_ratio", "taker_z300", "trades_ratio60", "ats_ratio300", "basis", "basis_z60")
        for key in legacy_p1:
            np.testing.assert_array_equal(f11[key], f16[key])
            np.testing.assert_array_equal(f11[key], f17[key])

        legacy_p2 = (
            "oi_chg60", "oi_z300", "tt_ls_z300", "taker_ls_z300",
            "acct_ls_z300", "funding_bps", "funding_z300",
        )
        for key in legacy_p2:
            np.testing.assert_array_equal(f16[key], f17[key])

        # scorer.evaluate(GOLD_RULE / EXP_GOLD_RULE) が 5列/17列で完全一致
        for rule in (S.GOLD_RULE, S.EXP_GOLD_RULE):
            res5 = S.evaluate(f5, rule, strict_time=True)
            res17 = S.evaluate(f17, rule, strict_time=True)
            self.assertEqual(
                (res5["n"], res5["wins"], res5["losses"], res5["fires"]),
                (res17["n"], res17["wins"], res17["losses"], res17["fires"]),
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
