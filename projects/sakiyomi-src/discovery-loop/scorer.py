#!/usr/bin/env python3
"""サキヨミ探索ループ 固定採点プログラム。
- 起動時に manifest.json のハッシュと一致しないファイルがあれば実行を拒否する。
- ルールは JSON で受け取り、事前チェック (書式・重複・最小発火) を通してから採点する。
- 採点は統一プロトコル: 1m は決済 close[e+1]・クールダウン e+4、5m は close[e+5]・e+6、同値負け。
- 決済参照の前にタイムスタンプ連続性を検証し、欠損足ではスキップする (Gemini 指摘の重大事項)。
- 結果は不合格も含めて results.jsonl に全件記録する。
- 合格基準 (2026-12-07 ユーザー固定): 発見窓で 勝率>=65%・n>=100・permutation 通過。
使い方:
  python3 scorer.py --golden            ゴールデンテスト (固定データで本番モデルとの完全一致を確認)
  python3 scorer.py --verify            ハッシュ照合のみ
  python3 scorer.py rule.json [...]     ルールを採点して results.jsonl に記録
"""
import hashlib, json, math, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import features as F

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data", "discovery_202601_08.json")
MANIFEST = os.path.join(BASE, "manifest.json")
RESULTS = os.path.join(BASE, "results.jsonl")
GOLDEN = {
    "binance": os.path.expanduser("~/workspace/sakiyomi-btc-alert/v416/verify/klines_binance_45000_20261205.json"),
    "coinbase": os.path.expanduser("~/workspace/sakiyomi-btc-alert/v416/verify/klines_coinbase_10500_20261205.json"),
}
CRITERIA = {"min_winrate": 0.65, "min_fires": 100, "perm_p95": True}
# ルール条件に使える特徴量のホワイトリスト。t (時刻) と close (絶対価格) は
# 時期狙い撃ち・レジーム逆引きの過学習を招くため遮断し、内部参照専用とする。
# basis の生値も非定常のため遮断する (正規化した basis_z60 は可)。
ALLOWED_FEATURES = {"w1", "w5", "dir1_up", "dir5_up", "clv", "ret1m", "exhausted",
                    "dir_agree", "sustained", "taker_ratio", "taker_z300",
                    "trades_ratio60", "ats_ratio300", "basis_z60",
                    "oi_chg60", "oi_z300", "tt_ls_z300", "taker_ls_z300",
                    "acct_ls_z300", "funding_bps", "funding_z300",
                    # 2026-12-09 追加 (Gemini 頻度相談への回答): 本番モデル内部量。
                    # いずれも定常な比率・Zスコアで、features.py の production_model
                    # と完全同一の値。direction には使わない (条件専用)。
                    "bb_z20", "vol_ratio", "ret_3m", "ret_5m",
                    # 2026-12-09 追加 (レジーム別探索、ユーザー決定): ボラ読み。
                    # 過去1440本の実現ボラの 3 分位 ID (0/1/2)。因果的で定常。
                    # direction には使わない (条件専用)。
                    "regime_id"}
# direction.source == "feature" に使えるのは符号に意味のあるゼロ中心系列のみ。
# 正値域の系列 (taker_ratio, w1 等) を許可すると片方向固定ルールが量産される。
ALLOWED_DIRECTION_FEATURES = {"taker_z300", "basis_z60", "clv", "ret1m",
                              "oi_chg60", "oi_z300", "tt_ls_z300", "taker_ls_z300",
                              "acct_ls_z300", "funding_z300"}
OPS = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b,
       ">": lambda a, b: a > b, "<": lambda a, b: a < b, "==": lambda a, b: a == b}
MIRROR_OP = {">=": "<=", "<=": ">=", ">": "<", "<": ">", "==": "=="}
# 対称ルール評価 (symmetric: true) の特徴量分類。3集合の和は ALLOWED_FEATURES と一致する。
# - SIGN: ゼロ中心の符号付き系列 (ミラーで不等号反転・しきい値符号反転)
# - UNIT: 0.5中心の [0,1] / 2値方向系列 (ミラーで不等号反転・しきい値 1-v)
# - INVARIANT: 方向に依存しない大きさ・フラグ・レジーム系列 (ミラーでも不変)
SYMMETRIC_SIGN_FEATURES = {
    "clv", "ret1m", "ret_3m", "ret_5m", "bb_z20",
    "taker_z300", "basis_z60", "oi_chg60", "oi_z300",
    "tt_ls_z300", "taker_ls_z300", "acct_ls_z300",
    "funding_bps", "funding_z300",
}
SYMMETRIC_UNIT_FEATURES = {"taker_ratio", "dir1_up", "dir5_up"}
SYMMETRIC_INVARIANT_FEATURES = {
    "w1", "w5", "exhausted", "dir_agree", "sustained",
    "trades_ratio60", "ats_ratio300", "vol_ratio", "regime_id",
}
HORIZON = {"1m": (1, 4), "5m": (5, 6)}  # (決済バー先, クールダウン間隔)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_manifest():
    man = json.load(open(MANIFEST))
    bad = []
    for rel, expect in man["files"].items():
        p = os.path.join(BASE, rel) if not os.path.isabs(rel) else rel
        if not os.path.exists(p) or sha256(p) != expect:
            bad.append(rel)
    if bad:
        raise SystemExit(f"HASH MISMATCH (refusing to run): {bad}")
    return man


SEEN_EXCLUDE_VERDICTS = {"rejected_precheck", "rejected_loop_cap"}


def load_seen():
    """results.jsonl から重複判定用のハッシュ集合を読み直す (棄却分は含めない)。"""
    seen = set()
    if os.path.exists(RESULTS):
        for line in open(RESULTS):
            try:
                d = json.loads(line)
                if d.get("verdict") not in SEEN_EXCLUDE_VERDICTS and d.get("rule_hash"):
                    seen.add(d["rule_hash"])
            except Exception:
                pass
    return seen


def count_trials():
    if not os.path.exists(RESULTS):
        return 0
    return sum(1 for _ in open(RESULTS))


def append_result(rec):
    with open(RESULTS, "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _canon_num(v):
    if not _is_number(v):
        return v
    fv = round(float(v), 12)
    return 0.0 if fv == 0.0 else fv


def mirror_condition(cond):
    """対称ルール (symmetric: true) 用のミラー条件を返す。"""
    feat = cond.get("feature")
    op = cond.get("op")
    val = cond.get("value")
    if feat in SYMMETRIC_SIGN_FEATURES and _is_number(val):
        mval = round(-float(val), 12)
        if mval == 0.0:
            mval = 0.0
        return {"feature": feat, "op": MIRROR_OP.get(op, op), "value": mval}
    if feat in SYMMETRIC_UNIT_FEATURES and _is_number(val):
        mval = round(1.0 - float(val), 12)
        if mval == 0.0:
            mval = 0.0
        return {"feature": feat, "op": MIRROR_OP.get(op, op), "value": mval}
    return dict(cond)


def _eval_conditions(feats, conditions, n):
    cond = np.ones(n, dtype=bool)
    for c in conditions:
        v = feats[c["feature"]]
        cond &= ~np.isnan(v) & OPS[c["op"]](v, float(c["value"]))
    return cond


def canonical_hash(rule):
    if rule.get("symmetric") is True:
        def _canon_list(conds):
            return sorted([
                json.dumps(
                    {"feature": c.get("feature"), "op": c.get("op"),
                     "value": _canon_num(c.get("value"))},
                    sort_keys=True,
                )
                for c in conds
            ])
        pos_c = _canon_list(rule["conditions"])
        neg_c = _canon_list([mirror_condition(c) for c in rule["conditions"]])
        core = {"tf": rule["tf"], "direction": rule["direction"],
                "conditions": min(pos_c, neg_c), "symmetric": True}
    else:
        core = {"tf": rule["tf"], "direction": rule["direction"],
                "conditions": sorted([json.dumps(c, sort_keys=True) for c in rule["conditions"]])}
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()[:16]


def precheck(rule, seen_hashes):
    errs = []
    for k in ("id", "tf", "direction", "conditions"):
        if k not in rule:
            errs.append(f"missing field: {k}")
    if errs:
        return errs
    if "symmetric" in rule and not isinstance(rule["symmetric"], bool):
        errs.append("symmetric must be boolean")
    if rule["tf"] not in HORIZON:
        errs.append("tf must be 1m or 5m")
    src = rule["direction"].get("source")
    if src not in ("model1m", "model5m", "feature"):
        errs.append("direction.source invalid")
    if src == "feature" and rule["direction"].get("feature") not in ALLOWED_DIRECTION_FEATURES:
        errs.append("direction.feature not allowed (zero-centered series only)")
    has_mirrorable = False
    for c in rule["conditions"]:
        if c.get("feature") not in ALLOWED_FEATURES:
            errs.append(f"feature not allowed: {c.get('feature')}")
        elif c.get("feature") in (SYMMETRIC_SIGN_FEATURES | SYMMETRIC_UNIT_FEATURES):
            has_mirrorable = True
        if c.get("op") not in OPS:
            errs.append(f"unknown op: {c.get('op')}")
        if not _is_number(c.get("value")):
            errs.append("condition value must be numeric")
    if rule.get("symmetric") is True and not has_mirrorable:
        errs.append("symmetric rule requires at least one directional/signed condition")
    h = canonical_hash(rule)
    if h in seen_hashes:
        errs.append(f"duplicate rule (hash {h})")
    return errs


def evaluate(feats, rule, strict_time=False):
    """統一プロトコルでルールを採点。返り値: dict(n, wins, losses, winrate, fires)。
    strict_time=True (発見窓データ用) では入力窓 [e-299..e] の時刻整合性
    (t[e] - t[e-299] == 299分) も検証し、欠損・重複のあるバーは評価しない。
    ゴールデンテストは過去合意値がインデックス基準のため strict_time=False で行う。
    rule["symmetric"] == True の場合、正側条件とミラー条件の双方を1ルールとして
    統合評価する (両側のクールダウンは方向非依存で共有)。"""
    t = feats["t"]; close = feats["close"]; n = len(close)
    h, cd_step = HORIZON[rule["tf"]]
    src = rule["direction"]["source"]
    if src == "model1m":
        dir_up_pos = feats["dir1_up"] >= 0.5
        dir_up_neg = dir_up_pos
    elif src == "model5m":
        dir_up_pos = feats["dir5_up"] >= 0.5
        dir_up_neg = dir_up_pos
    else:
        v = feats[rule["direction"]["feature"]]
        dir_up_pos = v >= 0
        # ミラー側は (-v) >= 0 の否定 (= v > 0) を使い、v == 0 境界でも完全対称を保つ
        dir_up_neg = v > 0
        if rule["direction"].get("invert"):
            dir_up_pos = ~dir_up_pos
            dir_up_neg = ~dir_up_neg
    cond_pos = _eval_conditions(feats, rule["conditions"], n)
    if rule.get("symmetric") is True:
        mirror_conds = [mirror_condition(c) for c in rule["conditions"]]
        cond_neg = _eval_conditions(feats, mirror_conds, n)
        cond = cond_pos | cond_neg
        dir_up = np.where(cond_pos, dir_up_pos, dir_up_neg)
    else:
        cond = cond_pos
        dir_up = dir_up_pos
    fires = []
    nxt = 299
    for e in range(299, n - h):
        if e < nxt:
            continue
        if not cond[e] or np.isnan(feats["w1"][e]):
            continue
        if strict_time and t[e] - t[e - 299] != 299 * 60000:
            continue
        # 欠損足ガード: 決済バーのタイムスタンプがちょうど horizon 分先でなければスキップ
        if t[e + h] != t[e] + h * 60000:
            continue
        fires.append(e)
        nxt = e + cd_step
    if not fires:
        return {"n": 0, "wins": 0, "losses": 0, "winrate": None, "fires": []}
    fi = np.array(fires)
    up = dir_up[fi]
    chg = close[fi + h] - close[fi]
    won = np.where(up, chg > 0, chg < 0)
    wins = int(np.sum(won))
    return {"n": len(fires), "wins": wins, "losses": len(fires) - wins,
            "winrate": wins / len(fires), "fires": fires,
            "_up": up, "_chg": chg, "_fire_t": t[fi], "_won": won}


def permutation_p95(res, seed=42, iters=500):
    """発火点はそのままに方向をランダム化し、勝率分布の95パーセンタイルを返す。
    帰無仮説は2通り計算し、厳しい方 (大きい方) を採用する:
    (a) 50/50 のランダム方向、(b) 実測の方向比率を保ったまま時刻との対応をシャッフル。
    (b) はトレンド期間の片方向バイアスによる見かけの優位を排除するため。"""
    if res["n"] == 0:
        return None
    rng = np.random.default_rng(seed)
    chg = res["_chg"]
    rates_a, rates_b = [], []
    for _ in range(iters):
        up = rng.random(len(chg)) < 0.5
        rates_a.append(float(np.mean(np.where(up, chg > 0, chg < 0))))
        up_b = rng.permutation(res["_up"])
        rates_b.append(float(np.mean(np.where(up_b, chg > 0, chg < 0))))
    return max(float(np.percentile(rates_a, 95)), float(np.percentile(rates_b, 95)))


def score_rule(feats, rule, seen_hashes):
    errs = precheck(rule, seen_hashes)
    rec = {"rule_id": rule.get("id"), "parent": rule.get("parent"),
           "rule_hash": canonical_hash(rule) if "tf" in rule and "direction" in rule and "conditions" in rule else None,
           "tf": rule.get("tf")}
    if rule.get("symmetric") is True:
        rec["symmetric"] = True
    if errs:
        rec.update({"verdict": "rejected_precheck", "errors": errs})
        return rec
    res = evaluate(feats, rule, strict_time=True)
    rec.update({"n": res["n"], "wins": res["wins"], "losses": res["losses"],
                "winrate": res["winrate"]})
    if res["n"] < 10:
        rec["verdict"] = "unscoreable_too_few_fires"
        return rec
    p95 = permutation_p95(res)
    rec["perm_p95"] = p95
    rec["perm_pass"] = bool(res["winrate"] > p95)
    ok = (res["winrate"] >= CRITERIA["min_winrate"] and res["n"] >= CRITERIA["min_fires"]
          and rec["perm_pass"])
    rec["verdict"] = "discovery_pass" if ok else "fail"
    return rec


def load_discovery_feats():
    rows = json.load(open(DATA))
    return F.build_features(rows)


def load_golden_feats(kind):
    raw = json.load(open(GOLDEN[kind]))
    rows = []
    for r in raw:
        if kind == "coinbase":  # [time(s), low, high, open, close, volume]
            rows.append([int(r[0]) * 1000, float(r[3]), float(r[2]), float(r[1]), float(r[4])])
        else:  # binance klines [openTime(ms), open, high, low, close, vol, ...]
            rows.append([int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4])])
    return F.build_features(rows)


GOLD_RULE = {"id": "GOLD_SUSTAINED", "parent": None, "tf": "1m",
             "direction": {"source": "model1m"},
             "conditions": [{"feature": "w1", "op": ">=", "value": 57.5},
                            {"feature": "w5", "op": ">=", "value": 54.0},
                            {"feature": "dir_agree", "op": ">=", "value": 1},
                            {"feature": "exhausted", "op": "<=", "value": 0},
                            {"feature": "sustained", "op": ">=", "value": 1}]}
EXP_GOLD_RULE = {"id": "EXP_GOLD", "parent": None, "tf": "1m",
                 "direction": {"source": "model1m"},
                 "conditions": GOLD_RULE["conditions"][:-1]}
# 注: coinbase EXP_GOLD の過去合意値は 34W36L (インデックス基準)。固定ファイルには
# 300本チャンク境界の重複タイムスタンプが34箇所あり、index 8091 の発火は決済参照が
# 重複バー (同一時刻) を指すため、タイムスタンプ厳密ガードでは無効として 34W35L になる。
# これはガードが意図どおり働いた結果であり、モデル計算自体は完全一致している。
EXPECT = {("binance", "GOLD_SUSTAINED"): (42, 30), ("coinbase", "GOLD_SUSTAINED"): (21, 14),
          ("binance", "EXP_GOLD"): (71, 67), ("coinbase", "EXP_GOLD"): (34, 35)}


def golden_test():
    ok_all = True
    for kind in ("binance", "coinbase"):
        feats = load_golden_feats(kind)
        for rule in (GOLD_RULE, EXP_GOLD_RULE):
            res = evaluate(feats, rule)
            exp = EXPECT[(kind, rule["id"])]
            ok = (res["wins"], res["losses"]) == exp
            ok_all &= ok
            print(f"golden {kind} {rule['id']}: {res['wins']}W{res['losses']}L "
                  f"(expect {exp[0]}W{exp[1]}L) {'OK' if ok else 'MISMATCH'}")
    print("GOLDEN TEST:", "PASS" if ok_all else "FAIL")
    return ok_all


def main():
    args = sys.argv[1:]
    if "--verify" in args:
        verify_manifest()
        print("manifest OK")
        return
    verify_manifest()
    if "--golden" in args:
        sys.exit(0 if golden_test() else 1)
    if not args:
        raise SystemExit("usage: scorer.py [--golden|--verify|rule.json ...]")
    feats = load_discovery_feats()
    seen = load_seen()
    trial = count_trials()
    for path in args:
        rule = json.load(open(path))
        trial += 1
        rec = score_rule(feats, rule, seen)
        rec["trial"] = trial
        if rec.get("rule_hash") and rec.get("verdict") not in SEEN_EXCLUDE_VERDICTS:
            seen.add(rec["rule_hash"])
        append_result(rec)
        print(json.dumps(rec, ensure_ascii=False))


if __name__ == "__main__":
    main()
