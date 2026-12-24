#!/usr/bin/env python3
"""
Unit tests for Sakiyomi v6 Engine (stdlib unittest only).

Covers:
1. Frozen model golden vector (fixed 300-bar sequence -> exact p_up & confidence_pct)
   and absence of p_down / p_tie in signal/2 payload
2. Multi-tier latch separation (BASE fires -> GOLD not starved during active/cooldown,
   including BASE + 247s -> GOLD fires cleanly; BASE yields while GOLD active/cooldown)
3. Cooldown 180s enforcement (same-tier suppressed inside 180s, allowed at >=180s)
4. Quiet hours (00:00-07:00 JST): recording & settlement continue, notification suppressed
5. Settlement strict inequality (tie = LOSS for both UP and DOWN)
6. Append-only ledger (UPDATE/DELETE rejected by triggers, hash chain verification)
7. Restart recovery (pending 1m and 5m EXP signals restored & settled after new engine instance)
8. EXP 8 rules + 5m +300s settlement + shadow reason classification
9. Drift detection (n >= 30 and |gap| > 5.0pt)
10. 3-stream EVAL recording and compare.py smoke check
11. Optional read-only +7s 1s DB reference (returns null when unset/missing, reads ro when present)
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from typing import List, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sakiyomi_engine as eng  # noqa: E402


def make_synthetic_candles(
    count: int = 300,
    start_open_ms: int = 1_766_500_020_000,  # 60s aligned
    base_price: float = 95000.0,
    mode: str = "golden",
) -> List[eng.Candle]:
    candles: List[eng.Candle] = []
    px = base_price
    for i in range(count):
        open_ms = start_open_ms + i * 60_000
        if mode == "golden":
            # Deterministic oscillating series exercising all features & vol_ratio
            step = 18.0 * math.sin(i * 0.17) + 9.0 * math.cos(i * 0.41) - 1.5
            o = px
            c = px + step
            h = max(o, c) + 12.0 + (i % 7) * 2.5
            l = min(o, c) - 10.0 - (i % 5) * 3.0
            v = 10.0 + (i % 11) * 1.3
            px = c
        elif mode == "flat":
            o = c = base_price
            h = base_price + 10.0
            l = base_price - 10.0
            v = 10.0
        else:
            raise ValueError(f"Unknown mode: {mode}")
        candles.append(eng.Candle(open_time_ms=open_ms, open=o, high=h, low=l, close=c, volume=v))
    return candles


def make_model_output(
    direction: str = "UP",
    conf_pct: float = 58.0,
    price: float = 95000.0,
    high_vol: bool = False,
    clv: float = 0.2,
    ret_1m: float = 0.0005,
    vol_ratio: float = 1.0,
    bar_open_ms: int = 1_766_500_020_000,
) -> eng.ModelOutput:
    p_up = conf_pct / 100.0 if direction == "UP" else 1.0 - conf_pct / 100.0
    return eng.ModelOutput(
        price=price,
        p_up=p_up,
        direction=direction,
        confidence_pct=conf_pct,
        high_vol=high_vol,
        logit=0.0,
        clv=clv,
        ret_1m=ret_1m,
        vol_ratio=vol_ratio,
        bar_open_ms=bar_open_ms,
    )


def jst_epoch_ms(year: int, month: int, day: int, hour: int, minute: int, second: int = 0) -> int:
    jst = dt.timezone(dt.timedelta(hours=9))
    return int(dt.datetime(year, month, day, hour, minute, second, tzinfo=jst).timestamp() * 1000)


class TestFrozenModel(unittest.TestCase):
    def test_golden_vector_1m_and_5m(self) -> None:
        candles = make_synthetic_candles(count=300, mode="golden")
        p1 = eng.analyze_candles(candles, is_1m=True, round_pct_2=False)
        p5 = eng.analyze_candles(candles, is_1m=False, round_pct_2=False)

        # Golden values cross-verified against ModelEngine.java (12-decimal parity):
        # JAVA 1m: dir=DOWN conf=52.059273622811 highVol=false logit=-0.094780201000
        # JAVA 5m: dir=UP   conf=50.130088638691 highVol=false logit=0.005984090882
        self.assertAlmostEqual(p1.p_up, 0.479407263771887, places=11)
        self.assertAlmostEqual(p1.logit, -0.094780201000, places=10)
        self.assertEqual(p1.direction, "DOWN")
        self.assertAlmostEqual(p1.confidence_pct, 52.059273622811, places=9)
        self.assertAlmostEqual(p5.p_up, 0.5013008863869087, places=11)
        self.assertAlmostEqual(p5.logit, 0.005984090882, places=10)
        self.assertEqual(p5.direction, "UP")
        self.assertAlmostEqual(p5.confidence_pct, 50.130088638691, places=9)

        # Determinism check: adding older candles beyond 300 must not change result
        older = make_synthetic_candles(count=20, start_open_ms=candles[0].open_time_ms - 20 * 60_000, mode="flat")
        p1_ext = eng.analyze_candles(older + candles, is_1m=True, round_pct_2=False)
        self.assertAlmostEqual(p1.p_up, p1_ext.p_up, places=12)

    def test_flat_series_matches_bias_only(self) -> None:
        candles = make_synthetic_candles(count=300, mode="flat")
        p1 = eng.analyze_candles(candles, is_1m=True)
        # Recompute z directly from frozen MU/SD/W/B when returns=0, bb_z20=0, clv=0,
        # range_pct=20/95000, vol_ratio=1.0
        feats = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 20.0 / 95000.0, 1.0)
        z = eng.B_1M
        for f, m, s, w in zip(feats, eng.MU_1M, eng.SD_1M, eng.W_1M):
            norm = max(-4.0, min(4.0, (f - m) / s))
            z += w * norm
        expected_p_up = 1.0 / (1.0 + math.exp(-(z / eng.TEMP_NORMAL)))
        self.assertAlmostEqual(p1.p_up, expected_p_up, places=12)
        self.assertAlmostEqual(p1.confidence_pct, max(expected_p_up, 1.0 - expected_p_up) * 100.0, places=12)

    def test_signal2_has_no_p_down_or_p_tie(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = eng.EngineConfig(ledger_db_path=os.path.join(tmp, "ledger.sqlite3"), dry_run=True)
            engine = eng.SakiyomiEngine(cfg)
            try:
                p1 = make_model_output(direction="UP", conf_pct=58.12)
                p5 = make_model_output(direction="UP", conf_pct=55.40)
                payload = engine._build_signal2_payload(
                    event_id="ev1",
                    stream=eng.STREAM_NOTIFY,
                    now_ms=1_766_500_080_000,
                    p1=p1,
                    p5=p5,
                    sustained_2m=True,
                    tier_label="GOLD_SUSTAINED",
                    latch_group_id="1m_GOLD",
                    priority="HIGH",
                    horizon_label="1m",
                    horizon_sec=60,
                    target_open_ms=1_766_500_080_000,
                    model_tag="frozen_v3.2_bn",
                    source="Binance",
                )
                self.assertIn("p_up", payload)
                self.assertIn("confidence_pct", payload)
                self.assertNotIn("p_down", payload)
                self.assertNotIn("p_tie", payload)
                self.assertEqual(payload["schema"], "signal/2")
            finally:
                engine.close()


class TestLatchAndCooldown(unittest.TestCase):
    def test_latch_separation_base_247s_gold_no_starvation(self) -> None:
        latch = eng.MultiTierLatch(cooldown_sec=180)
        p_base = make_model_output(direction="UP", conf_pct=56.4)
        p_gold = make_model_output(direction="UP", conf_pct=58.1)
        p5 = make_model_output(direction="UP", conf_pct=54.8)

        t0 = 1_766_500_000_000
        # t=0: BASE fires
        slot, reason = latch.decide(t0, gold_hit=False, base_hit=True, p1=p_base)
        self.assertIsNotNone(slot)
        self.assertEqual(slot.tier_label, "BASELINE")
        self.assertIsNone(reason)
        latch.mark_active(slot, "ev_base_0", p_base, p5, t0, t0 + 60_000, t0 + 67_000)

        # t=30s (while BASE is still active): GOLD is NOT starved!
        self.assertTrue(latch.is_gold_ready(t0 + 30_000))
        self.assertFalse(latch.is_base_ready(t0 + 30_000))

        # BASE settles at t=67s (7s delay + 60s horizon)
        latch.mark_settled("ev_base_0", t0 + 67_000)

        # t=120s (inside BASE 180s cooldown): BASE blocked, GOLD ready!
        slot_b, reason_b = latch.decide(t0 + 120_000, gold_hit=False, base_hit=True, p1=p_base)
        self.assertIsNone(slot_b)
        self.assertEqual(reason_b, "cooldown")
        self.assertTrue(latch.is_gold_ready(t0 + 120_000))

        # t=247s (67s settle + 180s cooldown): GOLD fires without starvation
        slot_g, reason_g = latch.decide(t0 + 247_000, gold_hit=True, base_hit=True, p1=p_gold)
        self.assertIsNotNone(slot_g)
        self.assertEqual(slot_g.tier_label, "GOLD_SUSTAINED")
        self.assertIsNone(reason_g)
        latch.mark_active(slot_g, "ev_gold_247", p_gold, p5, t0 + 247_000, t0 + 307_000, t0 + 314_000)

        # While GOLD is active (t=260s), BASE yields
        self.assertFalse(latch.is_base_ready(t0 + 260_000))
        # GOLD settles at t=314s -> at t=400s (86s after settle < 180s) both GOLD and BASE blocked
        latch.mark_settled("ev_gold_247", t0 + 314_000)
        self.assertFalse(latch.is_gold_ready(t0 + 400_000))
        self.assertFalse(latch.is_base_ready(t0 + 400_000))
        # At t=494s (180s after GOLD settle), both ready again
        self.assertTrue(latch.is_gold_ready(t0 + 494_000))
        self.assertTrue(latch.is_base_ready(t0 + 494_000))

    def test_cooldown_180s_exact_boundary(self) -> None:
        latch = eng.MultiTierLatch(cooldown_sec=180)
        p_base = make_model_output(direction="DOWN", conf_pct=56.2)
        p5 = make_model_output(direction="DOWN", conf_pct=53.5)
        t0 = 1_766_500_000_000
        slot, _ = latch.decide(t0, False, True, p_base)
        latch.mark_active(slot, "ev1", p_base, p5, t0, t0 + 60_000, t0 + 60_000)
        latch.mark_settled("ev1", t0 + 60_000)

        self.assertFalse(latch.is_base_ready(t0 + 60_000 + 179_999))
        self.assertTrue(latch.is_base_ready(t0 + 60_000 + 180_000))


class TestSettlementAndLedger(unittest.TestCase):
    def test_tie_is_loss(self) -> None:
        self.assertTrue(eng.is_win_strict("UP", 95000.0, 95000.01))
        self.assertFalse(eng.is_win_strict("UP", 95000.0, 95000.0))
        self.assertFalse(eng.is_win_strict("UP", 95000.0, 94999.99))

        self.assertTrue(eng.is_win_strict("DOWN", 95000.0, 94999.99))
        self.assertFalse(eng.is_win_strict("DOWN", 95000.0, 95000.0))
        self.assertFalse(eng.is_win_strict("DOWN", 95000.0, 95000.01))

    def test_ledger_append_only_and_hash_chain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "ledger.sqlite3")
            ledger = eng.SignalLedger(db)
            try:
                ledger.append("e1", "EVAL", eng.STREAM_SYSTEM, 1_766_500_000_000, {"a": 1})
                ledger.append("e2", "STATUS", eng.STREAM_SYSTEM, 1_766_500_060_000, {"b": 2})

                with self.assertRaises(sqlite3.IntegrityError):
                    ledger.conn.execute("UPDATE events SET stream='hacked' WHERE event_id='e1'")
                with self.assertRaises(sqlite3.IntegrityError):
                    ledger.conn.execute("DELETE FROM events WHERE event_id='e1'")

                ok, count, errors = ledger.verify_chain()
                self.assertTrue(ok)
                self.assertEqual(count, 2)
                self.assertEqual(errors, [])
            finally:
                ledger.close()

    def test_quiet_hours_records_and_still_sends_notify(self) -> None:
        # 03:00 JST is inside quiet hours (00:00-07:00 JST)
        now_ms = jst_epoch_ms(2026, 12, 24, 3, 0, 2)
        self.assertTrue(eng.is_quiet_hours_jst(now_ms, 0, 7))
        # 07:00 JST is outside quiet hours
        day_ms = jst_epoch_ms(2026, 12, 24, 7, 0, 2)
        self.assertFalse(eng.is_quiet_hours_jst(day_ms, 0, 7))

        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "ledger.sqlite3")
            # Force evaluate_stream_model to return a GOLD hit using monkeypatch
            candles = make_synthetic_candles(count=300, start_open_ms=now_ms - 301 * 60_000)
            cfg = eng.EngineConfig(
                ledger_db_path=db,
                enable_ntfy=True,
                dry_run=False,
                ntfy_topic="test-topic-never-sent",
            )
            sent_calls: List[str] = []
            orig_eval = eng.evaluate_stream_model

            def fake_eval(cs, round_pct_2=False):
                last_ms = cs[-1].open_time_ms
                return {
                    "p1": make_model_output("UP", 58.2, cs[-1].close, bar_open_ms=last_ms),
                    "prev_p1": make_model_output("UP", 56.0, cs[-2].close, bar_open_ms=cs[-2].open_time_ms),
                    "p5": make_model_output("UP", 54.8, cs[-1].close, bar_open_ms=last_ms),
                    "agree": True,
                    "non_exhausted": True,
                    "sustained_2m": True,
                    "gold_hit": True,
                    "base_hit": True,
                }

            eng.evaluate_stream_model = fake_eval
            try:
                engine = eng.SakiyomiEngine(
                    cfg,
                    binance_fetcher=lambda: candles,
                    coinbase_fetcher=lambda: (candles, "Coinbase"),
                    sec1_reader=lambda _ts: None,
                )
                engine.notifier.send_json_event = lambda **kw: (sent_calls.append(kw["title"]), (True, "mock"))[1]
                try:
                    res = engine.run_cycle(now_ms=now_ms)
                    # Quiet hours: SIGNAL is recorded AND sent; the app toggle
                    # decides whether to notify (server must not suppress).
                    self.assertEqual(res["eval"]["notify_action"], "notified")
                    self.assertEqual(len(res["emitted_signals"]), 1)
                    self.assertNotEqual(res["emitted_signals"][0]["priority"], "SILENT_LOG")
                    self.assertTrue(res["emitted_signals"][0]["quiet_suppressed"])
                    signal_sent = [t for t in sent_calls if "GOLD_SUSTAINED" in t or "BASELINE" in t]
                    self.assertEqual(len(signal_sent), 1)
                finally:
                    engine.close()
            finally:
                eng.evaluate_stream_model = orig_eval

    def test_restart_recovery_settles_pending_1m_and_5m(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "ledger.sqlite3")
            t0 = (jst_epoch_ms(2026, 12, 24, 12, 0, 0) // 60_000) * 60_000
            bar_open = t0 - 60_000  # closed at t0

            # Engine #1 inserts a pending 1m notify_candidate SIGNAL and a pending 5m EXP_C5 SIGNAL
            cfg = eng.EngineConfig(ledger_db_path=db, dry_run=True)
            e1 = eng.SakiyomiEngine(cfg, binance_fetcher=lambda: [], coinbase_fetcher=lambda: ([], "Coinbase"))
            e1.ledger.append(
                event_id="sig_1m_test",
                event_type="SIGNAL",
                stream=eng.STREAM_NOTIFY,
                epoch_ms=t0 + 2000,
                payload={
                    "schema": "signal/2",
                    "event_type": "SIGNAL",
                    "event_id": "sig_1m_test",
                    "anchor_price": 95000.0,
                    "anchor_bar_open_ms": bar_open,
                    "target_open_ms": t0,
                    "expires_at_ms": t0 + 62_000,
                    "confidence_pct": 58.0,
                    "p_up": 0.58,
                },
                tier_label="GOLD_SUSTAINED",
                direction="UP",
                horizon_label="1m",
            )
            e1.ledger.append(
                event_id="sig_5m_exp_test",
                event_type="SIGNAL",
                stream=eng.STREAM_WORKER_COMPAT,
                epoch_ms=t0 + 2000,
                payload={
                    "schema": "signal/2",
                    "event_type": "SIGNAL",
                    "event_id": "sig_5m_exp_test",
                    "anchor_price": 95000.0,
                    "anchor_bar_open_ms": t0,
                    "target_open_ms": t0 + 240_000,  # closes at t0 + 300_000
                    "expires_at_ms": t0 + 302_000,
                    "confidence_pct": 57.8,
                    "p_up": 0.578,
                },
                tier_label="EXP_C5",
                direction="UP",
                horizon_label="5m",
            )
            e1.close()

            # Simulate restart: Engine #2 at t0 + 65s settles ONLY 1m; 5m remains pending
            e2 = eng.SakiyomiEngine(
                cfg,
                binance_fetcher=lambda: [],
                coinbase_fetcher=lambda: ([], "Coinbase"),
                sec1_reader=lambda _ts: None,
            )
            try:
                bn_bars = [eng.Candle(t0, 95000.0, 95050.0, 94990.0, 95040.0, 1.0)]
                cb_bars = [
                    eng.Candle(t0, 95000.0, 95050.0, 94990.0, 95040.0, 1.0),
                    eng.Candle(t0 + 240_000, 95010.0, 95020.0, 94980.0, 95000.0, 1.0),  # tie => LOSS
                ]
                s1 = e2.settle_pending(t0 + 65_000, bn_bars, cb_bars)
                self.assertEqual(len(s1), 1)
                self.assertEqual(s1[0]["parent_event_id"], "sig_1m_test")
                self.assertTrue(s1[0]["won"])
                self.assertIsNone(s1[0]["anchor_7s"])
                self.assertIsNone(s1[0]["exit_7s"])
                self.assertIsNone(s1[0]["won_7s"])

                # Now at t0 + 305s, 5m EXP_C5 settles (tie => LOSS)
                s2 = e2.settle_pending(t0 + 305_000, bn_bars, cb_bars)
                self.assertEqual(len(s2), 1)
                self.assertEqual(s2[0]["parent_event_id"], "sig_5m_exp_test")
                self.assertFalse(s2[0]["won"])

                self.assertEqual(len(e2.ledger.get_pending_signals()), 0)
                ok, count, _ = e2.ledger.verify_chain()
                self.assertTrue(ok)
                self.assertEqual(count, 4)
            finally:
                e2.close()


class TestExpAndDriftAndCompare(unittest.TestCase):
    def test_exp_8_rules_and_shadow_reasons(self) -> None:
        # All 8 EXP rules match simultaneously
        res_all = {
            "p1": make_model_output("UP", 58.6, ret_1m=0.0010, vol_ratio=1.10, high_vol=False, clv=0.3),
            "p5": make_model_output("UP", 58.2),
            "agree": True,
            "non_exhausted": True,
            "sustained_2m": True,
            "gold_hit": True,
            "base_hit": True,
        }
        e1m, e5m, sh = eng.evaluate_worker_exp_rules(res_all)
        self.assertEqual(
            set(e1m),
            {"EXP_GOLD", "EXP_LOWVOL57", "EXP_SUSTAINED", "EXP_C4", "EXP_C1", "EXP_C2"},
        )
        self.assertEqual(set(e5m), {"EXP_C5", "EXP_5M_GOLD"})
        self.assertIsNone(sh)

        # Not sustained shadow reason
        res_ns = {
            **res_all,
            "sustained_2m": False,
            "gold_hit": False,
        }
        _, _, sh_ns = eng.evaluate_worker_exp_rules(res_ns)
        self.assertEqual(sh_ns, "not_sustained")

        # Exhausted shadow reason
        res_exh = {
            **res_all,
            "non_exhausted": False,
            "gold_hit": False,
        }
        e1m_x, e5m_x, sh_exh = eng.evaluate_worker_exp_rules(res_exh)
        self.assertEqual(e1m_x, [])
        self.assertEqual(e5m_x, [])
        self.assertEqual(sh_exh, "exhausted")

        # No MTF agree shadow reason
        res_mtf = {
            **res_all,
            "agree": False,
            "gold_hit": False,
        }
        _, _, sh_mtf = eng.evaluate_worker_exp_rules(res_mtf)
        self.assertEqual(sh_mtf, "no_mtf_agree")

        # Below gold shadow reason
        res_bg = {
            **res_all,
            "p1": make_model_output("UP", 56.5),
            "p5": make_model_output("UP", 54.2),
            "gold_hit": False,
        }
        _, _, sh_bg = eng.evaluate_worker_exp_rules(res_bg)
        self.assertEqual(sh_bg, "below_gold")

    def test_drift_detection_threshold(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "ledger.sqlite3")
            ledger = eng.SignalLedger(db)
            try:
                base_ms = 1_766_500_000_000
                # 29 samples -> no alert yet (n < 30)
                for i in range(29):
                    eid = f"s{i}"
                    ledger.append(eid, "SIGNAL", eng.STREAM_NOTIFY, base_ms + i * 1000, {"confidence_pct": 58.0}, tier_label="BASELINE", direction="UP", horizon_label="1m")
                    ledger.append(f"{eid}_t", "SETTLEMENT", eng.STREAM_NOTIFY, base_ms + i * 1000 + 500, {"won": False}, parent_event_id=eid, tier_label="BASELINE", direction="UP", horizon_label="1m", won=False)
                d29 = ledger.check_drift(eng.STREAM_NOTIFY, min_samples=30, gap_threshold_pt=5.0)
                self.assertFalse(d29["alert"])
                self.assertEqual(d29["n"], 29)

                # 30th sample -> actual 0% vs expected 58% -> |gap|=58 > 5 -> alert!
                ledger.append("s29", "SIGNAL", eng.STREAM_NOTIFY, base_ms + 29_000, {"confidence_pct": 58.0}, tier_label="BASELINE", direction="UP", horizon_label="1m")
                ledger.append("s29_t", "SETTLEMENT", eng.STREAM_NOTIFY, base_ms + 29_500, {"won": False}, parent_event_id="s29", tier_label="BASELINE", direction="UP", horizon_label="1m", won=False)
                d30 = ledger.check_drift(eng.STREAM_NOTIFY, min_samples=30, gap_threshold_pt=5.0)
                self.assertTrue(d30["alert"])
                self.assertEqual(d30["n"], 30)
                self.assertAlmostEqual(d30["gap_pt"], -58.0, places=2)
            finally:
                ledger.close()

    def test_3stream_eval_and_compare_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "ledger.sqlite3")
            now_ms = jst_epoch_ms(2026, 12, 24, 15, 0, 2)
            bn = make_synthetic_candles(count=302, start_open_ms=now_ms - 303 * 60_000, base_price=95000.0)
            cb = make_synthetic_candles(count=302, start_open_ms=now_ms - 302 * 60_000, base_price=95010.0)
            cfg = eng.EngineConfig(ledger_db_path=db, dry_run=True)
            engine = eng.SakiyomiEngine(
                cfg,
                binance_fetcher=lambda: bn,
                coinbase_fetcher=lambda: (cb, "Coinbase"),
                sec1_reader=lambda _ts: None,
            )
            try:
                res = engine.run_cycle(now_ms=now_ms, force_status=True)
                streams = res["eval"]["streams"]
                self.assertTrue(streams[eng.STREAM_NOTIFY]["ok"])
                self.assertTrue(streams[eng.STREAM_CB_CLOSED]["ok"])
                self.assertTrue(streams[eng.STREAM_WORKER_COMPAT]["ok"])
            finally:
                engine.close()

            compare_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "compare.py")
            proc = subprocess.run(
                [sys.executable, compare_py, "--ledger", db, "--days", "7"],
                capture_output=True,
                text=True,
                check=True,
            )
            rep = json.loads(proc.stdout)
            self.assertEqual(rep["schema"], "compare/1")
            self.assertTrue(rep["chain"]["ok"])
            self.assertEqual(rep["eval_comparison"]["eval_cycles"], 1)

    def test_sec1_readonly_lookup(self) -> None:
        self.assertIsNone(eng.read_sec1_price_readonly("", 1_766_500_000))
        self.assertIsNone(eng.read_sec1_price_readonly("/nonexistent/sec1.sqlite3", 1_766_500_000))
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "sec1.sqlite3")
            conn = sqlite3.connect(p)
            conn.execute("CREATE TABLE ticks (ts_sec INTEGER, close REAL)")
            conn.execute("INSERT INTO ticks VALUES (1766500007, 95123.45)")
            conn.commit()
            conn.close()
            self.assertAlmostEqual(eng.read_sec1_price_readonly(p, 1766500007), 95123.45, places=2)


class TestNtfyDualSend(unittest.TestCase):
    """Dual-send mirror (NTFY_SECONDARY_URL): auth isolation + failure rules."""

    def _notifier(self, secondary: str = "https://ntfy.sh") -> eng.NtfyNotifier:
        cfg = eng.EngineConfig(
            ntfy_server_url="http://127.0.0.1:2586",
            ntfy_secondary_url=secondary,
            ntfy_topic="test-topic-never-sent",
            ntfy_token="test-token-never-sent",
            enable_ntfy=True,
            dry_run=False,
        )
        return eng.NtfyNotifier(cfg)

    def test_dual_send_both_and_auth_only_on_primary(self) -> None:
        notifier = self._notifier()
        calls = []

        def fake_post(base_url, path, body, headers, timeout_sec, attempts):
            calls.append((base_url, path, dict(headers), timeout_sec, attempts))
            return 200

        notifier._post = fake_post  # type: ignore[method-assign]
        ok, reason = notifier.send_json_event(
            "t", {"event_type": "STATUS", "schema": "status/1"}, ntfy_priority="min"
        )
        self.assertTrue(ok)
        self.assertEqual(reason, "http_200;secondary=http_200")
        self.assertEqual([c[0] for c in calls], ["http://127.0.0.1:2586", "https://ntfy.sh"])
        self.assertIn("Authorization", calls[0][2])
        self.assertNotIn("Authorization", calls[1][2])
        # Secondary: single attempt, short timeout (must not stall the loop).
        self.assertEqual(calls[1][4], 1)
        self.assertLessEqual(calls[1][3], eng.NtfyNotifier.SECONDARY_TIMEOUT_SEC)
        self.assertEqual(calls[0][4], 2)

    def test_secondary_attempted_when_primary_fails(self) -> None:
        notifier = self._notifier()
        seen = []

        def fake_post(base_url, path, body, headers, timeout_sec, attempts):
            seen.append(base_url)
            if "127.0.0.1" in base_url:
                raise OSError("connection refused (test)")
            return 200

        notifier._post = fake_post  # type: ignore[method-assign]
        ok, reason = notifier.send_json_event("t", {"event_type": "SIGNAL"})
        self.assertFalse(ok)  # bool is the primary outcome only
        self.assertEqual(seen, ["http://127.0.0.1:2586", "https://ntfy.sh"])
        self.assertIn("secondary=http_200", reason)

    def test_secondary_failure_does_not_mask_primary(self) -> None:
        notifier = self._notifier()

        def fake_post(base_url, path, body, headers, timeout_sec, attempts):
            return 429 if "ntfy.sh" in base_url else 200

        notifier._post = fake_post  # type: ignore[method-assign]
        ok, reason = notifier.send_json_event("t", {"event_type": "STATUS"})
        self.assertTrue(ok)
        self.assertEqual(reason, "http_200;secondary=http_429")

    def test_no_secondary_keeps_legacy_reason(self) -> None:
        notifier = self._notifier(secondary="")
        calls = []
        notifier._post = lambda *a: (calls.append(a), 200)[1]  # type: ignore[method-assign]
        ok, reason = notifier.send_json_event("t", {"event_type": "STATUS"})
        self.assertTrue(ok)
        self.assertEqual(reason, "http_200")
        self.assertEqual(len(calls), 1)

    def test_env_secondary_url_and_status_interval(self) -> None:
        old = {k: os.environ.get(k) for k in ("NTFY_SECONDARY_URL", "STATUS_INTERVAL_SEC")}
        try:
            os.environ["NTFY_SECONDARY_URL"] = "https://ntfy.sh/"
            os.environ["STATUS_INTERVAL_SEC"] = "60"
            cfg = eng.EngineConfig.from_env()
            self.assertEqual(cfg.ntfy_secondary_url, "https://ntfy.sh")
            self.assertEqual(cfg.status_interval_sec, 60)
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_post_supports_plain_http_primary(self) -> None:
        # Self-hosted primary is http://127.0.0.1:2586; the old _post was
        # HTTPSConnection-only and could not reach it at all.
        import http.server
        import threading

        received = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                received["path"] = self.path
                received["auth"] = self.headers.get("Authorization")
                received["body"] = self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args):  # silence
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            cfg = eng.EngineConfig(
                ntfy_server_url=f"http://127.0.0.1:{server.server_address[1]}",
                ntfy_topic="test-topic-never-sent",
                ntfy_token="test-token-never-sent",
                enable_ntfy=True,
                dry_run=False,
            )
            ok, reason = eng.NtfyNotifier(cfg).send_json_event(
                "t", {"event_type": "STATUS", "schema": "status/1"}
            )
            self.assertTrue(ok)
            self.assertEqual(reason, "http_200")
            self.assertEqual(received["path"], "/test-topic-never-sent")
            self.assertTrue(str(received["auth"]).startswith("Bearer "))
            self.assertEqual(json.loads(received["body"])["schema"], "status/1")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
