"""
keiba_strategy_g_v2_platt.py
----------------------------
keiba_strategy_g.py（作戦G比較モジュール）の Platt 校正対応・拡張候補。
Gemini 定期返信「2026-12-05-keiba-戦略比較モジュールPlatt拡張」（Drive
replies/keiba、2026-12-05 08:57 JST）の仕様を Muse が再構成したもの。
返信ドキュメント自体にコード全文が含まれていなかったため、仕様記述からの
再構成であり、Gemini の原文コードそのものではない。

拡張点（仕様＝Gemini 返信 §5、検証済み値と一致）:
- apply_platt_place_calibration(probs, a=0.9164, b=-0.0308):
  logit(p_raw) 入力の Platt 変換。a/b は 12/3 に検証済みの対応表と同一
  （p_raw 0.60 -> p_platt 0.5844）。clip は 1e-6 .. 1-1e-6。
- compare_strategies(df, place_calib_a=..., place_calib_b=...):
  prob_place_calib 列があればそれを使い、無ければ prob_place_bin から
  Platt 変換して算出。従来の 7 行に C_platt_equiv（>= 0.584）と
  G_place_platt（prob >= 0.55 & EV >= 1.05）の 2 行を加えた計 9 行。
- Bench_fav1_win / Bench_fav1_place の race_id 重複排除ガード:
  現行版は settled 全行を数えるため、1レース複数行のログではベンチが
  過大計上される潜在リスクがあった。race_id ごとに先頭行のみで集計する。
  （現行の台帳は 1レース1行のため、48R の既存数値には影響しない）

状態: PC の D:\\keiba\\analysis\\ へ配置済み（2026-12-07、12/5-6 確定集計で使用）。
2026-12-08 追加：返還行（着順 0）の分離表示。compare_strategies の各行に
refunds 列を追加（bets・払戻合計には含め、hits には数えない。ベンチ行は
台帳に 1番人気の着順が無いため None）。検証プロトコル §5/§6 の改訂に伴う。
2026-12-08 ユーザー裁定（同日午後）：的中は「払戻 > 0（返還を除く）」に
統一。返還行の識別は着順 0 かつ払戻 100（競走中止・失格は払戻 0 のため
refunds にも hits にも入らない）。監査レビューの「着順ベース維持」は
本裁定で置き換えた。PC への配置は次回接続時。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict
import numpy as np
import pandas as pd


@dataclass(frozen=True)
class StrategyGConfig:
    place_min_prob: float = 0.55
    place_min_ev: float = 1.05
    win_min_top1_race_prob: float = 0.15
    win_min_prob: float = 0.10
    win_max_odds: float = 20.0
    win_min_ev: float = 1.20


# Platt 校正パラメータ（2026-12-03 検証済み対応表と同一）
PLACE_PLATT_A = 0.9164
PLACE_PLATT_B = -0.0308
C_PLATT_EQUIV_THRESHOLD = 0.584
G_PLACE_PLATT_MIN_PROB = 0.55
G_PLACE_PLATT_MIN_EV = 1.05


def apply_platt_place_calibration(
    probs,
    a: float = PLACE_PLATT_A,
    b: float = PLACE_PLATT_B,
) -> pd.Series:
    """logit(p_raw) 入力の Platt 変換。p_raw 0.60 -> 約 0.5844。"""
    p = pd.to_numeric(pd.Series(probs), errors="coerce").clip(1e-6, 1 - 1e-6)
    logit = np.log(p / (1 - p))
    z = a * logit + b
    return 1.0 / (1.0 + np.exp(-z))


def apply_strategy_g(
    df: pd.DataFrame,
    cfg: StrategyGConfig = StrategyGConfig(),
    race_id_col: str = "race_id",
    win_prob_col: str = "prob_win_rank",
    place_prob_col: str = "prob_place_bin",
    win_odds_col: str = "pre_win_odds",
    place_odds_col: str = "pre_place_odds_min",
) -> pd.DataFrame:
    out = df.copy()
    p_win = pd.to_numeric(out[win_prob_col], errors="coerce")
    p_place = pd.to_numeric(out[place_prob_col], errors="coerce")
    o_win = pd.to_numeric(out[win_odds_col], errors="coerce")
    o_place = pd.to_numeric(out[place_odds_col], errors="coerce")

    if race_id_col in out.columns:
        race_top1 = p_win.groupby(out[race_id_col]).transform("max")
    else:
        race_top1 = p_win

    ev_win = p_win * o_win
    ev_place = p_place * o_place

    out["ev_G_win"] = ev_win
    out["ev_G_place"] = ev_place

    cond_g_win = (
        (race_top1 >= cfg.win_min_top1_race_prob)
        & (p_win >= cfg.win_min_prob)
        & (o_win > 0)
        & (o_win <= cfg.win_max_odds)
        & (ev_win >= cfg.win_min_ev)
    )
    cond_g_place = (
        (p_place >= cfg.place_min_prob)
        & (o_place > 0)
        & (ev_place >= cfg.place_min_ev)
    )

    out["buy_flag_G_win"] = cond_g_win.fillna(False).astype(int)
    out["buy_flag_G_place"] = cond_g_place.fillna(False).astype(int)
    return out


def compare_strategies(
    df: pd.DataFrame,
    place_calib_a: float = PLACE_PLATT_A,
    place_calib_b: float = PLACE_PLATT_B,
) -> pd.DataFrame:
    work = apply_strategy_g(df) if "buy_flag_G_win" not in df.columns else df.copy()
    settled = work[pd.to_numeric(work.get("actual_jyuni"), errors="coerce").notna()].copy()

    # 校正済み複勝確率: 既存列があればそれを使い、無ければ生確率から Platt 変換
    if "prob_place_calib" in settled.columns:
        p_place_platt = pd.to_numeric(settled["prob_place_calib"], errors="coerce")
    else:
        p_place_platt = apply_platt_place_calibration(
            settled["prob_place_bin"], a=place_calib_a, b=place_calib_b
        )
        p_place_platt.index = settled.index
    settled["prob_place_platt"] = p_place_platt
    o_place = pd.to_numeric(settled["pre_place_odds_min"], errors="coerce")
    ev_place_platt = p_place_platt * o_place
    settled["ev_G_place_platt"] = ev_place_platt

    def _row(name: str, mask: pd.Series, pay_col: str, hit_cond: pd.Series,
             frame: pd.DataFrame | None = None,
             refunds_cond: pd.Series | None = None) -> Dict[str, Any]:
        base = settled if frame is None else frame
        sub = base[mask]
        bets = int(len(sub))
        stake = bets * 100
        ret = float(pd.to_numeric(sub[pay_col], errors="coerce").fillna(0).sum())
        hits = int(hit_cond[mask].sum())
        # 返還行（着順 0・払戻 100）は hits に数えず refunds 列に分離
        # 表示する（2026-12-08 採用・同日ユーザー裁定で識別を厳密化）。
        # bets・払戻合計には含める（払戻 100 円が入る）。
        # ベンチ行は台帳に 1番人気の着順が無いため分離不可（None）。
        refunds = (
            int(refunds_cond[mask].sum()) if refunds_cond is not None else None
        )
        return {
            "strategy": name,
            "bets": bets,
            "hits": hits,
            "refunds": refunds,
            "hit_rate_pct": round(hits * 100.0 / bets, 1) if bets > 0 else 0.0,
            "roi_pct": round(ret * 100.0 / stake, 2) if stake > 0 else 0.0,
            "profit_jpy": int(round(ret - stake)),
        }

    jyuni = pd.to_numeric(settled["actual_jyuni"], errors="coerce").fillna(99).astype(int)
    # オッズの有効性は「存在する」こと（2026-12-07 ユーザー裁定で仕様に統一）。
    # 1.0 は実在するオッズであり欠測ではない。旧実装の > 1.0 は作戦C の
    # 「オッズ条件なし」という設計に反する追加条件だったため廃止した。
    o_place_valid = o_place.fillna(0) > 0
    c_flag = (
        (pd.to_numeric(settled.get("buy_flag_C_place"), errors="coerce").fillna(0) == 1)
        if "buy_flag_C_place" in settled.columns
        else (pd.to_numeric(settled["prob_place_bin"], errors="coerce") >= 0.60)
    ) & o_place_valid

    c_platt_flag = (p_place_platt >= C_PLATT_EQUIV_THRESHOLD) & o_place_valid
    g_place_platt_flag = (
        (p_place_platt >= G_PLACE_PLATT_MIN_PROB)
        & o_place_valid
        & (ev_place_platt >= G_PLACE_PLATT_MIN_EV)
    )

    # ベンチマークはレース単位: race_id 重複行を先頭のみに絞る
    if "race_id" in settled.columns:
        bench = settled[~settled["race_id"].duplicated(keep="first")].copy()
    else:
        bench = settled
    bench_mask = pd.Series(True, index=bench.index)
    bench_hit_win = pd.to_numeric(bench["fav1_tan_pay"], errors="coerce").fillna(0) > 0
    bench_hit_place = pd.to_numeric(bench["fav1_fuku_pay"], errors="coerce").fillna(0) > 0

    tan_pay = pd.to_numeric(settled["actual_tan_pay"], errors="coerce").fillna(0)
    fuku_pay = pd.to_numeric(settled["actual_fuku_pay"], errors="coerce").fillna(0)
    # 的中は払戻 > 0（2026-12-08 ユーザー裁定）。返還行（着順 0・払戻 100）は
    # hits に数えず refunds 列に分離する。着順 1〜3 でも払戻 0（少頭数で
    # 複勝対象外など）は的中に数えない。競走中止・失格（着順 0・払戻 0）は
    # refunds でも hits でもない不的中。
    refund_win = (jyuni == 0) & (tan_pay == 100)
    refund_place = (jyuni == 0) & (fuku_pay == 100)
    hit_win = (tan_pay > 0) & ~refund_win
    hit_place = (fuku_pay > 0) & ~refund_place

    rows = [
        _row("A_win", pd.to_numeric(settled["buy_flag_A"], errors="coerce") == 1, "actual_tan_pay", hit_win, refunds_cond=refund_win),
        _row("B_win (EV>=1.05)", pd.to_numeric(settled["buy_flag_B_win"], errors="coerce") == 1, "actual_tan_pay", hit_win, refunds_cond=refund_win),
        _row("G_win (厳選EV>=1.20)", settled["buy_flag_G_win"] == 1, "actual_tan_pay", hit_win, refunds_cond=refund_win),
        _row("C_place (>=0.60)", c_flag, "actual_fuku_pay", hit_place, refunds_cond=refund_place),
        _row("C_platt_equiv (>=0.584)", c_platt_flag, "actual_fuku_pay", hit_place, refunds_cond=refund_place),
        _row("G_place (prob>=0.55 & EV>=1.05)", settled["buy_flag_G_place"] == 1, "actual_fuku_pay", hit_place, refunds_cond=refund_place),
        _row("G_place_platt (platt>=0.55 & EV>=1.05)", g_place_platt_flag, "actual_fuku_pay", hit_place, refunds_cond=refund_place),
        _row("Bench_fav1_win", bench_mask, "fav1_tan_pay", bench_hit_win, frame=bench),
        _row("Bench_fav1_place", bench_mask, "fav1_fuku_pay", bench_hit_place, frame=bench),
    ]
    table = pd.DataFrame(rows)
    # refunds は None（ベンチ行）を含むため、NaN 化させず object として保持
    # （float 化すると JSON 出力に NaN が出てしまう）。
    table["refunds"] = pd.Series([r["refunds"] for r in rows], dtype=object)
    return table


def run_self_tests() -> Dict[str, str]:
    # 1) Platt 対応表の再現: p_raw 0.60 -> p_platt 0.5844（2026-12-03 検証値）
    p = float(apply_platt_place_calibration(pd.Series([0.60])).iloc[0])
    assert abs(p - 0.5844) < 1e-3, f"Platt(0.60)={p}"
    # 境界: 0.584 ちょうど付近は C_platt_equiv に入る / 入らないが分かれる
    assert float(apply_platt_place_calibration(pd.Series([0.601])).iloc[0]) >= 0.584
    assert float(apply_platt_place_calibration(pd.Series([0.599])).iloc[0]) < 0.5844

    # 2) 従来フィクスチャ: 9 行になり、G 判定は従来どおり
    df = pd.DataFrame({
        "race_id": ["R_FAV", "R_CHAOS", "R_LONGSHOT", "R_VALUE"],
        "prob_win_rank": [0.35, 0.12, 0.04, 0.20],
        "prob_place_bin": [0.70, 0.30, 0.20, 0.58],
        "pre_win_odds": [2.2, 12.0, 40.0, 6.5],
        "pre_place_odds_min": [1.1, 2.5, 5.0, 1.9],
        "buy_flag_A": [1, 1, 1, 1],
        "buy_flag_B_win": [0, 1, 1, 1],
        "actual_jyuni": [1, 5, 8, 1],
        "actual_tan_pay": [220, 0, 0, 650],
        "actual_fuku_pay": [110, 0, 0, 190],
        "fav1_tan_pay": [220, 0, 0, 0],
        "fav1_fuku_pay": [110, 130, 0, 120],
    })
    out = apply_strategy_g(df)
    assert out.loc[0, "buy_flag_G_place"] == 0
    assert out.loc[1, "buy_flag_G_win"] == 0
    assert out.loc[2, "buy_flag_G_win"] == 0
    assert out.loc[3, "buy_flag_G_win"] == 1 and out.loc[3, "buy_flag_G_place"] == 1
    table = compare_strategies(out)
    assert len(table) == 9, table
    # R_FAV: p_place 0.70 -> platt 約 0.66 (>=0.584) で C_platt 的中
    # R_VALUE: p_place 0.58 -> platt 約 0.564 (<0.584) で C_platt は見送り
    c_platt = table[table["strategy"] == "C_platt_equiv (>=0.584)"].iloc[0]
    assert int(c_platt["bets"]) == 1 and int(c_platt["hits"]) == 1, c_platt
    g_platt = table[table["strategy"] == "G_place_platt (platt>=0.55 & EV>=1.05)"].iloc[0]
    # R_FAV: platt 0.66 x 1.1 = 0.73 < 1.05 で見送り / R_VALUE: platt 0.564 x 1.9 = 1.07 >= 1.05 で的中
    assert int(g_platt["bets"]) == 1 and int(g_platt["hits"]) == 1, g_platt

    # 3) ベンチ重複排除: 同一 race_id を 2 行にしてもベンチはレース数単位
    dup = pd.concat([df, df.iloc[[0]]], ignore_index=True)
    table_dup = compare_strategies(dup)
    bw = table_dup[table_dup["strategy"] == "Bench_fav1_win"].iloc[0]
    bp = table_dup[table_dup["strategy"] == "Bench_fav1_place"].iloc[0]
    assert int(bw["bets"]) == 4 and int(bw["hits"]) == 1, bw
    assert int(bp["bets"]) == 4 and int(bp["hits"]) == 3, bp
    # 旧版（重複排除なし）なら bets=5 になることを確認＝ガードが効いている証拠
    assert int(bw["bets"]) != 5

    # 4) prob_place_calib 列が既にある場合はそれを優先（再計算しない）
    df2 = df.copy()
    df2["prob_place_calib"] = [0.90, 0.10, 0.10, 0.10]
    table2 = compare_strategies(df2)
    c2 = table2[table2["strategy"] == "C_platt_equiv (>=0.584)"].iloc[0]
    assert int(c2["bets"]) == 1 and int(c2["hits"]) == 1, c2

    # 5) ユーザー裁定（2026-12-07）: 複勝オッズ 1.0 は「存在する」ので作戦C の分母に入る
    df3 = pd.DataFrame({
        "race_id": ["R_ODDS10"],
        "prob_win_rank": [0.40],
        "prob_place_bin": [0.70],
        "pre_win_odds": [1.8],
        "pre_place_odds_min": [1.0],
        "buy_flag_A": [1],
        "buy_flag_B_win": [0],
        "actual_jyuni": [2],
        "actual_tan_pay": [0],
        "actual_fuku_pay": [110],
        "fav1_tan_pay": [180],
        "fav1_fuku_pay": [110],
    })
    table3 = compare_strategies(apply_strategy_g(df3))
    c3 = table3[table3["strategy"] == "C_place (>=0.60)"].iloc[0]
    assert int(c3["bets"]) == 1 and int(c3["hits"]) == 1, c3
    # 6) 返還行（2026-12-08 採用：Gemini 検証プロトコル監査レビュー）
    # 着順 0・複勝払戻 100 の行は bets と払戻合計には含めるが hits には
    # 数えず、refunds 列に分離表示する。ベンチ行は台帳に 1番人気の着順が
    # 無いため refunds は None（分離不可）。
    df4 = pd.DataFrame({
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
    })
    table4 = compare_strategies(apply_strategy_g(df4))
    c4 = table4[table4["strategy"] == "C_place (>=0.60)"].iloc[0]
    assert int(c4["bets"]) == 2 and int(c4["hits"]) == 1, c4
    assert int(c4["refunds"]) == 1, c4
    assert c4["roi_pct"] == 115.0, c4  # (100+130)/200
    a4 = table4[table4["strategy"] == "A_win"].iloc[0]
    assert int(a4["bets"]) == 2 and int(a4["hits"]) == 0, a4
    assert int(a4["refunds"]) == 1, a4
    assert a4["roi_pct"] == 50.0, a4  # 返還は単勝も 100（fill_results_nl.py: IJyoCD 1/2/3 -> tan/fuku 共に 100）
    bp4 = table4[table4["strategy"] == "Bench_fav1_place"].iloc[0]
    assert bp4["refunds"] is None, bp4  # ベンチは分離不可

    # 7) ユーザー裁定（2026-12-08）: 的中は払戻 > 0（返還を除く）
    # - 3着でも複勝払戻 0（少頭数で複勝対象外）→ 的中に数えない
    #   （202612050908 の実例：ダッシュボードの着順基準 56 件 vs 払戻基準 55 件）
    # - 競走中止（着順 0・払戻 0）→ 的中でも返還でもない
    df5 = pd.DataFrame({
        "race_id": ["R_PAY0_3RD", "R_ABORT"],
        "prob_win_rank": [0.30, 0.20],
        "prob_place_bin": [0.70, 0.30],
        "pre_win_odds": [3.0, 5.0],
        "pre_place_odds_min": [1.6, 2.2],
        "buy_flag_A": [1, 1],
        "buy_flag_B_win": [0, 0],
        "actual_jyuni": [3, 0],
        "actual_tan_pay": [0, 0],
        "actual_fuku_pay": [0, 0],
        "fav1_tan_pay": [0, 0],
        "fav1_fuku_pay": [110, 0],
    })
    table5 = compare_strategies(apply_strategy_g(df5))
    a5 = table5[table5["strategy"] == "A_win"].iloc[0]
    assert int(a5["bets"]) == 2 and int(a5["hits"]) == 0 and int(a5["refunds"]) == 0, a5
    c5 = table5[table5["strategy"] == "C_place (>=0.60)"].iloc[0]
    assert int(c5["bets"]) == 1 and int(c5["hits"]) == 0 and int(c5["refunds"]) == 0, c5
    assert c5["roi_pct"] == 0.0, c5
    return {"status": "ALL_STRATEGY_G_TESTS_PASSED"}


if __name__ == "__main__":
    print(run_self_tests())
