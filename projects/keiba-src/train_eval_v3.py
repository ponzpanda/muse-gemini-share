import pickle
import sqlite3
from pathlib import Path
import numpy as np
import pandas as pd
import lightgbm as lgb

DB_PATH = Path(r"D:\keiba\jrvltsql\data\keiba.db")
MODEL_OUT_PATH = Path(r"D:\keiba\analysis\models_v3.pkl")
MIN_TRAIN_MONTHS = 6

CAT_COLS = ["JyoCD", "TrackCD", "BabaCD", "KisyuCode", "ChokyosiCode"]

FEATURE_COLS = [
    "JyoCD", "TrackCD", "Kyori", "RaceNum", "BabaCD", "tosu",
    "Wakuban", "Umaban", "FutanKg", "BaTaijyuKg", "ZogenSaKg",
    "KisyuCode", "ChokyosiCode",
    "prev_jyuni_1", "prev_jyuni_2", "prev_ninki_1", "prev_odds_1",
    "days_since_prev", "kyori_diff_prev",
    "past_win_rate", "past_top3_rate", "past_runs_count",
    "prev_timediff_1", "prev_timediff_2", "prev_agari_rank_1",
    "prev_pos4c_ratio_1", "prev_dm_time_1",
    "same_track_top3_rate",
    "prev_odds_1_race_ratio", "past_top3_rate_race_diff",
    "KisyuCode_win_rate_past", "KisyuCode_top3_rate_past",
    "ChokyosiCode_win_rate_past", "ChokyosiCode_top3_rate_past",
    "hc_count_14d", "hc_best_4f_14d", "hc_best_1f_14d", "hc_best_accel_14d",
    "wc_count_14d", "wc_best_5f_14d", "wc_best_4f_14d", "wc_best_1f_14d", "wc_best_accel_14d",
    "train_total_count_14d", "train_best_1f_14d",
    "dm_time_z_pre", "dm_rank_pre", "dm_gosa_range_pre"
]


def load_historical_data(db_path):
    if not db_path.exists():
        raise FileNotFoundError(f"DB not found: {db_path.resolve()}")
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        query_se = """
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
            ON se.Year = ra.Year
            AND se.MonthDay = ra.MonthDay
            AND se.JyoCD = ra.JyoCD
            AND se.Kaiji = ra.Kaiji
            AND se.Nichiji = ra.Nichiji
            AND se.RaceNum = ra.RaceNum
        WHERE se.DataKubun = '7'
          AND ra.DataKubun = '7'
          AND se.IJyoCD NOT IN ('1', '2', '3')
        """
        df = pd.read_sql_query(query_se, conn)

        query_hr = """
        SELECT
            Year, MonthDay, JyoCD, Kaiji, Nichiji, RaceNum,
            TanUmaban, TanPay, TanUmaban2, TanPay2, TanUmaban3, TanPay3,
            FukuUmaban, FukuPay, FukuUmaban2, FukuPay2, FukuUmaban3, FukuPay3,
            FukuUmaban4, FukuPay4, FukuUmaban5, FukuPay5
        FROM NL_HR
        WHERE DataKubun = '2'
        """
        df_hr = pd.read_sql_query(query_hr, conn)

        query_dm = """
        SELECT
            Year, MonthDay, JyoCD, Kaiji, Nichiji, RaceNum,
            Umaban, MakeHM, DMTime, DMGosaP, DMGosaM
        FROM NL_DM
        WHERE DataKubun = '7'
        """
        df_dm = pd.read_sql_query(query_dm, conn)

        query_hc = """
        SELECT
            KettoNum, ChokyoDate, HaronTime4, LapTime2, LapTime1
        FROM NL_HC
        WHERE CAST(HaronTime4 AS INTEGER) > 0
        """
        df_hc = pd.read_sql_query(query_hc, conn)

        # NL_WC real schema: cumulative HaronTimeNTotal + per-200m LapTime_* columns.
        # Aliased to the HC-style names the feature code expects.
        query_wc = """
        SELECT
            KettoNum, ChokyoDate,
            HaronTime5Total AS HaronTime5,
            HaronTime4Total AS HaronTime4,
            LapTime_400M_200M AS LapTime2,
            LapTime_200M_0M AS LapTime1
        FROM NL_WC
        WHERE CAST(HaronTime4Total AS INTEGER) > 0
        """
        df_wc = pd.read_sql_query(query_wc, conn)
    finally:
        conn.close()
    return df, df_hr, df_dm, df_hc, df_wc


def build_features(df, df_dm, df_hc, df_wc, is_inference=False):
    df = df.copy()
    key_cols = ["Year", "MonthDay", "JyoCD", "Kaiji", "Nichiji", "RaceNum"]
    df["race_id"] = df[key_cols].astype(str).agg("_".join, axis=1)
    df["race_date"] = pd.to_datetime(
        df["Year"].astype(str) + df["MonthDay"].astype(str).str.zfill(4),
        format="%Y%m%d",
        errors="coerce"
    )
    df = df.dropna(subset=["race_date"]).copy()
    df["year_month"] = df["race_date"].dt.to_period("M")

    num_cols = [
        "Wakuban", "Umaban", "FutanKg", "BaTaijyuKg", "ZogenSaKg",
        "KakuteiJyuni", "Odds", "Ninki", "Kyori", "RaceNum",
        "TimeDiff", "HaronTimeL3", "Jyuni4c"
    ]
    for col in num_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df["BaTaijyuKg"] = df["BaTaijyuKg"].where(df["BaTaijyuKg"] > 200, np.nan)
    df["HaronTimeL3"] = df["HaronTimeL3"].where((df["HaronTimeL3"] > 200) & (df["HaronTimeL3"] < 600), np.nan)
    df["Jyuni4c"] = df["Jyuni4c"].where(df["Jyuni4c"] > 0, np.nan)

    # IJyoCD 4 (race stopped) / 5 (disqualified) count as out-of-the-money
    # finishers per JRA-VAN: keep the row, but map KakuteiJyuni 0 -> 99 so it
    # never counts as a win/top3 and ranks below every real finisher.
    if "IJyoCD" in df.columns:
        stopped = df["IJyoCD"].isin(["4", "5"]) & (df["KakuteiJyuni"] == 0)
        df.loc[stopped, "KakuteiJyuni"] = 99

    df["tosu"] = df.groupby("race_id")["Umaban"].transform("count")

    df["target_win"] = np.where(df["KakuteiJyuni"].notna(), (df["KakuteiJyuni"] == 1).astype(int), np.nan)
    df["is_top3"] = np.where(df["KakuteiJyuni"].notna(), ((df["KakuteiJyuni"] >= 1) & (df["KakuteiJyuni"] <= 3)).astype(int), np.nan)

    df["race_agari_rank"] = df.groupby("race_id")["HaronTimeL3"].rank(ascending=True, method="min")
    df["race_pos4c_ratio"] = df["Jyuni4c"] / df["tosu"]

    # --- NL_DM ---
    dm = df_dm.copy()
    dm["Umaban"] = pd.to_numeric(dm["Umaban"], errors="coerce")
    for col in ["DMTime", "DMGosaP", "DMGosaM"]:
        dm[col] = pd.to_numeric(dm[col], errors="coerce")

    dm_cols = key_cols + ["Umaban", "MakeHM", "DMTime", "DMGosaP", "DMGosaM"]
    if "MakeDate" in dm.columns:
        dm = dm.rename(columns={"MakeDate": "MakeDate_dm"})
        dm_cols = dm_cols + ["MakeDate_dm"]
    df = df.merge(
        dm[dm_cols],
        on=key_cols + ["Umaban"],
        how="left"
    )
    hasso_num = pd.to_numeric(df["HassoTime"], errors="coerce")
    make_num = pd.to_numeric(df["MakeHM"], errors="coerce")
    if "MakeDate_dm" in df.columns:
        # Realtime DM for a raceday is published the previous evening
        # (measured 2026-12-13: MakeDate=20261212, MakeHM 1915-1918 for
        # 2026-12-13 races), so a time-of-day-only comparison masks every
        # value. Compare full datetimes when MakeDate is available.
        make_dt = pd.to_datetime(
            df["MakeDate_dm"].astype(str) + df["MakeHM"].astype(str).str.zfill(4),
            format="%Y%m%d%H%M", errors="coerce")
        race_dt = df["race_date"] + pd.to_timedelta(
            (hasso_num // 100).fillna(0).astype(int), unit="h") + pd.to_timedelta(
            (hasso_num % 100).fillna(0).astype(int), unit="m")
        pre_mask = make_dt.notna() & hasso_num.notna() & (make_dt < race_dt)
    else:
        pre_mask = hasso_num.notna() & make_num.notna() & (make_num < hasso_num)

    df["dm_time_raw"] = df["DMTime"]
    df["dm_time_pre"] = np.where(pre_mask, df["DMTime"], np.nan)
    df["dm_gosa_range_pre"] = np.where(pre_mask, df["DMGosaP"] + df["DMGosaM"], np.nan)

    g_race = df.groupby("race_id")
    dm_mean = g_race["dm_time_pre"].transform("mean")
    dm_std = g_race["dm_time_pre"].transform("std").replace(0, np.nan)
    df["dm_time_z_pre"] = (df["dm_time_pre"] - dm_mean) / dm_std
    df["dm_rank_pre"] = g_race["dm_time_pre"].rank(ascending=True, method="min")

    # --- training data (HC / WC) ---
    targets = df[["race_id", "KettoNum", "race_date"]].drop_duplicates()

    hc = df_hc.copy()
    hc["chokyo_date"] = pd.to_datetime(hc["ChokyoDate"].astype(str), format="%Y%m%d", errors="coerce")
    hc = hc.dropna(subset=["chokyo_date"])
    for col in ["HaronTime4", "LapTime2", "LapTime1"]:
        hc[col] = pd.to_numeric(hc[col], errors="coerce")
    hc = hc[hc["HaronTime4"] > 0]
    hc["lap_accel"] = hc["LapTime1"] - hc["LapTime2"]

    m_hc = targets.merge(hc, on="KettoNum", how="inner")
    diff_hc = (m_hc["race_date"] - m_hc["chokyo_date"]).dt.days
    m_hc = m_hc[(diff_hc >= 1) & (diff_hc <= 14)]
    agg_hc = m_hc.groupby(["race_id", "KettoNum"], as_index=False).agg(
        hc_count_14d=("HaronTime4", "count"),
        hc_best_4f_14d=("HaronTime4", "min"),
        hc_best_1f_14d=("LapTime1", "min"),
        hc_best_accel_14d=("lap_accel", "min")
    )
    df = df.merge(agg_hc, on=["race_id", "KettoNum"], how="left")
    df["hc_count_14d"] = df["hc_count_14d"].fillna(0)

    if not df_wc.empty:
        wc = df_wc.copy()
        wc["chokyo_date"] = pd.to_datetime(wc["ChokyoDate"].astype(str), format="%Y%m%d", errors="coerce")
        wc = wc.dropna(subset=["chokyo_date"])
        for col in ["HaronTime5", "HaronTime4", "LapTime2", "LapTime1"]:
            wc[col] = pd.to_numeric(wc[col], errors="coerce")
        wc = wc[wc["HaronTime4"] > 0]
        wc["HaronTime5"] = wc["HaronTime5"].where(wc["HaronTime5"] > 0, np.nan)
        wc["lap_accel"] = wc["LapTime1"] - wc["LapTime2"]

        m_wc = targets.merge(wc, on="KettoNum", how="inner")
        diff_wc = (m_wc["race_date"] - m_wc["chokyo_date"]).dt.days
        m_wc = m_wc[(diff_wc >= 1) & (diff_wc <= 14)]
        agg_wc = m_wc.groupby(["race_id", "KettoNum"], as_index=False).agg(
            wc_count_14d=("HaronTime4", "count"),
            wc_best_5f_14d=("HaronTime5", "min"),
            wc_best_4f_14d=("HaronTime4", "min"),
            wc_best_1f_14d=("LapTime1", "min"),
            wc_best_accel_14d=("lap_accel", "min")
        )
        df = df.merge(agg_wc, on=["race_id", "KettoNum"], how="left")
        df["wc_count_14d"] = df["wc_count_14d"].fillna(0)
    else:
        for col in ["wc_count_14d", "wc_best_5f_14d", "wc_best_4f_14d", "wc_best_1f_14d", "wc_best_accel_14d"]:
            df[col] = 0.0 if col == "wc_count_14d" else np.nan

    df["train_total_count_14d"] = df["hc_count_14d"] + df["wc_count_14d"]
    df["train_best_1f_14d"] = np.fmin(df["hc_best_1f_14d"], df["wc_best_1f_14d"])

    # --- past-race aggregates ---
    df = df.sort_values(["race_date", "JyoCD", "RaceNum", "Umaban"]).reset_index(drop=True)

    g_horse = df.groupby("KettoNum", sort=False)
    df["prev_jyuni_1"] = g_horse["KakuteiJyuni"].shift(1)
    df["prev_jyuni_2"] = g_horse["KakuteiJyuni"].shift(2)
    df["prev_ninki_1"] = g_horse["Ninki"].shift(1)
    df["prev_odds_1"] = g_horse["Odds"].shift(1)
    df["prev_date_1"] = g_horse["race_date"].shift(1)
    df["prev_kyori_1"] = g_horse["Kyori"].shift(1)

    df["prev_timediff_1"] = g_horse["TimeDiff"].shift(1)
    df["prev_timediff_2"] = g_horse["TimeDiff"].shift(2)
    df["prev_agari_rank_1"] = g_horse["race_agari_rank"].shift(1)
    df["prev_pos4c_ratio_1"] = g_horse["race_pos4c_ratio"].shift(1)
    df["prev_dm_time_1"] = g_horse["dm_time_raw"].shift(1)

    df["days_since_prev"] = (df["race_date"] - df["prev_date_1"]).dt.days
    df["kyori_diff_prev"] = df["Kyori"] - df["prev_kyori_1"]

    win_fill = df["target_win"].fillna(0)
    top3_fill = df["is_top3"].fillna(0)
    known_run = df["KakuteiJyuni"].notna().astype(int)

    horse_runs = g_horse.cumcount()
    horse_wins = win_fill.groupby(df["KettoNum"]).cumsum() - win_fill
    horse_top3 = top3_fill.groupby(df["KettoNum"]).cumsum() - top3_fill

    df["past_win_rate"] = np.where(horse_runs > 0, horse_wins / horse_runs, np.nan)
    df["past_top3_rate"] = np.where(horse_runs > 0, horse_top3 / horse_runs, np.nan)
    df["past_runs_count"] = horse_runs

    df["track_group"] = df["TrackCD"].astype(str).str[0]
    ht_runs = df.groupby(["KettoNum", "track_group"], sort=False).cumcount()
    ht_top3 = top3_fill.groupby([df["KettoNum"], df["track_group"]]).cumsum() - top3_fill
    df["same_track_top3_rate"] = np.where(ht_runs > 0, ht_top3 / ht_runs, np.nan)

    race_prev_odds_mean = df.groupby("race_id")["prev_odds_1"].transform("mean").replace(0, np.nan)
    df["prev_odds_1_race_ratio"] = df["prev_odds_1"] / race_prev_odds_mean

    race_top3_mean = df.groupby("race_id")["past_top3_rate"].transform("mean")
    df["past_top3_rate_race_diff"] = df["past_top3_rate"] - race_top3_mean

    df["_known_run"] = known_run
    df["_win_fill"] = win_fill
    df["_top3_fill"] = top3_fill

    for entity in ["KisyuCode", "ChokyosiCode"]:
        df[entity] = df[entity].astype(str)
        daily = (
            df.groupby([entity, "race_date"], as_index=False)
            .agg(runs=("_known_run", "sum"), wins=("_win_fill", "sum"), top3=("_top3_fill", "sum"))
            .sort_values([entity, "race_date"])
        )
        daily["cum_runs"] = daily.groupby(entity)["runs"].cumsum() - daily["runs"]
        daily["cum_wins"] = daily.groupby(entity)["wins"].cumsum() - daily["wins"]
        daily["cum_top3"] = daily.groupby(entity)["top3"].cumsum() - daily["top3"]
        daily[f"{entity}_win_rate_past"] = np.where(
            daily["cum_runs"] > 0, daily["cum_wins"] / daily["cum_runs"], np.nan
        )
        daily[f"{entity}_top3_rate_past"] = np.where(
            daily["cum_runs"] > 0, daily["cum_top3"] / daily["cum_runs"], np.nan
        )
        df = df.merge(
            daily[[entity, "race_date", f"{entity}_win_rate_past", f"{entity}_top3_rate_past"]],
            on=[entity, "race_date"],
            how="left"
        )

    df = df.drop(columns=["_known_run", "_win_fill", "_top3_fill", "track_group"])

    for col in CAT_COLS:
        df[col] = df[col].astype(str).astype("category")

    return df


def build_payout_maps(df_hr):
    key_cols = ["Year", "MonthDay", "JyoCD", "Kaiji", "Nichiji", "RaceNum"]
    df_hr = df_hr.copy()
    df_hr["race_id"] = df_hr[key_cols].astype(str).agg("_".join, axis=1)
    tan_dict, fuku_dict = {}, {}
    tan_cols = [("TanUmaban", "TanPay"), ("TanUmaban2", "TanPay2"), ("TanUmaban3", "TanPay3")]
    fuku_cols = [
        ("FukuUmaban", "FukuPay"), ("FukuUmaban2", "FukuPay2"), ("FukuUmaban3", "FukuPay3"),
        ("FukuUmaban4", "FukuPay4"), ("FukuUmaban5", "FukuPay5")
    ]
    for row in df_hr.itertuples(index=False):
        rid = row.race_id
        for u_col, p_col in tan_cols:
            uma, pay = getattr(row, u_col, None), getattr(row, p_col, None)
            if pd.notna(uma) and pd.notna(pay):
                try:
                    u_i, p_i = int(uma), int(pay)
                    if u_i > 0 and p_i > 0:
                        tan_dict[(rid, u_i)] = p_i
                except ValueError:
                    pass
        for u_col, p_col in fuku_cols:
            uma, pay = getattr(row, u_col, None), getattr(row, p_col, None)
            if pd.notna(uma) and pd.notna(pay):
                try:
                    u_i, p_i = int(uma), int(pay)
                    if u_i > 0 and p_i > 0:
                        fuku_dict[(rid, u_i)] = p_i
                except ValueError:
                    pass
    return tan_dict, fuku_dict


def softmax_by_race(df, score_col):
    max_s = df.groupby("race_id")[score_col].transform("max")
    exp_s = np.exp(df[score_col] - max_s)
    return exp_s / exp_s.groupby(df["race_id"]).transform("sum")


def make_win_bin():
    return lgb.LGBMClassifier(
        objective="binary", n_estimators=1200, learning_rate=0.02,
        num_leaves=23, min_child_samples=30, colsample_bytree=0.8,
        subsample=0.8, random_state=42, n_jobs=-1, verbose=-1
    )


def make_win_rank():
    return lgb.LGBMRanker(
        objective="lambdarank", n_estimators=1200, learning_rate=0.02,
        num_leaves=23, min_child_samples=30, colsample_bytree=0.8,
        subsample=0.8, random_state=42, n_jobs=-1, verbose=-1
    )


def make_place_bin():
    return lgb.LGBMClassifier(
        objective="binary", n_estimators=1200, learning_rate=0.02,
        num_leaves=23, min_child_samples=30, colsample_bytree=0.8,
        subsample=0.8, random_state=42, n_jobs=-1, verbose=-1
    )


def rel_labels(s):
    return np.where(s == 1, 3, np.where(s == 2, 1, 0))


def walk_forward_eval_v3(df, tan_dict, fuku_dict):
    for col in CAT_COLS:
        df[col] = df[col].astype("category")

    months = sorted(df["year_month"].unique())
    eval_records = []

    for i in range(MIN_TRAIN_MONTHS, len(months)):
        val_month = months[i]
        train_df = df[df["year_month"] < val_month]
        val_df = df[df["year_month"] == val_month].copy()
        if val_df.empty:
            continue

        es_month = months[i - 1]
        tr_sub = train_df[train_df["year_month"] < es_month].sort_values("race_id")
        es_sub = train_df[train_df["year_month"] == es_month].sort_values("race_id")

        m_win_bin = make_win_bin()
        m_win_bin.fit(
            tr_sub[FEATURE_COLS], tr_sub["target_win"],
            eval_set=[(es_sub[FEATURE_COLS], es_sub["target_win"])],
            callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)]
        )
        val_df["prob_win_bin"] = m_win_bin.predict_proba(val_df[FEATURE_COLS])[:, 1]

        tr_groups = tr_sub.groupby("race_id", sort=False).size().values
        es_groups = es_sub.groupby("race_id", sort=False).size().values
        tr_rel = rel_labels(tr_sub["KakuteiJyuni"])
        es_rel = rel_labels(es_sub["KakuteiJyuni"])

        m_win_rank = make_win_rank()
        m_win_rank.fit(
            tr_sub[FEATURE_COLS], tr_rel,
            group=tr_groups,
            eval_set=[(es_sub[FEATURE_COLS], es_rel)],
            eval_group=[es_groups],
            callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)]
        )
        val_df["score_win_rank"] = m_win_rank.predict(val_df[FEATURE_COLS])
        val_df["prob_win_rank"] = softmax_by_race(val_df, "score_win_rank")

        m_place_bin = make_place_bin()
        m_place_bin.fit(
            tr_sub[FEATURE_COLS], tr_sub["is_top3"],
            eval_set=[(es_sub[FEATURE_COLS], es_sub["is_top3"])],
            callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)]
        )
        val_df["prob_place_bin"] = m_place_bin.predict_proba(val_df[FEATURE_COLS])[:, 1]

        eval_records.append(val_df)

    all_val = pd.concat(eval_records, ignore_index=True)
    all_val["norm_prob_bin"] = all_val["prob_win_bin"] / all_val.groupby("race_id")["prob_win_bin"].transform("sum")

    all_val["tan_pay"] = [tan_dict.get((r, int(u)), 0) for r, u in zip(all_val["race_id"], all_val["Umaban"])]
    all_val["fuku_pay"] = [fuku_dict.get((r, int(u)), 0) for r, u in zip(all_val["race_id"], all_val["Umaban"])]

    top1_bin = all_val.sort_values(["race_id", "norm_prob_bin", "Umaban"], ascending=[True, False, True]).groupby("race_id", as_index=False).nth(0)
    top1_rank = all_val.sort_values(["race_id", "prob_win_rank", "Umaban"], ascending=[True, False, True]).groupby("race_id", as_index=False).nth(0)
    top1_place = all_val.sort_values(["race_id", "prob_place_bin", "Umaban"], ascending=[True, False, True]).groupby("race_id", as_index=False).nth(0)

    # Save per-race predictions for reliability analysis (monthly / bootstrap / trimmed / popularity-band)
    all_val["is_top1_bin"] = all_val.index.isin(top1_bin.index).astype(int)
    all_val["is_top1_rank"] = all_val.index.isin(top1_rank.index).astype(int)
    all_val["is_top1_place"] = all_val.index.isin(top1_place.index).astype(int)
    eval_cols = [
        "race_id", "year_month", "Umaban", "Ninki", "Odds",
        "target_win", "is_top3", "tan_pay", "fuku_pay",
        "norm_prob_bin", "prob_win_rank", "prob_place_bin",
        "is_top1_bin", "is_top1_rank", "is_top1_place"
    ]
    eval_out = all_val[eval_cols].copy()
    eval_out["year_month"] = eval_out["year_month"].astype(str)
    eval_out.to_csv(r"D:\keiba\analysis\eval_predictions_v3.csv", index=False)
    print("[saved] eval_predictions_v3.csv")

    fav1_cand = all_val[all_val["Ninki"] == 1]
    fav1 = fav1_cand.loc[fav1_cand.groupby("race_id")["Umaban"].idxmin()]

    def show(sub_df, name):
        n = len(sub_df)
        if n == 0:
            print(f"{name:34s} | 0R")
            return
        win_r = sub_df["target_win"].mean() * 100
        top3_r = sub_df["is_top3"].mean() * 100
        tan_roi = sub_df["tan_pay"].sum() / (n * 100) * 100
        fuku_roi = sub_df["fuku_pay"].sum() / (n * 100) * 100
        print(f"{name:34s} | {n:4d}R | win {win_r:5.1f}% (top3 {top3_r:5.1f}%) | tan {tan_roi:6.2f}% | fuku {fuku_roi:6.2f}%")

    print("=" * 110)
    print(f"Walk-Forward results v3 ({months[MIN_TRAIN_MONTHS]} to {months[-1]})")
    print("=" * 110)
    show(fav1, "[BENCH] favorite")
    show(top1_bin, "[WIN binary] top1")
    show(top1_rank, "[WIN lambdarank] top1")
    show(top1_place, "[PLACE binary] top1")
    print("-" * 110)
    print("lambdarank prob thresholds")
    for th in [0.15, 0.20, 0.25, 0.30, 0.35]:
        sub = top1_rank[top1_rank["prob_win_rank"] >= th]
        if len(sub) > 0:
            show(sub, f"  prob_win_rank >= {th:.2f}")
    print("-" * 110)
    print("place prob thresholds")
    for th in [0.40, 0.45, 0.50, 0.55, 0.60]:
        sub = top1_place[top1_place["prob_place_bin"] >= th]
        if len(sub) > 0:
            show(sub, f"  prob_place_bin >= {th:.2f}")


def train_and_save_production_models(df, out_path):
    for col in CAT_COLS:
        df[col] = df[col].astype("category")

    months = sorted(df["year_month"].unique())
    es_month = months[-1]
    tr_df = df[df["year_month"] < es_month].sort_values("race_id")
    es_df = df[df["year_month"] == es_month].sort_values("race_id")

    m_win_bin = make_win_bin()
    m_win_bin.fit(
        tr_df[FEATURE_COLS], tr_df["target_win"],
        eval_set=[(es_df[FEATURE_COLS], es_df["target_win"])],
        callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)]
    )

    tr_groups = tr_df.groupby("race_id", sort=False).size().values
    es_groups = es_df.groupby("race_id", sort=False).size().values
    tr_rel = rel_labels(tr_df["KakuteiJyuni"])
    es_rel = rel_labels(es_df["KakuteiJyuni"])

    m_win_rank = make_win_rank()
    m_win_rank.fit(
        tr_df[FEATURE_COLS], tr_rel, group=tr_groups,
        eval_set=[(es_df[FEATURE_COLS], es_rel)], eval_group=[es_groups],
        callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)]
    )

    m_place_bin = make_place_bin()
    m_place_bin.fit(
        tr_df[FEATURE_COLS], tr_df["is_top3"],
        eval_set=[(es_df[FEATURE_COLS], es_df["is_top3"])],
        callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)]
    )

    cat_categories = {col: df[col].cat.categories.tolist() for col in CAT_COLS}

    artifact = {
        "m_win_bin": m_win_bin,
        "m_win_rank": m_win_rank,
        "m_place_bin": m_place_bin,
        "feature_cols": FEATURE_COLS,
        "cat_cols": CAT_COLS,
        "cat_categories": cat_categories,
        "trained_until": str(months[-1])
    }
    with open(out_path, "wb") as f:
        pickle.dump(artifact, f)
    print(f"[done] production models saved: {out_path.resolve()} (trained until {months[-1]})")


if __name__ == "__main__":
    df_raw, df_hr_raw, df_dm_raw, df_hc_raw, df_wc_raw = load_historical_data(DB_PATH)
    df_feat = build_features(df_raw, df_dm_raw, df_hc_raw, df_wc_raw)
    tan_map, fuku_map = build_payout_maps(df_hr_raw)
    walk_forward_eval_v3(df_feat, tan_map, fuku_map)
    train_and_save_production_models(df_feat, MODEL_OUT_PATH)
