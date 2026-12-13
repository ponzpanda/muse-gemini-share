#!/usr/bin/env python3
"""サキヨミ探索ループ用 特徴量モジュール。
- 本番モデル (1m/5m) は worker.js / ModelEngine.java と同一の固定重み実装 (検算済みの移植)。
- 統計量はすべてバー e 時点の [e-299..e] スライス内でのみ計算する (未来情報を使わない)。
- 第1フェーズ特徴量: Taker Buy Ratio / 取引回数比 / 平均約定サイズ比 / 先物-現物乖離 / Δbasis / CVD吸収乖離。
- OHLCV 独立特徴量 (Coinbase Worker 互換): ret1m_z60 / body_ratio / wick_asym / parkinson_ratio / vol_rel20 / vwap_z20。
- 第2フェーズ特徴量: 価格中立 OI (oi_btc_chg60 / oi_btc_z300)、対称対数 Taker L/S (log_taker_ls_z300)、
  イベント基準資金調達率 (funding_chg / funding_z_events) を既存列の後方互換を保ったまま追加。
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

FUNDING_INTERVAL_MS = 8 * 3600 * 1000
FUNDING_GRACE_MS = 5 * 60 * 1000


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


def _ffill_strict(x):
    """厳格な因果 forward-fill (先頭の未観測区間は未来値で埋めず NaN のまま残す)。"""
    arr = np.asarray(x, dtype=float)
    n = len(arr)
    if n == 0:
        return arr.copy()
    valid = np.isfinite(arr)
    if not valid.any():
        return np.full(n, np.nan, dtype=float)
    idx = np.where(valid, np.arange(n), 0)
    np.maximum.accumulate(idx, out=idx)
    has_seen = np.cumsum(valid) > 0
    return np.where(has_seen, arr[idx], np.nan)


def _rolling_z_strict(x, win):
    """NaN 安全かつ厳格因果のローリング Z スコア。窓内に NaN が1本でもあれば NaN を返す。"""
    arr = np.asarray(x, dtype=float)
    n = len(arr)
    if n == 0:
        return np.empty(0, dtype=float)
    finite = np.isfinite(arr)
    if not finite.any():
        return np.full(n, np.nan, dtype=float)
    first_idx = int(np.argmax(finite))
    base_val = float(arr[first_idx])
    centered = np.where(finite, arr - base_val, 0.0)
    c_cnt = np.concatenate([[0], np.cumsum(finite.astype(np.int64))])
    c1 = np.concatenate([[0.0], np.cumsum(centered)])
    c2 = np.concatenate([[0.0], np.cumsum(centered * centered)])
    idx = np.arange(n)
    lo = idx - win + 1
    in_range = lo >= 0
    lo_safe = np.maximum(lo, 0)
    cnt = c_cnt[idx + 1] - c_cnt[lo_safe]
    full_win = in_range & (cnt == win)
    s1 = c1[idx + 1] - c1[lo_safe]
    s2 = c2[idx + 1] - c2[lo_safe]
    m = np.where(full_win, s1 / win, 0.0)
    var = np.where(full_win, np.maximum(s2 / win - m * m, 0.0), 0.0)
    sd = np.sqrt(var)
    has_sd = full_win & (sd > 1e-12)
    z = np.where(has_sd, (centered - m) / np.where(has_sd, sd, 1.0), 0.0)
    return np.where(full_win, z, np.nan)


def _funding_event_features(t, fund_raw, max_events=90, min_events=3):
    """8時間ステップ系列の funding_rate から、厳格因果のイベント基準特徴量を計算する。
    - funding_chg: 直前の資金調達率確定値との差分 (raw rate 単位、1e-4 = 1bps)
    - funding_z_events: 直近 max_events 回 (既定 90 回 ≒ 30日) の確定値に対する Z スコア
      (同一値が連続する 8h 決済も +5分グレース付き 8h 境界で重複なく1イベントとして計上)。
    """
    n = len(fund_raw)
    if n == 0:
        return np.empty(0, dtype=float), np.empty(0, dtype=float)
    f_ffill = _ffill_strict(fund_raw)
    finite = np.isfinite(f_ffill)
    if not finite.any():
        return np.full(n, np.nan, dtype=float), np.full(n, np.nan, dtype=float)

    t_arr = np.asarray(t, dtype=np.int64)
    first_idx = int(np.argmax(finite))
    grace_bucket = (t_arr - np.int64(FUNDING_GRACE_MS)) // np.int64(FUNDING_INTERVAL_MS)

    val_changed = np.zeros(n, dtype=bool)
    bucket_crossed = np.zeros(n, dtype=bool)
    if first_idx + 1 < n:
        val_changed[first_idx + 1:] = finite[first_idx + 1:] & (
            f_ffill[first_idx + 1:] != f_ffill[first_idx:-1]
        )
        bucket_crossed[first_idx + 1:] = finite[first_idx + 1:] & (
            grace_bucket[first_idx + 1:] > grace_bucket[first_idx:-1]
        )

    cands = [first_idx] + [int(i) for i in np.flatnonzero(val_changed | bucket_crossed)]
    ev_indices = []
    ev_vals = []
    ev_chg = []
    ev_z = []
    last_val = None
    last_bucket = None

    for idx in cands:
        v = float(f_ffill[idx])
        ti = int(t_arr[idx])
        cur_bucket = ti // FUNDING_INTERVAL_MS
        chk_bucket = (ti - FUNDING_GRACE_MS) // FUNDING_INTERVAL_MS
        if last_val is None:
            ev_indices.append(idx)
            ev_vals.append(v)
            ev_chg.append(np.nan)
            ev_z.append(np.nan)
            last_val = v
            last_bucket = cur_bucket
            continue

        is_val_change = v != last_val
        is_new_bucket = chk_bucket > last_bucket
        if not (is_val_change or is_new_bucket):
            continue

        chg = v - last_val
        ev_vals.append(v)
        win = ev_vals[-max_events:]
        if len(win) >= min_events:
            w_arr = np.asarray(win, dtype=float)
            mu = float(np.mean(w_arr))
            sd = float(np.std(w_arr, ddof=0))
            z = (v - mu) / sd if sd > 1e-12 else 0.0
        else:
            z = np.nan
        ev_indices.append(idx)
        ev_chg.append(chg)
        ev_z.append(z)
        last_val = v
        last_bucket = cur_bucket if is_val_change else chk_bucket

    ev_idx_arr = np.asarray(ev_indices, dtype=np.int64)
    ev_chg_arr = np.asarray(ev_chg, dtype=float)
    ev_z_arr = np.asarray(ev_z, dtype=float)
    pos = np.searchsorted(ev_idx_arr, np.arange(n, dtype=np.int64), side="right") - 1
    ok = pos >= 0
    safe_pos = np.maximum(pos, 0)
    funding_chg = np.where(ok, ev_chg_arr[safe_pos], np.nan)
    funding_z_events = np.where(ok, ev_z_arr[safe_pos], np.nan)
    return funding_chg, funding_z_events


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
    """rows: discovery JSON 形式 [t,o,h,l,c,vol,quoteVol,trades,takerBase,takerQuote,futClose,...]
    OHLC (5列) の場合は末尾列が無くてもよい (OHLCV 出来高系は cols>=6、第1フェーズは cols>=11、
    第2フェーズは cols>=16、価格中立 oi_btc 厳密列は cols>=17 で有効化)。
    返り値: dict of np.array (バー e で参照可能な特徴量)。
    """
    arr = np.asarray(rows, dtype=float)
    t = arr[:, 0].astype(np.int64)
    o, h, l, c = arr[:, 1], arr[:, 2], arr[:, 3], arr[:, 4]
    n = len(c)
    p1, p5, bb_z20, vol_ratio, ret_3m, ret_5m = production_model(h, l, c)
    w1 = np.maximum(p1, 1 - p1) * 100.0
    w5 = np.maximum(p5, 1 - p5) * 100.0
    dir1 = p1 >= 0.5
    dir5 = p5 >= 0.5
    rng = h - l
    rng_pos = rng > 1e-9
    clv = np.where(rng_pos, ((c - l) - (h - c)) / np.where(rng_pos, rng, 1.0), 0.0)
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

    # 2026-12-13 追加 (OHLC 独立特徴量・Coinbase Worker でも算出可):
    # - ret1m_z60: 直近60本の 1m リターン標本標準偏差で正規化した 1m リターン
    # - body_ratio: ローソク足実体比 |c - o| / (h - l) in [0, 1]
    # - wick_asym: ヒゲ非対称度 (下ヒゲ - 上ヒゲ) / (h - l) in [-1, 1] (+=下ヒゲ優勢/買い反発)
    # - parkinson_ratio: Parkinson ボラ 15m / 60m 比 (高値安値レンジ由来)
    rstd60 = np.full(n, np.nan, dtype=float)
    if n > 1:
        rets_1m = (c[1:] - c[:-1]) / np.where(c[:-1] > 0, c[:-1], 1.0)
        rstd60[1:] = _rolling_std_sample(rets_1m, 60)
    rstd60_ok = np.isfinite(rstd60)
    rstd60_pos = rstd60_ok & (rstd60 > 1e-12)
    ret1m_z60 = np.where(
        rstd60_ok,
        np.where(rstd60_pos, ret1 / np.where(rstd60_pos, rstd60, 1.0), 0.0),
        np.nan,
    )
    body_ratio = np.where(rng_pos, np.abs(c - o) / np.where(rng_pos, rng, 1.0), 0.0)
    upper_wick = h - np.maximum(o, c)
    lower_wick = np.minimum(o, c) - l
    wick_asym = np.where(rng_pos, (lower_wick - upper_wick) / np.where(rng_pos, rng, 1.0), 0.0)
    hl_valid = (h > 0) & (l > 0) & (h >= l)
    log_hl = np.where(
        hl_valid,
        np.log(np.where(hl_valid, h, 1.0) / np.where(hl_valid, l, 1.0)),
        0.0,
    )
    log_hl2 = log_hl * log_hl
    p15_sq = _rolling_mean(log_hl2, 15)
    p60_sq = _rolling_mean(log_hl2, 60)
    p15_ok = np.isfinite(p15_sq)
    p60_ok = np.isfinite(p60_sq)
    p15 = np.sqrt(np.where(p15_ok, np.maximum(np.where(p15_ok, p15_sq, 0.0), 0.0), 0.0))
    p60 = np.sqrt(np.where(p60_ok, np.maximum(np.where(p60_ok, p60_sq, 0.0), 0.0), 0.0))
    p60_pos = p60_ok & (p60 > 1e-12)
    parkinson_ratio = np.where(
        p60_ok,
        np.where(p60_pos, p15 / np.where(p60_pos, p60, 1.0), 1.0),
        np.nan,
    )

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
        # 2026-12-13 追加: OHLC 独立特徴量。
        "ret1m_z60": ret1m_z60, "body_ratio": body_ratio,
        "wick_asym": wick_asym, "parkinson_ratio": parkinson_ratio,
    }
    if arr.shape[1] >= 6:
        # 2026-12-13 追加 (OHLCV 出来高系・Coinbase Worker でも同一定義で算出可):
        # - vol_rel20: 出来高 / 直近20本平均出来高
        # - vwap_z20: (終値 - 20本典型価格VWAP) / 20本終値母集団標準偏差
        vol = arr[:, 5]
        vol_m20 = _rolling_mean(vol, 20)
        vol_m20_pos = np.isfinite(vol_m20) & (vol_m20 > 1e-12)
        vol_rel20 = np.where(vol_m20_pos, vol / np.where(vol_m20_pos, vol_m20, 1.0), np.nan)
        tp = (h + l + c) / 3.0
        c_base = float(c[0]) if n > 0 else 0.0
        tp_shift = tp - c_base
        c_shift = c - c_base
        tpv_m20 = _rolling_mean(tp_shift * vol, 20)
        vwap20_shift = np.where(
            vol_m20_pos, tpv_m20 / np.where(vol_m20_pos, vol_m20, 1.0), np.nan
        )
        c_std20 = _rolling_std_pop(c_shift, 20)
        vwap_ok = vol_m20_pos & np.isfinite(c_std20)
        c_std20_pos = vwap_ok & (c_std20 > 1e-12)
        vwap_z20 = np.where(
            vwap_ok,
            np.where(
                c_std20_pos,
                (c_shift - np.where(vwap_ok, vwap20_shift, 0.0))
                / np.where(c_std20_pos, c_std20, 1.0),
                0.0,
            ),
            np.nan,
        )
        feats.update({
            "vol_rel20": vol_rel20,
            "vwap_z20": vwap_z20,
        })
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
        # 2026-12-13 追加: 瞬間乖離変化 dbasis_1m と 5分 CVD 吸収乖離 cvd_div5m
        dbasis_1m = np.zeros(n, dtype=float)
        if n > 1:
            dbasis_1m[1:] = basis[1:] - basis[:-1]
        delta = 2.0 * taker_base - vol
        vol_m5 = _rolling_mean(vol, 5)
        delta_m5 = _rolling_mean(delta, 5)
        vol_m5_pos = np.isfinite(vol_m5) & (vol_m5 > 1e-12)
        cvd5_norm = np.where(vol_m5_pos, delta_m5 / np.where(vol_m5_pos, vol_m5, 1.0), np.nan)
        cvd5_z60 = _rolling_z_strict(cvd5_norm, 60)
        ret5 = np.full(n, np.nan, dtype=float)
        if n > 5:
            ret5[5:] = (c[5:] - c[:-5]) / np.where(c[:-5] > 0, c[:-5], 1.0)
        rstd60_5m = math.sqrt(5.0) * rstd60
        rstd5_ok = np.isfinite(ret5) & np.isfinite(rstd60_5m)
        rstd5_pos = rstd5_ok & (rstd60_5m > 1e-12)
        ret5_z60 = np.where(
            rstd5_ok,
            np.where(rstd5_pos, ret5 / np.where(rstd5_pos, rstd60_5m, 1.0), 0.0),
            np.nan,
        )
        cvd_div5m = np.where(
            np.isfinite(cvd5_z60) & np.isfinite(ret5_z60),
            cvd5_z60 - ret5_z60,
            np.nan,
        )
        feats.update({
            "taker_ratio": taker_ratio, "taker_z300": taker_z300,
            "trades_ratio60": trades_ratio60, "ats_ratio300": ats_ratio300,
            "basis": basis, "basis_z60": basis_z60,
            "dbasis_1m": dbasis_1m, "cvd_div5m": cvd_div5m,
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

        # 2026-12-13 追加 (厳格因果・価格中立 OI / 対称対数 Taker L/S / イベント基準 Funding):
        # 列 16 (sum_open_interest: BTC 契約数建て) があれば使用し、未付与 16 列 JSON では
        # 因果的に oi_value / close へフォールバックする。
        oi_strict = _ffill_strict(arr[:, 11])
        oi_btc_fallback = np.where(
            np.isfinite(oi_strict) & (c > 0),
            oi_strict / np.where(c > 0, c, 1.0),
            np.nan,
        )
        if arr.shape[1] >= 17:
            oi_btc_col = _ffill_strict(arr[:, 16])
            oi_btc = np.where(np.isfinite(oi_btc_col), oi_btc_col, oi_btc_fallback)
        else:
            oi_btc = oi_btc_fallback
        oi_btc_prev60 = np.full(n, np.nan, dtype=float)
        if n > 60:
            oi_btc_prev60[60:] = oi_btc[:-60]
        oi_btc_both = np.isfinite(oi_btc) & np.isfinite(oi_btc_prev60)
        oi_btc_pos = oi_btc_both & (oi_btc_prev60 > 0)
        oi_btc_chg60 = np.where(
            oi_btc_both,
            np.where(oi_btc_pos, (oi_btc - oi_btc_prev60) / np.where(oi_btc_pos, oi_btc_prev60, 1.0), 0.0),
            np.nan,
        )
        oi_btc_z300 = _rolling_z_strict(oi_btc, 300)

        tk_strict = _ffill_strict(arr[:, 13])
        tk_pos = np.isfinite(tk_strict) & (tk_strict > 0)
        log_tk = np.where(tk_pos, np.log(np.where(tk_pos, tk_strict, 1.0)), np.nan)
        log_taker_ls_z300 = _rolling_z_strict(log_tk, 300)

        funding_chg, funding_z_events = _funding_event_features(t, arr[:, 15])

        feats.update({
            "oi_chg60": oi_chg60, "oi_z300": _z300(oi),
            "tt_ls_z300": _z300(tt), "taker_ls_z300": _z300(tk),
            "acct_ls_z300": _z300(ac),
            "funding_bps": fund * 10000.0, "funding_z300": _z300(fund),
            "oi_btc_chg60": oi_btc_chg60, "oi_btc_z300": oi_btc_z300,
            "log_taker_ls_z300": log_taker_ls_z300,
            "funding_chg": funding_chg, "funding_z_events": funding_z_events,
        })
    return feats
