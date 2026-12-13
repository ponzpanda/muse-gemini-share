#!/usr/bin/env python3
"""ホールドアウト照会モジュール (封印データへの唯一の入口)。
- 照会できるのは results.jsonl で verdict == "discovery_pass" のルールだけ。
- 照会回数には上限がある (全体 TOTAL_CAP 回、系統ごと LINEAGE_CAP 回)。消費は holdout_log.jsonl に記録。
- 最終合格: 全天候ルールは両レジーム (レンジ 2026-09..10 / 高ボラ 2026-11..12) で各 n>=30 かつ 勝率>=65%。
  レジーム専用ルール (regime_id == 条件つき、2026-12-09 ユーザー決定) は、そのレジーム内合算で
  n>=30 かつ 勝率>=65%、加えて各期間側で n>=15 のとき勝率>=60% (崩壊ガード) かつ両期間とも n>=5。
- 最終合格候補には +7秒遅延ゲート (1秒足で再判定) を別途かける (--gate)。
使い方:
  python3 holdout.py --check rule.json   資格と残予算の確認のみ (データを採点しない)
  python3 holdout.py rule.json           照会を実行し記録する
  python3 holdout.py --gate rule.json    最終合格済みルールに +7秒ゲートをかける
"""
import json, os, sys, zipfile
from datetime import datetime, timezone
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import features as F
import scorer as S

BASE = os.path.dirname(os.path.abspath(__file__))
HOLDOUT = os.path.join(BASE, "holdout-data", "holdout_202609_12.json")
LOG = os.path.join(BASE, "holdout_log.jsonl")
TOTAL_CAP = 20
LINEAGE_CAP = 5
RANGE = (1788220800000, 1793491200000)   # 2026-09-01 .. 2026-11-01 UTC (ms)
MIN_N = 30
MIN_WR = 0.65
GATE_MIN_WR = 0.60
GATE_MAX_DROP = 0.05


def load_log():
    if not os.path.exists(LOG):
        return []
    with open(LOG) as f:
        return [json.loads(l) for l in f if l.strip()]


def lineage_root(rule):
    """results.jsonl の parent チェーンを辿って系統の根 (rule_id) を返す。"""
    by_id = {}
    if os.path.exists(S.RESULTS):
        with open(S.RESULTS) as f:
            for line in f:
                try:
                    d = json.loads(line)
                    if d.get("rule_id"):
                        by_id[d["rule_id"]] = d.get("parent")
                except Exception:
                    pass
    cur, seen = rule.get("id"), set()
    while by_id.get(cur) and cur not in seen:
        seen.add(cur)
        cur = by_id[cur]
    return cur


def discovery_verdict(rule):
    h = S.canonical_hash(rule)
    verdict = None
    if os.path.exists(S.RESULTS):
        with open(S.RESULTS) as f:
            for line in f:
                try:
                    d = json.loads(line)
                    if d.get("rule_hash") == h and d.get("verdict") not in S.SEEN_EXCLUDE_VERDICTS:
                        verdict = d.get("verdict")
                except Exception:
                    pass
    return verdict


def check_eligible(rule):
    v = discovery_verdict(rule)
    if v != "discovery_pass":
        return False, f"not discovery_pass (verdict={v})"
    log = load_log()
    root = lineage_root(rule)
    total_used = sum(1 for d in log if d.get("kind") == "query")
    if total_used >= TOTAL_CAP:
        return False, "total budget exhausted"
    used = sum(1 for d in log if d.get("lineage_root") == root and d.get("kind") == "query")
    if used >= LINEAGE_CAP:
        return False, f"lineage budget exhausted ({used}/{LINEAGE_CAP})"
    return True, f"eligible (total {total_used}/{TOTAL_CAP}, lineage {used}/{LINEAGE_CAP})"


def run_query(rule):
    ok, msg = check_eligible(rule)
    if not ok:
        raise SystemExit(f"REFUSED: {msg}")
    with open(HOLDOUT) as f:
        rows = json.load(f)
    t_min, t_max = rows[0][0], rows[-1][0]
    assert t_min <= RANGE[0] < RANGE[1] <= t_max + 60000, \
        f"regime boundaries outside data span: data {t_min}..{t_max}, range {RANGE}"
    feats = F.build_features(rows)
    res = S.evaluate(feats, rule, strict_time=True)
    out = {"ts": datetime.now(timezone.utc).isoformat(), "kind": "query",
           "rule_id": rule.get("id"), "rule_hash": S.canonical_hash(rule),
           "lineage_root": lineage_root(rule), "regimes": {}}
    ft, won = res["_fire_t"], res["_won"]
    for name, (a, b) in (("range_202609_10", RANGE), ("highvol_202611_12", (RANGE[1], 1 << 62))):
        m = (ft >= a) & (ft < b)
        n = int(np.sum(m)); w = int(np.sum(won[m])) if n else 0
        out["regimes"][name] = {"n": n, "wins": w, "losses": n - w,
                                "winrate": (w / n) if n else None}
    r1, r2 = out["regimes"]["range_202609_10"], out["regimes"]["highvol_202611_12"]
    # レジーム専用ルール (regime_id == k の条件を含む) は、そのレジーム内だけで判定する
    # (発火は定義上すべて対象レジーム内)。2026-12-09 ユーザー決定による基準変更。
    regime_cond = [c for c in rule.get("conditions", [])
                   if c.get("feature") == "regime_id" and c.get("op") == "=="]
    if regime_cond:
        out["mode"] = "regime"
        out["target_regime"] = regime_cond[0].get("value")
        tot_n = r1["n"] + r2["n"]
        tot_w = r1["wins"] + r2["wins"]
        tot_wr = (tot_w / tot_n) if tot_n else None
        out["within_regime_total"] = {"n": tot_n, "wins": tot_w,
                                      "losses": tot_n - tot_w, "winrate": tot_wr}
        guard = all((r["n"] < 15) or ((r["winrate"] or 0) >= 0.60) for r in (r1, r2))
        both_sides = all(r["n"] >= 5 for r in (r1, r2))
        passed = (tot_n >= MIN_N and (tot_wr or 0) >= MIN_WR
                  and guard and both_sides)
    else:
        out["mode"] = "allweather"
        passed = all(r["n"] >= MIN_N and (r["winrate"] or 0) >= MIN_WR for r in (r1, r2))
    out["verdict"] = "holdout_pass" if passed else "holdout_fail"
    with open(LOG, "a") as f:
        f.write(json.dumps(out, ensure_ascii=False) + "\n")
    return out


def run_gate(rule):
    """+7秒遅延ゲート: 最終合格ルールの発火について、エントリーを +7秒ずらして再判定する。
    1秒足は data.binance.vision の日別zip (spot) を使う。決済は 1m は +67秒時点から +60秒後、
    5m は +307秒時点から +300秒後ではなく、エントリー +7秒・決済も +7秒ずらしで統一する。"""
    log = load_log()
    h = S.canonical_hash(rule)
    if not any(d.get("rule_hash") == h and d.get("verdict") == "holdout_pass" for d in log):
        raise SystemExit("REFUSED: rule has not passed holdout")
    with open(HOLDOUT) as f:
        rows = json.load(f)
    feats = F.build_features(rows)
    res = S.evaluate(feats, rule, strict_time=True)
    horizon_sec = 60 if rule["tf"] == "1m" else 300
    # 発火日および決済日 (UTC) ごとに1秒足を取得 (23:55〜23:59 UTC の日跨ぎ欠落防止)
    fires = res["fires"]; ft = res["_fire_t"]; up = res["_up"]
    day_set = set()
    for t in ft:
        entry_t = int(t) + 60000 + 7000
        exit_t = entry_t + horizon_sec * 1000
        for ts_ms in (int(t), entry_t, exit_t):
            day_set.add(datetime.fromtimestamp(ts_ms / 1000, timezone.utc).strftime("%Y-%m-%d"))
    days = sorted(day_set)
    sec_close = {}
    cache_dir = os.path.join(BASE, "holdout-data", "raw-1s")
    os.makedirs(cache_dir, exist_ok=True)
    import urllib.request
    for day in days:
        path = os.path.join(cache_dir, f"BTCUSDT-1s-{day}.zip")
        if not os.path.exists(path):
            url = f"https://data.binance.vision/data/spot/daily/klines/BTCUSDT/1s/BTCUSDT-1s-{day}.zip"
            urllib.request.urlretrieve(url, path)
        with zipfile.ZipFile(path) as z:
            for line in z.read(z.namelist()[0]).decode().splitlines():
                if not line or line.startswith("open_time"):
                    continue
                p = line.split(",")
                t = int(p[0]); t = t // 1000 if t > 10**15 else t
                sec_close[t] = float(p[4])
    wins = losses = skipped = 0
    for e, t0, u in zip(fires, ft, up):
        entry_t = int(t0) + 60000 + 7000       # 足の確定 (t0+60s) から +7秒
        exit_t = entry_t + horizon_sec * 1000
        if entry_t not in sec_close or exit_t not in sec_close:
            skipped += 1
            continue
        chg = sec_close[exit_t] - sec_close[entry_t]
        if (u and chg > 0) or (not u and chg < 0):
            wins += 1
        else:
            losses += 1
    n = wins + losses
    wr = wins / n if n else None
    base_wr = res["winrate"]
    passed = bool(n and wr >= GATE_MIN_WR and (base_wr - wr) <= GATE_MAX_DROP)
    out = {"ts": datetime.now(timezone.utc).isoformat(), "kind": "gate7s",
           "rule_id": rule.get("id"), "rule_hash": h,
           "n": n, "wins": wins, "losses": losses, "skipped": skipped,
           "winrate_7s": wr, "winrate_base": base_wr,
           "verdict": "gate_pass" if passed else "gate_fail"}
    with open(LOG, "a") as f:
        f.write(json.dumps(out, ensure_ascii=False) + "\n")
    return out


def main():
    args = sys.argv[1:]
    if not args:
        raise SystemExit("usage: holdout.py [--check|--gate] rule.json")
    mode = "query"
    if args[0] == "--check":
        mode, args = "check", args[1:]
    elif args[0] == "--gate":
        mode, args = "gate", args[1:]
    with open(args[0]) as f:
        rule = json.load(f)
    errs = S.precheck(rule, set())
    if errs:
        raise SystemExit(f"rule precheck failed: {errs}")
    if mode == "check":
        ok, msg = check_eligible(rule)
        print(("ELIGIBLE: " if ok else "NOT ELIGIBLE: ") + msg)
    elif mode == "gate":
        print(json.dumps(run_gate(rule), ensure_ascii=False, indent=1))
    else:
        print(json.dumps(run_query(rule), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
