#!/usr/bin/env python3
"""Exp-C3: vision aggTrades 秒波形 + 1mマイクロ特徴量の天井/昇格判定.

Exp-C1と同一プロトコル: 発見窓2026-01..08のみ、厳密ラベル y_win(d)=I(d*dclose>0)
(同値負け)、M1符号反対称拡張、本番方向メタ評価、Expanding 5fold OOF 2026-04..08、
24hエンバーゴ、ゴールデン19-24時 時系列閾値ポリシーPareto (閾値はOOF内選択=楽観側)。
metrics由来列は全面除外 (未来参照リーク前科)。特徴量はバー確定時刻以前の約定のみ。
"""
import json, math, hashlib, os, sys, time
from pathlib import Path
import numpy as np
import pandas as pd

SEED = 20261223
HORIZONS = {"1m": (1, 4), "5m": (5, 6)}
C1_SIGNED = ["clv", "ret1m", "ret_3m", "ret_5m", "bb_z20", "taker_z300", "basis_z60",
             "tt_ls_z300", "acct_ls_z300", "funding_bps", "ret1m_z60", "wick_asym",
             "vwap_z20", "dbasis_1m", "cvd_div5m", "oi_btc_chg60", "oi_btc_z300",
             "log_taker_ls_z300", "funding_chg", "funding_z_events"]
C1_UNSIGNED = ["w1", "w5", "exhausted", "dir_agree", "sustained", "trades_ratio60",
               "ats_ratio300", "vol_ratio", "regime_id", "body_ratio", "parkinson_ratio",
               "vol_rel20", "amihud_shock_5_60", "is_golden"]
VISION_SIGNED = ["fut_taker_imb_1m", "fut_large_imb_1m", "fut_cvd_z_15m",
                 "fut_cvd5m_z_60m", "perp_spot_vwap_bps"]


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def wilson_lcb(w, n, z=1.959964):
    if not n:
        return None
    p = w / n; d = 1 + z * z / n
    return (p + z * z / (2 * n)) / d - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d


def load_all(parquet, vision_npz, sec_npz):
    df = pd.read_parquet(parquet)
    assert df["t_ms"].max() < 1788220800000, "holdout contamination"
    vz = np.load(vision_npz)
    assert np.array_equal(vz["t_ms"], df["t_ms"].values), "vision t_ms mismatch"
    for c in VISION_SIGNED:
        df[c] = vz[c]
    sz = np.load(sec_npz)
    assert np.array_equal(sz["t_ms"], df["t_ms"].values), "sec t_ms mismatch"
    sec_feats = list(sz["features"]); sec_signed = list(sz["signed"])
    X = sz["X"]
    for j, c in enumerate(sec_feats):
        df[c] = X[:, j]
    # 因果ラグ/ローリング (過去バーのみ)
    for base in ("sec_imb_last15", "sec_imb_last30"):
        s = df[base]
        for lag in (1, 2, 3):
            df[f"{base}_lag{lag}"] = s.shift(lag).fillna(0.0)
            sec_feats.append(f"{base}_lag{lag}"); sec_signed.append(f"{base}_lag{lag}")
        df[f"{base}_mean5"] = s.shift(1).rolling(5).mean().fillna(0.0)
        sec_feats.append(f"{base}_mean5"); sec_signed.append(f"{base}_mean5")
    # agyレビュー反映: 吸収/インパクト/件数ガード (全てバー内・因果)
    df["sec_cnt_log"] = np.log1p(sz["tot_cnt"])
    df["sec_absorb30"] = df["sec_ret_last30_bps"] * df["sec_imb_last30"]
    df["sec_range_per_vol"] = df["sec_range_bps"] / (1.0 + df["sec_vol_log"])
    sec_feats += ["sec_cnt_log", "sec_absorb30", "sec_range_per_vol"]
    sec_signed += ["sec_absorb30"]
    return df, sec_feats, sec_signed


def folds(df):
    t = df["t_ms"].values
    bounds = [int(pd.Timestamp(f"2026-{m:02d}-01", tz="UTC").timestamp() * 1000)
              for m in range(4, 10)]
    out = []
    for k in range(5):
        lo, hi = bounds[k], bounds[k + 1]
        test = np.where((t >= lo) & (t < hi))[0]
        train = np.where(t < lo - 24 * 3600 * 1000)[0]
        out.append((train, test))
    return out


def design(df, idx, horizon, signed, unsigned, mirror=False):
    settle, _ = HORIZONS[horizon]
    close = df["close"].values
    p = df["p_up1" if horizon == "1m" else "p_up5"].values
    ok = idx[idx + settle < len(df)]
    delta = close[ok + settle] - close[ok]
    feats = signed + unsigned
    base = df[feats].values[ok].astype(np.float64)
    if mirror:
        rows, labels, dirs = [], [], []
        for dval in (1.0, -1.0):
            X = base.copy(); X[:, :len(signed)] *= dval
            rows.append(X); labels.append((dval * delta > 0).astype(int))
            dirs.append(np.full(len(ok), dval))
        return ok, np.vstack(rows), np.concatenate(dirs), np.concatenate(labels)
    d = np.where(p[ok] >= 0.5, 1.0, -1.0)
    X = base.copy(); X[:, :len(signed)] *= d[:, None]
    y = (d * delta > 0).astype(int)
    return ok, X, d, y


def fit_predict(Xtr, ytr, Xte):
    from sklearn.linear_model import SGDClassifier
    from sklearn.preprocessing import StandardScaler
    from sklearn.impute import SimpleImputer
    imp = SimpleImputer(strategy="median")
    Xtr_i = imp.fit_transform(Xtr); Xte_i = imp.transform(Xte)
    sc = StandardScaler()
    lr = SGDClassifier(loss="log_loss", penalty="elasticnet", alpha=1e-5,
                       l1_ratio=0.2, max_iter=30, tol=1e-4,
                       random_state=SEED, n_jobs=-1)
    lr.fit(sc.fit_transform(Xtr_i), ytr)
    out = {"logistic": lr.predict_proba(sc.transform(Xte_i))[:, 1]}
    import lightgbm as lgb
    gbm = lgb.LGBMClassifier(max_depth=3, num_leaves=15, n_estimators=300,
                             learning_rate=0.05, subsample=0.8, colsample_bytree=0.8,
                             reg_lambda=1.0, random_state=SEED, n_jobs=-1, verbose=-1)
    gbm.fit(Xtr_i, ytr)
    out["lgbm"] = gbm.predict_proba(Xte_i)[:, 1]
    return out


def pareto(df, idx, prob, direction, horizon):
    settle, spacing = HORIZONS[horizon]
    close = df["close"].values; golden = df["is_golden"].values.astype(bool)
    t = df["t_ms"].values
    days = max(1.0, (t[idx].max() - t[idx].min()) / 86400000)
    sel = golden[idx] & np.isfinite(prob)
    ii, pp, dd = idx[sel], prob[sel], direction[sel]
    chron = np.argsort(ii); ii, pp, dd = ii[chron], pp[chron], dd[chron]
    uniq = np.sort(np.unique(pp))[::-1]

    def fire(thr):
        chosen, last = [], -10 ** 9
        for j in np.where(pp >= thr)[0]:
            if ii[j] - last >= spacing:
                chosen.append(j); last = ii[j]
        return np.array(chosen, dtype=int)

    rows = []
    for target in (1, 3, 5, 10, 15, 20):
        want = int(round(target * days))
        lo, hi, best = 0, len(uniq) - 1, None
        while lo <= hi:
            mid = (lo + hi) // 2; ch = fire(uniq[mid]); c = len(ch)
            if best is None or abs(c - want) < abs(best[1] - want):
                best = (uniq[mid], c, ch)
            if c < want:
                lo = mid + 1
            elif c > want:
                hi = mid - 1
            else:
                break
        thr, c, ch = best
        if not len(ch):
            rows.append({"target_per_day": target, "n": 0}); continue
        bars = ii[ch]
        win_mask = dd[ch] * (close[bars + settle] - close[bars]) > 0
        wins, n = int(win_mask.sum()), len(ch)
        months = pd.to_datetime(t[bars], unit="ms", utc=True).month
        per_month = {}
        for m in sorted(set(months)):
            mm = months == m
            per_month[int(m)] = {"n": int(mm.sum()), "wr": float(win_mask[mm].mean())}
        rows.append({"target_per_day": target, "n": n, "wins": wins, "wr": wins / n,
                     "lcb95": wilson_lcb(wins, n), "per_day": n / days,
                     "per_month": per_month, "threshold": float(thr),
                     "dir_share_up": float((dd[ch] > 0).mean())})
    return rows


def judge(pareto_map):
    """Exp-C1同一基準。主判定は c1+vision の最良 (1m/5m x logistic/lgbm)。"""
    best = None
    for key, rows in pareto_map.items():
        if not key.startswith("c1vision/"):
            continue
        r10 = next(r for r in rows if r["target_per_day"] == 10)
        r3 = next(r for r in rows if r["target_per_day"] == 3)
        cand = {"key": key, "wr10": r10["wr"], "lcb10": r10["lcb95"],
                "month_min10": min(v["wr"] for v in r10["per_month"].values()),
                "wr3": r3["wr"], "n10": r10["n"]}
        if best is None or cand["wr10"] > best["wr10"]:
            best = cand
    promote = (best["wr10"] >= 0.63 and best["lcb10"] >= 0.605
               and best["month_min10"] >= 0.58)
    ceiling = best["wr10"] < 0.60 and best["wr3"] < 0.625
    verdict = "PROMOTE_CANDIDATE" if promote else ("CEILING" if ceiling else "MIDDLE")
    return {"best": best, "verdict": verdict,
            "criteria": "promote: wr10>=63% & LCB>=60.5% & month_min>=58%; "
                        "ceiling: wr10<60% & wr3<62.5% (Exp-C1同一)"}


def main():
    parquet, vision_npz, sec_npz, outdir = sys.argv[1:5]
    out = Path(outdir); out.mkdir(parents=True, exist_ok=True)
    df, sec_feats, sec_signed = load_all(parquet, vision_npz, sec_npz)
    sec_unsigned = [f for f in sec_feats if f not in sec_signed]
    sets = {
        "c1": (C1_SIGNED, C1_UNSIGNED),
        "c1vision": (C1_SIGNED + VISION_SIGNED + sec_signed,
                     C1_UNSIGNED + sec_unsigned),
        "vision": (VISION_SIGNED + sec_signed, sec_unsigned + ["is_golden", "regime_id"]),
    }
    report = {"exp_id": "exp-c3", "seed": SEED,
              "inputs": {p: sha256(p) for p in (parquet, vision_npz, sec_npz)},
              "rows": len(df), "t_max": int(df["t_ms"].max()),
              "feature_sets": {k: {"signed": v[0], "unsigned": v[1]}
                               for k, v in sets.items()},
              "pareto": {}}
    for set_name, (signed, unsigned) in sets.items():
        for horizon in HORIZONS:
            oof_idx, oof_dir, oof_fold, oof_probs = [], [], [], {"logistic": [], "lgbm": []}
            for k, (tr, te) in enumerate(folds(df)):
                t0 = time.time()
                _, Xtr, _, ytr = design(df, tr, horizon, signed, unsigned, mirror=True)
                ok, Xte, dte, _ = design(df, te, horizon, signed, unsigned)
                probs = fit_predict(Xtr, ytr, Xte)
                oof_idx.append(ok); oof_dir.append(dte); oof_fold.append(np.full(len(ok), k))
                for m in oof_probs:
                    oof_probs[m].append(probs[m])
                print(f"{set_name} {horizon} fold{k} {time.time()-t0:.0f}s", flush=True)
            idx = np.concatenate(oof_idx); direction = np.concatenate(oof_dir)
            fold_id = np.concatenate(oof_fold)
            for model, plist in oof_probs.items():
                prob = np.concatenate(plist)
                key = f"{set_name}/{horizon}/{model}"
                report["pareto"][key] = pareto(df, idx, prob, direction, horizon)
                np.savez_compressed(out / f"oof_{set_name}_{horizon}_{model}.npz",
                                    idx=idx, direction=direction, prob=prob, fold=fold_id)
    report["judgement"] = judge(report["pareto"])
    (out / "exp_c3_report.result.json").write_text(json.dumps(report, indent=1))
    for key, rows in report["pareto"].items():
        r = {x["target_per_day"]: x for x in rows}
        print(key, " ".join(f"{t}/d:{r[t]['wr']*100:.2f}%(n={r[t]['n']})"
                            for t in (1, 3, 5, 10, 15, 20)))
    print(json.dumps(report["judgement"], indent=1))


if __name__ == "__main__":
    main()
