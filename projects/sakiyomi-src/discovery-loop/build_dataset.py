#!/usr/bin/env python3
"""発見窓 (2026-01..08) の Binance spot+futures 1分足を結合し、検証用JSONを作る。
ホールドアウト (09..12月) のファイルは一切読まない。
出力: data/discovery_202601_08.json  [t_ms, o,h,l,c, vol, quoteVol, trades, takerBuyBase, takerBuyQuote, futClose]
"""
import zipfile, json, os, sys

RAW = os.path.join(os.path.dirname(__file__), "data", "raw")
OUT = os.path.join(os.path.dirname(__file__), "data", "discovery_202601_08.json")
MONTHS = ["01","02","03","04","05","06","07","08"]

def norm_t(v):
    v = int(v)
    return v // 1000 if v > 10**15 else v  # µs -> ms

def load(market):
    out = {}
    for m in MONTHS:
        z = zipfile.ZipFile(os.path.join(RAW, market, f"BTCUSDT-1m-2026-{m}.zip"))
        name = z.namelist()[0]
        for line in z.read(name).decode().splitlines():
            if not line or line.startswith("open_time"):
                continue
            p = line.split(",")
            t = norm_t(p[0])
            out[t] = p
    return out

spot = load("spot")
fut = load("futures")
common = sorted(set(spot) & set(fut))
rows = []
for t in common:
    s = spot[t]; f = fut[t]
    rows.append([t, float(s[1]), float(s[2]), float(s[3]), float(s[4]),
                 float(s[5]), float(s[7]), int(float(s[8])), float(s[9]), float(s[10]),
                 float(f[4])])
# gap report
gaps = 0; max_gap = 0
for i in range(1, len(rows)):
    d = (rows[i][0] - rows[i-1][0]) // 60000
    if d > 1:
        gaps += 1; max_gap = max(max_gap, d - 1)
print(f"bars: {len(rows)}  span: {rows[0][0]} .. {rows[-1][0]}")
print(f"spot only dropped: {len(spot)-len(common)}, futures only dropped: {len(fut)-len(common)}")
print(f"gap segments: {gaps}, max missing bars in a gap: {max_gap}")
json.dump(rows, open(OUT, "w"))
print("wrote", OUT, os.path.getsize(OUT)//1024, "KB")
