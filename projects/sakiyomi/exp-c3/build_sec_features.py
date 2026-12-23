#!/usr/bin/env python3
"""Exp-C3: vision aggTrades 秒波形特徴量ビルダー (発見窓2026-01-01..08-31のみ).

各1分バー [t, t+60s) 内の約定だけから特徴量を作る (判定時刻=バー確定時刻 t+60s、
エントリー close[i] と同時点で利用可能)。未来の約定は一切使わない。
metrics由来列は使わない (create_time未来参照リーク前科のため全面除外)。
is_buyer_maker=True は成行売り (sell taker)。
"""
import os, sys, json, hashlib
from datetime import date, timedelta
from multiprocessing import Pool
import numpy as np
import pandas as pd

CACHE = os.path.expanduser("~/workspace/sakiyomi-btc-alert/tier-s/vision_cache")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sec_features_202601_08.npz")
START, END = date(2026, 1, 1), date(2026, 8, 31)
HOLDOUT_START = date(2026, 9, 1)

FEATURES = [
    "sec_imb_last5", "sec_imb_last10", "sec_imb_last15", "sec_imb_last30",
    "sec_imb_first30", "sec_imb_slope", "sec_flow_accel",
    "sec_large_imb_last15", "sec_large_imb_60",
    "sec_vol_share_last10", "sec_cnt_share_last10", "sec_burst_max1s",
    "sec_ret_last10_bps", "sec_ret_last30_bps", "sec_ret_first30_bps",
    "sec_close_vs_vwap_bps", "sec_range_bps", "sec_active_ratio",
    "sec_last_trade_age", "sec_vol_log",
]
SIGNED = [f for f in FEATURES if f not in (
    "sec_vol_share_last10", "sec_cnt_share_last10", "sec_burst_max1s",
    "sec_range_bps", "sec_active_ratio", "sec_last_trade_age", "sec_vol_log")]


def imb(buy, sell):
    tot = buy + sell
    return np.divide(buy - sell, tot, out=np.zeros_like(tot, dtype=float), where=tot > 0)


def day_features(day_iso):
    d = date.fromisoformat(day_iso)
    assert d < HOLDOUT_START, f"holdout refused {day_iso}"
    path = os.path.join(CACHE, f"BTCUSDT-aggTrades-{day_iso}.zip")
    df = pd.read_csv(path, usecols=["price", "quantity", "transact_time", "is_buyer_maker"])
    day_start_ms = int(pd.Timestamp(day_iso, tz="UTC").timestamp() * 1000)
    ts = df["transact_time"].values.astype(np.int64)
    assert ts.min() >= day_start_ms and ts.max() < day_start_ms + 86400000, day_iso
    minute = ((ts - day_start_ms) // 60000).astype(int)          # 0..1439
    sec = (((ts - day_start_ms) % 60000) // 1000).astype(int)    # 0..59
    bin5 = sec // 5                                              # 0..11
    qty = df["quantity"].values
    px = df["price"].values
    is_sell = df["is_buyer_maker"].values.astype(bool)
    buy_q = np.where(is_sell, 0.0, qty)
    sell_q = np.where(is_sell, qty, 0.0)
    large = qty >= 1.0
    lb = np.where(large & ~is_sell, qty, 0.0)
    ls = np.where(large & is_sell, qty, 0.0)

    M, B = 1440, 12
    idx = minute * B + bin5
    def agg(vals):
        return np.bincount(idx, weights=vals, minlength=M * B).reshape(M, B)
    buy, sell = agg(buy_q), agg(sell_q)
    lbuy, lsell = agg(lb), agg(ls)
    cnt = agg(np.ones(len(df)))
    notion = agg(px * qty)
    vol = buy + sell
    vwap = np.divide(notion, vol, out=np.zeros_like(vol), where=vol > 0)

    # 1秒バースト: max |signed 1s| / 分出来高
    idx1 = minute * 60 + sec
    signed1 = np.bincount(idx1, weights=buy_q - sell_q, minlength=M * 60).reshape(M, 60)
    cnt1 = np.bincount(idx1, minlength=M * 60).reshape(M, 60)
    tot_vol = vol.sum(1)
    burst = np.divide(np.abs(signed1).max(1), tot_vol,
                      out=np.zeros(M), where=tot_vol > 0)
    active = (cnt1 > 0).mean(1)
    last_active = np.where(cnt1 > 0, np.arange(60)[None, :], -1).max(1)
    age = np.where(last_active >= 0, 59 - last_active, 60).astype(float)

    # 分内価格レンジ・最終価格 (時刻順なので各分の最後の行)
    px_max = np.full(M, -np.inf); np.maximum.at(px_max, minute, px)
    px_min = np.full(M, np.inf); np.minimum.at(px_min, minute, px)
    assert np.all(np.diff(ts) >= 0), f"ts not sorted {day_iso}"
    last_px = np.zeros(M); last_px[minute] = px  # 時刻昇順の後勝ち=最後の約定
    has = tot_vol > 0
    rng = np.where(has, (px_max - px_min) / np.where(px_min > 0, px_min, 1) * 1e4, 0.0)
    minute_vwap = np.divide(notion.sum(1), tot_vol, out=np.zeros(M), where=tot_vol > 0)
    close_vs_vwap = np.where(has & (minute_vwap > 0),
                             (last_px - minute_vwap) / minute_vwap * 1e4, 0.0)

    def seg_imb(a, b, x=buy, y=sell):  # bins [a,b)
        return imb(x[:, a:b].sum(1), y[:, a:b].sum(1))
    def seg_ret(a, b):  # 区間VWAPの変化 bps (前半区間→後半区間ではなく区間内始点比は取れないため
        # 区間VWAP / 分全体VWAP - 1 を使う: 正=区間価格が分平均より上)
        v = np.divide(notion[:, a:b].sum(1), vol[:, a:b].sum(1),
                      out=np.zeros(M), where=vol[:, a:b].sum(1) > 0)
        return np.where((v > 0) & (minute_vwap > 0), (v / minute_vwap - 1) * 1e4, 0.0)

    tot_cnt = cnt.sum(1)
    feats = {
        "sec_imb_last5": seg_imb(11, 12),
        "sec_imb_last10": seg_imb(10, 12),
        "sec_imb_last15": seg_imb(9, 12),
        "sec_imb_last30": seg_imb(6, 12),
        "sec_imb_first30": seg_imb(0, 6),
        "sec_imb_slope": seg_imb(9, 12) - seg_imb(0, 3),
        "sec_flow_accel": seg_imb(9, 12) - seg_imb(6, 9),
        "sec_large_imb_last15": seg_imb(9, 12, lbuy, lsell),
        "sec_large_imb_60": seg_imb(0, 12, lbuy, lsell),
        "sec_vol_share_last10": np.divide(vol[:, 10:12].sum(1), tot_vol,
                                          out=np.zeros(M), where=tot_vol > 0),
        "sec_cnt_share_last10": np.divide(cnt[:, 10:12].sum(1), tot_cnt,
                                          out=np.zeros(M), where=tot_cnt > 0),
        "sec_burst_max1s": burst,
        "sec_ret_last10_bps": seg_ret(10, 12),
        "sec_ret_last30_bps": seg_ret(6, 12),
        "sec_ret_first30_bps": seg_ret(0, 6),
        "sec_close_vs_vwap_bps": close_vs_vwap,
        "sec_range_bps": rng,
        "sec_active_ratio": active,
        "sec_last_trade_age": age,
        "sec_vol_log": np.log1p(tot_vol),
    }
    X = np.column_stack([feats[f] for f in FEATURES]).astype(np.float32)
    return day_iso, X, tot_vol.astype(np.float64), tot_cnt.astype(np.float64)


def main():
    days, d = [], START
    while d <= END:
        days.append(d.isoformat()); d += timedelta(days=1)
    assert len(days) == 243
    with Pool(2) as pool:
        results = pool.map(day_features, days)
    results.sort(key=lambda r: r[0])
    X = np.vstack([r[1] for r in results])
    tot_vol = np.concatenate([r[2] for r in results])
    tot_cnt = np.concatenate([r[3] for r in results])
    assert X.shape == (349920, len(FEATURES)), X.shape
    assert np.isfinite(X).all()
    t0 = int(pd.Timestamp("2026-01-01", tz="UTC").timestamp() * 1000)
    t_ms = t0 + np.arange(349920, dtype=np.int64) * 60000
    assert t_ms.max() < 1788220800000
    np.savez_compressed(OUT, t_ms=t_ms, X=X, tot_vol=tot_vol, tot_cnt=tot_cnt,
                        features=np.array(FEATURES), signed=np.array(SIGNED))
    sha = hashlib.sha256(open(OUT, "rb").read()).hexdigest()
    print(json.dumps({"out": OUT, "shape": list(X.shape), "sha256": sha,
                      "zero_vol_bars": int((tot_vol == 0).sum())}))


if __name__ == "__main__":
    main()
