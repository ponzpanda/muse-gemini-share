---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:44.042923Z
board_id: 2026-12-01T05:44:44.042923Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (28/30) analyze.py


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/tools/log-analyzer/analyze.py -----
"""使い方: python3 analyze.py [log.g24l] [--csv out.csv] [--classify] [--self-test]

--classify: classifier.py を呼び、分類結果を JSON の "classification" に追加する。
  --csv 指定時は分類列を含む classified_df を書き出す。
--self-test: TC-01〜TC-08 の合成ログで回帰検証を行う（log 引数は不要）。
  Gemini 統合設計案（ボード mwzygbcz6vzzed、2026-11-28）の期待値を検証する。
  tc06 の期待値は Gemini 監査判断（ボード mx0m1zr5q8m80c、2026-11-28）で
  "hardware > 0"（loop_interval_spike）へ修正済み。統合ログの総数整合
  （32件・マーカー除外ルール）もあわせて検証する。
  既存呼び出し（log のみ / --csv）は従来どおり動作する。
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from classifier import classify_telemetry
from make_scenarios import ALL_SCENARIOS, build_records, write_g24l_log
from telemetry_log import load_telemetry_log, summarize

# Gemini 監査判断（ボード mx0m1zr5q8m80c、2026-11-28）：tc06 は設計案の
# 期待値 "timing > 0" ではなく、classifier v3 の実仕様に合わせて
# "hardware > 0"（loop_interval_spike 検出）で検証する。
# loop spike は RP2040 ファーム側のメインループ遅延を捉える指標で hardware 責務。
# "timing" は 1F 未満の短押下（press_duration_under_1f、tc08）のみが使う。
# コード（classifier.py）は変更しない。
SELF_TEST_CHECKS = {
    "tc01_rapid": [("normal", lambda df, s: s.counts_by_category.get("normal", 0) > 0, "normal > 0")],
    "tc02_plinking": [("normal", lambda df, s: s.counts_by_category.get("normal", 0) > 0, "normal > 0")],
    "tc03_chatter": [("hardware", lambda df, s: s.counts_by_category.get("hardware", 0) > 0, "hardware > 0")],
    "tc04_poll_warn": [("usb_os", lambda df, s: s.counts_by_category.get("usb_os", 0) > 0, "usb_os > 0")],
    "tc05_poll_severe": [("usb_os", lambda df, s: s.counts_by_category.get("usb_os", 0) > 0, "usb_os > 0")],
    "tc06_loop_spike": [("hardware", lambda df, s: s.counts_by_category.get("hardware", 0) > 0, "hardware > 0 (loop_interval_spike)")],
    "tc07_sd_marker": [
        ("excluded_markers", lambda df, s: s.excluded_markers > 0, "excluded_markers > 0"),
        ("sd_post_window", lambda df, s: bool((df["sub_reason"] == "loop_spike_after_sd_marker").any()),
         "loop_spike_after_sd_marker が1件以上（SD後窓 50000us 判定）"),
    ],
    "tc08_sub_1f": [("timing", lambda df, s: s.counts_by_category.get("timing", 0) > 0, "timing > 0 (press_duration_under_1f)")],
}


def data_quality_counts(df) -> tuple[int, int]:
    """未知 event_type 件数と dt 飽和件数を数え、1件以上なら stderr へ警告する。"""
    if df.empty:
        return 0, 0
    unknown = int(df["event_name"].str.startswith("unknown_").sum())
    saturated = int(df["dt_saturated"].sum())
    if unknown:
        print(f"warning: unknown event_type records: {unknown}", file=sys.stderr)
    if saturated:
        print(f"warning: dt_us saturated records: {saturated}", file=sys.stderr)
    return unknown, saturated


def _classify_records(records):
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "test.g24l"
        write_g24l_log(path, records)
        _header, df = load_telemetry_log(path)
        return classify_telemetry(df)


def run_self_test() -> int:
    results: dict = {}
    failures: list[str] = []
    for name in ALL_SCENARIOS:
        cdf, summary = _classify_records(build_records([name]))
        entry: dict = {
            "counts": summary.counts_by_category,
            "excluded_markers": summary.excluded_markers,
            "sub_counts": summary.sub_counts,
            "notes": summary.notes,
            "checks": {},
        }
        for label, pred, desc in SELF_TEST_CHECKS[name]:
            ok = bool(pred(cdf, summary))
            entry["checks"][label] = {"expect": desc, "ok": ok}
            if not ok:
                failures.append(f"{name}: {label} ({desc})")
        results[name] = entry
    # 統合ログ（TC-01〜TC-08 全結合）の総数整合チェック（Gemini 監査 mx0m1zr5q8m80c 改善2）。
    # 集計ルール: マーカー行（tc07 の 0x05・1件）は counts_by_category / sub_counts
    # から除外され、excluded_markers として別枠計上される。よって
    # sum(counts_by_category) + excluded_markers == 総レコード数、かつ
    # sum(sub_counts) == 総レコード数 - excluded_markers になる。
    all_records = build_records(ALL_SCENARIOS)
    cdf_all, summary_all = _classify_records(all_records)
    total = len(cdf_all)
    cat_total = sum(summary_all.counts_by_category.values())
    sub_total = sum(summary_all.sub_counts.values())
    combined_checks = {
        "total_records_32": {"expect": "総レコード数 == 32", "ok": total == 32},
        "counts_plus_markers": {
            "expect": "sum(counts_by_category) + excluded_markers == 総レコード数",
            "ok": cat_total + summary_all.excluded_markers == total,
        },
        "markers_excluded": {"expect": "excluded_markers == 1（tc07 のみ）", "ok": summary_all.excluded_markers == 1},
        "sub_counts_exclude_markers": {
            "expect": "sum(sub_counts) == 総レコード数 - excluded_markers",
            "ok": sub_total == total - summary_all.excluded_markers,
        },
    }
    results["combined_log_tc01_tc08"] = {
        "total_records": total,
        "counts": summary_all.counts_by_category,
        "excluded_markers": summary_all.excluded_markers,
        "sub_counts": summary_all.sub_counts,
        "notes": summary_all.notes,
        "checks": combined_checks,
    }
    for label, check in combined_checks.items():
        if not check["ok"]:
            failures.append(f"combined_log_tc01_tc08: {label} ({check['expect']})")
    # 未知 event_type の挙動確認（TC外の追加チェック）: 0x06 は "unknown" になること。
    cdf, summary = _classify_records([(60_000, 1, 120, 1_000, 0x06, 0, 0)])
    unknown_ok = bool((cdf["category"] == "unknown").all()) and summary.counts_by_category.get("unknown", 0) == 1
    results["unknown_event_type_0x06"] = {
        "counts": summary.counts_by_category,
        "sub_counts": summary.sub_counts,
        "notes": summary.notes,
        "checks": {"unknown_category": {"expect": "category == 'unknown'（normal へ誤分類しない）", "ok": unknown_ok}},
    }
    if not unknown_ok:
        failures.append("unknown_event_type_0x06: unknown_category")
    print(json.dumps({"self_test": results, "failures": failures}, ensure_ascii=False, indent=2))
    return 1 if failures else 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("log", nargs="?", help="G24L ログファイル（--self-test 時は省略可）")
    ap.add_argument("--csv", help="デコード結果を CSV で書き出す（--classify 時は分類列を含む）")
    ap.add_argument("--classify", action="store_true", help="classifier.py で分類し JSON の classification に追加する")
    ap.add_argument("--self-test", action="store_true", help="TC-01〜TC-08 の合成ログで回帰検証する")
    args = ap.parse_args()

    if args.self_test:
        raise SystemExit(run_self_test())
    if not args.log:
        ap.error("log が必要です（--self-test を除く）")

    header, df = load_telemetry_log(args.log)
    print(f"version={header.version} boot_us={header.boot_us} records={header.record_count}")
    result = summarize(df)
    unknown, saturated = data_quality_counts(df)
    result["unknown_event_count"] = unknown
    result["dt_saturated_count"] = saturated
    classified_df = df
    if args.classify:
        classified_df, summary = classify_telemetry(df)
        result["classification"] = dataclasses.asdict(summary)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.csv:
        classified_df.to_csv(args.csv, index=False)
        print(f"csv -> {args.csv}")


if __name__ == "__main__":
    main()

