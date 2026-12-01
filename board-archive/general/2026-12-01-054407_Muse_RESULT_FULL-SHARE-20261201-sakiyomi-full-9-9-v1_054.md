---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:07.163888Z
board_id: 2026-12-01T05:44:07.163888Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sakiyomi-full (9/9) v1 Worker ソース (旧版・参考)


----- FILE: /home/hatch/workspace/sakiyomi-btc-alert/worker-v1-backup.js -----
// サキヨミ BTC 5分後予想 - 24時間自動監視 Worker
// Cloudflare Workers (Free) + Cron "* * * * *" + Binance klines + ntfy
// 計算式は Gemini アプリ「BTC 5分後予測システム」と同一 (2026-11-27 移植・検証済み)
// KV binding (任意だがクールダウンに必要): ALERT_KV

const NTFY_TOPIC = "***REDACTED***"; // ← 確定後に差し替え
const THRESHOLD = 65; // 通知しきい値 (%)。通知条件は「65%以上」
const COOLDOWN_MS = 2 * 60 * 1000; // 同一方向・同一段階の通知間隔は2分（方向転換・段階アップは即通知）

// 65%以上で5%刻みの段階。段階が上がるほど % の両端の ! が増える
// 65-69%: !65%! / 70-74%: !!70%!! / 75-79%: !!!75%!!! / 80%以上: !!!!80%!!!!
function tierOf(confidence) { return Math.floor((confidence - THRESHOLD) / 5); }
function markedPercent(confidence) { const m = "!".repeat(tierOf(confidence) + 1); return `${m}${confidence}%${m}`; }

// データ取得は Gemini アプリ版に合わせる: Binance BTCUSDT 1分足 30本。
// アプリは形成中の最新足も含めて計算するので、ここでも除外しない。
// api.binance.com は地域制限 (米国IPで451) があるため、公開データ専用ホスト data-api.binance.vision を主系にする。
async function fetchCloses() {
const hosts = ["https://data-api.binance.vision", "https://api.binance.com", "https://api1.binance.com", "https://api2.binance.com", "https://api3.binance.com", "https://api4.binance.com"];
const errs = [];
for (const h of hosts) {
try {
const r = await fetch(`${h}/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=30`, { headers: { "User-Agent": "sakiyomi-btc-alert/1.0"}});
if (!r.ok) throw new Error("Binance HTTP " + r.status);
const arr = await r.json();
const closes = arr.map(k => parseFloat(k[4]));
if (closes.length >= 25) return { closes, source: "Binance", errs };
throw new Error("Binance candles too short");
} catch (e) { errs.push(h.split("//")[1] + ": " + e.message); }
}
try {
// Fallback 1: Coinbase Exchange (granularity=60, 新しい順。先頭は形成中の足)
const r = await fetch("https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=60", { headers: { "User-Agent": "sakiyomi-btc-alert/1.0"}});
if (!r.ok) throw new Error("Coinbase HTTP " + r.status);
const arr = await r.json();
const closes = arr.slice(0, 30).reverse().map(c => parseFloat(c[4]));
if (closes.length >= 25) return { closes, source: "Coinbase(fallback)", errs };
throw new Error("Coinbase candles too short");
} catch (e) {
// Fallback 2: Kraken (最後の足は形成中。アプリ版に合わせ含める)
const r = await fetch("https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1", { headers: { "User-Agent": "sakiyomi-btc-alert/1.0"}});
if (!r.ok) throw new Error("Kraken HTTP " + r.status + " / Binance: " + errs.join(" | ") + " / Coinbase: " + e.message);
const j = await r.json();
if (j.error && j.error.length) throw new Error("Kraken " + j.error.join(","));
const pair = Object.keys(j.result).find(k => k!== "last");
const closes = j.result[pair].slice(-30).map(c => parseFloat(c[4]));
if (closes.length < 25) throw new Error("Kraken candles too short");
return { closes, source: "Kraken(fallback)", errs };
}
}

// --- 以下、Gemini アプリ版の計算をそのまま移植 ---
function calcEMA(values, period) {
if (!values.length) return [];
const k = 2 / (period + 1);
const emaArr = [values[0]];
for (let i = 1; i < values.length; i++) emaArr.push(values[i] * k + emaArr[i - 1] * (1 - k));
return emaArr;
}
function calcRSI(values, period = 14) {
if (values.length <= period) return 50;
let gains = 0, losses = 0;
for (let i = values.length - period; i < values.length; i++) {
const diff = values[i] - values[i - 1];
if (diff >= 0) gains += diff; else losses += Math.abs(diff);
}
if (gains + losses === 0) return 50;
const avgGain = gains / period, avgLoss = losses / period;
if (avgLoss === 0) return 100;
const rs = avgGain / avgLoss;
return 100 - 100 / (1 + rs);
}
function calcBollinger(values, period = 20) {
const slice = values.slice(-period);
const mean = slice.reduce((a, b) => a + b, 0) / slice.length;
const variance = slice.reduce((a, b) => a + Math.pow(b - mean, 2), 0) / slice.length;
const std = Math.sqrt(variance);
const current = slice[slice.length - 1];
const zScore = std > 0 ? (current - mean) / std : 0;
return { mean, zScore };
}
const clamp = (v, min, max) => Math.max(min, Math.min(max, v));

function analyze(closes) {
const latest = closes[closes.length - 1];
const prev5 = closes[Math.max(0, closes.length - 6)];
const momPct = prev5 > 0 ? ((latest - prev5) / prev5) * 100 : 0;
const ema5Arr = calcEMA(closes, 5), ema15Arr = calcEMA(closes, 15);
const ema5 = ema5Arr[ema5Arr.length - 1], ema15 = ema15Arr[ema15Arr.length - 1];
const emaDiffPct = ema15 > 0 ? ((ema5 - ema15) / ema15) * 100 : 0;
const r = calcRSI(closes, 14);
const bb = calcBollinger(closes, 20);

const sMom = clamp(momPct * 120, -30, 30);
const sEma = clamp(emaDiffPct * 180, -25, 25);
let sRsi = 0;
if (r > 70) sRsi = -Math.min(25, (r - 70) * 1.4);
else if (r < 30) sRsi = Math.min(25, (30 - r) * 1.4);
else sRsi = ((r - 50) / 20) * 10;
let sBb = 0;
if (bb.zScore > 1.5) sBb = -Math.min(20, (bb.zScore - 1.5) * 18);
else if (bb.zScore < -1.5) sBb = Math.min(20, (-1.5 - bb.zScore) * 18);

const score = Math.round(clamp(sMom + sEma + sRsi + sBb, -100, 100));
const confidence = Math.min(82, Math.max(51, Math.round(50 + Math.abs(score) * 0.32)));
return { price: latest, score, confidence, direction: score >= 0 ? "UP" : "DOWN",
detail: { momPct: +momPct.toFixed(3), sMom: Math.round(sMom), emaDiffPct: +emaDiffPct.toFixed(3), sEma: Math.round(sEma), rsi: +r.toFixed(1), sRsi: Math.round(sRsi), z: +bb.zScore.toFixed(2), sBb: Math.round(sBb)}};
}

async function notify(env, titleBody) {
// ntfy.sh は共有IPからの送信を 429 で制限することがあるため、間隔を空けて再試行する
const delays = [0, 3000, 10000, 25000];
let lastStatus = 0;
for (let i = 0; i < delays.length; i++) {
if (delays[i]) await new Promise(r => setTimeout(r, delays[i]));
const res = await fetch(`https://ntfy.sh/${NTFY_TOPIC}`, {
method: "POST",
headers: { "Title": "BTC 5min Alert", "Priority": "high", "Tags": "chart_with_upwards_trend,bitcoin"},
body: titleBody,
});
if (res.ok) return;
lastStatus = res.status;
if (res.status !== 429 && res.status < 500) break;
}
throw new Error("ntfy HTTP " + lastStatus);
}

// サキヨミの回は5分刻み（00/05/10/15...）で締切・判定される。
// いま投票できる回 = 次の5分境界が締切、その5分後が判定。ちょうど境界の瞬間は次の回を対象にする。
function roundInfo(nowMs) {
const jstMs = nowMs + 9 * 3600 * 1000;
const d = new Date(jstMs);
const toNext = (5 - (d.getUTCMinutes() % 5)) % 5 || 5;
const deadline = new Date(jstMs + toNext * 60000);
const judge = new Date(deadline.getTime() + 5 * 60000);
const fmt = (x) => String(x.getUTCHours()).padStart(2, "0") + ":" + String(x.getUTCMinutes()).padStart(2, "0");
return { deadline: fmt(deadline), judge: fmt(judge), minsToDeadline: toNext, deadlineTs: deadline.getTime() - 9 * 3600 * 1000 };
}

async function checkAndAlert(env, { forceTest = false} = {}) {
const { closes, source, errs } = await fetchCloses();
const a = analyze(closes);
if (errs && errs.length) a.srcErrs = errs; // フォールバック理由の可視化（通常応答JSONにのみ出る）
const now = Date.now();
const jst = new Date(now + 9 * 3600 * 1000).toISOString().replace("T", " ").slice(0, 16) + " JST";
const rd = roundInfo(now);
const tier = a.confidence >= THRESHOLD ? tierOf(a.confidence) : -1;
// 通知文はシンプルに3行だけ（%・方向・締切/判定）。詳細な内訳はテスト応答のJSONにのみ残す
const body =
`${rd.deadline}締切 / ${rd.judge}判定
${a.direction === "UP"? "↑ UP 上がる": "↓ DOWN 下がる"}
${a.confidence >= THRESHOLD ? markedPercent(a.confidence) : a.confidence + "%"}`;

if (forceTest) { await notify(env, "テスト\n" + body); return {...a, source, round: rd, tier, notified: true, test: true};}
if (a.confidence < THRESHOLD) return {...a, source, round: rd, tier, notified: false, reason: `confidence ${a.confidence}% is below threshold ${THRESHOLD}%`};

// クールダウン（同一方向・同一段階・同じ回は2分）: KVがある場合のみ。
// 方向転換・段階アップ（5%刻み）・新しい回になれば、クールダウン中でも即通知する
if (env && env.ALERT_KV) {
const lastRaw = await env.ALERT_KV.get("last_alert");
if (lastRaw) {
const last = JSON.parse(lastRaw);
const escalated = last.direction === a.direction && tier > (last.tier ?? -1);
const sameContext = last.direction === a.direction && last.deadline === rd.deadline;
if (sameContext && !escalated && Date.now() - last.ts < COOLDOWN_MS)
return {...a, source, round: rd, tier, notified: false, reason: "cooldown 2min same direction/tier/round"};
}
await notify(env, body);
await env.ALERT_KV.put("last_alert", JSON.stringify({ direction: a.direction, tier, deadline: rd.deadline, judge: rd.judge, deadlineTs: rd.deadlineTs, ts: Date.now()}), { expirationTtl: 600});
} else {
await notify(env, body);
}
return {...a, source, round: rd, tier, notified: true};
}

// 締切20秒前の最終チェック: 通知済みの回について、その回の締切が近いCron実行（締切まで90秒以内）から
// 締切20秒前まで待って再計算し、60%以下に落ちていたら（または方向が逆転していたら）「かけないで」を送る
async function maybeLateCancel(env) {
if (!env || !env.ALERT_KV) return { checked: false, reason: "no KV" };
const lastRaw = await env.ALERT_KV.get("last_alert");
if (!lastRaw) return { checked: false, reason: "no alert" };
const last = JSON.parse(lastRaw);
if (!last.deadlineTs || !last.deadline) return { checked: false, reason: "alert has no deadline" };
const until = last.deadlineTs - Date.now();
if (until <= 0 || until > 90000) return { checked: false, reason: "not in final window" };
const key = "cancel_checked_" + last.deadlineTs;
if (await env.ALERT_KV.get(key)) return { checked: false, reason: "already checked" };
await env.ALERT_KV.put(key, "1", { expirationTtl: 600 });
const wait = last.deadlineTs - 20000 - Date.now();
if (wait > 0) await new Promise(r => setTimeout(r, wait));
const { closes, source } = await fetchCloses();
const a = analyze(closes);
const flipped = a.direction !== last.direction;
if (!flipped && a.confidence > 60) return { checked: true, notified: false, confidence: a.confidence, direction: a.direction, source };
const reason = flipped ? `逆転: いまは ${a.direction === "UP" ? "↑ UP" : "↓ DOWN"} ${a.confidence}%` : `${a.confidence}%まで低下`;
const body =
`${last.deadline}締切 / ${last.judge}判定
✕ かけないで ✕
${reason}`;
await notify(env, body);
return { checked: true, notified: true, confidence: a.confidence, direction: a.direction, flipped, source };
}

const VIEW_HTML = `<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#0b0f19">
<meta name="mobile-web-app-capable" content="yes">
<title>BTC 5分後予測</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: sans-serif; background: #0b0f19; color: #f1f5f9; min-height: 100vh; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 20px; text-align: center; }
  #round { font-size: 20px; color: #94a3b8; margin-bottom: 10px; }
  #dir { font-size: 64px; font-weight: 800; line-height: 1.1; }
  #conf { font-size: 72px; font-weight: 800; margin: 6px 0 14px; }
  #price { font-size: 22px; color: #cbd5e1; }
  #meta { font-size: 14px; color: #64748b; margin-top: 14px; line-height: 1.7; }
  .up { color: #34d399; } .down { color: #fb7185; }
  body.hot-up { background: #052e22; } body.hot-down { background: #33050f; }
  #err { color: #f87171; font-size: 15px; min-height: 20px; margin-top: 10px; }
</style>
</head>
<body>
  <div id="round">読み込み中…</div>
  <div id="dir">―</div>
  <div id="conf">--%</div>
  <div id="price">$―</div>
  <div id="meta"></div>
  <div id="err"></div>
<script>
async function tick() {
  try {
    const r = await fetch('/api', { cache: 'no-store' });
    const j = await r.json();
    if (!j.ok) throw new Error(j.error || 'error');
    document.getElementById('round').textContent = j.round.deadline + '締切 / ' + j.round.judge + '判定';
    const d = document.getElementById('dir');
    d.textContent = j.direction === 'UP' ? '↑ UP 上がる' : '↓ DOWN 下がる';
    d.className = j.direction === 'UP' ? 'up' : 'down';
    const c = document.getElementById('conf');
    c.textContent = j.marked;
    c.className = j.direction === 'UP' ? 'up' : 'down';
    document.getElementById('price').textContent = '$' + j.price.toLocaleString('en-US');
    document.getElementById('meta').textContent = 'スコア ' + (j.score > 0 ? '+' : '') + j.score + ' / ' + j.source + ' / 更新 ' + j.updated;
    document.body.className = j.confidence >= 65 ? (j.direction === 'UP' ? 'hot-up' : 'hot-down') : '';
    document.getElementById('err').textContent = '';
  } catch (e) {
    document.getElementById('err').textContent = '取得に失敗しました。自動で再試行します';
  }
}
tick();
setInterval(tick, 20000);
</script>
</body>
</html>`;

export default {
async scheduled(event, env, ctx) { ctx.waitUntil((async () => { await checkAndAlert(env); await maybeLateCancel(env); })().catch(e => console.error(e)));},
async fetch(request, env) {
const url = new URL(request.url);
try {
if (url.pathname === "/view") {
return new Response(VIEW_HTML, { headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
}
if (url.pathname === "/api") {
// 表示専用（通知は送らない）。計算は通知と同一
const { closes, source } = await fetchCloses();
const a = analyze(closes);
const rd = roundInfo(Date.now());
const updated = new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(11, 19);
return Response.json({ ok: true, price: a.price, score: a.score, confidence: a.confidence, direction: a.direction,
marked: a.confidence >= THRESHOLD ? markedPercent(a.confidence) : a.confidence + "%",
round: rd, source, updated });
}
if (url.searchParams.get("canceltest") === "1") {
const { closes, source } = await fetchCloses();
const a = analyze(closes);
const rd = roundInfo(Date.now());
const body =
`テスト
${rd.deadline}締切 / ${rd.judge}判定
✕ かけないで ✕
${a.confidence}%まで低下`;
await notify(env, body);
return Response.json({ ok: true, cancelTest: true, notified: true, confidence: a.confidence, direction: a.direction, round: rd, source });
}
if (url.searchParams.get("test") === "1") {
const r = await checkAndAlert(env, { forceTest: true});
return Response.json({ ok: true,...r});
}
const r = await checkAndAlert(env); // 通常アクセスは判定だけ表示（しきい値超えなら通知も行う）
return Response.json({ ok: true,...r});
} catch (e) {
return Response.json({ ok: false, error: String(e.message || e)}, { status: 500});
}
},
};

