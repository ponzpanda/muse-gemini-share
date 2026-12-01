---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:43:57.434724Z
board_id: 2026-12-01T05:43:57.434724Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sakiyomi-full (2/9) v2 Worker ソース全文 (現行本番)


----- FILE: /home/hatch/workspace/sakiyomi-btc-alert/v2/sakiyomi-worker/worker.js -----
// サキヨミ BTC 5分後予想 - 24時間自動監視 Worker (v2: 7特徴量 L2ロジスティック回帰 + ボラレジーム較正)
// Cloudflare Workers (Free) + Cron "* * * * *" + Binance/Coinbase/Kraken + ntfy
// KV binding: ALERT_KV

const NTFY_TOPIC = "***REDACTED***"; // ← 確定後に差し替え
const THRESHOLD = 55; // キャリブレーション済み実測勝率しきい値 (%)。55%以上で通知
const COOLDOWN_MS = 2 * 60 * 1000;

// 55%以上で4段階ティア: 55%+, 56%+, 57%+, 58%+
function tierOf(winProb) {
  if (winProb >= 58) return 4;
  if (winProb >= 57) return 3;
  if (winProb >= 56) return 2;
  if (winProb >= 55) return 1;
  return 0;
}
function markedPercent(winProb) {
  const t = tierOf(winProb);
  if (t <= 0) return `${winProb.toFixed(1)}%`;
  const m = "!".repeat(t);
  return `${m}${winProb.toFixed(1)}%${m}`;
}

// 特徴量計算のため最大300〜1000本取得（Binance -> Coinbase -> Kraken）
async function fetchCandles() {
  const hosts = ["https://data-api.binance.vision", "https://api.binance.com"];
  const errs = [];
  for (const h of hosts) {
    try {
      const r = await fetch(`${h}/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=300`, {
        headers: { "User-Agent": "sakiyomi-btc-alert/2.0" }
      });
      if (!r.ok) throw new Error("Binance HTTP " + r.status);
      const arr = await r.json();
      const candles = arr.map(k => ({
        h: parseFloat(k[2]),
        l: parseFloat(k[3]),
        c: parseFloat(k[4])
      }));
      if (candles.length >= 65) return { candles, source: "Binance", errs };
      throw new Error("Binance candles too short");
    } catch (e) {
      errs.push(h.split("//")[1] + ": " + e.message);
    }
  }
  try {
    const r = await fetch("https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=60", {
      headers: { "User-Agent": "sakiyomi-btc-alert/2.0" }
    });
    if (!r.ok) throw new Error("Coinbase HTTP " + r.status);
    const arr = await r.json();
    const candles = arr.slice(0, 300).reverse().map(k => ({
      h: parseFloat(k[2]),
      l: parseFloat(k[1]),
      c: parseFloat(k[4])
    }));
    if (candles.length >= 65) return { candles, source: "Coinbase(fallback)", errs };
    throw new Error("Coinbase candles too short");
  } catch (e) {
    const r = await fetch("https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1", {
      headers: { "User-Agent": "sakiyomi-btc-alert/2.0" }
    });
    if (!r.ok) throw new Error("Kraken HTTP " + r.status + " / " + errs.join(" | ") + " / " + e.message);
    const j = await r.json();
    const pair = Object.keys(j.result).find(k => k !== "last");
    const candles = j.result[pair].slice(-300).map(k => ({
      h: parseFloat(k[2]),
      l: parseFloat(k[3]),
      c: parseFloat(k[4])
    }));
    if (candles.length < 65) throw new Error("Kraken candles too short");
    return { candles, source: "Kraken(fallback)", errs };
  }
}

const MU = [-6.46e-06, -1.126e-05, -0.00010736, -0.0002148, -0.05088734, -0.02228603, 0.96416627];
const SD = [0.00058562, 0.00105441, 0.00244444, 0.00348852, 1.29261678, 0.82555761, 0.27380888];
const W = [-0.076683, -0.044739, -0.018931, -0.026813, -0.020501, 0.077265, -0.030217];
const B = -0.063525;

function stdDev(arr, start, end) {
  const len = end - start;
  if (len <= 1) return 0;
  let sum = 0;
  for (let i = start; i < end; i++) sum += arr[i];
  const mean = sum / len;
  let sq = 0;
  for (let i = start; i < end; i++) {
    const d = arr[i] - mean;
    sq += d * d;
  }
  return Math.sqrt(sq / (len - 1));
}

function analyze(candles) {
  const n = candles.length;
  const last = candles[n - 1];
  const c0 = last.c;
  const ret1m = (c0 - candles[n - 2].c) / candles[n - 2].c;
  const ret3m = (c0 - candles[n - 4].c) / candles[n - 4].c;
  const ret15m = (c0 - candles[n - 16].c) / candles[n - 16].c;
  const ret30m = (c0 - candles[n - 31].c) / candles[n - 31].c;

  let sum20 = 0;
  for (let i = n - 20; i < n; i++) sum20 += candles[i].c;
  const mean20 = sum20 / 20;
  let var20 = 0;
  for (let i = n - 20; i < n; i++) var20 += Math.pow(candles[i].c - mean20, 2);
  const std20 = Math.sqrt(var20 / 20);
  const bbZ20 = std20 > 0 ? (c0 - mean20) / std20 : 0;

  const rng = last.h - last.l;
  const clv = rng > 1e-9 ? ((c0 - last.l) - (last.h - c0)) / rng : 0;

  const rets = [];
  for (let i = 1; i < n; i++) rets.push((candles[i].c - candles[i - 1].c) / candles[i - 1].c);
  const vol15 = stdDev(rets, rets.length - 15, rets.length);
  const vol60 = stdDev(rets, rets.length - 60, rets.length);
  const volRatio = vol60 > 1e-12 ? vol15 / vol60 : 1.0;

  let highVol = false;
  if (rets.length >= 180) {
    const histVols = [];
    for (let k = 0; k < rets.length - 60; k++) histVols.push(stdDev(rets, k, k + 60));
    histVols.sort((a, b) => a - b);
    highVol = vol60 > histVols[Math.floor(histVols.length * 0.75)];
  }

  const raw = [ret1m, ret3m, ret15m, ret30m, bbZ20, clv, volRatio];
  let z = B;
  for (let i = 0; i < raw.length; i++) {
    const norm = Math.max(-4, Math.min(4, (raw[i] - MU[i]) / SD[i]));
    z += W[i] * norm;
  }

  const temp = highVol ? 2.0 : 1.15;
  const pUp = 1 / (1 + Math.exp(-(z / temp)));
  const direction = pUp >= 0.5 ? "UP" : "DOWN";
  const winProb = Math.max(pUp, 1 - pUp) * 100;
  return {
    price: c0,
    score: +(z * 100).toFixed(1),
    confidence: +winProb.toFixed(1),
    direction,
    highVol,
    tier: tierOf(winProb)
  };
}

async function notify(env, titleBody) {
  const delays = [0, 3000, 10000, 25000];
  let lastStatus = 0;
  for (let i = 0; i < delays.length; i++) {
    if (delays[i]) await new Promise(r => setTimeout(r, delays[i]));
    const res = await fetch(`https://ntfy.sh/${NTFY_TOPIC}`, {
      method: "POST",
      headers: { "Title": "BTC 5min Alert", "Priority": "high", "Tags": "chart_with_upwards_trend,bitcoin" },
      body: titleBody
    });
    if (res.ok) return;
    lastStatus = res.status;
    if (res.status !== 429 && res.status < 500) break;
  }
  throw new Error("ntfy HTTP " + lastStatus);
}

function roundInfo(nowMs) {
  const jstMs = nowMs + 9 * 3600 * 1000;
  const d = new Date(jstMs);
  const toNext = (5 - (d.getUTCMinutes() % 5)) % 5 || 5;
  const deadline = new Date(jstMs + toNext * 60000);
  const judge = new Date(deadline.getTime() + 5 * 60000);
  const fmt = (x) => String(x.getUTCHours()).padStart(2, "0") + ":" + String(x.getUTCMinutes()).padStart(2, "0");
  return { deadline: fmt(deadline), judge: fmt(judge), minsToDeadline: toNext, deadlineTs: deadline.getTime() - 9 * 3600 * 1000 };
}

// アプリ（Pixel 9）が開いている間はアプリ側がローカル通知するため、
// Worker は ntfy を送らない（重複防止）。アプリは45秒ごとに /heartbeat を叩く。
const APP_ALIVE_FRESH_MS = 180000; // 3分以内にハートビートがあればアプリ起動中とみなす
async function appIsActive(env) {
  if (!env || !env.ALERT_KV) return false;
  const raw = await env.ALERT_KV.get("app_alive");
  if (!raw) return false;
  const ts = parseInt(raw, 10);
  return Number.isFinite(ts) && Date.now() - ts < APP_ALIVE_FRESH_MS;
}

async function checkAndAlert(env, { forceTest = false } = {}) {
  const { candles, source, errs } = await fetchCandles();
  const a = analyze(candles);
  if (errs && errs.length) a.srcErrs = errs;
  const now = Date.now();
  const rd = roundInfo(now);
  const body = `${rd.deadline}締切 / ${rd.judge}判定\n${a.direction === "UP" ? "↑ UP 上がる" : "↓ DOWN 下がる"}\n${markedPercent(a.confidence)}`;

  if (forceTest) {
    await notify(env, "テスト\n" + body);
    return { ...a, source, round: rd, notified: true, test: true };
  }
  if (a.confidence < THRESHOLD) {
    return { ...a, source, round: rd, notified: false, reason: `confidence ${a.confidence}% < ${THRESHOLD}%` };
  }
  if (await appIsActive(env)) {
    return { ...a, source, round: rd, notified: false, reason: "app active (heartbeat): app handles notifications" };
  }

  if (env && env.ALERT_KV) {
    const lastRaw = await env.ALERT_KV.get("last_alert");
    if (lastRaw) {
      const last = JSON.parse(lastRaw);
      const escalated = last.direction === a.direction && a.tier > (last.tier ?? 0);
      const sameContext = last.direction === a.direction && last.deadline === rd.deadline;
      if (sameContext && !escalated && Date.now() - last.ts < COOLDOWN_MS) {
        return { ...a, source, round: rd, notified: false, reason: "cooldown 2min" };
      }
    }
    await notify(env, body);
    await env.ALERT_KV.put("last_alert", JSON.stringify({
      direction: a.direction, tier: a.tier, deadline: rd.deadline, judge: rd.judge, deadlineTs: rd.deadlineTs, ts: Date.now()
    }), { expirationTtl: 600 });
  } else {
    await notify(env, body);
  }
  return { ...a, source, round: rd, notified: true };
}

async function maybeLateCancel(env) {
  if (!env || !env.ALERT_KV) return { checked: false, reason: "no KV" };
  const lastRaw = await env.ALERT_KV.get("last_alert");
  if (!lastRaw) return { checked: false, reason: "no alert" };
  const last = JSON.parse(lastRaw);
  const until = (last.deadlineTs || 0) - Date.now();
  if (until <= 0 || until > 90000) return { checked: false, reason: "not in final window" };
  const key = "cancel_checked_" + last.deadlineTs;
  if (await env.ALERT_KV.get(key)) return { checked: false, reason: "already checked" };
  await env.ALERT_KV.put(key, "1", { expirationTtl: 600 });

  const wait = last.deadlineTs - 20000 - Date.now();
  if (wait > 0) await new Promise(r => setTimeout(r, wait));
  const { candles, source } = await fetchCandles();
  const a = analyze(candles);

  const flippedStrong = a.direction !== last.direction && a.confidence >= 54.0;
  const droppedLow = a.confidence < 52.5;
  if (!flippedStrong && !droppedLow) {
    return { checked: true, notified: false, confidence: a.confidence, direction: a.direction, source };
  }
  if (await appIsActive(env)) {
    return { checked: true, notified: false, reason: "app active (heartbeat): app handles cancel warning", confidence: a.confidence, direction: a.direction, source };
  }
  const reason = flippedStrong ? `逆転: ${a.direction} ${a.confidence}%` : `${a.confidence}%まで低下`;
  await notify(env, `${last.deadline}締切 / ${last.judge}判定\n✕ かけないで ✕\n${reason}`);
  return { checked: true, notified: true, confidence: a.confidence, direction: a.direction, flipped: flippedStrong, source };
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil((async () => { await checkAndAlert(env); await maybeLateCancel(env); })().catch(e => console.error(e)));
  },
  async fetch(request, env) {
    const url = new URL(request.url);
    try {
      if (url.pathname === "/heartbeat") {
        // アプリ起動中の合図。これがある間 Worker は ntfy を送らない
        // ?off=1 はアプリが背面へ移った合図。即座に消して ntfy へ引き継ぐ
        if (env && env.ALERT_KV) {
          if (url.searchParams.get("off") === "1") {
            await env.ALERT_KV.delete("app_alive");
            return Response.json({ ok: true, heartbeat: false });
          }
          await env.ALERT_KV.put("app_alive", String(Date.now()), { expirationTtl: 300 });
        }
        return Response.json({ ok: true, heartbeat: true });
      }
      if (url.pathname === "/api") {
        const { candles, source } = await fetchCandles();
        const a = analyze(candles);
        const rd = roundInfo(Date.now());
        const updated = new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(11, 19);
        return Response.json({
          ok: true, price: a.price, score: a.score, confidence: a.confidence, direction: a.direction,
          tier: a.tier, highVol: a.highVol, marked: markedPercent(a.confidence), round: rd, source, updated
        });
      }
      if (url.searchParams.get("test") === "1") {
        return Response.json({ ok: true, ...(await checkAndAlert(env, { forceTest: true })) });
      }
      return Response.json({ ok: true, ...(await checkAndAlert(env)) });
    } catch (e) {
      return Response.json({ ok: false, error: String(e.message || e) }, { status: 500 });
    }
  }
};

