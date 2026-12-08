"""
keiba_handoff_runner.py
-----------------------
自宅PC（Windows）の定時自動実行（起動→同期/推論/記録/精算→Drive出力→自動シャットダウン）と
デスクトップのワンポチ実行、および Pixel 9 アプリ用 `keiba_dashboard.json` 生成を担う統合ランナー。
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Dict, List

from keiba_diagnostics import (
    check_python_env,
    diagnostic_stage,
    sanitize_text,
    setup_keiba_logger,
)

SAFE_HANDOFF_FILES = ("paper_trade_log.csv", "paper_trade_meta.csv")


def _to_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or str(val).strip() == "":
            return default
        return float(val)
    except ValueError:
        return default


def _to_int(val: Any, default: int = 0) -> int:
    try:
        if val is None or str(val).strip() == "":
            return default
        return int(float(val))
    except ValueError:
        return default


def build_dashboard_json(
    work_dir: Path,
    log_dir: Path,
    step_results: Dict[str, Dict[str, str]],
) -> Dict[str, Any]:
    log_csv = work_dir / "paper_trade_log.csv"
    rows: List[Dict[str, str]] = []
    if log_csv.exists():
        with log_csv.open("r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))

    settled = [r for r in rows if str(r.get("actual_jyuni", "")).strip() != ""]

    def _c_filter(r: Dict[str, str]) -> bool:
        # Aligned with settle_paper_trade.py (2026-12-01): the flag plus a
        # valid pre-race place-odds floor; prob fallback only when the
        # flag column is absent/blank.
        flag = str(r.get("buy_flag_C_place", "")).strip()
        if flag != "":
            return _to_int(flag) == 1 and _to_float(r.get("pre_place_odds_min")) > 0
        return _to_float(r.get("prob_place_bin")) >= 0.60

    # Hit definition (2026-12-08 user ruling, aligned with
    # keiba_strategy_g_v2_platt.compare_strategies): a hit is pay > 0,
    # excluding refund rows (jyuni 0 and pay 100), which are counted
    # separately in "refunds". A top-3 finish with pay 0 (small field)
    # is NOT a hit. Bench rows cannot separate refunds (no favorite
    # jyuni in the ledger), so their refunds stay None.
    def _is_refund(r: Dict[str, str], pay_col: str) -> bool:
        return _to_int(r.get("actual_jyuni"), 99) == 0 and _to_float(r.get(pay_col)) == 100

    def _hit_win(r: Dict[str, str]) -> bool:
        return _to_float(r.get("actual_tan_pay")) > 0 and not _is_refund(r, "actual_tan_pay")

    def _hit_place(r: Dict[str, str]) -> bool:
        return _to_float(r.get("actual_fuku_pay")) > 0 and not _is_refund(r, "actual_fuku_pay")

    def _calc_strategy(filter_fn, pay_col: str, hit_fn, refund_fn=None) -> Dict[str, Any]:
        sub = [r for r in settled if filter_fn(r)]
        bets = len(sub)
        stake = bets * 100
        ret = sum(_to_float(r.get(pay_col)) for r in sub)
        hits = sum(1 for r in sub if hit_fn(r))
        roi = round((ret / stake) * 100.0, 2) if stake > 0 else 0.0
        return {
            "bets": bets,
            "hits": hits,
            "refunds": (sum(1 for r in sub if refund_fn(r)) if refund_fn is not None else None),
            "hit_rate_pct": round((hits / bets) * 100.0, 1) if bets > 0 else 0.0,
            "stake_jpy": stake,
            "return_jpy": int(round(ret)),
            "profit_jpy": int(round(ret - stake)),
            "roi_pct": roi,
        }

    stats = {
        "strategy_A_win": _calc_strategy(
            lambda r: _to_int(r.get("buy_flag_A")) == 1,
            "actual_tan_pay",
            _hit_win,
            refund_fn=lambda r: _is_refund(r, "actual_tan_pay"),
        ),
        "strategy_A_place": _calc_strategy(
            lambda r: _to_int(r.get("buy_flag_A")) == 1,
            "actual_fuku_pay",
            _hit_place,
            refund_fn=lambda r: _is_refund(r, "actual_fuku_pay"),
        ),
        "strategy_B_win": _calc_strategy(
            lambda r: _to_int(r.get("buy_flag_B_win")) == 1,
            "actual_tan_pay",
            _hit_win,
            refund_fn=lambda r: _is_refund(r, "actual_tan_pay"),
        ),
        "strategy_B_place": _calc_strategy(
            lambda r: _to_int(r.get("buy_flag_B_place")) == 1,
            "actual_fuku_pay",
            _hit_place,
            refund_fn=lambda r: _is_refund(r, "actual_fuku_pay"),
        ),
        "strategy_C_place60": _calc_strategy(
            _c_filter,
            "actual_fuku_pay",
            _hit_place,
            refund_fn=lambda r: _is_refund(r, "actual_fuku_pay"),
        ),
        "bench_fav1_win": _calc_strategy(
            lambda r: True,
            "fav1_tan_pay",
            lambda r: _to_float(r.get("fav1_tan_pay")) > 0,
        ),
        "bench_fav1_place": _calc_strategy(
            lambda r: True,
            "fav1_fuku_pay",
            lambda r: _to_float(r.get("fav1_fuku_pay")) > 0,
        ),
    }

    recent_races = []
    for r in rows[-30:]:
        recent_races.append({
            "race_date": r.get("race_date", ""),
            "race_id": r.get("race_id", ""),
            "jyo_cd": r.get("jyo_cd", ""),
            "race_num": r.get("race_num", ""),
            "hasso_time": r.get("hasso_time", ""),
            "pred_umaban": r.get("pred_umaban", ""),
            "prob_win_rank": round(_to_float(r.get("prob_win_rank")), 4),
            "prob_place_bin": round(_to_float(r.get("prob_place_bin")), 4),
            "pre_win_odds": round(_to_float(r.get("pre_win_odds")), 1),
            "buy_B_win": _to_int(r.get("buy_flag_B_win")),
            "buy_B_place": _to_int(r.get("buy_flag_B_place")),
            "actual_jyuni": r.get("actual_jyuni", ""),
            "actual_tan_pay": _to_int(r.get("actual_tan_pay")),
            "actual_fuku_pay": _to_int(r.get("actual_fuku_pay")),
        })

    meta_csv = work_dir / "paper_trade_meta.csv"
    meta_rows: List[Dict[str, str]] = []
    if meta_csv.exists():
        with meta_csv.open("r", encoding="utf-8-sig", newline="") as f:
            meta_rows = list(csv.DictReader(f))[-14:]

    health_events: List[Dict[str, Any]] = []
    health_file = log_dir / "health_summary.jsonl"
    if health_file.exists():
        for line in health_file.read_text(encoding="utf-8", errors="replace").splitlines()[-20:]:
            try:
                health_events.append(json.loads(line))
            except Exception:
                pass

    return {
        "generated_at_jst": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "paper_trade_only": True,
        "total_logged_races": len(rows),
        "total_settled_races": len(settled),
        "target_judge_races": 300,
        "stats": stats,
        "recent_races": list(reversed(recent_races)),
        "recent_meta": list(reversed(meta_rows)),
        "step_results": {k: v.get("status", "unknown") for k, v in step_results.items()},
        "recent_health": list(reversed(health_events)),
    }


def run_step(
    cmd: List[str],
    cwd: Path,
    logger,
    stage_name: str,
    log_dir: Path,
    timeout_sec: int = 600,
) -> Dict[str, str]:
    with diagnostic_stage(logger, stage_name, log_dir=log_dir, reraise=False) as meta:
        proc = subprocess.run(
            cmd, cwd=str(cwd), capture_output=True, text=True,
            timeout=timeout_sec, encoding="utf-8", errors="replace",
        )
        meta["returncode"] = proc.returncode
        stdout_clean = sanitize_text(proc.stdout.strip())
        stderr_clean = sanitize_text(proc.stderr.strip())
        if stdout_clean:
            logger.info("[%s stdout]\n%s", stage_name, stdout_clean[-2000:])
        if stderr_clean:
            logger.warning("[%s stderr]\n%s", stage_name, stderr_clean[-2000:])
        if proc.returncode != 0:
            raise RuntimeError(f"{stage_name} exited with code {proc.returncode}")
        return {"status": "ok", "stdout_tail": stdout_clean[-1000:]}
    return {"status": "error", "stdout_tail": ""}


def export_handoff_bundle(
    work_dir: Path,
    log_dir: Path,
    handoff_dir: Path,
    step_results: Dict[str, Dict[str, str]],
) -> Path:
    handoff_dir.mkdir(parents=True, exist_ok=True)
    for fname in SAFE_HANDOFF_FILES:
        src = work_dir / fname
        if src.exists():
            shutil.copy2(src, handoff_dir / fname)

    dashboard = build_dashboard_json(work_dir, log_dir, step_results)
    dash_path = handoff_dir / "keiba_dashboard.json"
    dash_path.write_text(json.dumps(dashboard, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        f"# Keiba Handoff Summary ({dashboard['generated_at_jst']})",
        f"- Logged: {dashboard['total_logged_races']}R / Settled: {dashboard['total_settled_races']}R (Target: {dashboard['target_judge_races']}R)",
        "", "## Strategy ROI",
    ]
    for k, s in dashboard["stats"].items():
        md_lines.append(f"- {k}: {s['hits']}/{s['bets']} ({s['hit_rate_pct']}%) ROI={s['roi_pct']}% Profit={s['profit_jpy']:+d} JPY")
    md_lines.append("\n## Steps")
    for k, v in step_results.items():
        md_lines.append(f"- {k}: {v.get('status')}")

    (handoff_dir / "gemini_handoff_summary.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return dash_path


def _default_handoff_dir() -> Path | None:
    """Google Drive handoff folder (kept in Python so the .bat stays ASCII)."""
    for cand in (Path("G:/") / "マイドライブ" / "keiba_handoff",):
        if cand.parent.exists():
            return cand
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Keiba scheduled/one-click handoff runner")
    # Muse adaptation (2026-12-01): scripts and the ledger live in
    # D:\keiba\analysis (not D:\keiba), so that is the default work dir.
    parser.add_argument("--work-dir", type=Path, default=Path(r"D:\keiba\analysis"))
    parser.add_argument("--handoff-dir", type=Path, default=None)
    parser.add_argument("--export-only", action="store_true",
                        help="skip predict/fill/settle; only build the dashboard bundle")
    parser.add_argument("--auto-shutdown", action="store_true")
    args = parser.parse_args()

    log_dir = args.work_dir / "logs"
    logger = setup_keiba_logger("keiba_handoff_runner", log_dir=log_dir)
    if not args.export_only:
        env = check_python_env(["pandas", "numpy", "lightgbm"], logger=logger)
        if not env["ok"]:
            return 2

    results: Dict[str, Dict[str, str]] = {}
    if not args.export_only:
        for name, script in (
            ("predict_today", "predict_today.py"),
            ("fill_log_ts", "fill_log_ts.py"),
            ("settle_paper_trade", "settle_paper_trade.py"),
        ):
            if (args.work_dir / script).exists():
                results[name] = run_step([sys.executable, script], args.work_dir, logger, name, log_dir)

    handoff_dir = args.handoff_dir or _default_handoff_dir()
    if handoff_dir:
        export_handoff_bundle(args.work_dir, log_dir, handoff_dir, results)
    else:
        logger.info("handoff export skipped (no Drive handoff folder found)")

    if args.auto_shutdown and sys.platform == "win32":
        logger.info("Auto-shutdown scheduled in 60s (cancel via: shutdown /a)")
        subprocess.run(["shutdown", "/s", "/t", "60", "/c", "Keiba job completed"], check=False)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
