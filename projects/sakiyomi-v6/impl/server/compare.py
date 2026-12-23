#!/usr/bin/env python3
"""
Parallel verification comparator for Sakiyomi v6 (stdlib only, no secrets).

Compares:
- Local v6 SQLite ledger (EVAL + v_signal_outcomes across all 3 streams:
  notify_candidate, shadow_coinbase_closed, shadow_worker_compat)
- Optional Worker /api JSON snapshot (URL passed as CLI argument)
- Optional Worker CSV exports (/baseline.csv, /logs.csv, /exp.csv, /shadow.csv)
  passed as URL or local file path
- Optional current Android app CSV export passed as local file path

Outputs a JSON summary report (agreement rates, missing cycle counts,
settlement match rates, win rates, hash chain check).
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import os
import sqlite3
import sys
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from sakiyomi_engine import SignalLedger  # type: ignore
except ImportError:
    SignalLedger = None  # type: ignore


def _load_text(src: str, timeout: int = 10) -> str:
    if src.startswith("http://") or src.startswith("https://"):
        req = urllib.request.Request(src, headers={"User-Agent": "sakiyomi-v6-compare/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8")
    with open(src, "r", encoding="utf-8") as f:
        return f.read()


def _parse_csv_rows(text: str) -> List[Dict[str, str]]:
    reader = csv.DictReader(io.StringIO(text.strip()))
    return [dict(r) for r in reader]


def _minute_key_from_iso(ts_utc: str) -> str:
    # "2026-12-23T14:30:02Z" -> "2026-12-23T14:30"
    if not ts_utc:
        return ""
    return ts_utc.replace(" ", "T")[:16]


def _jst_to_utc_minute_key(jst_str: str) -> str:
    # "2026-12-23 23:30:02" -> "2026-12-23T14:30"
    if not jst_str or len(jst_str) < 16:
        return ""
    try:
        d = dt.datetime.strptime(jst_str[:19], "%Y-%m-%d %H:%M:%S")
        u = d - dt.timedelta(hours=9)
        return u.strftime("%Y-%m-%dT%H:%M")
    except ValueError:
        return ""


def _read_ledger_evals(db_path: str, days: int) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    cutoff_ms = int((dt.datetime.now(dt.timezone.utc).timestamp() - days * 86400) * 1000)
    uri = f"file:{os.path.abspath(db_path)}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT epoch_ms, ts_utc, payload_json
            FROM events
            WHERE event_type='EVAL' AND epoch_ms >= ?
            ORDER BY epoch_ms ASC
            """,
            (cutoff_ms,),
        ).fetchall()
        evals = [json.loads(r["payload_json"]) for r in rows]

        sig_rows = conn.execute(
            """
            SELECT stream, event_id, signal_ts_utc, signal_epoch_ms, tier_label,
                   direction, horizon_label, won, settlement_payload_json
            FROM v_signal_outcomes
            WHERE signal_epoch_ms >= ?
            ORDER BY signal_epoch_ms ASC
            """,
            (cutoff_ms,),
        ).fetchall()
        outcomes = [dict(r) for r in sig_rows]
    finally:
        conn.close()

    chain_info: Dict[str, Any] = {"checked": False}
    if SignalLedger is not None:
        sl = SignalLedger(db_path)
        try:
            ok, count, errs = sl.verify_chain()
            chain_info = {"checked": True, "ok": ok, "event_count": count, "error_count": len(errs), "errors": errs[:10]}
        finally:
            sl.close()
    return evals, {"outcomes": outcomes, "chain": chain_info}


def compare_eval_streams(evals: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(evals)
    missing_total = sum(int(e.get("missing_bars", 0) or 0) for e in evals)
    pairs = [
        ("notify_candidate", "shadow_coinbase_closed"),
        ("notify_candidate", "shadow_worker_compat"),
        ("shadow_coinbase_closed", "shadow_worker_compat"),
    ]
    pair_stats: Dict[str, Any] = {}
    for a, b in pairs:
        compared = 0
        dir_agree = 0
        base_agree = 0
        gold_agree = 0
        p1_diffs: List[float] = []
        for e in evals:
            sa = e.get("streams", {}).get(a, {})
            sb = e.get("streams", {}).get(b, {})
            if not (sa.get("ok") and sb.get("ok")):
                continue
            compared += 1
            if sa.get("p1_dir") == sb.get("p1_dir"):
                dir_agree += 1
            if bool(sa.get("base_hit")) == bool(sb.get("base_hit")):
                base_agree += 1
            if bool(sa.get("gold_hit")) == bool(sb.get("gold_hit")):
                gold_agree += 1
            if sa.get("p1_up") is not None and sb.get("p1_up") is not None:
                p1_diffs.append(abs(float(sa["p1_up"]) - float(sb["p1_up"])) * 100.0)
        pair_stats[f"{a}_vs_{b}"] = {
            "compared_cycles": compared,
            "dir_agree_pct": round(dir_agree * 100.0 / compared, 2) if compared else None,
            "base_hit_agree_pct": round(base_agree * 100.0 / compared, 2) if compared else None,
            "gold_hit_agree_pct": round(gold_agree * 100.0 / compared, 2) if compared else None,
            "mean_abs_p1_diff_pt": round(sum(p1_diffs) / len(p1_diffs), 3) if p1_diffs else None,
            "max_abs_p1_diff_pt": round(max(p1_diffs), 3) if p1_diffs else None,
        }

    expected_cycles = total + missing_total
    missing_rate_pct = round(missing_total * 100.0 / expected_cycles, 3) if expected_cycles else None
    return {
        "eval_cycles": total,
        "missing_bars_total": missing_total,
        "missing_rate_pct": missing_rate_pct,
        "stream_pairs": pair_stats,
    }


def summarize_outcomes(outcomes: List[Dict[str, Any]]) -> Dict[str, Any]:
    stats: Dict[str, Dict[str, int]] = {}
    for r in outcomes:
        key = f"{r['stream']}|{r['tier_label']}|{r['horizon_label']}"
        st = stats.setdefault(key, {"total": 0, "settled": 0, "wins": 0, "losses": 0})
        st["total"] += 1
        if r["won"] is not None:
            st["settled"] += 1
            if int(r["won"]) == 1:
                st["wins"] += 1
            else:
                st["losses"] += 1
    out: Dict[str, Any] = {}
    for k, v in sorted(stats.items()):
        wr = round(v["wins"] * 100.0 / v["settled"], 2) if v["settled"] else None
        out[k] = {**v, "win_rate_pct": wr}
    return out


def compare_with_worker_csv(
    outcomes: List[Dict[str, Any]],
    csv_rows: List[Dict[str, str]],
    target_stream: str,
    tier_filter: Optional[List[str]] = None,
) -> Dict[str, Any]:
    ledger_by_min: Dict[str, Dict[str, Any]] = {}
    for r in outcomes:
        if r["stream"] != target_stream:
            continue
        if tier_filter and r["tier_label"] not in tier_filter:
            continue
        mk = _minute_key_from_iso(r["signal_ts_utc"])
        if mk:
            ledger_by_min[mk] = r

    worker_by_min: Dict[str, Dict[str, str]] = {}
    for row in csv_rows:
        mk = _minute_key_from_iso(row.get("timestamp_utc", "")) or _jst_to_utc_minute_key(row.get("jst_time", ""))
        if mk:
            worker_by_min[mk] = row

    all_keys = sorted(set(ledger_by_min.keys()) | set(worker_by_min.keys()))
    both = 0
    ledger_only = 0
    worker_only = 0
    dir_match = 0
    outcome_compared = 0
    outcome_match = 0
    mismatches: List[Dict[str, Any]] = []

    for mk in all_keys:
        lr = ledger_by_min.get(mk)
        wr = worker_by_min.get(mk)
        if lr and wr:
            both += 1
            w_dir = wr.get("direction", "")
            if lr["direction"] == w_dir:
                dir_match += 1
            w_won_str = (wr.get("won") or wr.get("result") or "").upper()
            if lr["won"] is not None and w_won_str in ("WIN", "LOSS"):
                outcome_compared += 1
                w_won = w_won_str == "WIN"
                if bool(lr["won"]) == w_won:
                    outcome_match += 1
                else:
                    mismatches.append(
                        {
                            "minute_utc": mk,
                            "ledger_dir": lr["direction"],
                            "worker_dir": w_dir,
                            "ledger_won": bool(lr["won"]),
                            "worker_won": w_won,
                        }
                    )
        elif lr:
            ledger_only += 1
        else:
            worker_only += 1

    union = len(all_keys)
    return {
        "stream": target_stream,
        "union_events": union,
        "matched_minute": both,
        "ledger_only": ledger_only,
        "worker_only": worker_only,
        "fire_match_pct": round(both * 100.0 / union, 2) if union else None,
        "dir_match_pct": round(dir_match * 100.0 / both, 2) if both else None,
        "settlement_compared": outcome_compared,
        "settlement_match_pct": round(outcome_match * 100.0 / outcome_compared, 2) if outcome_compared else None,
        "sample_mismatches": mismatches[:10],
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Compare Sakiyomi v6 ledger against Worker /api and CSV exports")
    parser.add_argument("--ledger", required=True, help="Path to v6 signal_events.sqlite3")
    parser.add_argument("--days", type=int, default=7, help="Lookback window in days (default: 7)")
    parser.add_argument("--worker-api-url", default="", help="Optional Worker /api URL (snapshot check)")
    parser.add_argument("--worker-baseline-csv", default="", help="Optional Worker /baseline.csv URL or file path")
    parser.add_argument("--worker-logs-csv", default="", help="Optional Worker /logs.csv URL or file path")
    parser.add_argument("--worker-exp-csv", default="", help="Optional Worker /exp.csv URL or file path")
    parser.add_argument("--app-csv", default="", help="Optional current Android app CSV file path")
    args = parser.parse_args(argv)

    evals, extra = _read_ledger_evals(args.ledger, args.days)
    outcomes = extra["outcomes"]

    report: Dict[str, Any] = {
        "schema": "compare/1",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days": args.days,
        "ledger_path": args.ledger,
        "chain": extra["chain"],
        "eval_comparison": compare_eval_streams(evals),
        "outcome_summary": summarize_outcomes(outcomes),
    }

    if args.worker_api_url:
        try:
            snap = json.loads(_load_text(args.worker_api_url))
            latest_eval = evals[-1] if evals else {}
            w_compat = latest_eval.get("streams", {}).get("shadow_worker_compat", {})
            report["worker_api_snapshot"] = {
                "ok": bool(snap.get("ok")),
                "worker_source": snap.get("source"),
                "worker_version": snap.get("version"),
                "worker_p1": snap.get("pred1m"),
                "worker_p5": snap.get("pred5m"),
                "latest_ledger_worker_compat": w_compat,
            }
        except Exception as exc:
            report["worker_api_snapshot"] = {"ok": False, "error": str(exc)}

    if args.worker_baseline_csv:
        try:
            rows = _parse_csv_rows(_load_text(args.worker_baseline_csv))
            report["vs_worker_baseline_csv"] = compare_with_worker_csv(
                outcomes, rows, target_stream="shadow_worker_compat", tier_filter=["EXP_GOLD", "GOLD_SUSTAINED", "BASELINE"]
            )
            report["notify_vs_worker_baseline_csv"] = compare_with_worker_csv(
                outcomes, rows, target_stream="notify_candidate", tier_filter=["GOLD_SUSTAINED", "BASELINE"]
            )
        except Exception as exc:
            report["vs_worker_baseline_csv"] = {"ok": False, "error": str(exc)}

    if args.worker_logs_csv:
        try:
            rows = _parse_csv_rows(_load_text(args.worker_logs_csv))
            report["vs_worker_logs_csv"] = compare_with_worker_csv(
                outcomes, rows, target_stream="shadow_worker_compat", tier_filter=None
            )
        except Exception as exc:
            report["vs_worker_logs_csv"] = {"ok": False, "error": str(exc)}

    if args.worker_exp_csv:
        try:
            rows = _parse_csv_rows(_load_text(args.worker_exp_csv))
            report["vs_worker_exp_csv"] = {
                "worker_exp_rows": len(rows),
                "comparison": compare_with_worker_csv(
                    outcomes, rows, target_stream="shadow_worker_compat", tier_filter=None
                ),
            }
        except Exception as exc:
            report["vs_worker_exp_csv"] = {"ok": False, "error": str(exc)}

    if args.app_csv:
        try:
            rows = _parse_csv_rows(_load_text(args.app_csv))
            report["notify_vs_current_app_csv"] = compare_with_worker_csv(
                outcomes, rows, target_stream="notify_candidate", tier_filter=["GOLD_SUSTAINED", "BASELINE"]
            )
        except Exception as exc:
            report["notify_vs_current_app_csv"] = {"ok": False, "error": str(exc)}

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
