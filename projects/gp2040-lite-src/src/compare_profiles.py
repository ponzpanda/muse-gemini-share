#!/usr/bin/env python3
"""Compare Before/After /api/liteProfile JSONs and optional SF6InputLogger inputs.csv.

Original: Gemini (gp2040-lite Phase 1, 2026-12-04).
Muse fixes: `from __future__ import annotations` and the
`if __name__ == "__main__":` guard were mangled in the shared document.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

BIN_BOUNDS = [50, 100, 150, 200, 300, 400, 500, 750, 1000, 1500, 2000, 3000, 5000, 10000, 20000, 50000]


def est_percentile(hist: list[int], q: float) -> float:
    total = sum(hist)
    if total == 0:
        return 0.0
    target = total * q
    acc = 0
    for i, c in enumerate(hist):
        acc += c
        if acc >= target:
            return float(BIN_BOUNDS[min(i, len(BIN_BOUNDS) - 1)])
    return float(BIN_BOUNDS[-1])


def pct_diff(before: float, after: float) -> str:
    # Gemini Phase 1 revision (2026-12-04): compare after rounding to the
    # displayed precision so float noise does not fake a change.
    if round(before, 3) == round(after, 3):
        return "0.0% (同値)"
    if before == 0:
        return "N/A"
    d = ((after - before) / before) * 100.0
    return f"{d:+.1f}%"


def summarize_inputs_csv(path: Path) -> dict | None:
    if not path or not path.exists():
        return None
    df = pd.read_csv(path)
    ts_col = next((c for c in ("timestamp_ms", "t_ms", "elapsed_ms") if c in df.columns), None)
    if ts_col is None or len(df) < 2:
        return None
    dt = df[ts_col].diff().dropna()
    return {
        "events": int(len(df)),
        "dt_p50_ms": float(dt.quantile(0.50)),
        "dt_p95_ms": float(dt.quantile(0.95)),
        "dt_p99_ms": float(dt.quantile(0.99)),
        "jitter_p99_p50_ms": float(dt.quantile(0.99) - dt.quantile(0.50)),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", required=True, type=Path, help="Baseline /api/liteProfile JSON")
    ap.add_argument("--after", required=True, type=Path, help="Optimized /api/liteProfile JSON")
    ap.add_argument("--pc-before", type=Path, help="Optional baseline inputs.csv")
    ap.add_argument("--pc-after", type=Path, help="Optional optimized inputs.csv")
    args = ap.parse_args()

    b = json.loads(args.before.read_text(encoding="utf-8"))
    a = json.loads(args.after.read_text(encoding="utf-8"))
    print("# GP2040-lite Before/After 改善レポート\n")
    print("| 指標 | Before | After | 変化率 |")
    print("|---|---:|---:|---:|")
    for sec in ("total", "scan", "host_addon", "driver",
                "send_wait", "sof_phase", "usb_host", "gamepad_proc", "addons_c0"):
        if sec not in a["sections"]:
            continue
        if sec not in b["sections"]:
            as_ = a["sections"][sec]
            ap99 = est_percentile(as_["hist"], 0.99)
            print(f"| {sec} mean (us) | (new in v4) | {as_['mean']} | - |")
            print(f"| {sec} p99上限 (us) | (new in v4) | {ap99:.0f} | - |")
            print(f"| {sec} max (us) | (new in v4) | {as_['max']} | - |")
            continue
        bs, as_ = b["sections"][sec], a["sections"][sec]
        bp99 = est_percentile(bs["hist"], 0.99)
        ap99 = est_percentile(as_["hist"], 0.99)
        print(f"| {sec} mean (us) | {bs['mean']} | {as_['mean']} | {pct_diff(bs['mean'], as_['mean'])} |")
        print(f"| {sec} p99上限 (us) | {bp99:.0f} | {ap99:.0f} | {pct_diff(bp99, ap99)} |")
        print(f"| {sec} max (us) | {bs['max']} | {as_['max']} | {pct_diff(bs['max'], as_['max'])} |")
    print(f"| send_anomaly_count | {b['send_anomaly_count']} | {a['send_anomaly_count']} | {pct_diff(b['send_anomaly_count'], a['send_anomaly_count'])} |")
    print(f"| loop_spike_count | {b['loop_spike_count']} | {a['loop_spike_count']} | {pct_diff(b['loop_spike_count'], a['loop_spike_count'])} |")

    pc_b, pc_a = summarize_inputs_csv(args.pc_before), summarize_inputs_csv(args.pc_after)
    if pc_b and pc_a:
        print("\n## PC側 SF6InputLogger 連携比較")
        print(f"- jitter (p99-p50): {pc_b['jitter_p99_p50_ms']:.3f} ms -> {pc_a['jitter_p99_p50_ms']:.3f} ms ({pct_diff(pc_b['jitter_p99_p50_ms'], pc_a['jitter_p99_p50_ms'])})")


if __name__ == "__main__":
    main()
