#!/usr/bin/env python3
"""diff_check_ledger.py -- standard NL diff-check for the paper-trade ledger.

Pipeline role (verification protocol section 5): after the ledger's
actual_* / fav1_* columns are filled (provisionally from RT_SE/RT_HR or
finally from NL_SE/NL_HR), run this check before the settlement is
called final. It recomputes the expected values from the confirmed
NL_SE (DataKubun='7') / NL_HR data with exactly the rules of
fill_results_nl.py and compares them against the ledger, row by row.

This replaces the one-off diff_check_48r.py of 2026-12-02 (kept on the
PC for reference). Differences from that script:
- refund set is IJyoCD {'1','2','3'} (the old script missed '2',
  hassou-jogai, which fill_results_nl.py treats as a refund);
- actual_ninki is compared too;
- any subset of dates can be checked (--date, repeatable), and only
  settled rows (actual_jyuni filled) are compared;
- exit code is 0 only when diffs == 0, so it can gate a pipeline step.

Read-only. Prints one line per difference plus a summary.
"""
import argparse
import csv
import sqlite3
import sys
import tempfile
from pathlib import Path

DB_DEFAULT = r"D:\keiba\jrvltsql\data\keiba.db"
LEDGER_DEFAULT = r"D:\keiba\analysis\paper_trade_log.csv"
REFUND_IJYO = {"1", "2", "3"}  # shusso-torikeshi / hassou-jogai / kyousou-jogai
COMPARE_COLS = ("actual_jyuni", "actual_ninki", "actual_tan_pay",
                "actual_fuku_pay", "fav1_tan_pay", "fav1_fuku_pay")


def _md_candidates(race_date):
    """NL MonthDay has mixed 3/4-char forms; try the 4-char form first."""
    md = race_date[4:]
    out = [md]
    stripped = md.lstrip("0") or "0"
    if stripped not in out:
        out.append(stripped)
    return out


def _hr_pays(conn, year, mds, jyo, rnum):
    row = None
    for md in mds:
        row = conn.execute(
            "SELECT * FROM NL_HR WHERE Year=? AND MonthDay=? AND JyoCD=? "
            "AND CAST(RaceNum AS INTEGER)=?",
            (year, md, jyo, rnum)).fetchone()
        if row is not None:
            break
    if row is None:
        return None
    tan = {}
    for suffix in ("", "2", "3"):
        uma = row[f"TanUmaban{suffix}"]
        pay = row[f"TanPay{suffix}"]
        if uma and str(uma).strip() not in ("", "0", "00"):
            tan[int(uma)] = int(pay or 0)
    fuku = {}
    for i in range(1, 6):
        uma = row["FukuUmaban"] if i == 1 else row[f"FukuUmaban{i}"]
        pay = row["FukuPay"] if i == 1 else row[f"FukuPay{i}"]
        if uma and str(uma).strip() not in ("", "0", "00"):
            fuku[int(uma)] = int(pay or 0)
    return tan, fuku


def _se_rows(conn, year, mds, jyo, rnum):
    for md in mds:
        rows = conn.execute(
            "SELECT Umaban, KakuteiJyuni, Ninki, IJyoCD FROM NL_SE "
            "WHERE Year=? AND MonthDay=? AND JyoCD=? "
            "AND CAST(RaceNum AS INTEGER)=? AND DataKubun='7'",
            (year, md, jyo, rnum)).fetchall()
        if rows:
            return rows
    return []


def _expected_pays(se, tan_map, fuku_map):
    """(jyuni, tan, fuku) for one horse, with fill_results_nl.py rules."""
    ijyo = str(se["IJyoCD"] or "")
    uma = int(se["Umaban"])
    if ijyo in REFUND_IJYO:
        return 0, 100, 100
    if ijyo not in ("", "0"):
        return 0, 0, 0  # kyousou-chuushi / shikkaku etc.
    jyuni = int(se["KakuteiJyuni"] or 0)
    tan = tan_map.get(uma, 0) if jyuni == 1 else 0
    fuku = fuku_map.get(uma, 0) if 1 <= jyuni <= 3 else 0
    return jyuni, tan, fuku


def _as_int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def run_check(db_path, ledger_path, dates=None):
    """Returns (checked, diffs, messages). Read-only."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    with open(ledger_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    messages = []
    checked = 0
    diffs = 0
    for r in rows:
        if str(r.get("actual_jyuni", "")).strip() == "":
            continue  # unsettled rows are out of scope
        date = str(r["race_date"])
        if dates and date not in dates:
            continue
        year = date[:4]
        mds = _md_candidates(date)
        jyo = str(r["jyo_cd"]).zfill(2)
        rnum = int(r["race_num"])
        uma = int(r["pred_umaban"])
        pays = _hr_pays(conn, year, mds, jyo, rnum)
        se_rows = _se_rows(conn, year, mds, jyo, rnum)
        se = next((s for s in se_rows if int(s["Umaban"]) == uma), None)
        if pays is None or se is None:
            messages.append(f"MISSING NL data: {date} jyo={jyo} R{rnum}")
            diffs += 1
            continue
        tan_map, fuku_map = pays
        e_jyuni, e_tan, e_fuku = _expected_pays(se, tan_map, fuku_map)
        expected = {
            "actual_jyuni": e_jyuni,
            "actual_ninki": int(se["Ninki"] or 0),
            "actual_tan_pay": e_tan,
            "actual_fuku_pay": e_fuku,
        }
        fav = next((s for s in se_rows if int(s["Ninki"] or 0) == 1), None)
        if fav is not None:
            _, f_tan, f_fuku = _expected_pays(fav, tan_map, fuku_map)
            expected["fav1_tan_pay"] = f_tan
            expected["fav1_fuku_pay"] = f_fuku
        checked += 1
        for col in COMPARE_COLS:
            if col not in expected:
                continue
            cur = _as_int(r.get(col))
            if cur != expected[col]:
                messages.append(
                    f"DIFF {date} jyo={jyo} R{rnum} uma={uma} {col}: "
                    f"ledger={cur} vs NL={expected[col]}")
                diffs += 1
    conn.close()
    return checked, diffs, messages


def run_self_tests():
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "t.db"
        conn = sqlite3.connect(db)
        conn.execute(
            "CREATE TABLE NL_SE (Year TEXT, MonthDay TEXT, JyoCD TEXT, "
            "RaceNum TEXT, Umaban INTEGER, KakuteiJyuni INTEGER, "
            "Ninki INTEGER, IJyoCD TEXT, DataKubun TEXT)")
        hr_cols = ["Year TEXT", "MonthDay TEXT", "JyoCD TEXT", "RaceNum TEXT",
                   "TanUmaban TEXT", "TanPay TEXT", "TanUmaban2 TEXT",
                   "TanPay2 TEXT", "TanUmaban3 TEXT", "TanPay3 TEXT",
                   "FukuUmaban TEXT", "FukuPay TEXT"]
        for i in range(2, 6):
            hr_cols += [f"FukuUmaban{i} TEXT", f"FukuPay{i} TEXT"]
        conn.execute(f"CREATE TABLE NL_HR ({', '.join(hr_cols)})")

        def se(rnum, uma, jyuni, ninki, ijyo):
            conn.execute("INSERT INTO NL_SE VALUES ('2026','1205','06',?,?,?,?,?,?)",
                         (str(rnum), uma, jyuni, ninki, ijyo, "7"))

        def hr(rnum, tan, fuku):
            vals = {"TanUmaban": "", "TanPay": "", "TanUmaban2": "",
                    "TanPay2": "", "TanUmaban3": "", "TanPay3": "",
                    "FukuUmaban": "", "FukuPay": ""}
            for i in range(2, 6):
                vals[f"FukuUmaban{i}"] = ""
                vals[f"FukuPay{i}"] = ""
            for idx, (u, p) in enumerate(tan):
                sfx = "" if idx == 0 else str(idx + 1)
                vals[f"TanUmaban{sfx}"] = str(u)
                vals[f"TanPay{sfx}"] = str(p)
            for idx, (u, p) in enumerate(fuku):
                sfx = "" if idx == 0 else str(idx + 1)
                vals[f"FukuUmaban{sfx}"] = str(u)
                vals[f"FukuPay{sfx}"] = str(p)
            cols = ["Year", "MonthDay", "JyoCD", "RaceNum"] + [c.split()[0] for c in hr_cols[4:]]
            conn.execute(
                f"INSERT INTO NL_HR ({', '.join(cols)}) VALUES "
                f"({', '.join('?' * len(cols))})",
                ["2026", "1205", "06", str(rnum)] + [vals[c] for c in cols[4:]])

        # R1: pred wins; favorite 2nd
        se(1, 5, 1, 2, "0"); se(1, 3, 2, 1, "0")
        hr(1, [(5, 450)], [(5, 140), (3, 120), (7, 200)])
        # R2: pred refunded via IJyoCD '2' (the case diff_check_48r missed)
        se(2, 8, 0, 3, "2"); se(2, 1, 1, 1, "0")
        hr(2, [(1, 300)], [(1, 110), (2, 150)])
        # R3: pred 3rd with place pay 0 (small field); favorite wins
        se(3, 4, 3, 4, "0"); se(3, 2, 1, 1, "0")
        hr(3, [(2, 260)], [(2, 105), (6, 130)])
        conn.commit()
        conn.close()

        base = {"race_date": "20261205", "jyo_cd": "06",
                "buy_flag_A": "1", "buy_flag_B_win": "0",
                "buy_flag_B_place": "0", "buy_flag_C_place": "0"}
        rows = [
            {**base, "race_id": "T1", "race_num": "1", "pred_umaban": "5",
             "actual_jyuni": "1", "actual_ninki": "2", "actual_tan_pay": "450",
             "actual_fuku_pay": "140", "fav1_tan_pay": "0", "fav1_fuku_pay": "120"},
            {**base, "race_id": "T2", "race_num": "2", "pred_umaban": "8",
             "actual_jyuni": "0", "actual_ninki": "3", "actual_tan_pay": "100",
             "actual_fuku_pay": "100", "fav1_tan_pay": "300", "fav1_fuku_pay": "110"},
            {**base, "race_id": "T3", "race_num": "3", "pred_umaban": "4",
             "actual_jyuni": "3", "actual_ninki": "4", "actual_tan_pay": "0",
             "actual_fuku_pay": "0", "fav1_tan_pay": "260", "fav1_fuku_pay": "105"},
            {**base, "race_id": "T4", "race_num": "4", "pred_umaban": "9",
             "actual_jyuni": "", "actual_ninki": "", "actual_tan_pay": "",
             "actual_fuku_pay": "", "fav1_tan_pay": "", "fav1_fuku_pay": ""},
        ]
        ledger = Path(td) / "ledger.csv"
        with ledger.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        checked, diffs, msgs = run_check(str(db), str(ledger))
        assert (checked, diffs) == (3, 0), (checked, diffs, msgs)
        # corrupt one value -> exactly one diff, naming the column
        rows[0]["actual_tan_pay"] = "999"
        with ledger.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        checked, diffs, msgs = run_check(str(db), str(ledger))
        assert (checked, diffs) == (3, 1), (checked, diffs, msgs)
        assert "actual_tan_pay" in msgs[0], msgs
    print("ALL_DIFF_CHECK_TESTS_PASSED")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Diff-check the paper-trade ledger against NL_SE/NL_HR.")
    ap.add_argument("--db", default=DB_DEFAULT)
    ap.add_argument("--ledger", default=LEDGER_DEFAULT)
    ap.add_argument("--date", action="append", default=None,
                    help="race date YYYYMMDD (repeatable); default: all settled rows")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return run_self_tests()
    checked, diffs, messages = run_check(args.db, args.ledger, args.date)
    for m in messages:
        print(m)
    print(f"checked {checked} rows, diffs: {diffs}")
    return 0 if diffs == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
