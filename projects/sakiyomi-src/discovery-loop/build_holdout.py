#!/usr/bin/env python3
"""ホールドアウト (2026-09..12) データの構築。封印データ:
このファイルの出力は holdout.py からだけ読む。探索ループ (scorer/loop) は読まない。
行形式は発見窓と同一: [t_ms, o,h,l,c, vol, quoteVol, trades, takerBase, takerQuote, futClose]
"""
import zipfile, json, os

RAW = os.path.join(os.path.dirname(__file__), "holdout-data", "raw")
OUT = os.path.join(os.path.dirname(__file__), "holdout-data", "holdout_202609_12.json")
MONTHLY = ["09", "10", "11"]
DAILY_DEC = ["01", "02", "03", "04", "05", "06"]
DAILY_NOV_SPOT = [f"{d:02d}" for d in range(1, 31)]  # spot の 11月月別zipは未公開のため日別で代替

def norm_t(v):
    v = int(v)
    return v // 1000 if v > 10**15 else v

def files(market):
    months = MONTHLY if market == "futures" else ["09", "10"]
    out = [os.path.join(RAW, market, f"BTCUSDT-1m-2026-{m}.zip") for m in months]
    if market == "spot":
        out += [os.path.join(RAW, market, f"BTCUSDT-1m-2026-11-{d}.zip") for d in DAILY_NOV_SPOT]
    out += [os.path.join(RAW, market, f"BTCUSDT-1m-2026-12-{d}.zip") for d in DAILY_DEC]
    return out

def load(market):
    out = {}
    for path in files(market):
        z = zipfile.ZipFile(path)
        for line in z.read(z.namelist()[0]).decode().splitlines():
            if not line or line.startswith("open_time"):
                continue
            p = line.split(",")
            out[norm_t(p[0])] = p
    return out

spot = load("spot"); fut = load("futures")
common = sorted(set(spot) & set(fut))
rows = []
for t in common:
    s = spot[t]; f = fut[t]
    rows.append([t, float(s[1]), float(s[2]), float(s[3]), float(s[4]),
                 float(s[5]), float(s[7]), int(float(s[8])), float(s[9]), float(s[10]),
                 float(f[4])])
gaps = sum(1 for i in range(1, len(rows)) if rows[i][0] - rows[i-1][0] != 60000)
print(f"bars: {len(rows)}  gap steps: {gaps}")
json.dump(rows, open(OUT, "w"))
print("wrote", OUT)
