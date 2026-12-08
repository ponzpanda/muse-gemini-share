import argparse
import json
import pickle
import sqlite3
from datetime import datetime
from pathlib import Path
import numpy as np
import pandas as pd
from train_eval_v3 import build_features, softmax_by_race

DB_PATH = Path(r"D:\keiba\jrvltsql\data\keiba.db")
MODEL_PATH = Path(r"D:\keiba\analysis\models_v3.pkl")
TARGET_DATE = "20261129"


def load_data_for_prediction(db_path, target_date):
    target_year = target_date[:4]
    target_md = target_date[4:]

    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)

    try:
        q_past = f"""
        SELECT
            se.Year, se.MonthDay, se.JyoCD, se.Kaiji, se.Nichiji, se.RaceNum,
            se.KettoNum, se.Wakuban, se.Umaban, se.FutanKg,
            se.BaTaijyuKg, se.ZogenSaKg, se.KisyuCode, se.ChokyosiCode,
            se.KakuteiJyuni, se.IJyoCD, se.Odds, se.Ninki,
            se.TimeDiff, se.HaronTimeL3, se.Jyuni4c,
            ra.Kyori, ra.TrackCD, ra.HassoTime,
            COALESCE(NULLIF(ra.SibaBabaCD, '0'), NULLIF(ra.DirtBabaCD, '0'), '0') AS BabaCD
        FROM NL_SE se
        INNER JOIN NL_RA ra
            ON se.Year = ra.Year AND se.MonthDay = ra.MonthDay
            AND se.JyoCD = ra.JyoCD AND se.Kaiji = ra.Kaiji
            AND se.Nichiji = ra.Nichiji AND se.RaceNum = ra.RaceNum
        WHERE se.DataKubun = '7' AND ra.DataKubun = '7'
          AND (se.Year || se.MonthDay) < '{target_date}'
          AND se.IJyoCD NOT IN ('1', '2', '3')
        """
        df_past = pd.read_sql_query(q_past, conn)

        q_today_se = f"""
        SELECT
            Year, MonthDay, JyoCD, Kaiji, Nichiji, RaceNum,
            KettoNum, Wakuban, Umaban, FutanKg,
            BaTaijyuKg, ZogenSaKg, KisyuCode, ChokyosiCode,
            DataKubun, MakeDate
        FROM NL_SE
        WHERE Year = '{target_year}' AND MonthDay = '{target_md}'
        """
        df_t_se = pd.read_sql_query(q_today_se, conn)

        q_today_ra = f"""
        SELECT
            Year, MonthDay, JyoCD, Kaiji, Nichiji, RaceNum,
            Kyori, TrackCD, HassoTime,
            COALESCE(NULLIF(SibaBabaCD, '0'), NULLIF(DirtBabaCD, '0'), '0') AS BabaCD,
            DataKubun, MakeDate
        FROM NL_RA
        WHERE Year = '{target_year}' AND MonthDay = '{target_md}'
        """
        df_t_ra = pd.read_sql_query(q_today_ra, conn)

        if df_t_se.empty or df_t_ra.empty:
            raise ValueError(f"target date ({target_date}) not in DB. Sync raceday data first.")

        se_keys = ["Year", "MonthDay", "JyoCD", "Kaiji", "Nichiji", "RaceNum", "Umaban"]
        df_t_se = df_t_se.sort_values(["MakeDate", "DataKubun"], ascending=False).drop_duplicates(se_keys)

        # Bodyweight fallback (2026-12-01; design adopted from Gemini review,
        # user approved): on raceday the NL_SE weights are still blank, while
        # RT_SE carries the announced weights (~1h before each race; measured
        # 337/338 horses on 2026-11-28). Fill BaTaijyuKg where the NL value is
        # missing or <= 0, and ZogenSaKg only where NL is missing (a weight
        # change can be negative, so no > 0 guard there). Best-effort: the
        # RT_SE columns are checked at runtime and any schema surprise leaves
        # the NL values untouched.
        try:
            rt_cols = [r[1] for r in conn.execute("PRAGMA table_info(RT_SE)")]
            if "BaTaijyuKg" in rt_cols:
                rt_sel = [c for c in se_keys + ["BaTaijyuKg", "ZogenSaKg", "MakeDate", "DataKubun"] if c in rt_cols]
                q_rt = f"""
                SELECT {", ".join(rt_sel)}
                FROM RT_SE
                WHERE Year = '{target_year}' AND MonthDay = '{target_md}'
                """
                df_rt = pd.read_sql_query(q_rt, conn)
                # RT_SE may hold several snapshots per horse: keep the latest
                # (Gemini review checklist, 2026-12-01).
                order = [c for c in ["MakeDate", "DataKubun"] if c in df_rt.columns]
                if order:
                    df_rt = df_rt.sort_values(order, ascending=False).drop_duplicates(se_keys, keep="first")
                else:
                    df_rt = df_rt.drop_duplicates(se_keys, keep="last")
                if not df_rt.empty:
                    df_t_se = df_t_se.merge(df_rt, on=se_keys, how="left", suffixes=("", "_rt"))
                    w_nl = pd.to_numeric(df_t_se["BaTaijyuKg"], errors="coerce")
                    w_rt = pd.to_numeric(df_t_se["BaTaijyuKg_rt"], errors="coerce")
                    df_t_se["BaTaijyuKg"] = w_nl.where(w_nl > 0, w_rt)
                    df_t_se = df_t_se.drop(columns=["BaTaijyuKg_rt"])
                    if "ZogenSaKg_rt" in df_t_se.columns:
                        z_nl = pd.to_numeric(df_t_se["ZogenSaKg"], errors="coerce")
                        z_rt = pd.to_numeric(df_t_se["ZogenSaKg_rt"], errors="coerce")
                        df_t_se["ZogenSaKg"] = z_nl.where(z_nl.notna(), z_rt)
                        df_t_se = df_t_se.drop(columns=["ZogenSaKg_rt"])
                    filled = int((pd.to_numeric(df_t_se["BaTaijyuKg"], errors="coerce") > 0).sum())
                    print(f"[weight fallback] RT_SE weights available for {filled}/{len(df_t_se)} horses")
        except Exception as e:
            print(f"[weight fallback] skipped ({e})")

        ra_keys = ["Year", "MonthDay", "JyoCD", "Kaiji", "Nichiji", "RaceNum"]
        df_t_ra = df_t_ra.sort_values(["MakeDate", "DataKubun"], ascending=False).drop_duplicates(ra_keys)

        df_today = df_t_se.drop(columns=["DataKubun", "MakeDate"]).merge(
            df_t_ra.drop(columns=["DataKubun", "MakeDate"]),
            on=ra_keys,
            how="inner"
        )

        df_today = df_today[pd.to_numeric(df_today["Umaban"], errors="coerce") > 0].copy()
        for col in ["KakuteiJyuni", "Odds", "Ninki", "TimeDiff", "HaronTimeL3", "Jyuni4c"]:
            df_today[col] = np.nan

        df_all = pd.concat([df_past, df_today], ignore_index=True)

        # Mining: NL_DM (accumulated) + RT_DM (realtime, filled on raceday).
        # Same columns in both; dedup keeps the latest MakeHM per horse.
        q_dm = f"""
        SELECT Year, MonthDay, JyoCD, Kaiji, Nichiji, RaceNum,
               Umaban, MakeDate, MakeHM, DMTime, DMGosaP, DMGosaM
        FROM NL_DM
        WHERE (Year || MonthDay) <= '{target_date}'
        UNION ALL
        SELECT Year, MonthDay, JyoCD, Kaiji, Nichiji, RaceNum,
               Umaban, MakeDate, MakeHM, DMTime, DMGosaP, DMGosaM
        FROM RT_DM
        WHERE (Year || MonthDay) <= '{target_date}'
        """
        df_dm = pd.read_sql_query(q_dm, conn)
        dm_keys = ["Year", "MonthDay", "JyoCD", "Kaiji", "Nichiji", "RaceNum", "Umaban"]
        df_dm = df_dm.sort_values(["MakeDate", "MakeHM"], ascending=False).drop_duplicates(dm_keys)

        q_hc = f"""
        SELECT KettoNum, ChokyoDate, HaronTime4, LapTime2, LapTime1
        FROM NL_HC
        WHERE ChokyoDate < '{target_date}' AND CAST(HaronTime4 AS INTEGER) > 0
        """
        df_hc = pd.read_sql_query(q_hc, conn)

        # NL_WC real schema: cumulative totals + per-200m laps (same aliasing as train_eval_v3)
        q_wc = f"""
        SELECT KettoNum, ChokyoDate,
               HaronTime5Total AS HaronTime5,
               HaronTime4Total AS HaronTime4,
               LapTime_400M_200M AS LapTime2,
               LapTime_200M_0M AS LapTime1
        FROM NL_WC
        WHERE ChokyoDate < '{target_date}' AND CAST(HaronTime4Total AS INTEGER) > 0
        """
        df_wc = pd.read_sql_query(q_wc, conn)
    finally:
        conn.close()

    return df_all, df_dm, df_hc, df_wc


def run_prediction(target_date, backup=True, suffix="", force_overwrite=False):
    # Morning-record protection (2026-12-08, independent-review fix):
    # the canonical pred_<date>.csv is the official morning record that
    # fill_log_ts.py reads into the ledger. Once it exists, a plain
    # re-run is refused before any work happens, so an afternoon re-run
    # can never silently replace it. Afternoon re-runs must be recorded
    # separately with --suffix (pred_<date>_<suffix>.csv). Only an
    # explicit --force-overwrite replaces the official record, and even
    # then the old file is kept as a timestamped .bak (unless --no-backup).
    _out_dir = Path(r"D:\keiba\analysis")
    _official = _out_dir / f"pred_{target_date}.csv"
    _official_all = _out_dir / f"pred_{target_date}_all.csv"
    if not suffix and not force_overwrite and (_official.exists() or _official_all.exists()):
        raise SystemExit(
            f"[refused] official prediction for {target_date} already exists "
            f"({_official.name}). The morning run is the official record and "
            "is never overwritten. Record an afternoon re-run separately "
            "with --suffix (e.g. --suffix pm). Use --force-overwrite only "
            "to deliberately replace the official record."
        )
    with open(MODEL_PATH, "rb") as f:
        art = pickle.load(f)

    df_all, df_dm, df_hc, df_wc = load_data_for_prediction(DB_PATH, target_date)
    df_feat = build_features(df_all, df_dm, df_hc, df_wc, is_inference=True)

    df_pred = df_feat[(df_feat["Year"].astype(str) + df_feat["MonthDay"].astype(str).str.zfill(4)) == target_date].copy()

    for col in art["cat_cols"]:
        df_pred[col] = pd.Categorical(df_pred[col].astype(str), categories=art["cat_categories"][col])

    X = df_pred[art["feature_cols"]]
    df_pred["prob_win_bin"] = art["m_win_bin"].predict_proba(X)[:, 1]
    df_pred["score_win_rank"] = art["m_win_rank"].predict(X)
    # Probability calibration (Step 1, 2026-12-01): if calib_params.json
    # exists, divide the lambdarank scores by the fitted temperature
    # before the softmax. Fitted on the 2026-05..11 OOF predictions
    # (T=0.14; quantile ECE 0.0221 -> 0.0099). Missing/broken file = T=1.
    _temp = 1.0
    _calib_path = Path(r"D:\keiba\analysis\calib_params.json")
    if _calib_path.exists():
        try:
            _temp = float(json.loads(_calib_path.read_text(encoding="utf-8"))["temperature_win_rank"])
        except Exception:
            _temp = 1.0
    if _temp != 1.0:
        df_pred["_score_cal"] = df_pred["score_win_rank"] / _temp
        df_pred["prob_win_rank"] = softmax_by_race(df_pred, "_score_cal")
        df_pred = df_pred.drop(columns=["_score_cal"])
        print(f"[calibration] temperature {_temp} applied to prob_win_rank")
    else:
        df_pred["prob_win_rank"] = softmax_by_race(df_pred, "score_win_rank")
    df_pred["prob_place_bin"] = art["m_place_bin"].predict_proba(X)[:, 1]
    # Place calibration (Step 2, adopted 2026-12-01): Platt scaling fitted
    # on the OOF val_calib split. Recorded in parallel as prob_place_calib
    # for strategy-G evaluation; strategy C keeps using the raw
    # prob_place_bin >= 0.60. Missing/broken params -> calib = raw.
    df_pred["prob_place_calib"] = df_pred["prob_place_bin"]
    try:
        _pcal_path = Path(r"D:\keiba\analysis\place_calib_params.json")
        if _pcal_path.exists():
            _pcal = json.loads(_pcal_path.read_text(encoding="utf-8"))
            _a = float(_pcal["platt_a"])
            _b = float(_pcal["platt_b"])
            _p = df_pred["prob_place_bin"].clip(1e-12, 1 - 1e-12)
            _logit = np.log(_p / (1 - _p))
            df_pred["prob_place_calib"] = 1.0 / (1.0 + np.exp(-(_a * _logit + _b)))
            print(f"[place calibration] Platt a={_a} b={_b} applied -> prob_place_calib")
    except Exception as _e:
        print(f"[place calibration] skipped ({_e})")
    df_pred["min_win_odds_ev105"] = (1.05 / df_pred["prob_win_rank"]).round(1)
    df_pred["min_place_odds_ev105"] = (1.05 / df_pred["prob_place_bin"]).round(1)

    df_pred = df_pred.sort_values(["JyoCD", "RaceNum", "prob_win_rank", "Umaban"], ascending=[True, True, False, True])
    df_pred["rank_in_race"] = df_pred.groupby("race_id")["prob_win_rank"].rank(ascending=False, method="min").astype(int)
    top1 = df_pred.groupby("race_id", as_index=False).nth(0).copy()

    out_cols = [
        "JyoCD", "RaceNum", "HassoTime", "Umaban", "BaTaijyuKg",
        "prob_win_rank", "min_win_odds_ev105",
        "prob_place_bin", "prob_place_calib", "min_place_odds_ev105", "dm_rank_pre"
    ]
    res = top1[out_cols].sort_values(["HassoTime", "JyoCD", "RaceNum"])

    _sfx = f"_{suffix.lstrip('_')}" if suffix else ""
    out_csv = Path(r"D:\keiba\analysis") / f"pred_{target_date}{_sfx}.csv"
    out_all_csv = Path(r"D:\keiba\analysis") / f"pred_{target_date}{_sfx}_all.csv"
    # Backup guard: an existing output at the target name (a suffixed
    # re-run, or the official record under --force-overwrite) is moved to
    # a timestamped backup first. --no-backup skips this and overwrites
    # directly. Plain re-runs of the official record never reach this
    # point: they are refused at the top of run_prediction.
    if backup:
        _ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        for _p in (out_csv, out_all_csv):
            if _p.exists():
                _bak = _p.with_name(f"{_p.name}.bak-{_ts}")
                _p.rename(_bak)
                print(f"[backup] existing output moved to {_bak.name}")
    res.to_csv(out_csv, index=False, encoding="utf-8-sig")

    # Full runner scores for the ledger (Gemini request, 2026-11-27):
    # every horse's raw scores, not only the top1 pick.
    all_cols = [
        "JyoCD", "RaceNum", "HassoTime", "Umaban", "BaTaijyuKg", "rank_in_race",
        "prob_win_bin", "score_win_rank", "prob_win_rank", "min_win_odds_ev105",
        "prob_place_bin", "prob_place_calib", "min_place_odds_ev105", "dm_rank_pre"
    ]
    res_all = df_pred[all_cols].sort_values(["HassoTime", "JyoCD", "RaceNum", "rank_in_race"])
    res_all.to_csv(out_all_csv, index=False, encoding="utf-8-sig")
    print(f"[saved] {out_all_csv.resolve()} ({len(res_all)} runners)")

    print(f"=== {target_date} predictions (top1 per race by lambdarank) ===")
    print(res.to_string(index=False))
    print(f"\n[saved] {out_csv.resolve()}")
    print("paper-trade rule: bet virtual 100 yen win only if pre-race odds >= min_win_odds_ev105,")
    print("and virtual 100 yen place only if place odds >= min_place_odds_ev105.")


if __name__ == "__main__":
    _ap = argparse.ArgumentParser(description="Predict top1/all runners for a race date (v3 model).")
    _ap.add_argument("--date", default=TARGET_DATE,
                     help="target date YYYYMMDD (default: %(default)s)")
    _ap.add_argument("--no-backup", action="store_true",
                     help="overwrite existing pred CSVs without timestamped backup")
    _ap.add_argument("--suffix", default="",
                     help="record this run separately as pred_<date>_<suffix>.csv "
                          "(e.g. --suffix pm for an afternoon re-run). The "
                          "unsuffixed pred_<date>.csv is the official morning "
                          "record and is never overwritten without it.")
    _ap.add_argument("--force-overwrite", action="store_true",
                     help="deliberately replace the official pred_<date>.csv "
                          "(keeps a timestamped .bak unless --no-backup)")
    _args = _ap.parse_args()
    try:
        datetime.strptime(_args.date, "%Y%m%d")
    except ValueError:
        _ap.error(f"--date must be YYYYMMDD, got {_args.date!r}")
    if _args.suffix and not all(c.isalnum() or c in "-_" for c in _args.suffix):
        _ap.error(f"--suffix must be filename-safe, got {_args.suffix!r}")
    run_prediction(_args.date, backup=not _args.no_backup,
                   suffix=_args.suffix, force_overwrite=_args.force_overwrite)
