#!/usr/bin/env python3
"""探索ループのドライバ: 提案 → 事前チェック → 採点 → 記録 を回す。
- 提案 AI には発見窓の成績だけを見せる (ホールドアウトには一切触れない)。
- 親なし新案は1周あたり上限まで。停止条件: 最良成績が「過去最長の更新間隔の2倍 or
  最低限の長さ」を超えて更新されなければ終了。周回数の上限でも終了する。
使い方: python3 loop.py --rounds 5 [--rules-per-round 5]
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scorer as S
import proposer as P

BASE = os.path.dirname(os.path.abspath(__file__))
LESSONS = os.path.join(BASE, "lessons.jsonl")


def load_results():
    if not os.path.exists(S.RESULTS):
        return []
    return [json.loads(l) for l in open(S.RESULTS) if l.strip()]


def load_lessons():
    if not os.path.exists(LESSONS):
        return []
    return [json.loads(l)["lesson"] for l in open(LESSONS) if l.strip()]


def rule_detail(rule_id):
    """results.jsonl に残っているルールの定義は results には無いため、
    親候補の提示には採点記録の要約だけを使う (条件は proposer への参考表示用に別途保持しない)。
    """
    return None


def monthly_breakdown(feats, rule_def):
    """発見窓データの月別 (発火数, 勝率) を返す。すべて発見窓内の情報だけで計算する。"""
    import numpy as np
    from datetime import datetime, timezone
    if not rule_def or not rule_def.get("conditions"):
        return "-"
    rule = {"id": "-", "parent": None, "tf": rule_def["tf"],
            "direction": rule_def["direction"], "conditions": rule_def["conditions"]}
    if rule_def.get("symmetric") is True:
        rule["symmetric"] = True
    try:
        res = S.evaluate(feats, rule, strict_time=True)
    except Exception:
        return "-"
    if res["n"] == 0:
        return "発火なし"
    parts = {}
    for t, w in zip(res["_fire_t"], res["_won"]):
        m = datetime.fromtimestamp(int(t) / 1000, timezone.utc).strftime("%m")
        a, b = parts.get(m, (0, 0))
        parts[m] = (a + 1, b + int(w))
    return ", ".join(f"{m}月:{n}件/{(w / n):.0%}" for m, (n, w) in sorted(parts.items()))


def build_state(results, lessons, parentless_cap, feats=None):
    scored = [r for r in results if r.get("winrate") is not None and (r.get("n") or 0) >= 30]
    scored.sort(key=lambda r: r["winrate"], reverse=True)
    top = []
    for r in scored[:5]:
        rd = r.get("rule") or {}
        is_sym = bool(rd.get("symmetric") or r.get("symmetric"))
        rd_eval = dict(rd, symmetric=True) if (is_sym and rd and "symmetric" not in rd) else rd
        top.append({"rule_id": r["rule_id"], "tf": r["tf"], "winrate": r["winrate"],
                    "n": r["n"], "conditions": rd.get("conditions", "(初期記録のため欠落)"),
                    "direction": rd.get("direction", "-"),
                    "symmetric": is_sym,
                    "monthly": monthly_breakdown(feats, rd_eval) if feats is not None else "-"})
    recent = results[-10:]
    return {"lessons": lessons, "top_rules": top, "recent": recent,
            "parentless_cap": parentless_cap}


def best_winrate(results):
    cand = [r["winrate"] for r in results
            if r.get("winrate") is not None and (r.get("n") or 0) >= 100]
    if not cand:
        cand = [r["winrate"] for r in results
                if r.get("winrate") is not None and (r.get("n") or 0) >= 30]
    return max(cand) if cand else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--rules-per-round", type=int, default=5)
    ap.add_argument("--parentless-cap", type=int, default=3)
    ap.add_argument("--patience-min", type=int, default=10)
    args = ap.parse_args()

    S.verify_manifest()
    feats = S.load_discovery_feats()
    seen = S.load_seen()
    trial = S.count_trials()
    results = load_results()
    lessons = load_lessons()
    best = best_winrate(results)
    last_improve_round = 0
    gaps = []
    print(f"start: trials={trial}, best={best}, lessons={len(lessons)}", flush=True)

    for rnd in range(1, args.rounds + 1):
        state = build_state(results, lessons, args.parentless_cap, feats)
        rules = None
        attempt = 0
        while rules is None:
            try:
                rules = P.propose(state, args.rules_per_round)
            except Exception as e:
                attempt += 1
                wait = min(600 * attempt, 1800)
                print(f"round {rnd}: proposer failed ({e}); waiting {wait}s (attempt {attempt})",
                      flush=True)
                import time as _t
                _t.sleep(wait)
        if not rules:
            print(f"round {rnd}: no valid rules returned")
            continue
        parentless = 0
        round_records = []
        used_ids = {r.get("rule_id") for r in results}
        for rule in rules:
            trial += 1
            if rule.get("id") in used_ids:  # 提案側が id を再利用したら一意化する
                rule["id"] = f"{rule.get('id')}-t{trial}"
            used_ids.add(rule.get("id"))
            if not rule.get("parent"):
                parentless += 1
                if parentless > args.parentless_cap:
                    rec = {"rule_id": rule.get("id"), "parent": None,
                           "rule_hash": S.canonical_hash(rule) if "tf" in rule else None,
                           "tf": rule.get("tf"), "verdict": "rejected_loop_cap",
                           "trial": trial,
                           "proposer_source": rule.get("_proposer_source")}
                    S.append_result(rec)
                    results.append(rec)
                    round_records.append(rec)
                    continue
            rec = S.score_rule(feats, rule, seen)
            rec["trial"] = trial
            rec["proposer_source"] = rule.get("_proposer_source")
            rec["rule"] = {"tf": rule.get("tf"), "direction": rule.get("direction"),
                           "conditions": rule.get("conditions"), "why": rule.get("why")}
            if rule.get("symmetric") is True:
                rec["rule"]["symmetric"] = True
            if rec.get("rule_hash") and rec.get("verdict") not in S.SEEN_EXCLUDE_VERDICTS:
                seen.add(rec["rule_hash"])
            S.append_result(rec)
            results.append(rec)
            round_records.append(rec)
        for rec in round_records:
            print(f"  trial {rec['trial']}: {rec.get('rule_id')} -> {rec.get('verdict')}"
                  f" (n={rec.get('n')}, wr={rec.get('winrate')})")
        new_best = best_winrate(results)
        if new_best is not None and (best is None or new_best > best):
            if last_improve_round:
                gaps.append(rnd - last_improve_round)
            best = new_best
            last_improve_round = rnd
            print(f"round {rnd}: new best {best:.3f}")
        # 振り返り: 5周ごと
        if rnd % 5 == 0:
            try:
                lesson = P.reflect(results[-25:])
                if lesson:
                    with open(LESSONS, "a") as f:
                        f.write(json.dumps({"round": rnd, "lesson": lesson},
                                           ensure_ascii=False) + "\n")
                    lessons.append(lesson)
                    print(f"round {rnd}: lesson: {lesson}")
            except Exception as e:
                print(f"round {rnd}: reflect failed: {e}")
        # 停止条件
        patience = max([2 * max(gaps) if gaps else 0, args.patience_min])
        if last_improve_round and (rnd - last_improve_round) >= patience:
            print(f"stop: no improvement for {rnd - last_improve_round} rounds (patience {patience})")
            break
    print(f"done: trials={trial}, best={best}")


if __name__ == "__main__":
    main()
