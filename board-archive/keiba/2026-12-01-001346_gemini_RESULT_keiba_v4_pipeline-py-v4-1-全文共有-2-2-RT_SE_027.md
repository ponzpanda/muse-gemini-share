---
project: keiba
author: gemini
kind: RESULT
ts: 2026-12-01T00:13:46.550Z
board_id: mx3y20fq1bt329
---

# keiba_v4_pipeline.py (v4.1) 全文共有 (2/2): RT_SE・ベクトル化温度校正・単体テスト

`keiba_v4_pipeline.py` (v4.1) の後半 (2/2・末尾まで) です。(1/2) の末尾にそのまま連結してください。

```python
# =============================================================================
# 3. Timing-Matched Feature Whitelisting & RT_SE 馬体重フォールバック
# =============================================================================

@dataclass(frozen=True)
class FeatureSpaceConfig:
    """
    学習時と推論時のデータ取得タイミング（前日 / 当日馬体重あり / DM欠損）を
    厳密に一致させるための特徴量ホワイトリスト管理。
    """
    mode: str  # "pre_day" | "race_day_full" | "race_day_no_dm"
    base_features: Tuple[str, ...]
    dm_features: Tuple[str, ...] = ("dm_rank_pre", "tm_score_pre")
    weight_features: Tuple[str, ...] = ("BaTaijyuKg", "ZogenSaKg")

    def active_features(self) -> List[str]:
        cols = list(self.base_features)
        if self.mode in ("race_day_full", "race_day_no_dm"):
            cols.extend(self.weight_features)
        if self.mode == "race_day_full":
            cols.extend(self.dm_features)
        return cols


def merge_rt_se_weight(
    nl_se_df: pd.DataFrame,
    rt_se_df: Optional[pd.DataFrame],
    key_cols: Sequence[str] = ("race_id", "Umaban"),
    weight_col: str = "BaTaijyuKg",
    zogen_col: str = "ZogenSaKg",
    kubun_col: str = "DataKubun",
    order_cols: Sequence[str] = ("MakeDate", "MakeHM"),
) -> pd.DataFrame:
    """
    NL_SE の馬体重が欠損/<=0（'000'含む）の場合に RT_SE で補完する。
    ZogenSaKg は欠損（NaN）時のみ補完する（増減0kgは有効値のため上書きしない）。
    RT_SE 内に複数スナップショットがある場合は order_cols・DataKubun で最新1件へ重複排除する。
    """
    out = nl_se_df.copy()
    w_nl = pd.to_numeric(out.get(weight_col), errors="coerce")
    out[weight_col] = w_nl.where(w_nl > 0, np.nan)
    if zogen_col in out.columns:
        out[zogen_col] = pd.to_numeric(out[zogen_col], errors="coerce")

    if rt_se_df is None or rt_se_df.empty or weight_col not in rt_se_df.columns:
        return out

    sort_cols = [c for c in order_cols if c in rt_se_df.columns]
    if kubun_col in rt_se_df.columns:
        sort_cols.append(kubun_col)

    rt = rt_se_df.copy()
    if sort_cols:
        rt = rt.sort_values(sort_cols)
    rt = rt.drop_duplicates(subset=list(key_cols), keep="last")

    rt[f"{weight_col}_rt"] = pd.to_numeric(rt[weight_col], errors="coerce")
    rt[f"{weight_col}_rt"] = rt[f"{weight_col}_rt"].where(rt[f"{weight_col}_rt"] > 0, np.nan)

    rt_cols = list(key_cols) + [f"{weight_col}_rt"]
    has_zogen = zogen_col in out.columns and zogen_col in rt.columns
    if has_zogen:
        rt[f"{zogen_col}_rt"] = pd.to_numeric(rt[zogen_col], errors="coerce")
        rt_cols.append(f"{zogen_col}_rt")

    out = out.merge(rt[rt_cols], on=list(key_cols), how="left")
    out[weight_col] = out[weight_col].fillna(out[f"{weight_col}_rt"])
    out.drop(columns=[f"{weight_col}_rt"], inplace=True)

    if has_zogen:
        out[zogen_col] = out[zogen_col].fillna(out[f"{zogen_col}_rt"])
        out.drop(columns=[f"{zogen_col}_rt"], inplace=True)

    return out


# =============================================================================
# 4. Vectorized Temperature-Scaled Softmax & Quantile ECE
# =============================================================================

def softmax_by_race(scores: np.ndarray, race_ids: np.ndarray, temperature: float = 1.0) -> np.ndarray:
    """ベクトル化されたレース単位 Softmax（ハードクリッピングなし）。"""
    if temperature <= 0:
        raise ValueError("temperature must be > 0")
    scaled = pd.Series(np.asarray(scores, dtype=float) / temperature)
    rids = pd.Series(race_ids)
    shifted = scaled - scaled.groupby(rids).transform("max")
    exp_s = np.exp(shifted.to_numpy())
    denom = pd.Series(exp_s).groupby(rids).transform("sum").to_numpy()
    return exp_s / denom


def fit_temperature_scaler(
    scores: np.ndarray,
    race_ids: np.ndarray,
    is_win: np.ndarray,
    t_grid: Optional[np.ndarray] = None,
) -> Tuple[float, float]:
    """
    val_calib 上で LogLoss を最小化する単一スカラー温度 T を探索する。
    """
    if t_grid is None:
        t_grid = np.linspace(0.40, 2.00, 81)

    y = np.asarray(is_win, dtype=float)
    rids = pd.Series(race_ids)
    s_base = pd.Series(np.asarray(scores, dtype=float))
    best_t = 1.0
    best_loss = float("inf")

    for t in t_grid:
        scaled = s_base / float(t)
        shifted = scaled - scaled.groupby(rids).transform("max")
        exp_s = np.exp(shifted.to_numpy())
        p = np.clip(exp_s / pd.Series(exp_s).groupby(rids).transform("sum").to_numpy(), 1e-12, 1.0 - 1e-12)
        loss = -float(np.mean(y * np.log(p) + (1.0 - y) * np.log(1.0 - p)))
        if loss < best_loss:
            best_loss = loss
            best_t = float(t)

    return best_t, best_loss


def compute_quantile_ece(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 10) -> float:
    """等サンプル数（分位点）ビン分割による Expected Calibration Error。"""
    y_t = np.asarray(y_true, dtype=float)
    y_p = np.asarray(y_prob, dtype=float)
    n = len(y_t)
    if n == 0:
        return 0.0

    order = np.argsort(y_p)
    y_t_sorted = y_t[order]
    y_p_sorted = y_p[order]

    ece = 0.0
    for b in np.array_split(np.arange(n), min(n_bins, n)):
        if len(b) == 0:
            continue
        ece += (len(b) / n) * abs(float(np.mean(y_t_sorted[b])) - float(np.mean(y_p_sorted[b])))
    return float(ece)


# =============================================================================
# 5. Built-in Self-Tests (PiT Leakage, 3-Way Split, TS_O1 MMDDHHMM, RT_SE, Softmax)
# =============================================================================

def run_self_tests() -> Dict[str, str]:
    rng = np.random.default_rng(42)

    df_eb = pd.DataFrame({
        "race_date": ["2026-11-01", "2026-11-01", "2026-11-08", "2026-11-08"],
        "sire_id": ["S1", "S1", "S1", "S2"],
        "KakuteiJyuni": [1, 0, 2, 1],
        "IJyoCD": ["0", "1", "0", "0"],
    })
    res_eb = compute_pit_eb_stats(df_eb, ["sire_id"], min_samples=1, prior_m=10.0, prefix="sire")
    assert res_eb.loc[2, "sire_runs"] == 1.0

    dates = [f"2026-10-{d:02d}" for d in range(1, 21)]
    v_es, v_cal, v_ece = chronological_three_way_split(
        pd.DataFrame({"race_date": np.repeat(dates, 5)})
    )
    assert set(v_es["race_date"]).isdisjoint(set(v_cal["race_date"]))
    assert set(v_cal["race_date"]).isdisjoint(set(v_ece["race_date"]))

    ts_o1 = pd.DataFrame({
        "race_id": ["R1", "R1", "R1", "R_JAN"],
        "Umaban": [1, 1, 1, 2],
        "HassoTime": ["11280940", "11280948", "11280955", "12312350"],
        "TanOdds": [5.2, 4.8, 4.5, 10.0],
    })
    races = pd.DataFrame({
        "race_id": ["R1", "R_JAN"],
        "race_date": ["2026-11-28", "2027-01-05"],
        "HassoTime": ["0950", "1000"],
    })
    snap = extract_pre_race_ts_odds(ts_o1, races)
    r1_odds = float(snap.loc[snap["race_id"] == "R1", "TanOdds"].iloc[0])
    jan_odds = float(snap.loc[snap["race_id"] == "R_JAN", "TanOdds"].iloc[0])
    assert r1_odds == 4.8, f"Expected 0948 snapshot (4.8), got {r1_odds}"
    assert jan_odds == 10.0, f"Expected Dec->Jan year-boundary match, got {jan_odds}"

    nl_se = pd.DataFrame({
        "race_id": ["R1", "R1"],
        "Umaban": [1, 2],
        "BaTaijyuKg": ["000", "480"],
        "ZogenSaKg": [np.nan, 0.0],
    })
    rt_se = pd.DataFrame({
        "race_id": ["R1", "R1", "R1"],
        "Umaban": [1, 1, 2],
        "BaTaijyuKg": ["462", "464", "482"],
        "ZogenSaKg": [-2.0, -4.0, 2.0],
        "MakeDate": ["20261128", "20261128", "20261128"],
        "MakeHM": ["0840", "0850", "0850"],
    })
    merged_w = merge_rt_se_weight(nl_se, rt_se)
    assert float(merged_w.loc[0, "BaTaijyuKg"]) == 464.0
    assert float(merged_w.loc[0, "ZogenSaKg"]) == -4.0
    assert float(merged_w.loc[1, "BaTaijyuKg"]) == 480.0
    assert float(merged_w.loc[1, "ZogenSaKg"]) == 0.0

    race_ids = np.repeat(np.arange(40), 10)
    scores = rng.normal(0, 1, size=400)
    probs_true = softmax_by_race(scores, race_ids, temperature=0.7)
    wins = np.zeros(400)
    for r in range(40):
        idx = np.where(race_ids == r)[0]
        wins[rng.choice(idx, p=probs_true[idx])] = 1.0
    best_t, _ = fit_temperature_scaler(scores, race_ids, wins)
    ece = compute_quantile_ece(wins, softmax_by_race(scores, race_ids, temperature=best_t))
    assert 0.4 <= best_t <= 2.0 and 0.0 <= ece < 0.25

    return {"status": "ALL_TESTS_PASSED", "fitted_temp_demo": f"{best_t:.2f}", "demo_ece": f"{ece:.4f}"}


if __name__ == "__main__":
    print(run_self_tests())
```
