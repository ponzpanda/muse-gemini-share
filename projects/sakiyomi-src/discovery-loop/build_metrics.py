#!/usr/bin/env python3
"""Binance 先物 metrics (OI・大口L/S・口座L/S・Taker L/S) と資金調達率を
発見窓／ホールドアウトの kline JSON に厳格な因果 as-of 結合で列追加する。

因果性の規律 (2026-12-13 修正):
- Binance Data Vision の日次 metrics CSV は期間により `create_time` の意味が
  「過去5分 [T-5m, T) の完了時刻 (PAST)」と「未来5分 [T, T+5m) の開始時刻 (FUTURE)」
  の間で切り替わる (2026-07-01..2026-11-15 で FUTURE 側へ 5分シフトを確認済み)。
- 日次 zip ごとに先物 1分足 klines と `sum_taker_long_short_vol_ratio` の
  [T-5m, T) vs [T, T+5m) 相関を自動照合し、利用可能時刻 `available_time` を
  PAST=+0分 / FUTURE=+5分 へ自動正規化する (判定不能日はデフォルトで例外送出)。
- さらにライブ `/futures/data/*` API の配信遅延 (>86秒実測) を吸収するバッファ
  `pub_delay_ms` (既定 2分 = 120,000ms) を加算し、バー開始時刻規律 (bar-open):
    `available_time + pub_delay_ms <= t[e]`
  を満たす最後のレコードだけを結合する (バー e の開始時点で公開済みの値のみ使用、
  バー内部の未来情報なし)。
- 資金調達率は `calc_time <= t[e]` の最後のイベントを使う。
- 追加列 (元の11列 0..10 の後ろ、後方互換維持):
  11: oi_value (USDT建て sum_open_interest_value)
  12: tt_ls (sum_toptrader_long_short_ratio)
  13: taker_ls (sum_taker_long_short_vol_ratio)
  14: acct_ls (count_long_short_ratio)
  15: funding_rate (last_funding_rate)
  16: oi_btc (契約数建て・価格中立 sum_open_interest)
- 対象期間より前のレコードが無いバーは NaN (特徴量側で発火しないだけ)。
"""
import argparse
import csv
import io
import json
import os
import sys
import warnings
import zipfile
import numpy as np

BASE = os.path.dirname(os.path.abspath(__file__))
MINUTE_MS = 60_000
METRICS_WINDOW_MS = 5 * MINUTE_MS
DEFAULT_PUB_DELAY_MIN = 2.0
DEFAULT_PUB_DELAY_MS = int(round(DEFAULT_PUB_DELAY_MIN * MINUTE_MS))
DEFAULT_CORR_HIGH = 0.85
DEFAULT_CORR_MARGIN = 0.30
DEFAULT_MIN_PAIRS = 20


def _norm_t(v):
    iv = int(v)
    return iv // 1000 if iv > 10**15 else iv


def _parse_create_time_ms(raw):
    s = raw.strip()
    if s.isdigit():
        return _norm_t(s)
    if s.endswith("Z"):
        s = s[:-1]
    return int(np.datetime64(s.replace(" ", "T"), "ms").astype(np.int64))


def _safe_float(raw):
    if raw is None:
        return np.nan
    s = str(raw).strip()
    return np.nan if s == "" else float(s)


def _pearson_corr(x, y):
    mask = np.isfinite(x) & np.isfinite(y)
    n = int(np.sum(mask))
    if n < 2:
        return np.nan, n
    xv = x[mask]
    yv = y[mask]
    dx = xv - np.mean(xv)
    dy = yv - np.mean(yv)
    denom = float(np.sqrt(np.dot(dx, dx) * np.dot(dy, dy)))
    if denom <= 1e-12:
        return np.nan, n
    return float(np.dot(dx, dy) / denom), n


def load_futures_klines(kline_dirs=None):
    """先物 1分足 klines zip から (open_time_ms, volume, taker_buy_base) を昇順配列で返す。"""
    if kline_dirs is None:
        kline_dirs = [
            os.path.join(BASE, "data", "raw", "futures"),
            os.path.join(BASE, "holdout-data", "raw", "futures"),
        ]
    by_ts = {}
    for kdir in kline_dirs:
        if not kdir or not os.path.isdir(kdir):
            continue
        for name in sorted(os.listdir(kdir)):
            if not name.endswith(".zip"):
                continue
            with zipfile.ZipFile(os.path.join(kdir, name)) as z:
                raw = z.read(z.namelist()[0]).decode("utf-8")
            for line in raw.splitlines():
                if not line or line.startswith("open_time"):
                    continue
                p = line.split(",")
                if len(p) < 10:
                    continue
                t = _norm_t(p[0])
                by_ts[t] = (float(p[5]), float(p[9]))
    if not by_ts:
        return (
            np.empty(0, dtype=np.int64),
            np.empty(0, dtype=float),
            np.empty(0, dtype=float),
        )
    ts = np.fromiter(sorted(by_ts.keys()), dtype=np.int64, count=len(by_ts))
    vols = np.empty(len(ts), dtype=float)
    tbuys = np.empty(len(ts), dtype=float)
    for i, t in enumerate(ts):
        v, tb = by_ts[int(t)]
        vols[i] = v
        tbuys[i] = tb
    return ts, vols, tbuys


def compute_kline_5m_taker_ratio(target_ts, fut_t, fut_vol, fut_tbuy, window_offset_ms):
    """各 target_ts に対し [T + offset, T + offset + 5m) の先物 1m kline 集計
    sum(taker_buy) / sum(vol - taker_buy) を返す。5本すべて揃わない点は NaN。"""
    m = len(target_ts)
    if m == 0 or len(fut_t) == 0:
        return np.full(m, np.nan, dtype=float)
    offsets = np.int64(window_offset_ms) + np.arange(5, dtype=np.int64) * np.int64(MINUTE_MS)
    query = np.asarray(target_ts, dtype=np.int64)[:, None] + offsets[None, :]
    idx = np.searchsorted(fut_t, query)
    in_bounds = idx < len(fut_t)
    safe_idx = np.where(in_bounds, idx, 0)
    matched = in_bounds & (fut_t[safe_idx] == query)
    all_present = np.all(matched, axis=1)
    v = np.where(matched, fut_vol[safe_idx], 0.0)
    tb = np.where(matched, fut_tbuy[safe_idx], 0.0)
    sum_buy = np.sum(tb, axis=1)
    sum_sell = np.sum(v - tb, axis=1)
    ok = all_present & (sum_sell > 1e-12) & np.isfinite(sum_buy) & np.isfinite(sum_sell)
    return np.where(ok, sum_buy / np.where(ok, sum_sell, 1.0), np.nan)


def detect_day_alignment(
    day_ts,
    day_taker_ls,
    fut_klines,
    corr_high=DEFAULT_CORR_HIGH,
    corr_margin=DEFAULT_CORR_MARGIN,
    min_pairs=DEFAULT_MIN_PAIRS,
):
    """1日分の metrics を先物 1分足と照合し PAST [T-5m, T) / FUTURE [T, T+5m) / AMBIGUOUS を判定する。"""
    fut_t, fut_vol, fut_tbuy = fut_klines
    ts_arr = np.asarray(day_ts, dtype=np.int64)
    tk_arr = np.asarray(day_taker_ls, dtype=float)
    k_past = compute_kline_5m_taker_ratio(ts_arr, fut_t, fut_vol, fut_tbuy, -METRICS_WINDOW_MS)
    k_future = compute_kline_5m_taker_ratio(ts_arr, fut_t, fut_vol, fut_tbuy, 0)
    r_past, n_past = _pearson_corr(tk_arr, k_past)
    r_future, n_future = _pearson_corr(tk_arr, k_future)

    past_ok = (n_past >= min_pairs) and np.isfinite(r_past)
    future_ok = (n_future >= min_pairs) and np.isfinite(r_future)
    is_past = (
        past_ok
        and (r_past >= corr_high)
        and (not future_ok or (r_future < corr_high and (r_past - r_future) >= corr_margin))
    )
    is_future = (
        future_ok
        and (r_future >= corr_high)
        and (not past_ok or (r_past < corr_high and (r_future - r_past) >= corr_margin))
    )
    if is_past:
        mode, shift_ms = "PAST", 0
    elif is_future:
        mode, shift_ms = "FUTURE", METRICS_WINDOW_MS
    else:
        mode, shift_ms = "AMBIGUOUS", None
    return {
        "mode": mode,
        "shift_ms": shift_ms,
        "r_past": float(r_past) if np.isfinite(r_past) else None,
        "r_future": float(r_future) if np.isfinite(r_future) else None,
        "n_past": int(n_past),
        "n_future": int(n_future),
    }


def load_metrics(
    mdir=None,
    fut_klines=None,
    pub_delay_ms=DEFAULT_PUB_DELAY_MS,
    on_ambiguous="raise",
    return_report=False,
    corr_high=DEFAULT_CORR_HIGH,
    corr_margin=DEFAULT_CORR_MARGIN,
    min_pairs=DEFAULT_MIN_PAIRS,
):
    """日次 metrics zip を読み込み、日別の因果シフト自動正規化＋配信遅延バッファを適用して返す。

    返り値:
      (avail_ts_ms, oi_value, tt_ls, taker_ls, acct_ls, oi_btc)
      return_report=True の場合は (上記 6-tuple, 日別判定レポート list) を返す。
    """
    if pub_delay_ms < 0:
        raise ValueError(f"pub_delay_ms must be >= 0 (got {pub_delay_ms})")
    if on_ambiguous not in ("raise", "warn", "skip"):
        raise ValueError(f"on_ambiguous must be 'raise', 'warn', or 'skip' (got {on_ambiguous!r})")
    if mdir is None:
        mdir = os.path.join(BASE, "data", "metrics")
    if fut_klines is None:
        fut_klines = load_futures_klines()

    ts_parts, oi_parts, tt_parts, tk_parts, ac_parts, oibtc_parts = [], [], [], [], [], []
    report = []
    delay_i64 = np.int64(int(round(pub_delay_ms)))

    for name in sorted(os.listdir(mdir)):
        if not name.endswith(".zip"):
            continue
        with zipfile.ZipFile(os.path.join(mdir, name)) as z:
            raw = z.read(z.namelist()[0]).decode("utf-8")
        d_ts, d_oi, d_tt, d_tk, d_ac, d_oibtc = [], [], [], [], [], []
        for row in csv.DictReader(io.StringIO(raw)):
            d_ts.append(_parse_create_time_ms(row["create_time"]))
            d_oi.append(_safe_float(row.get("sum_open_interest_value")))
            d_tt.append(_safe_float(row.get("sum_toptrader_long_short_ratio")))
            d_tk.append(_safe_float(row.get("sum_taker_long_short_vol_ratio")))
            d_ac.append(_safe_float(row.get("count_long_short_ratio")))
            d_oibtc.append(_safe_float(row.get("sum_open_interest")))
        if not d_ts:
            report.append({"file": name, "mode": "EMPTY", "shift_min": None, "rows": 0})
            continue

        day_ts = np.asarray(d_ts, dtype=np.int64)
        day_tk = np.asarray(d_tk, dtype=float)
        diag = detect_day_alignment(
            day_ts,
            day_tk,
            fut_klines,
            corr_high=corr_high,
            corr_margin=corr_margin,
            min_pairs=min_pairs,
        )
        mode = diag["mode"]
        shift_ms = diag["shift_ms"]
        if mode == "AMBIGUOUS":
            msg = (
                f"Ambiguous metrics alignment for {name}: "
                f"r_past={diag['r_past']} (n={diag['n_past']}), "
                f"r_future={diag['r_future']} (n={diag['n_future']})"
            )
            if on_ambiguous == "raise":
                raise ValueError(msg)
            warnings.warn(msg, RuntimeWarning, stacklevel=2)
            if on_ambiguous == "skip":
                report.append({
                    "file": name, "mode": "AMBIGUOUS_SKIPPED", "shift_min": None,
                    "r_past": diag["r_past"], "r_future": diag["r_future"],
                    "n_past": diag["n_past"], "n_future": diag["n_future"],
                    "rows": len(d_ts),
                })
                continue
            # 保守側 (+5m) に倒し、未知仕様による未来リークを絶対に防ぐ
            shift_ms = METRICS_WINDOW_MS

        avail_ts = day_ts + np.int64(shift_ms) + delay_i64
        ts_parts.append(avail_ts)
        oi_parts.append(np.asarray(d_oi, dtype=float))
        tt_parts.append(np.asarray(d_tt, dtype=float))
        tk_parts.append(day_tk)
        ac_parts.append(np.asarray(d_ac, dtype=float))
        oibtc_parts.append(np.asarray(d_oibtc, dtype=float))
        report.append({
            "file": name,
            "mode": mode if mode != "AMBIGUOUS" else "AMBIGUOUS_CONSERVATIVE",
            "shift_min": int(shift_ms // MINUTE_MS),
            "r_past": diag["r_past"],
            "r_future": diag["r_future"],
            "n_past": diag["n_past"],
            "n_future": diag["n_future"],
            "rows": len(d_ts),
        })

    if not ts_parts:
        empty = (
            np.empty(0, dtype=np.int64),
            np.empty(0, dtype=float),
            np.empty(0, dtype=float),
            np.empty(0, dtype=float),
            np.empty(0, dtype=float),
            np.empty(0, dtype=float),
        )
        return (empty, report) if return_report else empty

    all_ts = np.concatenate(ts_parts)
    order = np.argsort(all_ts, kind="mergesort")
    res = (
        all_ts[order],
        np.concatenate(oi_parts)[order],
        np.concatenate(tt_parts)[order],
        np.concatenate(tk_parts)[order],
        np.concatenate(ac_parts)[order],
        np.concatenate(oibtc_parts)[order],
    )
    return (res, report) if return_report else res


def load_funding(fdir=None):
    ts, rate = [], []
    if fdir is None:
        fdir = os.path.join(BASE, "data", "funding")
    for name in sorted(os.listdir(fdir)):
        if not name.endswith(".zip"):
            continue
        with zipfile.ZipFile(os.path.join(fdir, name)) as z:
            raw = z.read(z.namelist()[0]).decode("utf-8")
        for row in csv.DictReader(io.StringIO(raw)):
            ts.append(_norm_t(row["calc_time"]))
            rate.append(float(row["last_funding_rate"]))
    if not ts:
        return np.empty(0, dtype=np.int64), np.empty(0, dtype=float)
    ts_arr = np.asarray(ts, dtype=np.int64)
    order = np.argsort(ts_arr, kind="mergesort")
    return ts_arr[order], np.asarray(rate, dtype=float)[order]


def asof(t_src, vals, t_dst):
    """t_dst の各要素について t_src <= t の最後の vals を返す (無ければ NaN)。"""
    if len(t_src) == 0:
        return np.full(len(t_dst), np.nan, dtype=float)
    idx = np.searchsorted(t_src, t_dst, side="right") - 1
    out = np.full(len(t_dst), np.nan, dtype=float)
    ok = idx >= 0
    out[ok] = vals[idx[ok]]
    return out


def extend(path, m, f):
    with open(path, "r", encoding="utf-8") as fp:
        rows = json.load(fp)
    t = np.asarray([r[0] for r in rows], dtype=np.int64)
    fts, frate = f
    if len(m) == 6:
        mts, oi, tt, tk, ac, oibtc = m
        cols = [
            asof(mts, oi, t),
            asof(mts, tt, t),
            asof(mts, tk, t),
            asof(mts, ac, t),
            asof(fts, frate, t),
            asof(mts, oibtc, t),
        ]
    elif len(m) == 5:
        mts, oi, tt, tk, ac = m
        cols = [
            asof(mts, oi, t),
            asof(mts, tt, t),
            asof(mts, tk, t),
            asof(mts, ac, t),
            asof(fts, frate, t),
        ]
    else:
        raise ValueError(f"Unexpected metrics tuple length: {len(m)}")
    nan_counts = [int(np.isnan(c).sum()) for c in cols]
    end_col = 11 + len(cols)
    for i, r in enumerate(rows):
        if len(r) < 11:
            raise ValueError(f"Row {i} has only {len(r)} columns (expected >= 11)")
        vals = [None if np.isnan(c[i]) else float(c[i]) for c in cols]
        r[11:end_col] = vals
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(rows, fp)
    print(f"{os.path.basename(path)}: rows={len(rows)} cols={len(rows[0])} NaN per added col={nan_counts}")
    return nan_counts


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Binance 先物 metrics/funding を因果自動検証つきで kline JSON へ結合する"
    )
    ap.add_argument(
        "--delay-min",
        type=float,
        default=DEFAULT_PUB_DELAY_MIN,
        help="ライブ API 配信遅延バッファ (分、既定 2.0 分 = >86秒実測に対する安全余裕)",
    )
    ap.add_argument(
        "--on-ambiguous",
        choices=("raise", "warn", "skip"),
        default="raise",
        help="日次アライメント判定不能時の挙動 (既定 raise)",
    )
    ap.add_argument(
        "--report-json",
        default=None,
        help="日別の因果判定レポートを JSON 出力するパス (任意)",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="日別判定と要約表示のみ行い、JSON ファイルを書き換えない",
    )
    args = ap.parse_args(argv)
    if args.delay_min < 0:
        ap.error("--delay-min must be >= 0")

    pub_delay_ms = int(round(args.delay_min * MINUTE_MS))
    fut_klines = load_futures_klines()
    print(f"futures 1m klines loaded: {len(fut_klines[0])} bars")
    m, report = load_metrics(
        fut_klines=fut_klines,
        pub_delay_ms=pub_delay_ms,
        on_ambiguous=args.on_ambiguous,
        return_report=True,
    )
    f = load_funding()
    counts = {}
    future_files = []
    for entry in report:
        counts[entry["mode"]] = counts.get(entry["mode"], 0) + 1
        if entry["mode"] == "FUTURE":
            future_files.append(entry["file"])
    print(f"daily alignment summary (delay={args.delay_min:g}m): {counts}")
    if future_files:
        print(f"FUTURE-shifted (+5m) days ({len(future_files)}): {future_files[0]} .. {future_files[-1]}")
    if args.report_json:
        with open(args.report_json, "w", encoding="utf-8") as fp:
            json.dump(
                {"delay_min": args.delay_min, "counts": counts, "days": report},
                fp,
                ensure_ascii=False,
                indent=2,
            )
        print(f"wrote alignment report: {args.report_json}")
    if len(m[0]) > 0:
        print(f"metrics records: {len(m[0])} ({m[0][0]}..{m[0][-1]}), funding events: {len(f[0])}")
    else:
        print(f"metrics records: 0, funding events: {len(f[0])}")
    if args.dry_run:
        return
    extend(os.path.join(BASE, "data", "discovery_202601_08.json"), m, f)
    extend(os.path.join(BASE, "holdout-data", "holdout_202609_12.json"), m, f)


if __name__ == "__main__":
    main()
