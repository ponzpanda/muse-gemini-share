#!/usr/bin/env python3
"""サキヨミ探索ループ用 特徴量モジュール。
- 本番モデル (1m/5m) は worker.js / ModelEngine.java と同一の固定重み実装 (検算済みの移植)。
- 統計量はすべてバー e 時点の [e-299..e] スライス内でのみ計算する (未来情報を使わない)。
- 第1フェーズ特徴量: Taker Buy Ratio / 取引回数比 / 平均約定サイズ比 / 先物-現物乖離。
"""
import math
import numpy as np

MU1 = np.array([-7.28e-06, -1.453e-05, -2.18e-05, -3.634e-05, -0.00010884,
                -0.06283831, -0.00978746, 0.00062202, 0.9637807])
SD1 = np.array([0.00064689, 0.00090668, 0.00110659, 0.00141581, 0.00248247,
                1.320083, 0.82562968, 0.00071012, 0.27315875])
W1 = np.array([-0.073309, 0.011477, -0.029699, -0.016102, -0.046568,
               0.020571, 0.113569, 0.032316, 0.008457])
B1 = -0.085426
MU5 = np.array([-6.46e-06, -1.126e-05, -0.00010736, -0.0002148, -0.05088734,
                -0.02228603, 0.96416627])
SD5 = np.array([0.00058562, 0.00105441, 0.00244444, 0.00348852, 1.29261678,
                0.82555761, 0.27380888])
W5 = np.array([-0.076683, -0.044739, -0.018931, -0.026813, -0.020501,
               0.077265, -0.030217])
B5 = -0.063525


def _rolling_std_sample(x, win):
    n = len(x)
    c = np.concatenate([[0.0], np.cumsum(x)])
    c2 = np.concatenate([[0.0], np.cumsum(x * x)])
    idx = np.arange(n)
    lo = idx - win + 1
    valid = lo >= 0
    s = np.where(valid, c[idx + 1] - c[np.maximum(lo, 0)], 0.0)
    s2 = np.where(valid, c2[idx + 1] - c2[np.maximum(lo, 0)], 0.0)
    mean = np.where(valid, s / win, 0.0)
    var = np.where(valid, (s2 - win * mean * mean) / (win - 1), np.nan)
    return np.sqrt(np.maximum(var, 0.0))


def _rolling_mean(x, win):
    n = len(x)
    c = np.concatenate([[0.0], np.cumsum(x)])
    idx = np.arange(n)
    lo = idx - win + 1
    valid = lo >= 0
    s = np.where(valid, c[idx + 1] - c[np.maximum(lo, 0)], 0.0)
    return np.where(valid, s / win, np.nan)


def _rolling_std_pop(x, win):
    m = _rolling_mean(x, win)
    m2 = _rolling_mean(x * x, win)
    return np.sqrt(np.maximum(m2 - m * m, 0.0))


def production_model(highs, lows, closes):
    """本番モデルと同一計算。p1, p5 (p_up) を返す。"""
    n = len(closes)
    c = np.asarray(closes, dtype=float)
    h = np.asarray(highs, dtype=float)
    lo = np.asarray(lows, dtype=float)
    rets = (c[1:] - c[:-1]) / c[:-1]
    rstd60 = _rolling_std_sample(rets, 60)
    csum = np.concatenate([[0.0], np.cumsum(c)])
    csum2 = np.concatenate([[0.0], np.cumsum(c * c)])
    idx = np.arange(n)
    lo19 = np.maximum(idx - 19, 0)
    m20 = (csum[idx + 1] - csum[lo19]) / 20.0
    v20 = (csum2[idx + 1] - csum2[lo19]) / 20.0 - m20 * m20
    std20 = np.sqrt(np.maximum(v20, 0.0))
    p1 = np.full(n, np.nan)
    p5 = np.full(n, np.nan)
    # 2026-12-09 追加 (Gemini 頻度相談への回答を受けた開放):
    # 本番モデル内部で既に計算済みの4量をそのまま返す (モデルと完全同一の値)。
    # いずれもバー e 時点の [e-299..e] / [e-19..e] 内のみで計算され、未来情報は使わない。
    bbz_arr = np.full(n, np.nan)
    volr_arr = np.full(n, np.nan)
    ret3_arr = np.full(n, np.nan)
    ret5_arr = np.full(n, np.nan)
    for e in range(299, n):
        c0 = c[e]
        ret1 = (c0 - c[e - 1]) / c[e - 1]
        ret2 = (c0 - c[e - 2]) / c[e - 2]
        ret3 = (c0 - c[e - 3]) / c[e - 3]
        ret5m_ = (c0 - c[e - 5]) / c[e - 5]
        ret15 = (c0 - c[e - 15]) / c[e - 15]
        ret30 = (c0 - c[e - 30]) / c[e - 30]
        bbz = (c0 - m20[e]) / std20[e] if std20[e] > 0 else 0.0
        rng = h[e] - lo[e]
        clv = ((c0 - lo[e]) - (h[e] - c0)) / rng if rng > 1e-9 else 0.0
        range_pct = rng / c0 if c0 > 0 else 0.0
        seg15 = rets[e - 15:e]
        seg60 = rets[e - 60:e]
        vol15 = float(np.std(seg15, ddof=1))
        vol60 = float(np.std(seg60, ddof=1))
        vol_ratio = vol15 / vol60 if vol60 > 1e-12 else 1.0
        hist = np.sort(rstd60[e - 240:e - 1])
        hv = vol60 > hist[int(239 * 0.75)]
        temp = 2.00 if hv else 1.15
        raw1 = np.array([ret1, ret2, ret3, ret5m_, ret15, bbz, clv, range_pct, vol_ratio])
        z1 = B1 + float(np.dot(W1, np.clip((raw1 - MU1) / SD1, -4, 4)))
        p1[e] = 1.0 / (1.0 + math.exp(-(z1 / temp)))
        raw5 = np.array([ret1, ret3, ret15, ret30, bbz, clv, vol_ratio])
        z5 = B5 + float(np.dot(W5, np.clip((raw5 - MU5) / SD5, -4, 4)))
        p5[e] = 1.0 / (1.0 + math.exp(-(z5 / temp)))
        bbz_arr[e] = bbz
        volr_arr[e] = vol_ratio
        ret3_arr[e] = ret3
        ret5_arr[e] = ret5m_
    return p1, p5, bbz_arr, volr_arr, ret3_arr, ret5_arr


# レジームしきい値 (2026-12-09 ユーザー決定で固定): 過去1440本 (24h) の
# 1m log リターン標準偏差 (トレーリング実現ボラ) を発見窓 (2026-01〜08) の
# 分布で 3 分位に割った境界。以後変更しない (結果を見て動かさない)。
REGIME_Q1 = 0.0004510270671641552
REGIME_Q2 = 0.000635727243283984


def build_features(rows):
    """rows: discovery JSON 形式 [t,o,h,l,c,vol,quoteVol,trades,takerBase,takerQuote,futClose]
    OHLC のみの場合は末尾5列が無くてもよい (その場合 第1フェーズ特徴量は NaN)。
    返り値: dict of np.array (バー e で参照可能な特徴量)。
    """
    arr = np.asarray(rows, dtype=float)
    t = arr[:, 0].astype(np.int64)
    h, l, c = arr[:, 2], arr[:, 3], arr[:, 4]
    n = len(c)
    p1, p5, bb_z20, vol_ratio, ret_3m, ret_5m = production_model(h, l, c)
    w1 = np.maximum(p1, 1 - p1) * 100.0
    w5 = np.maximum(p5, 1 - p5) * 100.0
    dir1 = p1 >= 0.5
    dir5 = p5 >= 0.5
    rng = h - l
    clv = np.where(rng > 1e-9, ((c - l) - (h - c)) / np.where(rng > 1e-9, rng, 1.0), 0.0)
    ret1 = np.zeros(n); ret1[1:] = (c[1:] - c[:-1]) / c[:-1]
    dir_sign = np.where(dir1, 1.0, -1.0)
    exhausted = ((clv * dir_sign > 0.85) | (np.abs(ret1) > 0.0022)).astype(float)
    dir_agree = (dir1 == dir5).astype(float)
    # レジーム ID (2026-12-09 追加): 0=LOW / 1=MID / 2=HIGH。
    # 過去1440本の実現ボラのみから因果的に決まる (バー e の未来は使わない)。
    logret = np.zeros(n); logret[1:] = np.log(c[1:] / c[:-1])
    _cs = np.concatenate([[0.0], np.cumsum(logret)])
    _cs2 = np.concatenate([[0.0], np.cumsum(logret * logret)])
    _idx = np.arange(n); _lo = np.maximum(_idx - 1440, 0); _cnt = _idx + 1 - _lo
    _m = (_cs[_idx + 1] - _cs[_lo]) / _cnt
    _v = (_cs2[_idx + 1] - _cs2[_lo]) / _cnt - _m * _m
    _rvol = np.sqrt(np.maximum(_v, 0.0))
    regime_id = np.where(_rvol <= REGIME_Q1, 0.0,
                         np.where(_rvol <= REGIME_Q2, 1.0, 2.0))
    sustained = np.zeros(n)
    prev_w1 = np.full(n, np.nan); prev_w1[1:] = w1[:-1]
    prev_dir1 = np.zeros(n, dtype=bool); prev_dir1[1:] = dir1[:-1]
    sustained[1:] = ((prev_dir1[1:] == dir1[1:]) & (prev_w1[1:] >= 55.0)).astype(float)
    feats = {
        "t": t, "close": c, "w1": w1, "w5": w5,
        "dir1_up": dir1.astype(float), "dir5_up": dir5.astype(float),
        "clv": clv, "ret1m": ret1, "exhausted": exhausted,
        "dir_agree": dir_agree, "sustained": sustained,
        # 2026-12-09 追加: 本番モデル内部量の開放 (平均回帰系の絞り込み用)。
        # bb_z20 = (終値 - 20本平均) / 20本母集団標準偏差、vol_ratio = 直近15本の
        # リターン標準偏差 / 直近60本の同値、ret_3m/ret_5m = 3分/5分リターン。
        "bb_z20": bb_z20, "vol_ratio": vol_ratio,
        "ret_3m": ret_3m, "ret_5m": ret_5m,
        # 2026-12-09 追加: ボラティリティ・レジーム (条件専用)。
        "regime_id": regime_id,
    }
    if arr.shape[1] >= 11:
        vol = arr[:, 5]; trades = arr[:, 7]; taker_base = arr[:, 8]; fut_c = arr[:, 10]
        taker_ratio = np.where(vol > 0, taker_base / np.where(vol > 0, vol, 1.0), 0.5)
        tr_mean300 = _rolling_mean(taker_ratio, 300); tr_std300 = _rolling_std_pop(taker_ratio, 300)
        taker_z300 = np.where(tr_std300 > 1e-12, (taker_ratio - tr_mean300) / np.where(tr_std300 > 1e-12, tr_std300, 1.0), 0.0)
        trades_ratio60 = trades / np.where(_rolling_mean(trades, 60) > 0, _rolling_mean(trades, 60), np.nan)
        ats = np.where(trades > 0, vol / np.where(trades > 0, trades, 1.0), 0.0)
        ats_ratio300 = ats / np.where(_rolling_mean(ats, 300) > 0, _rolling_mean(ats, 300), np.nan)
        basis = (fut_c - c) / c
        b_mean60 = _rolling_mean(basis, 60); b_std60 = _rolling_std_pop(basis, 60)
        basis_z60 = np.where(b_std60 > 1e-12, (basis - b_mean60) / np.where(b_std60 > 1e-12, b_std60, 1.0), 0.0)
        feats.update({
            "taker_ratio": taker_ratio, "taker_z300": taker_z300,
            "trades_ratio60": trades_ratio60, "ats_ratio300": ats_ratio300,
            "basis": basis, "basis_z60": basis_z60,
        })
    if arr.shape[1] >= 16:
        # 第2フェーズ (2026-12-08 追加): 先物 metrics の as-of 系列 (列 11..15)。
        # 欠損は因果的 ffill で埋める。先頭の未観測区間は最初の観測値で埋めるが、
        # そこは 300 本ウォームアップ内でのみ影響し、採点対象バーには入らない。
        def _fill_causal(x):
            valid = ~np.isnan(x)
            if not valid.any():
                return np.zeros(len(x))
            idx = np.where(valid, np.arange(len(x)), 0)
            np.maximum.accumulate(idx, out=idx)
            y = x[idx]
            return np.where(np.cumsum(valid) > 0, y, x[valid][0])

        def _z300(x):
            m = _rolling_mean(x, 300); s = _rolling_std_pop(x, 300)
            return np.where(s > 1e-12, (x - m) / np.where(s > 1e-12, s, 1.0), 0.0)

        oi = _fill_causal(arr[:, 11]); tt = _fill_causal(arr[:, 12])
        tk = _fill_causal(arr[:, 13]); ac = _fill_causal(arr[:, 14])
        fund = _fill_causal(arr[:, 15])
        oi_prev60 = np.full(n, np.nan); oi_prev60[60:] = oi[:-60]
        oi_chg60 = np.where(oi_prev60 > 0, (oi - oi_prev60) / np.where(oi_prev60 > 0, oi_prev60, 1.0), 0.0)
        feats.update({
            "oi_chg60": oi_chg60, "oi_z300": _z300(oi),
            "tt_ls_z300": _z300(tt), "taker_ls_z300": _z300(tk),
            "acct_ls_z300": _z300(ac),
            "funding_bps": fund * 10000.0, "funding_z300": _z300(fund),
        })
    return feats
