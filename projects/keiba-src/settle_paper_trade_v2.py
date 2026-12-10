"""
settle_paper_trade_v2.py
------------------------
週末集計スクリプト（9系統戦略比較版）。
Gemini 定期返信「2026-12-07-keiba-週末集計スクリプトsettle_paper_trade作成」
（Drive replies/keiba、2026-12-07 09:07 JST）の仕様を Muse が再構成したもの。
返信ドキュメント自体にコード全文が含まれていなかったため、仕様記述からの
再構成であり、Gemini の原文コードそのものではない。
（2026-12-05 の keiba_strategy_g_v2_platt.py と同じ扱い）

仕様（Gemini 返信 §5）:
- 入力: --log-csv paper_trade_log.csv（および任意の --place-calib-json
  place_calib_params.json）。--meta-csv は当方で追加（settled_source は
  実データでは paper_trade_meta.csv 側に日付単位で記録されているため。
  ログ側に settled_source 列があればそちらを優先する）。
- 出力:
  1. 総行数・精算済み数・未精算数・未精算日付内訳
     （race_date / kaisai_date / date 列から自動検出）。
  2. settled_source（RT_HR / NL_HR / UNSETTLED）の件数内訳。
  3. 発走前オッズ（pre_win_odds / pre_place_odds_min）の欠損率
     （NaN の割合。精算済み行が対象。オッズ 1.0 は実在する値であり
     欠損ではない＝2026-12-07 ユーザー裁定で作戦C の分母定義と統一）。
  4. 9系統戦略比較の Markdown 表（および任意の --out-json 出力）。
     比較ロジックは keiba_strategy_g_v2_platt.compare_strategies を再利用
     （A_win / B_win / G_win / C_place / G_place / C_platt_equiv /
     G_place_platt / Bench_fav1_win / Bench_fav1_place）。
- 単体テスト: python3 settle_paper_trade_v2.py --self-test で
  ALL_SETTLE_PAPER_TRADE_TESTS_PASSED を確認。

制約: 固定100円単位・ペーパートレード専用（実馬券購入なし）。
生DB情報・馬名・認証情報は出力しない。入力は台帳 CSV のみを読む。

状態: PC の D:\\keiba\\analysis\\ へ配置済み（2026-12-07）。12/5-6 確定集計を
同日に実行済み。2026-12-07 ユーザー裁定により、オッズの有効性は「存在する」
ことに統一（keiba_strategy_g_v2_platt 側の分母定義と odds_missing_rate）。
2026-12-08 追加：返還行（着順 0）の分離表示。compare_strategies の各行に
refunds 列を追加（bets・払戻合計には含め、hits には数えない。ベンチ行は
台帳に 1番人気の着順が無いため None）。検証プロトコル §5/§6 の改訂に伴う。
PC への配置は次回接続時（2026-12-08 12:45 時点で PC へ SSH 到達不能）。
2026-12-10 追加（Gemini 定期返信「2026-12-10-keiba-校正モニターとレジー
ム分割集計実装」の仕様を再構成。返信にコード全文なし）：
- compute_c_calib_monitor：精算済み作戦C 候補の n・mean_prob_place_raw・
  mean_prob_place_calib・actual_place_rate（返還行を除外。返還の識別は
  2026-12-08 ユーザー裁定の厳密な定義「着順 0 かつ払戻 100」。
  Gemini 返信の「着順 0 のみ」は旧い定義のため採用しない）。
- --regime-split-date YYYYMMDD：日付列の値で修正前後（before_/from_）に
  分割し、9 系統比較と校正モニターを両レジームで同時出力。
  2026-12-07 は RT_DM 取り込み修正日（プロトコル §4 の境界）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from keiba_strategy_g_v2_platt import (  # noqa: E402
    C_PLATT_EQUIV_THRESHOLD,
    G_PLACE_PLATT_MIN_EV,
    G_PLACE_PLATT_MIN_PROB,
    PLACE_PLATT_A,
    PLACE_PLATT_B,
    apply_platt_place_calibration,
    compare_strategies,
)

DATE_COLUMNS = ("race_date", "kaisai_date", "date")
STRATEGY_ORDER = [
    "A_win",
    "B_win (EV>=1.05)",
    "G_win (厳選EV>=1.20)",
    "C_place (>=0.60)",
    "C_platt_equiv (>=0.584)",
    "G_place (prob>=0.55 & EV>=1.05)",
    "G_place_platt (platt>=0.55 & EV>=1.05)",
    "Bench_fav1_win",
    "Bench_fav1_place",
]


def detect_date_column(df: pd.DataFrame) -> str | None:
    for col in DATE_COLUMNS:
        if col in df.columns:
            return col
    return None


def load_place_calib(path: Path | None) -> tuple[float, float]:
    """place_calib_params.json から Platt a/b を読む。無ければ検証済み既定値。"""
    if path is None:
        return PLACE_PLATT_A, PLACE_PLATT_B
    params = json.loads(path.read_text(encoding="utf-8"))
    a = params.get("platt_a", params.get("a", PLACE_PLATT_A))
    b = params.get("platt_b", params.get("b", PLACE_PLATT_B))
    return float(a), float(b)


def resolve_settled_source(
    df: pd.DataFrame,
    date_col: str | None,
    meta_csv: Path | None,
) -> pd.Series:
    """settled_source を決める。優先順位: ログ列 > meta CSV 結合 > UNKNOWN。

    未精算行は UNSETTLED。meta は paper_trade_meta.csv（race_date 単位の
    settled_source 列を持つ）を想定し、ログと同じフォルダにあれば既定で使う。
    """
    settled = pd.to_numeric(df.get("actual_jyuni"), errors="coerce").notna()
    if "settled_source" in df.columns:
        src = df["settled_source"].fillna("").astype(str).str.strip()
        src = src.where(src != "", "UNKNOWN")
    elif meta_csv is not None and meta_csv.exists() and date_col is not None:
        meta = pd.read_csv(meta_csv, dtype={date_col: str})
        if "settled_source" in meta.columns and date_col in meta.columns:
            mapping = dict(
                zip(
                    meta[date_col].astype(str),
                    meta["settled_source"].astype(str),
                )
            )
            src = df[date_col].astype(str).map(mapping).fillna("UNKNOWN")
        else:
            src = pd.Series("UNKNOWN", index=df.index)
    else:
        src = pd.Series("UNKNOWN", index=df.index)
    return pd.Series(np.where(settled, src, "UNSETTLED"), index=df.index)


def odds_missing_rate(series: pd.Series) -> float:
    """NaN の割合（%）。オッズ 1.0 は実在する値であり欠損に数えない
    （2026-12-07 ユーザー裁定: 分母定義と統一）。"""
    s = pd.to_numeric(series, errors="coerce")
    if len(s) == 0:
        return 0.0
    return float((s.isna()).mean() * 100.0)


def compute_c_calib_monitor(
    df_settled: pd.DataFrame,
    place_calib_a: float = PLACE_PLATT_A,
    place_calib_b: float = PLACE_PLATT_B,
) -> dict:
    """作戦C（生確率 >= 0.60）候補の校正モニター。

    サキヨミ知見レビュー提案2（精算時の校正モニター、2026-12-07 採用）を
    settle v2 に組み込んだもの。Gemini 定期返信「2026-12-10-keiba-校正モニ
    ターとレジーム分割集計実装」の仕様を再構成（返信にコード全文なし）。
    返還行はモニターから除外する。返還の識別は 2026-12-08 ユーザー裁定の
    厳密な定義「着順 0 かつ払戻 100」とする（Gemini 返信の「着順 0 のみ」
    という記述は旧い定義であり採用しない。競走中止・失格は払戻 0 のため
    refunds でも hits でもない）。
    実績複勝率は的中定義「払戻 > 0（返還を除く）」で数える。
    C 候補の判定は compare_strategies と同一（buy_flag_C_place 列があれば
    それを使い、無ければ prob_place_bin >= 0.60。複勝オッズは「存在する」
    こと＝> 0 が条件で、1.0 は実在値として分母に入る）。
    """
    p_raw = pd.to_numeric(df_settled.get("prob_place_bin"), errors="coerce")
    if "prob_place_calib" in df_settled.columns:
        p_calib = pd.to_numeric(
            df_settled["prob_place_calib"], errors="coerce"
        )
    else:
        p_calib = apply_platt_place_calibration(
            p_raw, a=place_calib_a, b=place_calib_b
        )
        p_calib.index = df_settled.index
    o_place = pd.to_numeric(
        df_settled.get("pre_place_odds_min"), errors="coerce"
    )
    jyuni = pd.to_numeric(df_settled.get("actual_jyuni"), errors="coerce")
    fuku_pay = pd.to_numeric(
        df_settled.get("actual_fuku_pay"), errors="coerce"
    ).fillna(0)
    if "buy_flag_C_place" in df_settled.columns:
        c_flag = (
            pd.to_numeric(df_settled["buy_flag_C_place"], errors="coerce")
            .fillna(0)
            == 1
        )
    else:
        c_flag = p_raw >= 0.60
    c_flag = c_flag & (o_place.fillna(0) > 0)
    refund = (jyuni == 0) & (fuku_pay == 100)
    refunds_excluded = int((c_flag & refund).sum())
    cand = df_settled[c_flag & ~refund]
    n = int(len(cand))
    if n == 0:
        return {
            "n": 0,
            "mean_prob_place_raw": None,
            "mean_prob_place_calib": None,
            "actual_place_rate_pct": None,
            "refunds_excluded": refunds_excluded,
        }
    cand_raw = pd.to_numeric(cand["prob_place_bin"], errors="coerce")
    cand_calib = p_calib.loc[cand.index]
    cand_fuku = pd.to_numeric(cand["actual_fuku_pay"], errors="coerce").fillna(0)
    hits = int((cand_fuku > 0).sum())
    return {
        "n": n,
        "mean_prob_place_raw": round(float(cand_raw.mean()), 4),
        "mean_prob_place_calib": round(float(cand_calib.mean()), 4),
        "actual_place_rate_pct": round(hits * 100.0 / n, 1),
        "refunds_excluded": refunds_excluded,
    }


def summarize(
    df: pd.DataFrame,
    meta_csv: Path | None,
    place_calib_a: float = PLACE_PLATT_A,
    place_calib_b: float = PLACE_PLATT_B,
    regime_split_date: str | None = None,
) -> dict:
    date_col = detect_date_column(df)
    settled_mask = pd.to_numeric(df.get("actual_jyuni"), errors="coerce").notna()
    df_settled = df[settled_mask].copy()
    df_unsettled = df[~settled_mask].copy()

    src = resolve_settled_source(df, date_col, meta_csv)
    src_counts = src.value_counts().to_dict()
    # 仕様の 3 区分を必ずキーとして出す（0 件でも）
    for key in ("RT_HR", "NL_HR", "UNSETTLED"):
        src_counts.setdefault(key, 0)

    if date_col is not None and not df_unsettled.empty:
        unsettled_dates = (
            df_unsettled[date_col].astype(str).value_counts().to_dict()
        )
    else:
        unsettled_dates = {}

    table = compare_strategies(
        df_settled,
        place_calib_a=place_calib_a,
        place_calib_b=place_calib_b,
    )
    # 表示順を仕様の 9 系統順に固定
    order = {name: i for i, name in enumerate(STRATEGY_ORDER)}
    table["_ord"] = table["strategy"].map(order).fillna(99)
    table = table.sort_values("_ord").drop(columns=["_ord"]).reset_index(drop=True)

    monitor = compute_c_calib_monitor(
        df_settled, place_calib_a=place_calib_a, place_calib_b=place_calib_b
    )

    # レジーム分割（2026-12-10 Gemini 返信の --regime-split-date 仕様）。
    # 日付列の値（YYYYMMDD）と分割日を文字列比較する。2026-12-07 は
    # RT_DM 取り込み修正日（プロトコル §4 のレジーム境界）。
    regimes: dict | None = None
    if regime_split_date is not None and date_col is not None:
        dates = (
            df_settled[date_col]
            .astype(str)
            .str.replace(r"\D", "", regex=True)
        )
        regimes = {}
        for key, mask in (
            (f"before_{regime_split_date}", dates < regime_split_date),
            (f"from_{regime_split_date}", dates >= regime_split_date),
        ):
            sub = df_settled[mask]
            sub_table = compare_strategies(
                sub,
                place_calib_a=place_calib_a,
                place_calib_b=place_calib_b,
            )
            sub_table["_ord"] = sub_table["strategy"].map(order).fillna(99)
            sub_table = (
                sub_table.sort_values("_ord")
                .drop(columns=["_ord"])
                .reset_index(drop=True)
            )
            regimes[key] = {
                "settled_races": int(len(sub)),
                "strategies": sub_table.to_dict(orient="records"),
                "c_calib_monitor": compute_c_calib_monitor(
                    sub,
                    place_calib_a=place_calib_a,
                    place_calib_b=place_calib_b,
                ),
            }

    result = {
        "total_races": int(len(df)),
        "settled_races": int(len(df_settled)),
        "unsettled_races": int(len(df_unsettled)),
        "unsettled_dates": {str(k): int(v) for k, v in unsettled_dates.items()},
        "settled_source": {str(k): int(v) for k, v in src_counts.items()},
        "odds_missing_rate_pct": {
            "pre_win_odds": round(
                odds_missing_rate(df_settled.get("pre_win_odds", pd.Series(dtype=float))),
                1,
            ),
            "pre_place_odds_min": round(
                odds_missing_rate(
                    df_settled.get("pre_place_odds_min", pd.Series(dtype=float))
                ),
                1,
            ),
        },
        "strategies": table.to_dict(orient="records"),
        "c_calib_monitor": monitor,
        "platt_params": {"a": place_calib_a, "b": place_calib_b},
        "c_platt_equiv_threshold": C_PLATT_EQUIV_THRESHOLD,
        "g_place_platt": {
            "min_prob": G_PLACE_PLATT_MIN_PROB,
            "min_ev": G_PLACE_PLATT_MIN_EV,
        },
    }
    if regimes is not None:
        result["regime_split_date"] = regime_split_date
        result["regimes"] = regimes
    return result


def to_markdown_table(table_records: list[dict]) -> str:
    headers = ["strategy", "bets", "hits", "refunds", "hit_rate_pct", "roi_pct", "profit_jpy"]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for r in table_records:
        lines.append(
            "| "
            + " | ".join(
                "-" if r.get(h) is None else str(r.get(h, "")) for h in headers
            )
            + " |"
        )
    return "\n".join(lines)


def render_c_calib_monitor(monitor: dict) -> str:
    if monitor["n"] == 0:
        return (
            "- 作戦C 候補: 0 件（校正モニターは対象なし"
            f"、返還除外 {monitor['refunds_excluded']} 件）"
        )
    return (
        f"- 作戦C 候補: n={monitor['n']} / "
        f"mean_prob_place_raw={monitor['mean_prob_place_raw']} / "
        f"mean_prob_place_calib={monitor['mean_prob_place_calib']} / "
        f"actual_place_rate={monitor['actual_place_rate_pct']}%"
        f"（返還除外 {monitor['refunds_excluded']} 件）"
    )


def render_report(summary: dict, log_path: Path) -> str:
    lines = [
        f"# paper trade settlement: {log_path.name}",
        "",
        f"- total: {summary['total_races']}R / settled: "
        f"{summary['settled_races']}R / unsettled: {summary['unsettled_races']}R",
    ]
    if summary["unsettled_dates"]:
        lines.append(
            "- unsettled dates: "
            + ", ".join(
                f"{d} ({n}R)"
                for d, n in sorted(summary["unsettled_dates"].items())
            )
        )
    lines.append(
        "- settled_source: "
        + ", ".join(
            f"{k}={v}"
            for k, v in sorted(summary["settled_source"].items())
        )
    )
    om = summary["odds_missing_rate_pct"]
    lines.append(
        "- pre-race odds missing rate (settled rows): "
        f"pre_win_odds {om['pre_win_odds']}% / "
        f"pre_place_odds_min {om['pre_place_odds_min']}%"
    )
    lines.append("")
    lines.append("## 9-system comparison (100 yen flat, paper trade only)")
    lines.append("")
    lines.append(to_markdown_table(summary["strategies"]))
    lines.append("")
    lines.append("## 作戦C 校正モニター（精算済み候補のみ・返還行を除外）")
    lines.append("")
    lines.append(render_c_calib_monitor(summary["c_calib_monitor"]))
    if summary.get("regimes"):
        split = summary["regime_split_date"]
        for key in (f"before_{split}", f"from_{split}"):
            reg = summary["regimes"][key]
            label = (
                f"{split} 未満（修正前）"
                if key.startswith("before_")
                else f"{split} 以降（修正後）"
            )
            lines.append("")
            lines.append(f"## レジーム分割: {label}（{reg['settled_races']}R）")
            lines.append("")
            lines.append(to_markdown_table(reg["strategies"]))
            lines.append("")
            lines.append(render_c_calib_monitor(reg["c_calib_monitor"]))
    return "\n".join(lines) + "\n"


def run_self_tests() -> dict:
    import tempfile

    # ---- fixture: 6 行（4 精算済み / 2 未精算）。手計算で検算可能な値 ----
    df = pd.DataFrame(
        {
            "race_date": ["20261205", "20261205", "20261205",
                          "20261206", "20261206", "20261206"],
            "race_id": ["R1", "R2", "R3", "R4", "R5", "R6"],
            "prob_win_rank": [0.35, 0.12, 0.20, 0.04, 0.25, 0.10],
            "prob_place_bin": [0.70, 0.30, 0.58, 0.20, 0.65, 0.40],
            "pre_win_odds": [2.2, 12.0, 6.5, 40.0, np.nan, np.nan],
            "pre_place_odds_min": [1.1, 2.5, 1.9, np.nan, 1.5, np.nan],
            "buy_flag_A": [1, 1, 1, 1, 1, 0],
            "buy_flag_B_win": [0, 1, 1, 0, 1, 0],
            "actual_jyuni": [1, 5, np.nan, 8, 2, np.nan],
            "actual_tan_pay": [220, 0, np.nan, 0, 0, np.nan],
            "actual_fuku_pay": [110, 0, np.nan, 0, 150, np.nan],
            "fav1_tan_pay": [220, 0, np.nan, 0, 0, np.nan],
            "fav1_fuku_pay": [110, 130, np.nan, 0, 150, np.nan],
        }
    )
    with tempfile.TemporaryDirectory() as td:
        meta = Path(td) / "paper_trade_meta.csv"
        meta.write_text(
            "race_date,settled_source\n20261205,RT_HR\n20261206,NL_HR\n",
            encoding="utf-8",
        )
        out_json = Path(td) / "out.json"
        s = summarize(df, meta)

        # 1) 件数・未精算日付
        assert s["total_races"] == 6, s
        assert s["settled_races"] == 4, s
        assert s["unsettled_races"] == 2, s
        assert s["unsettled_dates"] == {"20261205": 1, "20261206": 1}, s
        # 2) settled_source 内訳（meta 結合）
        assert s["settled_source"]["RT_HR"] == 2, s
        assert s["settled_source"]["NL_HR"] == 2, s
        assert s["settled_source"]["UNSETTLED"] == 2, s
        # 3) オッズ欠損率（精算済み 4 行が対象）
        assert s["odds_missing_rate_pct"]["pre_win_odds"] == 25.0, s
        assert s["odds_missing_rate_pct"]["pre_place_odds_min"] == 25.0, s
        # 4) 9 系統表
        rows = {r["strategy"]: r for r in s["strategies"]}
        assert len(rows) == 9, s["strategies"]
        a_win = rows["A_win"]
        assert (a_win["bets"], a_win["hits"]) == (4, 1), a_win
        assert a_win["roi_pct"] == 55.0, a_win  # 220/400
        c_place = rows["C_place (>=0.60)"]
        assert (c_place["bets"], c_place["hits"]) == (2, 2), c_place
        assert c_place["roi_pct"] == 130.0, c_place  # (110+150)/200
        c_platt = rows["C_platt_equiv (>=0.584)"]
        assert (c_platt["bets"], c_platt["hits"]) == (2, 2), c_platt
        g_platt = rows["G_place_platt (platt>=0.55 & EV>=1.05)"]
        assert g_platt["bets"] == 0, g_platt  # EV が 1.05 未満で両方見送り
        bench_w = rows["Bench_fav1_win"]
        assert (bench_w["bets"], bench_w["hits"]) == (4, 1), bench_w
        bench_p = rows["Bench_fav1_place"]
        assert (bench_p["bets"], bench_p["hits"]) == (4, 3), bench_p

        # 5) meta が無い場合は settled は UNKNOWN になる
        s2 = summarize(df, None)
        assert s2["settled_source"]["UNKNOWN"] == 4, s2
        assert s2["settled_source"]["UNSETTLED"] == 2, s2

        # 6) ログ側に settled_source 列がある場合はそちらを優先
        df3 = df.copy()
        df3["settled_source"] = ["NL_HR"] * 6
        s3 = summarize(df3, meta)
        assert s3["settled_source"]["NL_HR"] == 4, s3

        # 7) --out-json 相当: JSON に落として読み戻せる
        out_json.write_text(
            json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        reloaded = json.loads(out_json.read_text(encoding="utf-8"))
        assert reloaded["total_races"] == 6
        assert len(reloaded["strategies"]) == 9

        # 8) Markdown 表が 9 行 + ヘッダ 2 行
        md = to_markdown_table(s["strategies"])
        assert md.count("\n") == 10, md
        assert "Bench_fav1_place" in md

        # 9) 返還行（2026-12-08 採用）：着順 0・払戻 100 は bets と ROI には
        # 入るが hits には数えず、refunds 列に分離表示される
        df_r = pd.DataFrame(
            {
                "race_date": ["20261205", "20261205"],
                "race_id": ["R_REFUND", "R_HIT"],
                "prob_win_rank": [0.40, 0.30],
                "prob_place_bin": [0.70, 0.65],
                "pre_win_odds": [1.8, 2.5],
                "pre_place_odds_min": [1.5, 1.4],
                "buy_flag_A": [1, 1],
                "buy_flag_B_win": [0, 0],
                "actual_jyuni": [0, 2],
                "actual_tan_pay": [100, 0],
                "actual_fuku_pay": [100, 130],
                "fav1_tan_pay": [0, 0],
                "fav1_fuku_pay": [100, 130],
            }
        )
        s_r = summarize(df_r, None)
        rows_r = {r["strategy"]: r for r in s_r["strategies"]}
        c_r = rows_r["C_place (>=0.60)"]
        assert (c_r["bets"], c_r["hits"], c_r["refunds"]) == (2, 1, 1), c_r
        assert c_r["roi_pct"] == 115.0, c_r  # (100+130)/200
        # 10) 作戦C 校正モニター（2026-12-10 追加）：精算済み C 候補は
        # R1（0.70・1着・複勝110）と R5（0.65・2着・複勝150）の 2 件。
        # mean_raw 0.675、実績複勝率 100.0%。Platt 平均は手計算 0.6546 前後。
        mon = s["c_calib_monitor"]
        assert mon["n"] == 2, mon
        assert mon["mean_prob_place_raw"] == 0.675, mon
        assert abs(mon["mean_prob_place_calib"] - 0.6546) < 1e-3, mon
        assert mon["actual_place_rate_pct"] == 100.0, mon
        assert mon["refunds_excluded"] == 0, mon
        # 返還行はモニターから除外される（着順 0 かつ払戻 100 のみ）。
        mon_r = s_r["c_calib_monitor"]
        assert mon_r["n"] == 1, mon_r
        assert mon_r["mean_prob_place_raw"] == 0.65, mon_r
        assert mon_r["actual_place_rate_pct"] == 100.0, mon_r
        assert mon_r["refunds_excluded"] == 1, mon_r

        # 11) レジーム分割（2026-12-10 追加）：20261206 で割ると
        # before は 20261205 分（精算 2R、C 候補は R1 のみ）、
        # from は 20261206 分（精算 2R、C 候補は R5 のみ）。
        s_split = summarize(df, meta, regime_split_date="20261206")
        assert s_split["regime_split_date"] == "20261206", s_split
        reg_b = s_split["regimes"]["before_20261206"]
        reg_f = s_split["regimes"]["from_20261206"]
        assert reg_b["settled_races"] == 2, reg_b
        assert reg_f["settled_races"] == 2, reg_f
        assert reg_b["c_calib_monitor"]["n"] == 1, reg_b
        assert reg_f["c_calib_monitor"]["n"] == 1, reg_f
        assert reg_b["c_calib_monitor"]["mean_prob_place_raw"] == 0.70, reg_b
        assert reg_f["c_calib_monitor"]["mean_prob_place_raw"] == 0.65, reg_f
        assert len(reg_b["strategies"]) == 9
        assert len(reg_f["strategies"]) == 9
        # 20261207 で割ると from 側は 0R（現行 120R は全て修正前と同じ状態）。
        s_split7 = summarize(df, meta, regime_split_date="20261207")
        assert s_split7["regimes"]["from_20261207"]["settled_races"] == 0
        assert s_split7["regimes"]["from_20261207"]["c_calib_monitor"]["n"] == 0
        assert (
            s_split7["regimes"]["from_20261207"]["c_calib_monitor"][
                "mean_prob_place_raw"
            ]
            is None
        )
        # レポートにモニターとレジーム節が出る
        rep = render_report(s_split, Path("paper_trade_log.csv"))
        assert "校正モニター" in rep and "レジーム分割" in rep, rep

    return {"status": "ALL_SETTLE_PAPER_TRADE_TESTS_PASSED"}


def main(argv: list[str] | None = None) -> int:
    # The report is UTF-8 text; the Windows console defaults to cp932 and
    # would crash on non-Japanese characters (this bit the refunds "-"
    # placeholder on 2026-12-08). Force UTF-8 stdout when available.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(
        description="paper_trade_log.csv の週末集計（9系統比較・固定100円）"
    )
    parser.add_argument("--log-csv", default="paper_trade_log.csv")
    parser.add_argument("--meta-csv", default=None)
    parser.add_argument("--place-calib-json", default=None)
    parser.add_argument("--out-json", default=None)
    parser.add_argument(
        "--regime-split-date",
        default=None,
        help="レジーム分割日（YYYYMMDD。例: 20261207）。指定すると日付列の値で"
        "分割し、9系統比較と作戦C校正モニターを修正前後で同時出力する",
    )
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)

    if args.self_test:
        print(run_self_tests()["status"])
        return 0

    log_path = Path(args.log_csv)
    if not log_path.exists():
        raise FileNotFoundError(f"log file not found: {log_path}")
    a, b = load_place_calib(
        Path(args.place_calib_json) if args.place_calib_json else None
    )

    meta_csv: Path | None
    if args.meta_csv:
        meta_csv = Path(args.meta_csv)
    else:
        candidate = log_path.parent / "paper_trade_meta.csv"
        meta_csv = candidate if candidate.exists() else None

    df = pd.read_csv(
        log_path,
        dtype={"race_date": str, "race_id": str, "jyo_cd": str, "hasso_time": str},
    )
    if args.regime_split_date is not None:
        if not (
            len(args.regime_split_date) == 8
            and args.regime_split_date.isdigit()
        ):
            raise ValueError(
                "--regime-split-date は YYYYMMDD（8桁の数字）で指定する: "
                f"{args.regime_split_date}"
            )
    summary = summarize(
        df,
        meta_csv,
        place_calib_a=a,
        place_calib_b=b,
        regime_split_date=args.regime_split_date,
    )
    report = render_report(summary, log_path)
    print(report, end="")
    if args.out_json:
        Path(args.out_json).write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"(json written: {args.out_json})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
