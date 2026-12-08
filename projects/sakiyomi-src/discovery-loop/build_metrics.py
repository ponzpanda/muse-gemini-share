#!/usr/bin/env python3
"""Binance 先物 metrics (OI・大口L/S・口座L/S・Taker L/S) と資金調達率を
発見窓／ホールドアウトの kline JSON に as-of 結合で列追加する。

因果性の規律:
- metrics は5分足スナップショット。バー e (開始時刻 t) には create_time <= t の
  最後のレコードだけを使う (バー開始時点で既知の値のみ。バー内部の未来情報なし)。
- 資金調達率も calc_time <= t の最後のイベントだけを使う。
- 追加列: [oi_value, tt_ls, taker_ls, acct_ls, funding_rate] (元の11列の後ろ)。
- 対象期間より前のレコードが無いバーは NaN (特徴量側で発火しないだけ)。
"""
import csv, io, json, os, sys, zipfile
import numpy as np

BASE = os.path.dirname(os.path.abspath(__file__))


def load_metrics():
    ts, oi, tt, tk, ac = [], [], [], [], []
    mdir = os.path.join(BASE, "data", "metrics")
    for name in sorted(os.listdir(mdir)):
        if not name.endswith(".zip"):
            continue
        with zipfile.ZipFile(os.path.join(mdir, name)) as z:
            raw = z.read(z.namelist()[0]).decode()
        for row in csv.DictReader(io.StringIO(raw)):
            t = int(np.datetime64(row["create_time"].replace(" ", "T"), "ms").astype(np.int64))
            ts.append(t)
            oi.append(float(row["sum_open_interest_value"]))
            tt.append(float(row["sum_toptrader_long_short_ratio"]))
            tk.append(float(row["sum_taker_long_short_vol_ratio"]))
            ac.append(float(row["count_long_short_ratio"]))
    order = np.argsort(ts)
    return (np.asarray(ts, dtype=np.int64)[order], np.asarray(oi)[order],
            np.asarray(tt)[order], np.asarray(tk)[order], np.asarray(ac)[order])


def load_funding():
    ts, rate = [], []
    fdir = os.path.join(BASE, "data", "funding")
    for name in sorted(os.listdir(fdir)):
        if not name.endswith(".zip"):
            continue
        with zipfile.ZipFile(os.path.join(fdir, name)) as z:
            raw = z.read(z.namelist()[0]).decode()
        for row in csv.DictReader(io.StringIO(raw)):
            ts.append(int(row["calc_time"]))
            rate.append(float(row["last_funding_rate"]))
    order = np.argsort(ts)
    return np.asarray(ts, dtype=np.int64)[order], np.asarray(rate)[order]


def asof(t_src, vals, t_dst):
    """t_dst の各要素について t_src <= t の最後の vals を返す (無ければ NaN)。"""
    idx = np.searchsorted(t_src, t_dst, side="right") - 1
    out = np.full(len(t_dst), np.nan)
    ok = idx >= 0
    out[ok] = vals[idx[ok]]
    return out


def extend(path, m, f):
    rows = json.load(open(path))
    t = np.asarray([r[0] for r in rows], dtype=np.int64)
    mts, oi, tt, tk, ac = m
    fts, frate = f
    cols = [asof(mts, oi, t), asof(mts, tt, t), asof(mts, tk, t),
            asof(mts, ac, t), asof(fts, frate, t)]
    nan_counts = [int(np.isnan(c).sum()) for c in cols]
    for i, r in enumerate(rows):
        if len(r) >= 16:
            r[11:16] = [None if np.isnan(c[i]) else float(c[i]) for c in cols]
        else:
            r.extend(None if np.isnan(c[i]) else float(c[i]) for c in cols)
    json.dump(rows, open(path, "w"))
    print(f"{os.path.basename(path)}: rows={len(rows)} cols={len(rows[0])} NaN per added col={nan_counts}")


def main():
    m = load_metrics()
    f = load_funding()
    print(f"metrics records: {len(m[0])} ({m[0][0]}..{m[0][-1]}), funding events: {len(f[0])}")
    extend(os.path.join(BASE, "data", "discovery_202601_08.json"), m, f)
    extend(os.path.join(BASE, "holdout-data", "holdout_202609_12.json"), m, f)


if __name__ == "__main__":
    main()
