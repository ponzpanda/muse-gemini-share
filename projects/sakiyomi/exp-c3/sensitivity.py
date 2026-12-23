#!/usr/bin/env python3
"""Exp-C3感度: +1バー遅延エントリーとNested閾値 (agyレビュー反映)."""
import json, sys
from pathlib import Path
import numpy as np
import pandas as pd
from exp_c3 import pareto, wilson_lcb, HORIZONS

parquet, outdir = sys.argv[1], Path(sys.argv[2])
df = pd.read_parquet(parquet)
result = {}
for npz_path in sorted(outdir.glob("oof_c1vision_*.npz")):
    z = np.load(npz_path)
    idx, direction, prob, fold = z["idx"], z["direction"], z["prob"], z["fold"]
    horizon = "1m" if "_1m_" in npz_path.name else "5m"
    settle, spacing = HORIZONS[horizon]
    # 遅延: エントリーを1バー遅らせる (idx+1で発火したものとして評価)
    delay_rows = pareto(df, idx + 1, prob, direction, horizon)
    # Nested: 前foldまでのOOFで10件/日閾値を決め、次foldへ固定適用
    golden = df["is_golden"].values.astype(bool)
    close = df["close"].values; t = df["t_ms"].values
    wins = n = 0
    for k in range(1, 5):
        prev = fold < k; cur = fold == k
        prev_rows = pareto(df, idx[prev], prob[prev], direction[prev], horizon)
        thr = next(r for r in prev_rows if r["target_per_day"] == 10)["threshold"]
        sel = cur & golden[idx] & (prob >= thr)
        ii, dd = idx[sel], direction[sel]
        chron = np.argsort(ii); ii, dd = ii[chron], dd[chron]
        chosen, last = [], -10 ** 9
        for j in range(len(ii)):
            if ii[j] - last >= spacing:
                chosen.append(j); last = ii[j]
        if chosen:
            bars = ii[chosen]
            wins += int((dd[chosen] * (close[bars + settle] - close[bars]) > 0).sum())
            n += len(chosen)
    days = (t[idx[fold >= 1]].max() - t[idx[fold >= 1]].min()) / 86400000
    result[npz_path.stem] = {
        "delay1bar_10perday": next(r for r in delay_rows if r["target_per_day"] == 10),
        "nested_thr_10perday": {"n": n, "wins": wins, "wr": wins / n if n else None,
                                "lcb95": wilson_lcb(wins, n), "per_day": n / days},
    }
    print(npz_path.stem, json.dumps(result[npz_path.stem]))
(outdir / "sensitivity.json").write_text(json.dumps(result, indent=1))
