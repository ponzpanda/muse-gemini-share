"""Fill paper_trade_log.csv from saved predictions + TS_O1 odds.

Source: TS_O1 (accumulated timeseries odds, JV-Data 0B41 system).
In this schema the TS_O1 column named "HassoTime" actually holds the
odds announcement time as MMDDHHMM (verified 2026-11-29: for Tokyo 12R
on 11/28 it runs 11271835..11281610 while the real post time in NL_RA
is 1600). CollectedAt in TS_O1 is only the fetch stamp, so selection is
by announcement time: the latest announcement at or before post time.

Fill the odds only when that announcement is within 60 minutes before
post; otherwise the race stays in the log with blank odds and B flags 0
(excluded from strategy B). Odds are never fabricated. Actuals stay
blank (results arrive later; settlement is weekly).

Strategy B flags (virtual 100 yen each):
  B_win   = 1 if pre_win_odds        >= min_win_odds_ev105
  B_place = 1 if pre_place_odds_min  >= min_place_odds_ev105

Strategy C flag (added 2026-11-30, user decision):
  C_place = 1 if prob_place_bin >= 0.60 (confidence-only filter, place
  bet only; threshold taken from the v3 backtest, where this segment
  scored 89.25% over 653 races)
"""
import argparse
import csv
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

LOG = Path(r"D:\keiba\analysis\paper_trade_log.csv")
HEADER = ["race_date", "race_id", "jyo_cd", "race_num", "hasso_time",
          "pred_umaban", "prob_win_rank", "min_win_odds_ev105",
          "prob_place_bin", "prob_place_calib", "min_place_odds_ev105", "pre_win_odds",
          "pre_place_odds_min", "buy_flag_A", "buy_flag_B_win",
          "buy_flag_B_place", "buy_flag_C_place", "actual_jyuni",
          "actual_ninki",
          "actual_tan_pay", "actual_fuku_pay", "fav1_tan_pay",
          "fav1_fuku_pay"]
TARGETS = [("20261128", "1128", 2026, 11, 28),
           ("20261129", "1129", 2026, 11, 29)]
# Date args + overwrite guard (2026-12-02, Gemini review): --date takes one
# or more YYYYMMDD dates (default: the TARGETS above). --force is required
# to re-fill a date whose rows already carry settled results; without it
# the script refuses rather than risk wiping actual_* columns. Re-fills
# always preserve existing actual_* values per race_id, and the log is
# backed up (timestamped) before every rewrite.
_ap = argparse.ArgumentParser(description="Fill paper_trade_log.csv odds from pred CSVs + TS_O1.")
_ap.add_argument("--date", action="append", default=[],
                 help="target date YYYYMMDD (repeatable; default: 20261128 20261129)")
_ap.add_argument("--force", action="store_true",
                 help="allow re-filling dates that already have settled results")
_args = _ap.parse_args()
if _args.date:
    TARGETS = []
    for _d in _args.date:
        try:
            _dt = datetime.strptime(_d, "%Y%m%d")
        except ValueError:
            _ap.error(f"--date must be YYYYMMDD, got {_d!r}")
        TARGETS.append((_d, _d[4:], _dt.year, _dt.month, _dt.day)
                       )
MAX_GAP_MIN = 60

con = sqlite3.connect("file:D:/keiba/jrvltsql/data/keiba.db?mode=ro", uri=True)
con.row_factory = sqlite3.Row


def parse_announce(raw, year):
    """MMDDHHMM -> datetime (naive, JST). Falls back across New Year."""
    month, day = int(raw[:2]), int(raw[2:4])
    hh, mm = int(raw[4:6]), int(raw[6:8])
    return datetime(year, month, day, hh, mm)


new_rows = []
# Read the current log first: settled rows (actual_jyuni filled) for a
# target date must not be silently re-filled with blank results.
_ACTUAL_COLS = ["actual_jyuni", "actual_ninki", "actual_tan_pay",
                "actual_fuku_pay", "fav1_tan_pay", "fav1_fuku_pay"]
_settled_actuals = {}
_existing_all = []
if LOG.exists():
    _existing_all = list(csv.DictReader(LOG.open(encoding="utf-8-sig")))
    _target_dates = {d for d, _md, _y, _m, _dd in TARGETS}
    _settled = [r for r in _existing_all
                if r["race_date"] in _target_dates and (r.get("actual_jyuni") or "")]
    if _settled and not _args.force:
        print(f"ERROR: {_settled[0]['race_date']} already has settled results "
              f"({len(_settled)} rows with actual_jyuni). Re-filling would "
              "blank them. Re-run with --force if this is intentional.",
              file=sys.stderr)
        sys.exit(1)
    for _r in _existing_all:
        if any((_r.get(c) or "") for c in _ACTUAL_COLS):
            _settled_actuals[_r["race_id"]] = {c: _r.get(c, "") for c in _ACTUAL_COLS}
for date, md, yy, mo, dd in TARGETS:
    pred_path = Path(rf"D:\keiba\analysis\pred_{date}.csv")
    if not pred_path.exists():
        print(f"ERROR: prediction file not found: {pred_path} "
              "(run predict_today.py --date {date} first)", file=sys.stderr)
        sys.exit(1)
    preds = list(csv.DictReader(pred_path.open(encoding="utf-8-sig")))
    filled, excluded = [], []
    for p in preds:
        jyo = str(p["JyoCD"]).zfill(2)
        race = int(p["RaceNum"])
        umaban = int(p["Umaban"])
        hhmm = str(p["HassoTime"]).zfill(4)
        post = datetime(yy, mo, dd, int(hhmm[:2]), int(hhmm[2:]))
        snaps = []
        for r in con.execute(
                "SELECT HassoTime AS ann, TanOdds, FukuOddsLow FROM TS_O1 "
                "WHERE Year=? AND MonthDay=? AND JyoCD=? AND RaceNum=? "
                "AND Umaban=? AND TanOdds IS NOT NULL",
                (str(yy), md, jyo, race, umaban)):
            ann = parse_announce(str(r["ann"]), yy)
            if ann > post + timedelta(days=1):
                ann = parse_announce(str(r["ann"]), yy - 1)
            if ann <= post:
                snaps.append((ann, r))
        pre_win, pre_place, b_win, b_place = "", "", 0, 0
        if not snaps:
            excluded.append(f"{jyo}-{race}R (no pre-post announcement)")
        else:
            snaps.sort(key=lambda t: t[0])
            ann, snap = snaps[-1]
            gap = (post - ann).total_seconds() / 60
            if gap > MAX_GAP_MIN:
                excluded.append(
                    f"{jyo}-{race}R (latest announcement {gap:.0f} min "
                    "before post)")
            else:
                pre_win = snap["TanOdds"]
                if float(pre_win) >= float(p["min_win_odds_ev105"]):
                    b_win = 1
                if snap["FukuOddsLow"] is not None:
                    pre_place = snap["FukuOddsLow"]
                    if float(pre_place) >= float(p["min_place_odds_ev105"]):
                        b_place = 1
                filled.append(f"{jyo}-{race}R (gap {gap:.0f} min)")
        _row = {
            "race_date": date,
            "race_id": f"{date}{jyo}{race:02d}",
            "jyo_cd": jyo,
            "race_num": race,
            "hasso_time": p["HassoTime"],
            "pred_umaban": umaban,
            "prob_win_rank": p["prob_win_rank"],
            "min_win_odds_ev105": p["min_win_odds_ev105"],
            "prob_place_bin": p["prob_place_bin"],
            "prob_place_calib": p.get("prob_place_calib", ""),
            "min_place_odds_ev105": p["min_place_odds_ev105"],
            "pre_win_odds": pre_win,
            "pre_place_odds_min": pre_place,
            "buy_flag_A": 1,
            "buy_flag_B_win": b_win,
            "buy_flag_B_place": b_place,
            "buy_flag_C_place": 1 if float(p["prob_place_bin"]) >= 0.60 else 0,
            "actual_jyuni": "", "actual_ninki": "", "actual_tan_pay": "",
            "actual_fuku_pay": "", "fav1_tan_pay": "", "fav1_fuku_pay": "",
        }
        # Keep settled results when re-filling a date (odds fill and
        # settlement write different columns; never blank actuals).
        _row.update(_settled_actuals.get(_row["race_id"], {}))
        new_rows.append(_row)
    print(f"== {date}: odds filled {len(filled)}, excluded {len(excluded)}")
    for s in filled:
        print("  FILLED  ", s)
    for s in excluded:
        print("  EXCLUDED", s)

dates = {d for d, _md, _y, _m, _dd in TARGETS}
existing = []
if _existing_all:
    existing = [r for r in _existing_all
                if r["race_date"] not in dates]
    for r in existing:
        if r.get("buy_flag_C_place") in (None, ""):
            try:
                r["buy_flag_C_place"] = 1 if float(r["prob_place_bin"]) >= 0.60 else 0
            except (TypeError, ValueError):
                r["buy_flag_C_place"] = ""
# Back up the log before rewriting it (the old version rewrote the whole
# file; a crash or wrong date must not lose settled rows).
if LOG.exists():
    _ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    _bak = LOG.with_name(f"{LOG.name}.bak-{_ts}")
    shutil.copy2(LOG, _bak)
    print(f"[backup] log backed up to {_bak.name}")
with LOG.open("w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=HEADER)
    w.writeheader()
    for r in existing + new_rows:
        w.writerow({k: r.get(k, "") for k in HEADER})
print(f"log total rows: {len(existing) + len(new_rows)}")
con.close()
