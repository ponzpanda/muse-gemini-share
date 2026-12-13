#!/usr/bin/env python3
"""考える AI の接続: Gemini コネクタ経由でルール JSON を生成させる。
出力は JSON 配列のみを許可し、コードは書かせない。プロンプトには発見窓の成績だけを載せ、
ホールドアウトの結果は合否を含めて一切載せない。
"""
import json, os, re, socket, subprocess, sys, tempfile, time
import urllib.error, urllib.request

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
対称ルール (symmetric):
- clv>=0.9・ret1m>=0.0015・bb_z20>=2.0・taker_z300>=2.0・basis_z60>=1.5 など符号付き／方向付き条件を使うルールでは、原則 "symmetric": true を付けること (付けないと片方向固定になり permutation 検定を構造的に通過できない)。
- "symmetric": true を付けると正側条件だけを書けばよく、採点側が自動でミラー側 (例: clv<=-0.9・ret1m<=-0.0015・反対方向) を1ルールとして統合評価する。発火数 n も両側合算される。
- 無符号・状態条件 (w1, w5, regime_id, vol_ratio, exhausted, dir_agree, sustained, trades_ratio60, ats_ratio300) のみのルールには "symmetric": true を付けないこと (事前チェックで棄却される)。
合格基準: 発見窓 (2026年1〜8月) で 勝率>=65%・発火 n>=100・permutation 通過。
発火が少なすぎるルール (n<10) は評価不能になる。絞り込みすぎに注意。
レジーム方針 (2026-12-09 変更): ルールは原則として regime_id == 0/1/2 のいずれか1つを条件に含め、そのレジーム専用として設計すること。レジーム専用ルールの合格・最終評価はそのレジーム内だけで判定される (全天候で勝つ必要はない)。regime_id を含まない全天候ルールも可だが、最終評価は全レジーム合算ではなく従来どおり両期間での判定になる。
LOW (regime_id == 0) を狙う場合の注意: 高ボラ期間は LOW バー自体が全体の数%しか出現しないため、最終評価の両期間 n>=5 を満たすには発火密度が要る。発見窓で n>=400〜500 を目安に、細く絞りすぎないこと。LOW では本番モデルの確率 (w1/w5) がしきい値に届きにくいので、無次元指標 (taker_z300, basis_z60, oi_z300, tt_ls_z300, clv, vol_ratio) を主軸にし、決済は同値負けを避けるため 5m を優先すること。"""


LOCAL_ANGLES = ["トレンド継続系", "平均回帰系", "レジーム条件系",
                "ボラティリティ系", "フロー・建玉系"]


def build_prompt(state, n_rules, flat=False, angle=None):
    lessons = state.get("lessons", [])[-3:]
    lesson_text = "\n".join(f"- {l}" for l in lessons) if lessons else "(まだない)"
    top = state.get("top_rules", [])
    top_text = "\n".join(
        f"- id={r['rule_id']} parent候補, tf={r['tf']}, 勝率={r['winrate']:.3f}, n={r['n']}, "
        f"{'symmetric=True, ' if r.get('symmetric') else ''}"
        f"条件={r['conditions']}, 方向={r['direction']}, 月別={r.get('monthly', '-')}"
        for r in top) if top else "(まだない)"
    recent = state.get("recent", [])
    recent_text = "\n".join(
        f"- {r.get('rule_id')}{' [対称]' if r.get('symmetric') else ''}: {r.get('verdict')}, 勝率={r.get('winrate')}, n={r.get('n')}"
        for r in recent) if recent else "(まだない)"
    return f"""あなたは BTC 1分足の方向予測ルールを設計する担当です。コードは書かず、決められた JSON 書式でルールだけを出してください。

{FEATURE_GUIDE}

これまでの教訓 (直近3件):
{lesson_text}

成績上位の既存ルール (改良する場合は parent にその id を入れる):
{top_text}

直近の採点結果:
{recent_text}

{"新しいルールを1件、JSON オブジェクトだけを出力してください (配列にしない。説明文やコードブロックは不要)。" if flat else f"新しいルールを {n_rules} 件、JSON 配列だけを出力してください (説明文やコードブロックは不要)。"}
{"各要素" if not flat else "形式"}:
{{"id": "R-連番", "parent": null または親ルールの id, "tf": "1m" または "5m",
  "symmetric": true (符号付き／方向付き条件を売り買い両側で統合評価するときのみ付与。不要時は省略または false),
  "direction": {{"source": "model1m"}} の形 (feature の場合は {{"source": "feature", "feature": "taker_z300", "invert": false}}),
  "conditions": [{{"feature": "w1", "op": ">=", "value": 57.5}}] (op は >=, <=, >, <, == のみ、条件は最大4つまで),
  "why": "なぜ効くはずかの仮説を40字以内で"}}
親なしの新案は最大 {state.get('parentless_cap', 3)} 件まで。残りは上位ルールの改良にすること。
注意: 最終評価は性質の異なる2つの期間で行われる。レジーム専用ルール (regime_id 条件つき) は、そのレジーム内での合算で発火数30件以上・勝率65%以上が必要で、片方の期間だけに発火が集中するルールは失格になる。全天候ルールは両期間とも各30件以上・勝率65%以上が必要。月別内訳を見て、複数の月にわたって発火するルールを優先すること。
各ルールには必ず why (仮説) を書くこと。{f"今回は特に「{angle}」の角度で設計すること。" if angle else ""}"""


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


CF_CLIENT = "/home/hatch/workspace/custom-connectors/custom.cloudflare-workers-ai/bin/client.py"
CF_MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"


def call_cloudflare(prompt):
    """最終フォールバック: Cloudflare Workers AI (無料 10,000 ニューロン/日)。
    llama-3.3-70b は JSON 配列をパース済み list で返すことがあるため文字列化して返す。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("cf_client", CF_CLIENT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    st, res, _dt = mod.run(CF_MODEL, prompt)
    if st != 200:
        raise RuntimeError(f"cloudflare HTTP {st}: {json.dumps(res)[:160]}")
    resp = (res.get("result") or {}).get("response")
    if isinstance(resp, str) and resp.strip():
        return resp
    if isinstance(resp, (list, dict)):
        return json.dumps(resp, ensure_ascii=False)
    raise RuntimeError("cloudflare: empty response")


LOCAL_SSH_KEY = "/home/hatch/.ssh/id_ed25519"
LOCAL_TUNNEL_PY = "/home/hatch/workspace/router/tunnel.py"
LOCAL_PC_USER = "jshos"
LOCAL_DEFAULT_HOST = "192.168.1.160"
LOCAL_SOURCE = "local:qwen3.5-9b-q4"
# ゲーム保護 (2026-12-11 緊急修正): ガード見送り後は一定時間ローカル段を
# 試行しない。状態はファイルに保持しループ再起動でも引き継ぐ。
LOCAL_COOLDOWN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "local_cooldown.json")
LOCAL_COOLDOWN_SEC = 30 * 60
LOCAL_GAMES = ("StreetFighter6", "sf6", "eldenring", "cs2", "VALORANT",
               "ffxiv_dx11", "GenshinImpact", "StarRail", "ZenlessZoneZero")


def _local_cooldown_remaining():
    try:
        until = float(json.load(open(LOCAL_COOLDOWN_FILE))["until"])
    except Exception:
        return 0
    return max(0, int(until - time.time()))


def _set_local_cooldown(reason):
    try:
        with open(LOCAL_COOLDOWN_FILE, "w") as f:
            json.dump({"until": time.time() + LOCAL_COOLDOWN_SEC,
                       "reason": reason}, f)
    except Exception:
        pass


def _local_ssh_base(host):
    return ["ssh", "-o", "IdentitiesOnly=yes", "-i", LOCAL_SSH_KEY,
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ConnectTimeout=8", "-o", "BatchMode=yes",
            "-o", f"ProxyCommand=python3 {LOCAL_TUNNEL_PY} %h %p",
            f"{LOCAL_PC_USER}@{host}"]


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


LOCAL_RULE_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "parent": {"type": ["string", "null"]},
        "tf": {"type": "string", "enum": ["1m", "5m"]},
        "direction": {"type": "object",
                      "properties": {
                          "source": {"type": "string",
                                     "enum": ["model1m", "model5m", "feature"]},
                          "feature": {"type": "string"},
                          "invert": {"type": "boolean"}},
                      "required": ["source"], "additionalProperties": False},
        "conditions": {"type": "array", "maxItems": 4,
                       "items": {"type": "object",
                                 "properties": {
                                     "feature": {"type": "string"},
                                     "op": {"type": "string",
                                            "enum": [">=", "<=", ">", "<", "=="]},
                                     "value": {"type": "number"}},
                                 "required": ["feature", "op", "value"],
                                 "additionalProperties": False}},
        "why": {"type": "string"}},
    "required": ["id", "parent", "tf", "direction", "conditions", "why"],
    "additionalProperties": False}


def _call_local_once(prompt, timeout=660, kind="propose", flat_prompts=None):
    """最終フォールバック (2026-12-11 ユーザー承認): ゲームPCのつなぎローカルLLM
    (Qwen3.5-9B Q4_K_M、llama-server 127.0.0.1:8080) を SSH トンネル経由で使う。
    PCがついていない/ゲーム中 (PC側起動ガード) /起動失敗の場合は RuntimeError を
    投げ、既存チェーン全滅時と同じくループの待機リトライに委ねる。
    サーバは既起動だった場合も含め、終了時に必ず stop.ps1 で止めて停止を
    検証する (2026-12-11 緊急修正: 所有権よりゲーム保護を優先。既起動を
    止めない設計だと、前回 stop 失敗/ループ強制終了で残ったサーバを誰も
    止めず VRAM を占有し続けた)。
    API は PC の localhost 限定のまま、SSH トンネルは呼び出しの間だけ張る。"""
    if os.environ.get("SAKIYOMI_LOCAL_DISABLE") == "1":
        raise RuntimeError("local disabled by env")
    remain = _local_cooldown_remaining()
    if remain > 0:
        raise RuntimeError(f"local skipped by cooldown ({remain}s left)")
    host = os.environ.get("SAKIYOMI_LOCAL_PC_HOST", LOCAL_DEFAULT_HOST)
    base = _local_ssh_base(host)
    # 1) PC側ガード付きでサーバ起動 (ゲーム中/GPU高負荷なら exit 2 で見送り)
    try:
        proc = subprocess.run(
            base + ["powershell -NoProfile -ExecutionPolicy Bypass -File "
                    "D:\\Muse\\local-llm\\scripts\\start.ps1 -Preset loop"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"local: pc unreachable (ssh start timeout, host={host})")
    out = (proc.stdout or "").strip()
    if proc.returncode == 2:
        _set_local_cooldown(out[:160])
        raise RuntimeError(f"local skipped by pc guard: {out[:160]}")
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()
        raise RuntimeError(
            f"local start failed rc={proc.returncode}: "
            f"{(out or (tail[-1] if tail else ''))[:160]}")
    tunnel = None
    try:
        # 2) SSH トンネル (VM側 127.0.0.1:free -> PC 127.0.0.1:8080)
        port = _free_port()
        tunnel = subprocess.Popen(
            base[:-1] + ["-n", "-N", "-o", "ExitOnForwardFailure=yes",
                         "-o", "ServerAliveInterval=15",
                         "-o", "ServerAliveCountMax=4",
                         "-L", f"127.0.0.1:{port}:127.0.0.1:8080", base[-1]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # 3) health 確認 (初回ロード最大~45秒を見込む)
        deadline = time.time() + 120
        healthy = False
        while time.time() < deadline:
            if tunnel.poll() is not None:
                raise RuntimeError("local: ssh tunnel exited early")
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/health", timeout=2) as r:
                    if r.status == 200:
                        healthy = True
                        break
            except Exception:
                time.sleep(1)
        if not healthy:
            raise RuntimeError("local: server health check timeout (120s)")
        # 3.5) 生成直前のゲーム再チェック (ロード待ちの間にゲームが始まったら
        # 生成せず、finally でサーバを止めて見送る)
        names = ",".join(f"'{g}'" for g in LOCAL_GAMES)
        try:
            chk = subprocess.run(
                base + ["powershell -NoProfile -Command "
                        f"\"$p=Get-Process -Name {names} "
                        "-ErrorAction SilentlyContinue; "
                        "if($p){$p[0].ProcessName}\""],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            hit = (chk.stdout or "").strip()
        except Exception:
            hit = ""
        if hit:
            _set_local_cooldown(f"game appeared before generation: {hit}")
            raise RuntimeError(f"local skipped by pc guard: game {hit}")
        # 4) 生成 (思考オフ明示、用途別サンプリングは config.json のプリセット相当)
        # プロンプト前半は固定文のため cache_prompt でプリフィルを再利用する
        # (実測: prompt 1471tok の2回目は cache_n=1467、prompt_ms 937->41)。
        if kind == "reflect":
            sampling = {"temperature": 0.2, "top_p": 0.9, "top_k": 20,
                        "min_p": 0.05, "repeat_penalty": 1.0}
            max_tokens = 256
        else:
            sampling = {"temperature": 0.8, "top_p": 0.95, "top_k": 40,
                        "min_p": 0.05, "repeat_penalty": 1.05}
            max_tokens = 1536
        http_timeout = max(120, min(timeout, 300))

        def one_request(text, mtok, schema=None):
            body = {"model": "speed",
                    "messages": [{"role": "user", "content": text}],
                    "max_tokens": mtok,
                    "cache_prompt": True,
                    "chat_template_kwargs": {"enable_thinking": False},
                    **sampling}
            if schema is not None:
                body["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": "rule", "strict": True,
                                    "schema": schema}}
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/chat/completions",
                data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=http_timeout) as r:
                    env = json.loads(r.read().decode())
            except Exception as e:
                raise RuntimeError(f"local: api request failed: {e}")
            choice = (env.get("choices") or [{}])[0]
            content = ((choice.get("message") or {}).get("content")) or ""
            if not content.strip():
                raise RuntimeError("local: empty content")
            return content

        if flat_prompts:
            # 1リクエスト=1提案のフラット構造を並列投入する (Geminiレビュー反映)。
            # ネスト配列より形式が安定し、-np 4 の並列で壁時計も短い
            # (実測: 配列1回16.4秒 vs フラット5並列9.9秒、いずれも5/5解釈可能。
            #  json_schema の負例テストでも制約が効くことを確認済み)。
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=len(flat_prompts)) as ex:
                outs = list(ex.map(
                    lambda t: one_request(t, 512, LOCAL_RULE_SCHEMA),
                    flat_prompts))
            rules = []
            for o in outs:
                try:
                    r = json.loads(o)
                except Exception:
                    continue
                if isinstance(r, dict) and "conditions" in r:
                    rules.append(r)
            if not rules:
                raise RuntimeError("local: empty content (flat parse 0)")
            return json.dumps(rules, ensure_ascii=False)
        return one_request(prompt, max_tokens)
    finally:
        if tunnel is not None:
            tunnel.terminate()
            try:
                tunnel.wait(timeout=5)
            except subprocess.TimeoutExpired:
                tunnel.kill()
                tunnel.wait(timeout=5)
        # 既起動だった場合も含め必ず停止し、停止を検証する (ゲーム保護優先)。
        # stop.ps1 は全 llama-server の消滅を確認して "verified" を出力する。
        for _attempt in range(2):
            try:
                sp = subprocess.run(
                    base + ["powershell -NoProfile -ExecutionPolicy Bypass -File "
                            "D:\\Muse\\local-llm\\scripts\\stop.ps1"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
                if "verified" in (sp.stdout or ""):
                    break
            except Exception:
                pass  # 次回 start.ps1 の残存掃除とウォッチドッグが最後の砦


def call_local(prompt, timeout=660, kind="propose", flat_prompts=None):
    """接続系の失敗 (トンネル切断・health・API) は1回だけ再試行する。
    PC不到達・ゲーム中ガード見送りは再試行しても変わらないので即座に諦める。"""
    try:
        return _call_local_once(prompt, timeout=timeout, kind=kind,
                                flat_prompts=flat_prompts)
    except RuntimeError as e:
        msg = str(e)
        if msg.startswith(("local: ssh tunnel", "local: server health",
                           "local: api request", "local: empty")):
            return _call_local_once(prompt, timeout=timeout, kind=kind,
                                flat_prompts=flat_prompts)
        raise


def call_llm_with_source(prompt, timeout=660, kind="propose", validator=None,
                         flat_prompts=None):
    """提案者チェーン: Gemini -> OpenRouter無料 -> Cloudflare -> ローカル9B。
    戻り値 (text, source)。source は results.jsonl に記録され、提案元ごとの
    採用率を後から測れるようにする。
    validator が指定された場合、応答が検証を通らなければ失敗として次段へ進む
    (非空だが JSON 解釈不能な応答でチェーンが止まり、ラウンドだけ回るのを防ぐ)。
    SAKIYOMI_PROPOSER_ONLY=local は接続テスト/保守用にローカルだけを叩く。"""
    errs = []

    def accept(text, source):
        if validator is not None and not validator(text):
            errs.append(f"{source}: response failed validation")
            return None
        return text, source

    if os.environ.get("SAKIYOMI_PROPOSER_ONLY") != "local":
        for model in MODELS:
            try:
                proc = subprocess.run(
                    [sys.executable, GEMINI, "ask", "--model", model, prompt],
                    capture_output=True, text=True, timeout=timeout)
                if proc.returncode == 0 and proc.stdout.strip():
                    got = accept(proc.stdout, f"gemini:{model}")
                    if got:
                        return got
                    continue
                tail = proc.stderr.strip().splitlines()
                errs.append(f"{model}: {(tail[-1] if tail else proc.stderr.strip())[:160]}")
            except subprocess.TimeoutExpired:
                errs.append(f"{model}: timeout")
        try:
            got = accept(call_openrouter(prompt), "openrouter:free")
            if got:
                return got
        except Exception as e:
            errs.append(f"openrouter: {e}")
        try:
            got = accept(call_cloudflare(prompt), "cloudflare:llama-3.3-70b")
            if got:
                return got
        except Exception as e:
            errs.append(f"cloudflare: {e}")
    try:
        got = accept(call_local(prompt, timeout=timeout, kind=kind,
                                flat_prompts=flat_prompts), LOCAL_SOURCE)
        if got:
            return got
    except Exception as e:
        errs.append(f"local: {e}")
    raise RuntimeError("proposer LLM failed: " + " | ".join(errs))


def call_llm(prompt, timeout=660, kind="propose"):
    return call_llm_with_source(prompt, timeout=timeout, kind=kind)[0]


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
    # ローカル段だけは 1リクエスト=1提案のフラット構造を角度違いで並列投入する。
    # 他の提案者は従来どおり配列形式 (記録・採点形式は共通)。
    flat = [build_prompt(state, 1, flat=True,
                         angle=LOCAL_ANGLES[i % len(LOCAL_ANGLES)])
            for i in range(n_rules)]
    raw, source = call_llm_with_source(
        build_prompt(state, n_rules), kind="propose",
        validator=lambda t: len(parse_rules(t)) > 0,
        flat_prompts=flat)
    # 診断用: 生の応答を保存 (parse 失敗時の原因特定用。採点には使わない)
    try:
        with open("raw_proposer_responses.log", "a") as f:
            f.write(f"\n=== {__import__('datetime').datetime.now().isoformat()} "
                    f"source={source} chars={len(raw)} ===\n")
            f.write(raw[:4000])
    except Exception:
        pass
    rules = parse_rules(raw)
    for r in rules:
        r["_proposer_source"] = source
    return rules


def reflect(recent_results):
    lines = "\n".join(
        f"- {r.get('rule_id')}: {r.get('verdict')}, 勝率={r.get('winrate')}, n={r.get('n')}, 条件={r.get('conditions')}"
        for r in recent_results)
    prompt = f"""以下は BTC 予測ルールの採点結果です。次に活かす教訓を1行 (80字以内、日本語) でだけ返してください。説明は不要です。

{lines}"""
    text = call_llm(prompt, timeout=120, kind="reflect").strip()
    return text.splitlines()[0][:120] if text else ""
