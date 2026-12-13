/**
 * Sakiyomi BTC Alert Worker (v4.17.4 Unified)
 * - Cron (* * * * *): Evaluates 1m (9 features) & 5m (7 features) calibrated L2 models
 *   using unified 300-candle window (Coinbase primary on CF Workers -> Kraken fallback)
 * - Quiet Hours (JST 00:00 - 07:00): Evaluates & logs 24/7, suppresses ntfy notifications only
 * - Heartbeat (/heartbeat, /heartbeat?off=1): Throttles KV writes (min 280s interval) to stay well within free tier (1,000 writes/day)
 * - Main rule (v4.14, user decision 2026-12-04): EXP_GOLD only — 1m>=57.5% & 5m>=54.0% & same direction & non-exhausted. Old rule (1m>=56% & 5m>=53%) continues as baseline shadow recording only.
 * - Signal Audit Log: Batches daily logs into `log_YYYY-MM-DD` (30-day TTL), auto-resolves outcomes, exports via /logs and /logs.csv
 * - Endpoints: /api (JSON), /view (HTML monitor), /heartbeat, /logs, /logs.csv, /test
 */

const VERSION = "4.17.5";

const CONFIG = {
  NTFY_TOPIC: "YOUR_NTFY_TOPIC_HERE", // ★デプロイ前に実際のトピック名へ差し替え
  THRESHOLD_PCT: 57.5,
  GOLD_1M_MIN_PCT: 57.5,
  GOLD_5M_MIN_PCT: 54.0,
  ALLOW_MTF_BOOST: true,
  MTF_1M_MIN_PCT: 56.0,
  MTF_5M_MIN_PCT: 53.0,
  APP_ALIVE_TTL_SEC: 420,
  HEARTBEAT_WRITE_MIN_INTERVAL_SEC: 280,
  SHADOW_MIN_INTERVAL_SEC: 300,
  COOLDOWN_SEC: 180,
  ENABLE_NTFY: false, // v4.17: アプリ終了時のプッシュ通知を廃止（裏のデータ収集は24時間継続）
  QUIET_HOURS_JST: { START: 0, END: 7 },
  LOG_RETENTION_DAYS: 30
};

const UNIFIED_WINDOW = 300;
const TEMP_NORMAL = 1.15;
const TEMP_HIGH_VOL = 2.00;

// 1m model (9 features): [ret_1m, ret_2m, ret_3m, ret_5m, ret_15m, bb_z20, clv, range_pct, vol_ratio]
const MU_1M = [-7.28e-06, -1.453e-05, -2.18e-05, -3.634e-05, -0.00010884, -0.06283831, -0.00978746, 0.00062202, 0.9637807];
const SD_1M = [0.00064689, 0.00090668, 0.00110659, 0.00141581, 0.00248247, 1.320083, 0.82562968, 0.00071012, 0.27315875];
const W_1M  = [-0.073309, 0.011477, -0.029699, -0.016102, -0.046568, 0.020571, 0.113569, 0.032316, 0.008457];
const B_1M  = -0.085426;

// 5m model (7 features): [ret_1m, ret_3m, ret_15m, ret_30m, bb_z20, clv, vol_ratio]
const MU_5M = [-6.46e-06, -1.126e-05, -0.00010736, -0.0002148, -0.05088734, -0.02228603, 0.96416627];
const SD_5M = [0.00058562, 0.00105441, 0.00244444, 0.00348852, 1.29261678, 0.82555761, 0.27380888];
const W_5M  = [-0.076683, -0.044739, -0.018931, -0.026813, -0.020501, 0.077265, -0.030217];
const B_5M  = -0.063525;

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(runCronCheck(env, false));
  },

  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;

    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          "access-control-allow-origin": "*",
          "access-control-allow-methods": "GET, POST, OPTIONS",
          "access-control-allow-headers": "Content-Type"
        }
      });
    }

    if (path === "/ingest" && request.method === "POST") {
      try {
        const body = await request.json();
        if (!body || (body.dir !== "UP" && body.dir !== "DOWN")) {
          return jsonResp({ ok: false, error: "invalid dir" }, 400);
        }
        const kind = body.kind === "shadow" ? "shadow_" : "log_";
        const epochMs = (typeof body.epochMs === "number" && Number.isFinite(body.epochMs) && body.epochMs > 0)
          ? body.epochMs : Date.now();
        const entryDate = new Date(epochMs);
        if (getKV(env)) {
          await appendDailyKV(env, kind, {
            ts: typeof body.ts === "string" && body.ts ? sanitizeCsvField(body.ts, 40) : entryDate.toISOString(),
            epochMs,
            jst: typeof body.jst === "string" && body.jst ? sanitizeCsvField(body.jst, 32) : getJstTimestampStr(entryDate),
            tf: body.tf === "5m" ? "5m" : "1m",
            reason: sanitizeCsvField(body.reason, 64),
            dir: body.dir,
            tier: sanitizeCsvField(body.tier, 32),
            prob1m: toFiniteNumOrNull(body.prob1m),
            prob5m: toFiniteNumOrNull(body.prob5m),
            price: toFiniteNumOrNull(body.price),
            exitPrice: toFiniteNumOrNull(body.exitPrice),
            won: typeof body.won === "boolean" ? body.won : null,
            source: sanitizeCsvField(body.source, 64) || "client"
          });
        }
        return jsonResp({ ok: true, stored: kind });
      } catch (e) {
        return jsonResp({ ok: false, error: e.message }, 400);
      }
    }

    if (path === "/heartbeat") {
      if (url.searchParams.get("off") === "1") {
        let deleted = false;
        if (getKV(env)) {
          const existing = await getKV(env).get("app_alive");
          if (existing) {
            await getKV(env).delete("app_alive");
            deleted = true;
          }
        }
        return jsonResp({ ok: true, app_alive: false, kv_deleted: deleted });
      }
      let kvWritten = false;
      if (getKV(env)) {
        const now = Date.now();
        const prev = await getKV(env).get("app_alive");
        const elapsedMs = prev ? (now - Number(prev)) : Infinity;
        if (elapsedMs >= CONFIG.HEARTBEAT_WRITE_MIN_INTERVAL_SEC * 1000) {
          await getKV(env).put("app_alive", String(now), {
            expirationTtl: CONFIG.APP_ALIVE_TTL_SEC
          });
          kvWritten = true;
        }
      }
      return jsonResp({ ok: true, app_alive: true, kv_written: kvWritten });
    }

    if (path === "/logs") {
      const days = Math.min(30, Math.max(1, Number(url.searchParams.get("days") || "7")));
      const logs = await collectKVByPrefix(env, "log_", days);
      return jsonResp({ ok: true, days, count: logs.length, logs });
    }

    if (path === "/exp.csv") {
      const days = Math.min(30, Math.max(1, Number(url.searchParams.get("days") || "7")));
      const logs = await collectKVByPrefix(env, "exp_", days);
      const header = "timestamp_utc,jst_time,exp_rule,direction,prob1m_pct,prob5m_pct,entry_price,exit_price,won,source\n";
      const rows = logs.map(r => [
        r.ts || "", r.jst || "", r.reason || "", r.dir || "",
        r.prob1m ?? "", r.prob5m ?? "", r.price ?? "", r.exitPrice ?? "",
        r.won === true ? "WIN" : (r.won === false ? "LOSS" : "PENDING"), r.source || ""
      ].join(",")).join("\n");
      return new Response(header + rows + (rows ? "\n" : ""), {
        headers: {
          "content-type": "text/csv; charset=utf-8",
          "content-disposition": `attachment; filename="sakiyomi_experimental_${getJstDateStr()}.csv"`,
          "access-control-allow-origin": "*"
        }
      });
    }

    if (path === "/baseline.csv") {
      const days = Math.min(30, Math.max(1, Number(url.searchParams.get("days") || "7")));
      const logs = await collectKVByPrefix(env, "baseline_", days);
      const header = "timestamp_utc,jst_time,timeframe,direction,tier,prob1m_pct,prob5m_pct,entry_price,exit_price,won,source\n";
      const rows = logs.map(r => [
        r.ts || "", r.jst || "", r.tf || "1m", r.dir || "", r.tier || "",
        r.prob1m ?? "", r.prob5m ?? "", r.price ?? "", r.exitPrice ?? "",
        r.won === true ? "WIN" : (r.won === false ? "LOSS" : "PENDING"), r.source || ""
      ].join(",")).join("\n");
      return new Response(header + rows + (rows ? "\n" : ""), {
        headers: {
          "content-type": "text/csv; charset=utf-8",
          "content-disposition": `attachment; filename="sakiyomi_baseline_00s_${getJstDateStr()}.csv"`,
          "access-control-allow-origin": "*"
        }
      });
    }

    if (path === "/shadow.csv") {
      const days = Math.min(30, Math.max(1, Number(url.searchParams.get("days") || "7")));
      const logs = await collectKVByPrefix(env, "shadow_", days);
      const header = "timestamp_utc,jst_time,reason,direction,prob1m_pct,prob5m_pct,entry_price,exit_price,won,source\n";
      const rows = logs.map(r => [
        r.ts || "", r.jst || "", r.reason || "", r.dir || "",
        r.prob1m ?? "", r.prob5m ?? "", r.price ?? "", r.exitPrice ?? "",
        r.won === true ? "WIN" : (r.won === false ? "LOSS" : "PENDING"), r.source || ""
      ].join(",")).join("\n");
      return new Response(header + rows + (rows ? "\n" : ""), {
        headers: {
          "content-type": "text/csv; charset=utf-8",
          "content-disposition": `attachment; filename="sakiyomi_shadow_logs_${getJstDateStr()}.csv"`,
          "access-control-allow-origin": "*"
        }
      });
    }

    if (path === "/logs.csv") {
      const days = Math.min(30, Math.max(1, Number(url.searchParams.get("days") || "7")));
      const logs = await collectKVByPrefix(env, "log_", days);
      const header = "timestamp_utc,jst_time,timeframe,direction,tier,prob1m_pct,prob5m_pct,entry_price,exit_price,won,source\n";
      const rows = logs.map(r => [
        r.ts || "",
        r.jst || "",
        r.tf || "",
        r.dir || "",
        r.tier || "",
        r.prob1m ?? "",
        r.prob5m ?? "",
        r.price ?? "",
        r.exitPrice ?? "",
        r.won === true ? "WIN" : (r.won === false ? "LOSS" : "PENDING"),
        r.source || ""
      ].join(",")).join("\n");
      return new Response(header + rows + (rows ? "\n" : ""), {
        headers: {
          "content-type": "text/csv; charset=utf-8",
          "content-disposition": `attachment; filename="sakiyomi_worker_logs_${getJstDateStr()}.csv"`,
          "access-control-allow-origin": "*"
        }
      });
    }

    if (path === "/test") {
      const res = await runCronCheck(env, true);
      return jsonResp(res);
    }

    if (path === "/api") {
      const data = await evaluateCurrent(env);
      return jsonResp(data);
    }

    if (path === "/view" || path === "/") {
      const data = await evaluateCurrent(env);
      return new Response(renderHtml(data), {
        headers: { "content-type": "text/html; charset=utf-8" }
      });
    }

    return new Response("Not Found", { status: 404 });
  }
};

function getJstDate(date = new Date()) {
  return new Date(date.getTime() + 9 * 3600 * 1000);
}

function getJstDateStr(date = new Date()) {
  return getJstDate(date).toISOString().slice(0, 10);
}

function getJstTimestampStr(date = new Date()) {
  return getJstDate(date).toISOString().replace("T", " ").slice(0, 19);
}

function isQuietHoursJst(date = new Date()) {
  const h = getJstDate(date).getUTCHours();
  const { START, END } = CONFIG.QUIET_HOURS_JST;
  if (START < END) return h >= START && h < END;
  return h >= START || h < END;
}

function toFiniteNumOrNull(v) {
  if (v === null || v === undefined || v === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function sanitizeCsvField(v, maxLen = 64) {
  if (typeof v !== "string") return "";
  return v.replace(/[\r\n,]/g, " ").trim().slice(0, maxLen);
}

function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function getKV(env) {
  return env.SAKIYOMI_KV || env.ALERT_KV || null;
}

function jsonResp(obj, status = 200) {
  return new Response(JSON.stringify(obj, null, 2), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "access-control-allow-origin": "*"
    }
  });
}

async function isAppAlive(env) {
  if (!getKV(env)) return false;
  const v = await getKV(env).get("app_alive");
  if (!v) return false;
  return (Date.now() - Number(v)) < CONFIG.APP_ALIVE_TTL_SEC * 1000;
}

async function runCronCheck(env, forceTest) {
  const quietHours = !forceTest && isQuietHoursJst();

  const { evalRes, candles: settleCandles } = await evaluateWithCandles(env);
  if (!evalRes.ok) return evalRes;

  if (!forceTest && getKV(env)) {
    await resolvePendingLogs(env, settleCandles, "log_");
    await resolvePendingLogs(env, settleCandles, "shadow_");
    await resolvePendingLogs(env, settleCandles, "baseline_");
    await recordBaseline00sShadow(env, evalRes);
    await resolvePendingLogs(env, settleCandles, "exp_");
    await recordExperimentalShadow(env, evalRes);
  }

  // v4.17.2 (案C, Gemini 境界相談回答 2026-12-09): app_alive でも本命の判定・
  // クールダウン・本命ログ記録は常時実行する。通知は ENABLE_NTFY=false で
  // 送信されないため二重通知にはならない。旧仕様の早期リターンは、アプリ生存時に
  // サーバー側の条件成立がどこにも記録されない盲点を作っていた。

  const p1 = evalRes.pred1m;
  const p5 = evalRes.pred5m;
  const hits = [];

  const sustained2m = Boolean(evalRes.sustained2m);
  if (isGoldHit(p1, p5, sustained2m)) {
    hits.push({ label: "1m", tier: "GOLD_SUSTAINED", p: p1 });
  }

  if (hits.length === 0 && !forceTest) {
    if (p1.winProbPct >= CONFIG.MTF_1M_MIN_PCT && getKV(env)) {
      const dirSignW = p1.direction === "UP" ? 1 : -1;
      const mtfOk = (p1.direction === p5.direction && p5.winProbPct >= CONFIG.GOLD_5M_MIN_PCT);
      const exhW = (p1.clv * dirSignW > 0.85) || (Math.abs(p1.ret1m) > 0.0022);
      const reason = !mtfOk ? "no_mtf_agree" : (exhW ? "exhausted" : (p1.winProbPct >= CONFIG.GOLD_1M_MIN_PCT && !sustained2m ? "not_sustained" : "below_gold"));
      await appendDailyKV(env, "shadow_", {
        ts: new Date().toISOString(), epochMs: Date.now(), jst: getJstTimestampStr(),
        tf: "1m", reason, dir: p1.direction, prob1m: p1.winProbPct, prob5m: p5.winProbPct,
        price: p1.price, exitPrice: null, won: null, source: evalRes.source
      });
    }
    return { ...evalRes, notified: false, reason: "below_threshold" };
  }

  const target = hits.length > 0 ? hits[0] : { label: "1m", tier: "TEST", p: p1 };
  const cooldownKey = `cd_${target.label}_${target.p.direction}`;
  if (!forceTest && getKV(env)) {
    const prev = await getKV(env).get(cooldownKey);
    if (prev && (Date.now() - Number(prev)) < CONFIG.COOLDOWN_SEC * 1000) {
      await appendDailyKV(env, "shadow_", {
        ts: new Date().toISOString(), epochMs: Date.now(), jst: getJstTimestampStr(),
        tf: "1m", reason: "cooldown", dir: p1.direction, prob1m: p1.winProbPct, prob5m: p5.winProbPct,
        price: p1.price, exitPrice: null, won: null, source: evalRes.source
      });
      return { ...evalRes, notified: false, reason: "cooldown" };
    }
  }

  if (CONFIG.ENABLE_NTFY && !quietHours) {
    await sendNtfy(target.label, target.tier, target.p, evalRes.source, forceTest);
  }
  if (!forceTest && getKV(env)) {
    await getKV(env).put(cooldownKey, String(Date.now()), { expirationTtl: CONFIG.COOLDOWN_SEC });
    await appendDailyKV(env, "log_", {
      ts: new Date().toISOString(),
      epochMs: Date.now(),
      jst: getJstTimestampStr(),
      tf: target.label,
      dir: target.p.direction,
      tier: target.tier,
      prob1m: p1.winProbPct,
      prob5m: p5.winProbPct,
      price: p1.price,
      exitPrice: null,
      won: null,
      source: quietHours ? `${evalRes.source}_quiet` : evalRes.source
    });
  }
  return {
    ...evalRes,
    notified: CONFIG.ENABLE_NTFY && !quietHours,
    reason: !CONFIG.ENABLE_NTFY ? "ntfy_disabled_logged" : (quietHours ? "quiet_hours_logged" : "notified"),
    alerted: target.label,
    tier: target.tier
  };
}

function isGoldHit(p1, p5, sustained2m = true) {
  if (!sustained2m) return false;
  if (p1.winProbPct < CONFIG.GOLD_1M_MIN_PCT || p5.winProbPct < CONFIG.GOLD_5M_MIN_PCT) return false;
  if (p1.direction !== p5.direction) return false;
  const dirSign = p1.direction === "UP" ? 1 : -1;
  return (p1.clv * dirSign <= 0.85) && (Math.abs(p1.ret1m) <= 0.0022);
}

function isMtfBoostHit(p1, p5) {
  if (p1.winProbPct < CONFIG.MTF_1M_MIN_PCT || p5.winProbPct < CONFIG.MTF_5M_MIN_PCT) return false;
  if (p1.direction !== p5.direction) return false;
  const dirSign = p1.direction === "UP" ? 1 : -1;
  const nonExhausted = (p1.clv * dirSign <= 0.85) && (Math.abs(p1.ret1m) <= 0.0022);
  return nonExhausted;
}

async function appendDailyKV(env, prefix, entry) {
  const entryDate = (typeof entry.epochMs === "number" && Number.isFinite(entry.epochMs))
    ? new Date(entry.epochMs) : new Date();
  const key = `${prefix}${getJstDateStr(entryDate)}`;
  let arr = [];
  try {
    const raw = await getKV(env).get(key);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) arr = parsed;
    }
  } catch (_) {}
  const minKey = (entry.jst || "").slice(0, 16);
  const isDup = arr.slice(-10).some(x =>
    (x.jst || "").slice(0, 16) === minKey &&
    x.dir === entry.dir &&
    (x.tf || "1m") === (entry.tf || "1m") &&
    (x.reason || "") === (entry.reason || "") &&
    String(x.price) === String(entry.price)
  );
  if (isDup) return;
  // v4.15.2 (plan A): space out shadow records per (reason, dir) to cut KV writes.
  // Recording-only change; firing/notification logic is untouched.
  if (prefix === "shadow_" && entry.epochMs) {
    const spaced = arr.slice(-10).some(x =>
      x.dir === entry.dir &&
      (x.reason || "") === (entry.reason || "") &&
      x.epochMs && (entry.epochMs - x.epochMs) < CONFIG.SHADOW_MIN_INTERVAL_SEC * 1000
    );
    if (spaced) return;
  }
  arr.push(entry);
  if (arr.length > 500) arr = arr.slice(-500);
  await getKV(env).put(key, JSON.stringify(arr), {
    expirationTtl: CONFIG.LOG_RETENTION_DAYS * 86400
  });
}

async function resolvePendingLogs(env, candles, prefix = "log_") {
  const kv = getKV(env);
  if (!kv) return;
  const now = Date.now();
  for (let d = 0; d <= 1; d++) {
    const key = `${prefix}${getJstDateStr(new Date(now - d * 86400000))}`;
    const raw = await kv.get(key);
    if (!raw) continue;
    let arr;
    try {
      arr = JSON.parse(raw);
      if (!Array.isArray(arr) || arr.length === 0) continue;
    } catch (_) {
      continue;
    }
    // v4.17.1 (W-01 fix): settle with the close of the settlement bar itself
    // (entry bar + waitMs), not the price at scan time; scan ALL pending items.
    const closeByOpen = new Map();
    if (Array.isArray(candles)) for (const cd of candles) closeByOpen.set(cd.t, cd.c);
    let changed = false;
    for (let i = 0; i < arr.length; i++) {
      const item = arr[i];
      if (item.won !== null && item.won !== undefined) continue;
      const waitMs = item.tf === "5m" ? 300000 : 60000;
      if (typeof item.price !== "number" || !Number.isFinite(item.price)) continue;
      if (item.epochMs && (now - item.epochMs) >= waitMs && (now - item.epochMs) <= waitMs + 600000) {
        const targetOpen = Math.floor((item.epochMs + waitMs - 60000) / 60000) * 60000;
        if (targetOpen + 60000 > now) continue; // settlement candle has not closed yet
        const exitPrice = closeByOpen.get(targetOpen);
        if (exitPrice === undefined) continue; // settlement candle not available yet; retry next run
        item.exitPrice = exitPrice;
        item.won = item.dir === "UP" ? (exitPrice > item.price) : (exitPrice < item.price);
        changed = true;
      }
    }
    if (changed) {
      await kv.put(key, JSON.stringify(arr), {
        expirationTtl: CONFIG.LOG_RETENTION_DAYS * 86400
      });
    }
  }
}

async function collectKVByPrefix(env, prefix, days) {
  if (!getKV(env)) return [];
  const all = [];
  const now = Date.now();
  for (let d = 0; d < days; d++) {
    const dt = new Date(now - d * 86400000);
    const key = `${prefix}${getJstDateStr(dt)}`;
    try {
      const raw = await getKV(env).get(key);
      if (raw) {
        const arr = JSON.parse(raw);
        if (Array.isArray(arr)) all.push(...arr);
      }
    } catch (_) {}
  }
  all.sort((a, b) => (b.epochMs || 0) - (a.epochMs || 0));
  return all;
}

// v4.15.2 (plan A): cooldown for baseline/exp recording is checked against the
// last stored entry instead of a separate cd_ KV key, saving one write per record.
// Checks today JST first, falling back to yesterday JST across 00:00 JST midnight.
async function lastEntryEpochMs(env, prefix, dir, tf = null) {
  const kv = getKV(env);
  if (!kv) return 0;
  const now = Date.now();
  for (let d = 0; d <= 1; d++) {
    try {
      const raw = await kv.get(`${prefix}${getJstDateStr(new Date(now - d * 86400000))}`);
      if (!raw) continue;
      const arr = JSON.parse(raw);
      if (!Array.isArray(arr)) continue;
      for (let i = arr.length - 1; i >= 0; i--) {
        const x = arr[i];
        if (!x || x.dir !== dir || !x.epochMs) continue;
        if (tf && (x.tf || "1m") !== tf) continue;
        return x.epochMs;
      }
    } catch (_) {}
  }
  return 0;
}

// v4.17.3: last entry epoch for one specific exp rule tag + direction (own cooldown).
async function lastRuleEpochMs(env, prefix, ruleTag, dir) {
  const kv = getKV(env);
  if (!kv) return 0;
  const now = Date.now();
  for (let d = 0; d <= 1; d++) {
    try {
      const raw = await kv.get(`${prefix}${getJstDateStr(new Date(now - d * 86400000))}`);
      if (!raw) continue;
      const arr = JSON.parse(raw);
      if (!Array.isArray(arr)) continue;
      let last = 0;
      for (const x of arr) {
        if (x && x.dir === dir && typeof x.reason === "string" &&
            x.reason.split("+").includes(ruleTag) && x.epochMs) {
          if (x.epochMs > last) last = x.epochMs;
        }
      }
      if (last > 0) return last;
    } catch (_) {}
  }
  return 0;
}

async function recordBaseline00sShadow(env, evalRes) {
  const kv = getKV(env);
  if (!kv || !evalRes || !evalRes.ok) return;
  const p1 = evalRes.pred1m;
  const p5 = evalRes.pred5m;
  const hit1m = isMtfBoostHit(p1, p5) && (p1.winProbPct >= CONFIG.MTF_1M_MIN_PCT);
  if (!hit1m) return;
  const lastBase = await lastEntryEpochMs(env, "baseline_", p1.direction);
  if (lastBase && (Date.now() - lastBase) < CONFIG.COOLDOWN_SEC * 1000) return;
  await appendDailyKV(env, "baseline_", {
    ts: new Date().toISOString(),
    epochMs: Date.now(),
    jst: getJstTimestampStr(),
    tf: "1m",
    dir: p1.direction,
    tier: p1.winProbPct >= 57.5 && p5.winProbPct >= 54.0 ? "GOLD" : (p1.winProbPct >= 56.5 && p5.winProbPct >= 53.5 ? "SILVER" : "BRONZE"),
    prob1m: p1.winProbPct,
    prob5m: p5.winProbPct,
    price: p1.price,
    exitPrice: null,
    won: null,
    source: `${evalRes.source}_00s`
  });
}

async function recordExperimentalShadow(env, evalRes) {
  const kv = getKV(env);
  if (!kv || !evalRes || !evalRes.ok) return;
  const p1 = evalRes.pred1m;
  const p5 = evalRes.pred5m;
  const agree = p1.direction === p5.direction;
  const dirSign = p1.direction === "UP" ? 1 : -1;
  const nonExh = (p1.clv * dirSign <= 0.85) && (Math.abs(p1.ret1m) <= 0.0022);

  // v4.16: sustained is computed from the previous candle in evaluateCurrent (no KV).
  const sustained2m = Boolean(evalRes.sustained2m);

  if (!agree || !nonExh) return;

  const matchedRules = [];
  if (p1.winProbPct >= 57.5 && p5.winProbPct >= 54.0) matchedRules.push("EXP_GOLD");
  if (!p1.highVol && p1.winProbPct >= 57.0 && p5.winProbPct >= 54.0) matchedRules.push("EXP_LOWVOL57");
  if (sustained2m && p1.winProbPct >= 56.5 && p5.winProbPct >= 53.5) matchedRules.push("EXP_SUSTAINED");
  if (sustained2m && p1.winProbPct >= 58.0 && p5.winProbPct >= 54.0 && Math.abs(p1.ret1m) <= 0.0015) matchedRules.push("EXP_C4");
  if (sustained2m && p1.winProbPct >= 58.5 && p5.winProbPct >= 54.0 && Math.abs(p1.ret1m) <= 0.0015) matchedRules.push("EXP_C1");
  if (sustained2m && p1.winProbPct >= 58.5 && p5.winProbPct >= 54.0 && (p1.volRatio ?? 9) <= 1.15) matchedRules.push("EXP_C2");

  // v4.17.3 EXP_C5 (user instruction 2026-12-09): 5m Gold + 1m>=57.5% + |ret1m|<=0.0015.
  // Candidate from the Gemini daily report, verified by Muse on both exchanges
  // (BN 69.2% n=65 / CB 63.4% n=41, recent window). Recorded as its own tf="5m"
  // entry with its own e+6 (360s) cooldown so the live forward test stays faithful.
  if (p5.winProbPct >= 58.0 && p1.winProbPct >= 57.5 && Math.abs(p1.ret1m) <= 0.0015) {
    const lastC5 = await lastRuleEpochMs(env, "exp_", "EXP_C5", p1.direction);
    if (!lastC5 || (Date.now() - lastC5) >= 360000) {
      await appendDailyKV(env, "exp_", {
        ts: new Date().toISOString(),
        epochMs: Date.now(),
        jst: getJstTimestampStr(),
        tf: "5m",
        reason: "EXP_C5",
        dir: p1.direction,
        prob1m: p1.winProbPct,
        prob5m: p5.winProbPct,
        price: p1.price,
        exitPrice: null,
        won: null,
        source: `${evalRes.source}_exp`
      });
    }
  }

  // v4.17.4 EXP_5M_GOLD (Gemini proposal 2026-12-09, adopted by Muse): the current
  // 5m Gold display criteria themselves (5m>=58.0% & 1m same-dir >=55.0% & non-exhausted;
  // agree/nonExh are already guaranteed above) recorded as their own tf="5m" entry with
  // an e+6 (360s) cooldown, as the control group for EXP_C5.
  if (p5.winProbPct >= 58.0 && p1.winProbPct >= 55.0) {
    const last5g = await lastRuleEpochMs(env, "exp_", "EXP_5M_GOLD", p1.direction);
    if (!last5g || (Date.now() - last5g) >= 360000) {
      await appendDailyKV(env, "exp_", {
        ts: new Date().toISOString(),
        epochMs: Date.now(),
        jst: getJstTimestampStr(),
        tf: "5m",
        reason: "EXP_5M_GOLD",
        dir: p1.direction,
        prob1m: p1.winProbPct,
        prob5m: p5.winProbPct,
        price: p1.price,
        exitPrice: null,
        won: null,
        source: `${evalRes.source}_exp`
      });
    }
  }

  if (matchedRules.length === 0) return;

  const ruleTag = matchedRules.join("+");
  const lastExp = await lastEntryEpochMs(env, "exp_", p1.direction, "1m");
  if (lastExp && (Date.now() - lastExp) < CONFIG.COOLDOWN_SEC * 1000) return;

  await appendDailyKV(env, "exp_", {
    ts: new Date().toISOString(),
    epochMs: Date.now(),
    jst: getJstTimestampStr(),
    tf: "1m",
    reason: ruleTag,
    dir: p1.direction,
    prob1m: p1.winProbPct,
    prob5m: p5.winProbPct,
    price: p1.price,
    exitPrice: null,
    won: null,
    source: `${evalRes.source}_exp`
  });
}

async function evaluateWithCandles(env) {
  try {
    const { candles, source } = await fetchCandles300();
    const pred1m = analyzeCandles(candles, true);
    const prevPred1m = analyzeCandles(candles.slice(0, -1), true);
    const pred5m = analyzeCandles(candles, false);
    const sustained2m = (prevPred1m.direction === pred1m.direction && prevPred1m.winProbPct >= 55.0);
    const appAlive = await isAppAlive(env);
    return {
      candles,
      evalRes: {
        ok: true,
        version: VERSION,
        timestamp: new Date().toISOString(),
        jstTime: getJstTimestampStr(),
        quietHoursActive: isQuietHoursJst(),
        source,
        appAlive,
        thresholdPct: CONFIG.THRESHOLD_PCT,
        sustained2m,
        mtfBoostHit: isGoldHit(pred1m, pred5m, sustained2m),
        pred1m,
        prevPred1m,
        pred5m
      }
    };
  } catch (err) {
    return { candles: null, evalRes: { ok: false, error: err.message } };
  }
}

async function evaluateCurrent(env) {
  const { evalRes } = await evaluateWithCandles(env);
  return evalRes;
}

async function fetchCandles300() {
  try {
    const res = await fetch("https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=60", {
      headers: { "User-Agent": "sakiyomi-btc-worker/4.3" }
    });
    if (res.ok) {
      const arr = await res.json();
      if (Array.isArray(arr) && arr.length >= 65) {
        const candles = arr.slice(0, UNIFIED_WINDOW).reverse().map(c => ({
          t: c[0] * 1000, l: c[1], h: c[2], o: c[3], c: c[4], v: c[5]
        }));
        return { candles, source: "Coinbase" };
      }
    }
  } catch (_) {}

  const krRes = await fetch("https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1", {
    headers: { "User-Agent": "sakiyomi-btc-worker/4.3" }
  });
  if (!krRes.ok) throw new Error("Kraken HTTP " + krRes.status);
  const krJson = await krRes.json();
  const key = Object.keys(krJson.result || {}).find(k => k !== "last");
  if (!key) throw new Error("Kraken pair missing");
  const raw = krJson.result[key].slice(-UNIFIED_WINDOW);
  const candles = raw.map(c => ({
    t: Number(c[0]) * 1000,
    o: parseFloat(c[1]), h: parseFloat(c[2]), l: parseFloat(c[3]), c: parseFloat(c[4]), v: parseFloat(c[6])
  }));
  if (candles.length < 65) throw new Error("Kraken insufficient candles");
  return { candles, source: "Kraken" };
}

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

function analyzeCandles(candles, is1m) {
  const n = candles.length;
  const last = candles[n - 1];
  const c0 = last.c;
  const c1 = candles[n - 2].c;
  const c2 = candles[n - 3].c;
  const c3 = candles[n - 4].c;
  const c5 = candles[n - 6].c;
  const c15 = candles[n - 16].c;
  const c30 = candles[n - 31].c;

  const ret1m = c1 > 0 ? (c0 - c1) / c1 : 0;
  const ret2m = c2 > 0 ? (c0 - c2) / c2 : 0;
  const ret3m = c3 > 0 ? (c0 - c3) / c3 : 0;
  const ret5m = c5 > 0 ? (c0 - c5) / c5 : 0;
  const ret15m = c15 > 0 ? (c0 - c15) / c15 : 0;
  const ret30m = c30 > 0 ? (c0 - c30) / c30 : 0;

  let sum20 = 0;
  for (let i = n - 20; i < n; i++) sum20 += candles[i].c;
  const mean20 = sum20 / 20;
  let var20 = 0;
  for (let i = n - 20; i < n; i++) {
    const d = candles[i].c - mean20;
    var20 += d * d;
  }
  const std20 = Math.sqrt(var20 / 20);
  const bbZ20 = std20 > 0 ? (c0 - mean20) / std20 : 0;

  const rng = last.h - last.l;
  const clv = rng > 1e-9 ? ((c0 - last.l) - (last.h - c0)) / rng : 0;
  const rangePct = c0 > 0 ? rng / c0 : 0;

  const rets = new Array(n - 1);
  for (let i = 1; i < n; i++) {
    const prev = candles[i - 1].c;
    rets[i - 1] = prev > 0 ? (candles[i].c - prev) / prev : 0;
  }
  const vol15 = stdDev(rets, rets.length - 15, rets.length);
  const vol60 = stdDev(rets, rets.length - 60, rets.length);
  const volRatio = vol60 > 1e-12 ? vol15 / vol60 : 1.0;

  let highVol = false;
  if (rets.length >= 180) {
    const samples = rets.length - 60;
    const histVols = new Array(samples);
    for (let k = 0; k < samples; k++) histVols[k] = stdDev(rets, k, k + 60);
    histVols.sort((a, b) => a - b);
    highVol = vol60 > histVols[Math.floor(samples * 0.75)];
  }

  const feats = is1m
    ? [ret1m, ret2m, ret3m, ret5m, ret15m, bbZ20, clv, rangePct, volRatio]
    : [ret1m, ret3m, ret15m, ret30m, bbZ20, clv, volRatio];
  const mu = is1m ? MU_1M : MU_5M;
  const sd = is1m ? SD_1M : SD_5M;
  const w = is1m ? W_1M : W_5M;
  let z = is1m ? B_1M : B_5M;

  for (let i = 0; i < feats.length; i++) {
    let norm = (feats[i] - mu[i]) / sd[i];
    if (norm > 4) norm = 4;
    if (norm < -4) norm = -4;
    z += w[i] * norm;
  }

  const temp = highVol ? TEMP_HIGH_VOL : TEMP_NORMAL;
  const pUp = 1 / (1 + Math.exp(-(z / temp)));
  const direction = pUp >= 0.5 ? "UP" : "DOWN";
  const winProbPct = Number((Math.max(pUp, 1 - pUp) * 100).toFixed(2));

  return {
    price: c0,
    direction,
    winProbPct,
    highVol,
    clv: Number(clv.toFixed(4)),
    volRatio: Number(volRatio.toFixed(4)),
    ret1m: Number(ret1m.toFixed(6)),
    z: Number(z.toFixed(4))
  };
}

async function sendNtfy(label, tier, pred, source, isTest) {
  const prefix = isTest ? "[TEST] " : "";
  let gradeTag = " [銅・通常]";
  if (pred.winProbPct >= 57.5) gradeTag = " [★金・大勝負]";
  else if (pred.winProbPct >= 56.5) gradeTag = " [◎銀・強気]";
  const tierTag = tier === "MTF_BOOST" ? gradeTag : `${gradeTag}`;
  const dirLabel = pred.direction === "UP" ? "UP (上がる)" : "DOWN (下がる)";
  const body = `${prefix}[${label}${tierTag}] ${dirLabel} ${pred.winProbPct}%\nPrice: $${pred.price.toLocaleString("en-US")} (${source})`;
  await fetch(`https://ntfy.sh/${encodeURIComponent(CONFIG.NTFY_TOPIC)}`, {
    method: "POST",
    headers: { Title: `BTC ${label} Alert`, Priority: "high" },
    body
  });
}

function renderHtml(data) {
  if (!data.ok) return `<html><body><h2>Error: ${escapeHtml(data.error)}</h2></body></html>`;
  const p1 = data.pred1m;
  const p5 = data.pred5m;
  const ver = escapeHtml(data.version || VERSION);
  const src = escapeHtml(data.source);
  const c1 = (p1.winProbPct >= CONFIG.THRESHOLD_PCT || data.mtfBoostHit) ? "#34d399" : "#fb7185";
  const is5mGold = p5.winProbPct >= 58.0 && data.pred1m.direction === p5.direction && data.pred1m.winProbPct >= 55.0;
  const c5 = is5mGold ? "#facc15" : "#fb7185";
  return `<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="20"><title>Sakiyomi BTC Monitor v${ver}</title></head><body style="background:#0b0f19;color:#f1f5f9;font-family:sans-serif;padding:20px;max-width:520px;margin:auto;"><h2>Sakiyomi BTC Worker v${ver} (${src})</h2><p>Price: $${p1.price.toLocaleString("en-US")} | AppAlive: ${data.appAlive} | QuietHours: ${data.quietHoursActive ? "ON(休止中)" : "OFF"}</p><div style="padding:16px;border-radius:14px;border:1px solid ${c1};margin-bottom:12px;"><div>1m Main ${data.mtfBoostHit ? "(MTF拡張ヒット)" : ""}</div><strong style="font-size:28px;color:${c1};">${p1.direction} ${p1.winProbPct}%</strong></div><div style="padding:16px;border-radius:14px;border:1px solid ${c5};"><div>5m Sub</div><strong style="font-size:24px;color:${c5};">${p5.direction} ${p5.winProbPct}%</strong></div><p style="margin-top:14px;"><a href="/logs.csv?days=7" style="color:#60a5fa;">直近7日間の実戦ログCSVをダウンロード</a></p></body></html>`;
}
