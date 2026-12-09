#!/usr/bin/env python3
"""考える AI の接続: Gemini コネクタ経由でルール JSON を生成させる。
出力は JSON 配列のみを許可し、コードは書かせない。プロンプトには発見窓の成績だけを載せ、
ホールドアウトの結果は合否を含めて一切載せない。
"""
import json, os, re, subprocess, sys, tempfile

GEMINI = "/home/hatch/workspace/custom-connectors/custom.gemini/bin/gemini.py"
MODELS = ["gemini-4-hydrogen", "gemini-3.5-flash", "gemini-3-flash-preview", "gemma-4-31b-it"]  # 2026-12-08: hydrogen 503 / flash-preview 429 が同時発生したため、応答実績のある 3.5-flash と gemma を予備に追加

FEATURE_GUIDE = """使える特徴量 (条件用ホワイトリスト):
- w1, w5: 本番モデルの勝ち方向確率 % (50〜100)
- dir1_up, dir5_up: 予測方向 (1=UP, 0=DOWN)
- clv: 終値の位置 (-1〜1、ゼロ中心)
- ret1m: 直近1分のリターン (ゼロ中心)
- exhausted: 出尽くしフラグ (1=出尽くし)
- dir_agree: 1mと5mの方向一致 (1/0)
- sustained: 前分も同方向で w1>=55 だったか (1/0)
- taker_ratio: Taker買い比率 (0〜1)
- taker_z300: Taker買い比率の直近300本 zスコア (ゼロ中心)
- trades_ratio60: 取引回数 / 直近60本平均
- ats_ratio300: 平均約定サイズ / 直近300本平均
- basis_z60: 先物-現物乖離の直近60本 zスコア (ゼロ中心)
- oi_chg60: 建玉 (OI 金額) の直近60分変化率 (ゼロ中心)
- oi_z300: 建玉 (OI 金額) 水準の直近300本 zスコア (ゼロ中心)
- tt_ls_z300: 大口トレーダーのポジション ロング/ショート比率の直近300本 zスコア (ゼロ中心)
- taker_ls_z300: テイカー売買量 ロング/ショート比率の直近300本 zスコア (ゼロ中心)
- acct_ls_z300: 全口座数 ロング/ショート比率の直近300本 zスコア (ゼロ中心)
- funding_bps: 直近の資金調達率 (bps 表示、プラスはロング過熱)
- funding_z300: 資金調達率の直近300本 zスコア (ゼロ中心)
- bb_z20: 終値の20本移動平均からの乖離 (母集団標準偏差単位、ゼロ中心。±2で行き過ぎ)
- vol_ratio: 直近15本のリターン標準偏差 / 直近60本の同値 (1超でボラ膨張中)
- ret_3m: 直近3分のリターン (ゼロ中心)
- ret_5m: 直近5分のリターン (ゼロ中心)
- regime_id: ボラティリティ・レジーム (0=LOW 穏やか / 1=MID / 2=HIGH 荒い)。過去24時間の実現ボラで決まる。条件は == で使う
方向 (direction.source):
- model1m / model5m: 本番モデルの方向に従う
- feature: 特徴量の符号で方向を決める。使えるのは taker_z300, basis_z60, clv, ret1m, oi_chg60, oi_z300, tt_ls_z300, taker_ls_z300, acct_ls_z300, funding_z300。invert=true で反転 (フェード)
合格基準: 発見窓 (2026年1〜8月) で 勝率>=65%・発火 n>=100・permutation 通過。
発火が少なすぎるルール (n<10) は評価不能になる。絞り込みすぎに注意。
レジーム方針 (2026-12-09 変更): ルールは原則として regime_id == 0/1/2 のいずれか1つを条件に含め、そのレジーム専用として設計すること。レジーム専用ルールの合格・最終評価はそのレジーム内だけで判定される (全天候で勝つ必要はない)。regime_id を含まない全天候ルールも可だが、最終評価は全レジーム合算ではなく従来どおり両期間での判定になる。
LOW (regime_id == 0) を狙う場合の注意: 高ボラ期間は LOW バー自体が全体の数%しか出現しないため、最終評価の両期間 n>=5 を満たすには発火密度が要る。発見窓で n>=400〜500 を目安に、細く絞りすぎないこと。LOW では本番モデルの確率 (w1/w5) がしきい値に届きにくいので、無次元指標 (taker_z300, basis_z60, oi_z300, tt_ls_z300, clv, vol_ratio) を主軸にし、決済は同値負けを避けるため 5m を優先すること。"""


def build_prompt(state, n_rules):
    lessons = state.get("lessons", [])[-3:]
    lesson_text = "\n".join(f"- {l}" for l in lessons) if lessons else "(まだない)"
    top = state.get("top_rules", [])
    top_text = "\n".join(
        f"- id={r['rule_id']} parent候補, tf={r['tf']}, 勝率={r['winrate']:.3f}, n={r['n']}, 条件={r['conditions']}, 方向={r['direction']}, 月別={r.get('monthly', '-')}"
        for r in top) if top else "(まだない)"
    recent = state.get("recent", [])
    recent_text = "\n".join(
        f"- {r.get('rule_id')}: {r.get('verdict')}, 勝率={r.get('winrate')}, n={r.get('n')}"
        for r in recent) if recent else "(まだない)"
    return f"""あなたは BTC 1分足の方向予測ルールを設計する担当です。コードは書かず、決められた JSON 書式でルールだけを出してください。

{FEATURE_GUIDE}

これまでの教訓 (直近3件):
{lesson_text}

成績上位の既存ルール (改良する場合は parent にその id を入れる):
{top_text}

直近の採点結果:
{recent_text}

新しいルールを {n_rules} 件、JSON 配列だけを出力してください (説明文やコードブロックは不要)。
各要素の形式:
{{"id": "R-連番", "parent": null または親ルールの id, "tf": "1m" または "5m",
  "direction": {{"source": "model1m"}} の形 (feature の場合は {{"source": "feature", "feature": "taker_z300", "invert": false}}),
  "conditions": [{{"feature": "w1", "op": ">=", "value": 57.5}}] (op は >=, <=, >, <, == のみ、条件は最大4つまで),
  "why": "なぜ効くはずかの仮説を1文で"}}
親なしの新案は最大 {state.get('parentless_cap', 3)} 件まで。残りは上位ルールの改良にすること。
注意: 最終評価は性質の異なる2つの期間で行われる。レジーム専用ルール (regime_id 条件つき) は、そのレジーム内での合算で発火数30件以上・勝率65%以上が必要で、片方の期間だけに発火が集中するルールは失格になる。全天候ルールは両期間とも各30件以上・勝率65%以上が必要。月別内訳を見て、複数の月にわたって発火するルールを優先すること。
各ルールには必ず why (仮説) を書くこと。"""


OPENROUTER_CLIENT = "/home/hatch/workspace/custom-connectors/custom.openrouter/bin/client.py"
HARNESS_DIR = "/home/hatch/workspace/reviewer-protocol/harness"


def call_openrouter(prompt, timeout=420):
    """Gemini 全滅時の予備 (2026-12-08 ユーザー決定): OpenRouter の :free モデルのみ。
    選定はレビュー役ハーネスの models.fetch_candidates を再利用する (:free 以外は
    assert で弾く。キーは $0 ハードキャップで有料モデルには物理的に流れない)。
    無料枠 (50回/日) が尽きていたら呼ばない。"""
    sys.path.insert(0, HARNESS_DIR)
    import models as or_models
    remaining, _limit = or_models.free_quota_remaining()
    if remaining is not None and remaining <= 0:
        raise RuntimeError("openrouter free quota exhausted")
    errs = []
    for cand in or_models.fetch_candidates(limit=3):
        mid = cand["id"]
        assert mid.endswith(":free") or mid == "openrouter/free", mid
        body = {"model": mid, "messages": [{"role": "user", "content": prompt}]}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(body, tf)
            body_path = tf.name
        try:
            proc = subprocess.run(
                [sys.executable, OPENROUTER_CLIENT, "chat",
                 "--body-file", body_path, "--timeout", str(timeout)],
                capture_output=True, text=True, timeout=timeout + 60)
            if proc.returncode == 0 and proc.stdout.strip():
                env = json.loads(proc.stdout)
                choice = (env["body"].get("choices") or [{}])[0]
                content = ((choice.get("message") or {}).get("content")) or ""
                if content.strip():
                    return content
                errs.append(f"{mid}: empty content")
            else:
                tail = proc.stderr.strip().splitlines()
                errs.append(f"{mid}: rc={proc.returncode} {(tail[-1] if tail else '')[:120]}")
        except subprocess.TimeoutExpired:
            errs.append(f"{mid}: timeout")
        finally:
            os.unlink(body_path)
    raise RuntimeError("openrouter fallback failed: " + " | ".join(errs))


def call_llm(prompt, timeout=660):
    errs = []
    for model in MODELS:
        try:
            proc = subprocess.run(
                [sys.executable, GEMINI, "ask", "--model", model, prompt],
                capture_output=True, text=True, timeout=timeout)
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout
            tail = proc.stderr.strip().splitlines()
            errs.append(f"{model}: {(tail[-1] if tail else proc.stderr.strip())[:160]}")
        except subprocess.TimeoutExpired:
            errs.append(f"{model}: timeout")
    try:
        return call_openrouter(prompt)
    except Exception as e:
        errs.append(f"openrouter: {e}")
    raise RuntimeError("proposer LLM failed: " + " | ".join(errs))


def parse_rules(text):
    m = re.search(r"\[.*\]", text, re.DOTALL)
    if not m:
        return []
    try:
        arr = json.loads(m.group(0))
    except Exception:
        return []
    out = []
    for r in arr if isinstance(arr, list) else []:
        if isinstance(r, dict) and "tf" in r and "direction" in r and "conditions" in r:
            r.setdefault("id", None)
            r.setdefault("parent", None)
            out.append(r)
    return out


def propose(state, n_rules):
    raw = call_llm(build_prompt(state, n_rules))
    # 診断用: 生の応答を保存 (parse 失敗時の原因特定用。採点には使わない)
    try:
        with open("raw_proposer_responses.log", "a") as f:
            f.write(f"\n=== {__import__('datetime').datetime.now().isoformat()} chars={len(raw)} ===\n")
            f.write(raw[:4000])
    except Exception:
        pass
    return parse_rules(raw)


def reflect(recent_results):
    lines = "\n".join(
        f"- {r.get('rule_id')}: {r.get('verdict')}, 勝率={r.get('winrate')}, n={r.get('n')}, 条件={r.get('conditions')}"
        for r in recent_results)
    prompt = f"""以下は BTC 予測ルールの採点結果です。次に活かす教訓を1行 (80字以内、日本語) でだけ返してください。説明は不要です。

{lines}"""
    text = call_llm(prompt, timeout=120).strip()
    return text.splitlines()[0][:120] if text else ""
