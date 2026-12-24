#!/usr/bin/env python3
"""
Sakiyomi v6 Engine (staging, single-file stdlib-only).

Implements Muse-reviewed v6 architecture:
- Frozen v3.2 L2 models (1m 9-feature / 5m 7-feature, 300-bar window, T=1.15/2.00)
- No fabricated p_tie / p_down: outputs p_up and confidence_pct=max(p_up,1-p_up)*100 only
- Evaluates & logs 3 streams every minute:
    1. notify_candidate       : Binance closed candles (App v4.19 compatible; BASELINE/GOLD latch)
    2. shadow_coinbase_closed : Coinbase closed candles (Kraken fallback)
    3. shadow_worker_compat   : Coinbase incl. in-progress bar (Worker v4.17.5 compatible; EXP 8 + shadow reasons)
- Append-only SQLite ledger (UPDATE/DELETE forbidden triggers, SHA-256 hash chain)
  Events: SIGNAL, SETTLEMENT, EVAL, STATUS
- Settlement: anchor=fired bar close, exit=+60s closed bar close (5m EXP: +300s), tie=LOSS
  +7s live reference attached read-only ONLY if 1s DB is readable, else null
- Full restart recovery of pending settlements & latch cooldowns from ledger
- Off-LAN path via ntfy message body JSON (signal/2, settlement/1, status/1)
  HTTP /v6/state and /v6/health are optional LAN/Tailscale helpers (bind 127.0.0.1 default)
- Staging default is dry-run (no real ntfy POST unless ENABLE_NTFY=true and not --dry-run)
- Zero secrets hardcoded; all config comes from environment variables.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import http.client
import http.server
import json
import math
import os
import signal
import socket
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

VERSION = "6.0.0-staging"
UNIFIED_WINDOW = 300
MIN_CANDLES = 65
TEMP_NORMAL = 1.15
TEMP_HIGH_VOL = 2.00

# Frozen 1m main model (9 features):
# [ret_1m, ret_2m, ret_3m, ret_5m, ret_15m, bb_z20, clv, range_pct, vol_ratio]
MU_1M: Tuple[float, ...] = (
    -7.28e-06, -1.453e-05, -2.18e-05, -3.634e-05, -0.00010884,
    -0.06283831, -0.00978746, 0.00062202, 0.9637807,
)
SD_1M: Tuple[float, ...] = (
    0.00064689, 0.00090668, 0.00110659, 0.00141581, 0.00248247,
    1.320083, 0.82562968, 0.00071012, 0.27315875,
)
W_1M: Tuple[float, ...] = (
    -0.073309, 0.011477, -0.029699, -0.016102, -0.046568,
    0.020571, 0.113569, 0.032316, 0.008457,
)
B_1M: float = -0.085426

# Frozen 5m sub model (7 features):
# [ret_1m, ret_3m, ret_15m, ret_30m, bb_z20, clv, vol_ratio]
MU_5M: Tuple[float, ...] = (
    -6.46e-06, -1.126e-05, -0.00010736, -0.0002148,
    -0.05088734, -0.02228603, 0.96416627,
)
SD_5M: Tuple[float, ...] = (
    0.00058562, 0.00105441, 0.00244444, 0.00348852,
    1.29261678, 0.82555761, 0.27380888,
)
W_5M: Tuple[float, ...] = (
    -0.076683, -0.044739, -0.018931, -0.026813,
    -0.020501, 0.077265, -0.030217,
)
B_5M: float = -0.063525

# Frozen thresholds
GOLD_1M_MIN_PCT = 57.5
GOLD_5M_MIN_PCT = 54.0
BASE_1M_MIN_PCT = 56.0
BASE_5M_MIN_PCT = 53.0
SUSTAINED_PREV_MIN_PCT = 55.0
EXH_CLV_LIMIT = 0.85
EXH_RET1M_LIMIT = 0.0022
EXP_C_RET1M_LIMIT = 0.0015
EXP_C2_VOL_RATIO_LIMIT = 1.15
EXP_5M_MIN_PCT = 58.0
EXP_5M_GOLD_1M_MIN_PCT = 55.0

STREAM_NOTIFY = "notify_candidate"
STREAM_CB_CLOSED = "shadow_coinbase_closed"
STREAM_WORKER_COMPAT = "shadow_worker_compat"
STREAM_SYSTEM = "system"

GENESIS_HASH = "0" * 64
JST = dt.timezone(dt.timedelta(hours=9))

# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Candle:
    open_time_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclasses.dataclass(frozen=True)
class ModelOutput:
    """Frozen model output: ONLY p_up and confidence_pct (no p_down, no p_tie)."""
    price: float
    p_up: float
    direction: str
    confidence_pct: float
    high_vol: bool
    logit: float
    clv: float
    ret_1m: float
    vol_ratio: float
    bar_open_ms: int


@dataclasses.dataclass
class EngineConfig:
    ledger_db_path: str = "/srv/data/projects/sakiyomi/v6/impl/data/signal_events.sqlite3"
    ntfy_server_url: str = "https://ntfy.sh"
    ntfy_topic: str = ""
    # Optional dual-send mirror base URL (e.g. https://ntfy.sh while the
    # primary is the self-hosted ntfy). No Authorization header is ever
    # sent to the secondary; empty disables dual-send.
    ntfy_secondary_url: str = ""
    ntfy_token: str = ""
    enable_ntfy: bool = False
    dry_run: bool = True
    http_bind: str = "127.0.0.1"
    http_port: int = 8765
    http_token: str = ""
    sec1_db_path: str = ""
    quiet_start_jst: int = 0
    quiet_end_jst: int = 7
    cooldown_sec: int = 180
    exp_5m_cooldown_sec: int = 360
    shadow_min_interval_sec: int = 300
    # Default 600s is safe for the ntfy.sh free daily quota (1min STATUS
    # exhausted it, 2026-12-24 429). With the self-hosted ntfy primary,
    # set STATUS_INTERVAL_SEC=60 (app freshness warnings assume 60s).
    status_interval_sec: int = 600
    drift_min_samples: int = 30
    drift_gap_pt: float = 5.0
    missing_gap_sec: int = 150
    settle_max_overdue_sec: int = 600
    fetch_timeout_sec: int = 8
    poll_offset_sec: int = 1
    binance_url: str = "https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=305"
    coinbase_url: str = "https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=60"
    kraken_url: str = "https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1"

    @classmethod
    def from_env(cls, dry_run_override: Optional[bool] = None) -> "EngineConfig":
        def env_bool(name: str, default: bool) -> bool:
            raw = os.environ.get(name)
            if raw is None or raw.strip() == "":
                return default
            return raw.strip().lower() in ("1", "true", "yes", "on")

        def env_int(name: str, default: int) -> int:
            raw = os.environ.get(name)
            if raw is None or raw.strip() == "":
                return default
            return int(raw.strip())

        def env_float(name: str, default: float) -> float:
            raw = os.environ.get(name)
            if raw is None or raw.strip() == "":
                return default
            return float(raw.strip())

        enable_ntfy = env_bool("ENABLE_NTFY", False)
        if dry_run_override is True:
            dry_run = True
        elif dry_run_override is False:
            dry_run = not enable_ntfy
        else:
            # Staging default: dry-run unless ENABLE_NTFY=true explicitly
            dry_run = env_bool("DRY_RUN", not enable_ntfy)

        return cls(
            ledger_db_path=os.environ.get(
                "LEDGER_DB_PATH",
                "/srv/data/projects/sakiyomi/v6/impl/data/signal_events.sqlite3",
            ).strip(),
            ntfy_server_url=os.environ.get("NTFY_SERVER_URL", "https://ntfy.sh").strip().rstrip("/"),
            ntfy_secondary_url=os.environ.get("NTFY_SECONDARY_URL", "").strip().rstrip("/"),
            ntfy_topic=os.environ.get("NTFY_TOPIC", "").strip(),
            ntfy_token=os.environ.get("NTFY_TOKEN", "").strip(),
            enable_ntfy=enable_ntfy,
            dry_run=dry_run,
            http_bind=os.environ.get("HTTP_BIND", "127.0.0.1").strip(),
            http_port=env_int("HTTP_PORT", 8765),
            http_token=os.environ.get("HTTP_TOKEN", "").strip(),
            sec1_db_path=os.environ.get("SEC1_DB_PATH", "").strip(),
            quiet_start_jst=env_int("QUIET_START_JST", 0),
            quiet_end_jst=env_int("QUIET_END_JST", 7),
            cooldown_sec=env_int("COOLDOWN_SEC", 180),
            exp_5m_cooldown_sec=env_int("EXP_5M_COOLDOWN_SEC", 360),
            shadow_min_interval_sec=env_int("SHADOW_MIN_INTERVAL_SEC", 300),
            status_interval_sec=env_int("STATUS_INTERVAL_SEC", 600),
            drift_min_samples=env_int("DRIFT_MIN_SAMPLES", 30),
            drift_gap_pt=env_float("DRIFT_GAP_PT", 5.0),
            missing_gap_sec=env_int("MISSING_GAP_SEC", 150),
            settle_max_overdue_sec=env_int("SETTLE_MAX_OVERDUE_SEC", 600),
            fetch_timeout_sec=env_int("FETCH_TIMEOUT_SEC", 8),
            poll_offset_sec=env_int("POLL_OFFSET_SEC", 1),
        )


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------

def epoch_ms_to_iso_utc(epoch_ms: int) -> str:
    d = dt.datetime.fromtimestamp(epoch_ms / 1000.0, tz=dt.timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def epoch_ms_to_jst_str(epoch_ms: int) -> str:
    d = dt.datetime.fromtimestamp(epoch_ms / 1000.0, tz=JST)
    return d.strftime("%Y-%m-%d %H:%M:%S")


def epoch_ms_to_jst_hms(epoch_ms: int) -> str:
    d = dt.datetime.fromtimestamp(epoch_ms / 1000.0, tz=JST)
    return d.strftime("%H:%M:%S")


def epoch_ms_to_jst_date(epoch_ms: int) -> str:
    d = dt.datetime.fromtimestamp(epoch_ms / 1000.0, tz=JST)
    return d.strftime("%Y-%m-%d")


def is_quiet_hours_jst(epoch_ms: int, start_hour: int = 0, end_hour: int = 7) -> bool:
    h = dt.datetime.fromtimestamp(epoch_ms / 1000.0, tz=JST).hour
    if start_hour < end_hour:
        return start_hour <= h < end_hour
    return h >= start_hour or h < end_hour


def log(msg: str) -> None:
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sys.stderr.write(f"[{ts}] {msg}\n")
    sys.stderr.flush()


def sd_notify(state: str) -> None:
    """Minimal systemd sd_notify over AF_UNIX without external libraries."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return
    if addr.startswith("@"):
        addr = "\0" + addr[1:]
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        try:
            sock.connect(addr)
            sock.sendall(state.encode("utf-8"))
        finally:
            sock.close()
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Frozen v3.2 model scoring (exact parity with ModelEngine.java & worker.js)
# ---------------------------------------------------------------------------

def _sample_stddev(arr: Sequence[float], start: int, end: int) -> float:
    length = end - start
    if length <= 1:
        return 0.0
    total = 0.0
    for i in range(start, end):
        total += arr[i]
    mean = total / length
    sq = 0.0
    for i in range(start, end):
        d = arr[i] - mean
        sq += d * d
    return math.sqrt(sq / (length - 1))


def analyze_candles(raw_candles: Sequence[Candle], is_1m: bool, round_pct_2: bool = False) -> ModelOutput:
    """
    Evaluate frozen 1m (9-feature) or 5m (7-feature) calibrated L2 model.
    Returns ModelOutput with p_up and confidence_pct=max(p_up,1-p_up)*100 ONLY.
    If round_pct_2=True, rounds confidence_pct to 2 decimals to match worker.js behavior.
    """
    if len(raw_candles) < MIN_CANDLES:
        raise ValueError(f"Insufficient candles: {len(raw_candles)} < {MIN_CANDLES}")

    start_idx = max(0, len(raw_candles) - UNIFIED_WINDOW)
    candles = raw_candles[start_idx:]
    n = len(candles)
    last = candles[n - 1]
    c0 = last.close
    c1 = candles[n - 2].close
    c2 = candles[n - 3].close
    c3 = candles[n - 4].close
    c5 = candles[n - 6].close
    c15 = candles[n - 16].close
    c30 = candles[n - 31].close

    ret_1m = (c0 - c1) / c1 if c1 > 0.0 else 0.0
    ret_2m = (c0 - c2) / c2 if c2 > 0.0 else 0.0
    ret_3m = (c0 - c3) / c3 if c3 > 0.0 else 0.0
    ret_5m = (c0 - c5) / c5 if c5 > 0.0 else 0.0
    ret_15m = (c0 - c15) / c15 if c15 > 0.0 else 0.0
    ret_30m = (c0 - c30) / c30 if c30 > 0.0 else 0.0

    # Population std over last 20 closes (matches Java & JS)
    sum20 = 0.0
    for i in range(n - 20, n):
        sum20 += candles[i].close
    mean20 = sum20 / 20.0
    var20 = 0.0
    for i in range(n - 20, n):
        d = candles[i].close - mean20
        var20 += d * d
    std20 = math.sqrt(var20 / 20.0)
    bb_z20 = (c0 - mean20) / std20 if std20 > 0.0 else 0.0

    rng = last.high - last.low
    clv = ((c0 - last.low) - (last.high - c0)) / rng if rng > 1e-9 else 0.0
    range_pct = rng / c0 if c0 > 0.0 else 0.0

    rets: List[float] = []
    for i in range(1, n):
        prev = candles[i - 1].close
        rets.append((candles[i].close - prev) / prev if prev > 0.0 else 0.0)

    rlen = len(rets)
    vol15 = _sample_stddev(rets, rlen - 15, rlen)
    vol60 = _sample_stddev(rets, rlen - 60, rlen)
    vol_ratio = vol15 / vol60 if vol60 > 1e-12 else 1.0

    high_vol = False
    if rlen >= 180:
        samples = rlen - 60
        hist_vols = [_sample_stddev(rets, k, k + 60) for k in range(samples)]
        hist_vols.sort()
        p75 = hist_vols[int(samples * 0.75)]
        high_vol = vol60 > p75

    if is_1m:
        feats = (ret_1m, ret_2m, ret_3m, ret_5m, ret_15m, bb_z20, clv, range_pct, vol_ratio)
        mu, sd, w, z = MU_1M, SD_1M, W_1M, B_1M
    else:
        feats = (ret_1m, ret_3m, ret_15m, ret_30m, bb_z20, clv, vol_ratio)
        mu, sd, w, z = MU_5M, SD_5M, W_5M, B_5M

    for fi, mi, si, wi in zip(feats, mu, sd, w):
        norm = (fi - mi) / si
        if norm > 4.0:
            norm = 4.0
        elif norm < -4.0:
            norm = -4.0
        z += wi * norm

    temp = TEMP_HIGH_VOL if high_vol else TEMP_NORMAL
    exponent = -(z / temp)
    if exponent > 700.0:
        p_up = 0.0
    elif exponent < -700.0:
        p_up = 1.0
    else:
        p_up = 1.0 / (1.0 + math.exp(exponent))

    direction = "UP" if p_up >= 0.5 else "DOWN"
    conf_pct = max(p_up, 1.0 - p_up) * 100.0
    if round_pct_2:
        conf_pct = round(conf_pct, 2)

    return ModelOutput(
        price=c0,
        p_up=p_up,
        direction=direction,
        confidence_pct=conf_pct,
        high_vol=high_vol,
        logit=z,
        clv=clv,
        ret_1m=ret_1m,
        vol_ratio=vol_ratio,
        bar_open_ms=last.open_time_ms,
    )


def evaluate_stream_model(candles: Sequence[Candle], round_pct_2: bool = False) -> Dict[str, Any]:
    """Compute p1, prev_p1, p5, sustained_2m, non_exhausted, agree, gold_hit, base_hit."""
    if len(candles) < MIN_CANDLES + 1:
        raise ValueError(f"Insufficient candles for prev1m eval: {len(candles)} < {MIN_CANDLES + 1}")
    p1 = analyze_candles(candles, is_1m=True, round_pct_2=round_pct_2)
    prev_p1 = analyze_candles(candles[:-1], is_1m=True, round_pct_2=round_pct_2)
    p5 = analyze_candles(candles, is_1m=False, round_pct_2=round_pct_2)

    dir_sign = 1 if p1.direction == "UP" else -1
    agree = p1.direction == p5.direction
    non_exhausted = (p1.clv * dir_sign <= EXH_CLV_LIMIT) and (abs(p1.ret_1m) <= EXH_RET1M_LIMIT)
    sustained_2m = (prev_p1.direction == p1.direction) and (prev_p1.confidence_pct >= SUSTAINED_PREV_MIN_PCT)

    gold_hit = (
        sustained_2m
        and agree
        and non_exhausted
        and p1.confidence_pct >= GOLD_1M_MIN_PCT
        and p5.confidence_pct >= GOLD_5M_MIN_PCT
    )
    base_hit = (
        agree
        and non_exhausted
        and p1.confidence_pct >= BASE_1M_MIN_PCT
        and p5.confidence_pct >= BASE_5M_MIN_PCT
    )

    return {
        "p1": p1,
        "prev_p1": prev_p1,
        "p5": p5,
        "agree": agree,
        "non_exhausted": non_exhausted,
        "sustained_2m": sustained_2m,
        "gold_hit": gold_hit,
        "base_hit": base_hit,
    }


def evaluate_worker_exp_rules(res: Dict[str, Any]) -> Tuple[List[str], List[str], Optional[str]]:
    """
    Exact parity with Worker v4.17.5 recordExperimentalShadow() & shadow reason logging.
    Returns:
        exp_1m_rules: matched 1m EXP rule tags (combined with '+')
        exp_5m_rules: matched 5m EXP rule tags ('EXP_C5', 'EXP_5M_GOLD')
        shadow_reason: shadow skip reason if not gold_hit and p1 >= 56.0, else None
    """
    p1: ModelOutput = res["p1"]
    p5: ModelOutput = res["p5"]
    agree: bool = res["agree"]
    non_exhausted: bool = res["non_exhausted"]
    sustained_2m: bool = res["sustained_2m"]
    gold_hit: bool = res["gold_hit"]

    exp_1m: List[str] = []
    exp_5m: List[str] = []

    if agree and non_exhausted:
        if p1.confidence_pct >= GOLD_1M_MIN_PCT and p5.confidence_pct >= GOLD_5M_MIN_PCT:
            exp_1m.append("EXP_GOLD")
        if (not p1.high_vol) and p1.confidence_pct >= 57.0 and p5.confidence_pct >= GOLD_5M_MIN_PCT:
            exp_1m.append("EXP_LOWVOL57")
        if sustained_2m and p1.confidence_pct >= 56.5 and p5.confidence_pct >= 53.5:
            exp_1m.append("EXP_SUSTAINED")
        if (
            sustained_2m
            and p1.confidence_pct >= 58.0
            and p5.confidence_pct >= GOLD_5M_MIN_PCT
            and abs(p1.ret_1m) <= EXP_C_RET1M_LIMIT
        ):
            exp_1m.append("EXP_C4")
        if (
            sustained_2m
            and p1.confidence_pct >= 58.5
            and p5.confidence_pct >= GOLD_5M_MIN_PCT
            and abs(p1.ret_1m) <= EXP_C_RET1M_LIMIT
        ):
            exp_1m.append("EXP_C1")
        if (
            sustained_2m
            and p1.confidence_pct >= 58.5
            and p5.confidence_pct >= GOLD_5M_MIN_PCT
            and p1.vol_ratio <= EXP_C2_VOL_RATIO_LIMIT
        ):
            exp_1m.append("EXP_C2")

        # 5m EXP rules (360s independent cooldown per rule+direction)
        if (
            p5.confidence_pct >= EXP_5M_MIN_PCT
            and p1.confidence_pct >= GOLD_1M_MIN_PCT
            and abs(p1.ret_1m) <= EXP_C_RET1M_LIMIT
        ):
            exp_5m.append("EXP_C5")
        if p5.confidence_pct >= EXP_5M_MIN_PCT and p1.confidence_pct >= EXP_5M_GOLD_1M_MIN_PCT:
            exp_5m.append("EXP_5M_GOLD")

    shadow_reason: Optional[str] = None
    if (not gold_hit) and p1.confidence_pct >= BASE_1M_MIN_PCT:
        mtf_ok = agree and (p5.confidence_pct >= GOLD_5M_MIN_PCT)
        if not mtf_ok:
            shadow_reason = "no_mtf_agree"
        elif not non_exhausted:
            shadow_reason = "exhausted"
        elif p1.confidence_pct >= GOLD_1M_MIN_PCT and not sustained_2m:
            shadow_reason = "not_sustained"
        else:
            shadow_reason = "below_gold"

    return exp_1m, exp_5m, shadow_reason


def is_win_strict(direction: str, anchor_price: float, exit_price: float) -> bool:
    """Tie = LOSS (strict inequality, parity with Worker v4.17.1 W-01 & App v4.17.1 A-01)."""
    if direction == "UP":
        return exit_price > anchor_price
    return exit_price < anchor_price


# ---------------------------------------------------------------------------
# Multi-Tier Latch & Cooldown Manager (App v4.19 MultiTierLatch parity)
# ---------------------------------------------------------------------------

@dataclasses.dataclass
class LatchSlot:
    tier_label: str
    latch_group_id: str
    priority: str
    active: bool = False
    event_id: str = ""
    direction: str = "UP"
    anchor_price: float = 0.0
    confidence_pct: float = 0.0
    p_up: float = 0.5
    p5_pct: float = 50.0
    p5_dir: str = "UP"
    bar_open_ms: int = 0
    fired_at_ms: int = 0
    target_open_ms: int = 0
    expires_at_ms: int = 0
    last_settled_ms: int = 0

    def is_cooldown_passed(self, now_ms: int, cooldown_ms: int) -> bool:
        if self.last_settled_ms <= 0 or now_ms < self.last_settled_ms:
            return True
        return (now_ms - self.last_settled_ms) >= cooldown_ms


class MultiTierLatch:
    """
    Separates GOLD_SUSTAINED and BASELINE latches:
    - GOLD has its own latch & cooldown; BASELINE active/cooldown never starves GOLD.
    - BASELINE yields while GOLD is active or inside GOLD cooldown so GOLD never
      produces a downgraded echo fire on trailing bars.
    """

    def __init__(self, cooldown_sec: int = 180) -> None:
        self.cooldown_ms = cooldown_sec * 1000
        self.gold = LatchSlot(
            tier_label="GOLD_SUSTAINED",
            latch_group_id="1m_GOLD",
            priority="HIGH",
        )
        self.base = LatchSlot(
            tier_label="BASELINE",
            latch_group_id="1m_BASE",
            priority="NORMAL",
        )

    def is_gold_ready(self, now_ms: int) -> bool:
        return (not self.gold.active) and self.gold.is_cooldown_passed(now_ms, self.cooldown_ms)

    def is_base_ready(self, now_ms: int) -> bool:
        return (
            (not self.base.active)
            and self.base.is_cooldown_passed(now_ms, self.cooldown_ms)
            and (not self.gold.active)
            and self.gold.is_cooldown_passed(now_ms, self.cooldown_ms)
        )

    def decide(
        self,
        now_ms: int,
        gold_hit: bool,
        base_hit: bool,
        p1: ModelOutput,
    ) -> Tuple[Optional[LatchSlot], Optional[str]]:
        """
        Decide whether to fire GOLD or BASELINE. Note: quiet hours do NOT suppress
        latch evaluation or recording; quiet hours only suppress ntfy sending.
        Returns (slot_to_fire, skip_reason).
        """
        gold_ready = self.is_gold_ready(now_ms)
        base_ready = self.is_base_ready(now_ms)
        if gold_hit and gold_ready:
            return self.gold, None
        if base_hit and base_ready:
            return self.base, None
        if (gold_hit and not gold_ready) or (base_hit and not base_ready):
            return None, "cooldown"
        return None, None

    def mark_active(
        self,
        slot: LatchSlot,
        event_id: str,
        p1: ModelOutput,
        p5: ModelOutput,
        now_ms: int,
        target_open_ms: int,
        expires_at_ms: int,
    ) -> None:
        slot.active = True
        slot.event_id = event_id
        slot.direction = p1.direction
        slot.anchor_price = p1.price
        slot.confidence_pct = p1.confidence_pct
        slot.p_up = p1.p_up
        slot.p5_pct = p5.confidence_pct
        slot.p5_dir = p5.direction
        slot.bar_open_ms = p1.bar_open_ms
        slot.fired_at_ms = now_ms
        slot.target_open_ms = target_open_ms
        slot.expires_at_ms = expires_at_ms

    def mark_settled(self, event_id: str, settled_ms: int) -> None:
        for slot in (self.gold, self.base):
            if slot.active and slot.event_id == event_id:
                slot.active = False
                slot.event_id = ""
                if settled_ms > slot.last_settled_ms:
                    slot.last_settled_ms = settled_ms

    def expire_stale(self, now_ms: int, max_overdue_ms: int = 30_000) -> None:
        for slot in (self.gold, self.base):
            if slot.active and now_ms > slot.expires_at_ms + max_overdue_ms:
                slot.active = False
                slot.event_id = ""

    def active_slots(self, now_ms: int) -> List[LatchSlot]:
        out: List[LatchSlot] = []
        for slot in (self.gold, self.base):
            if slot.active and now_ms <= slot.expires_at_ms + 30_000:
                out.append(slot)
        return out


# ---------------------------------------------------------------------------
# Append-only SQLite ledger with hash chain
# ---------------------------------------------------------------------------

def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def compute_event_hash(
    prev_hash: str,
    event_id: str,
    event_type: str,
    stream: str,
    parent_event_id: Optional[str],
    ts_utc: str,
    epoch_ms: int,
    tier_label: Optional[str],
    direction: Optional[str],
    horizon_label: Optional[str],
    won: Optional[int],
    payload_json: str,
) -> str:
    body = {
        "prev_hash": prev_hash,
        "event_id": event_id,
        "event_type": event_type,
        "stream": stream,
        "parent_event_id": parent_event_id,
        "ts_utc": ts_utc,
        "epoch_ms": epoch_ms,
        "tier_label": tier_label,
        "direction": direction,
        "horizon_label": horizon_label,
        "won": won,
        "payload_json": payload_json,
    }
    return hashlib.sha256(_canonical_json(body).encode("utf-8")).hexdigest()


class SignalLedger:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            self.conn.execute("PRAGMA journal_mode=WAL;")
            self.conn.execute("PRAGMA synchronous=FULL;")
            self.conn.execute("PRAGMA busy_timeout=5000;")
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    event_type TEXT NOT NULL CHECK(event_type IN ('SIGNAL','SETTLEMENT','EVAL','STATUS')),
                    stream TEXT NOT NULL,
                    parent_event_id TEXT,
                    ts_utc TEXT NOT NULL,
                    epoch_ms INTEGER NOT NULL,
                    tier_label TEXT,
                    direction TEXT,
                    horizon_label TEXT,
                    won INTEGER CHECK(won IS NULL OR won IN (0, 1)),
                    payload_json TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    hash TEXT NOT NULL
                );
                """
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_type_stream ON events(event_type, stream, epoch_ms);"
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_parent ON events(parent_event_id);"
            )
            self.conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS trg_events_no_update
                BEFORE UPDATE ON events
                BEGIN
                    SELECT RAISE(ABORT, 'signal_events is append-only: UPDATE forbidden');
                END;
                """
            )
            self.conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS trg_events_no_delete
                BEFORE DELETE ON events
                BEGIN
                    SELECT RAISE(ABORT, 'signal_events is append-only: DELETE forbidden');
                END;
                """
            )
            self.conn.execute(
                """
                CREATE VIEW IF NOT EXISTS v_signal_outcomes AS
                SELECT
                    s.seq AS signal_seq,
                    s.event_id AS event_id,
                    s.stream AS stream,
                    s.ts_utc AS signal_ts_utc,
                    s.epoch_ms AS signal_epoch_ms,
                    s.tier_label AS tier_label,
                    s.direction AS direction,
                    s.horizon_label AS horizon_label,
                    s.payload_json AS signal_payload_json,
                    t.event_id AS settlement_event_id,
                    t.ts_utc AS settled_ts_utc,
                    t.epoch_ms AS settled_epoch_ms,
                    t.won AS won,
                    t.payload_json AS settlement_payload_json
                FROM events s
                LEFT JOIN events t
                    ON t.event_type = 'SETTLEMENT'
                    AND t.parent_event_id = s.event_id
                WHERE s.event_type = 'SIGNAL';
                """
            )
            self.conn.commit()

    def append(
        self,
        event_id: str,
        event_type: str,
        stream: str,
        epoch_ms: int,
        payload: Dict[str, Any],
        parent_event_id: Optional[str] = None,
        tier_label: Optional[str] = None,
        direction: Optional[str] = None,
        horizon_label: Optional[str] = None,
        won: Optional[bool] = None,
    ) -> str:
        ts_utc = epoch_ms_to_iso_utc(epoch_ms)
        payload_json = _canonical_json(payload)
        won_int = None if won is None else (1 if won else 0)
        with self._lock:
            row = self.conn.execute("SELECT hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
            prev_hash = row["hash"] if row else GENESIS_HASH
            ev_hash = compute_event_hash(
                prev_hash=prev_hash,
                event_id=event_id,
                event_type=event_type,
                stream=stream,
                parent_event_id=parent_event_id,
                ts_utc=ts_utc,
                epoch_ms=epoch_ms,
                tier_label=tier_label,
                direction=direction,
                horizon_label=horizon_label,
                won=won_int,
                payload_json=payload_json,
            )
            self.conn.execute(
                """
                INSERT INTO events (
                    event_id, event_type, stream, parent_event_id,
                    ts_utc, epoch_ms, tier_label, direction, horizon_label,
                    won, payload_json, prev_hash, hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id, event_type, stream, parent_event_id,
                    ts_utc, epoch_ms, tier_label, direction, horizon_label,
                    won_int, payload_json, prev_hash, ev_hash,
                ),
            )
            self.conn.commit()
            return ev_hash

    def verify_chain(self) -> Tuple[bool, int, List[str]]:
        errors: List[str] = []
        expected_prev = GENESIS_HASH
        count = 0
        with self._lock:
            rows = self.conn.execute("SELECT * FROM events ORDER BY seq ASC").fetchall()
        for r in rows:
            count += 1
            if r["prev_hash"] != expected_prev:
                errors.append(
                    f"seq={r['seq']} event_id={r['event_id']}: prev_hash mismatch "
                    f"(got {r['prev_hash'][:12]}, expected {expected_prev[:12]})"
                )
            recomputed = compute_event_hash(
                prev_hash=r["prev_hash"],
                event_id=r["event_id"],
                event_type=r["event_type"],
                stream=r["stream"],
                parent_event_id=r["parent_event_id"],
                ts_utc=r["ts_utc"],
                epoch_ms=r["epoch_ms"],
                tier_label=r["tier_label"],
                direction=r["direction"],
                horizon_label=r["horizon_label"],
                won=r["won"],
                payload_json=r["payload_json"],
            )
            if r["hash"] != recomputed:
                errors.append(
                    f"seq={r['seq']} event_id={r['event_id']}: hash mismatch "
                    f"(got {r['hash'][:12]}, expected {recomputed[:12]})"
                )
            expected_prev = r["hash"]
        return len(errors) == 0, count, errors

    def has_event(self, event_id: str) -> bool:
        with self._lock:
            row = self.conn.execute(
                "SELECT 1 FROM events WHERE event_id = ? LIMIT 1",
                (event_id,),
            ).fetchone()
        return row is not None

    def get_pending_signals(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT event_id, stream, signal_epoch_ms AS epoch_ms, tier_label, direction, horizon_label, signal_payload_json
                FROM v_signal_outcomes
                WHERE settlement_event_id IS NULL
                ORDER BY signal_seq ASC
                """
            ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            payload = json.loads(r["signal_payload_json"])
            out.append(
                {
                    "event_id": r["event_id"],
                    "stream": r["stream"],
                    "epoch_ms": r["epoch_ms"],
                    "tier_label": r["tier_label"],
                    "direction": r["direction"],
                    "horizon_label": r["horizon_label"],
                    "payload": payload,
                }
            )
        return out

    def get_last_settled_ms_by_tier(self, stream: str, tier_label: str) -> int:
        with self._lock:
            row = self.conn.execute(
                """
                SELECT MAX(settled_epoch_ms) AS last_ms
                FROM v_signal_outcomes
                WHERE stream = ? AND tier_label = ? AND settled_epoch_ms IS NOT NULL
                """,
                (stream, tier_label),
            ).fetchone()
        return int(row["last_ms"]) if row and row["last_ms"] is not None else 0

    def get_last_signal_ms(
        self,
        stream: str,
        direction: str,
        horizon_label: Optional[str] = None,
        rule_tag: Optional[str] = None,
    ) -> int:
        with self._lock:
            if horizon_label:
                rows = self.conn.execute(
                    """
                    SELECT epoch_ms, tier_label FROM events
                    WHERE event_type='SIGNAL' AND stream=? AND direction=? AND horizon_label=?
                    ORDER BY epoch_ms DESC LIMIT 200
                    """,
                    (stream, direction, horizon_label),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    """
                    SELECT epoch_ms, tier_label FROM events
                    WHERE event_type='SIGNAL' AND stream=? AND direction=?
                    ORDER BY epoch_ms DESC LIMIT 200
                    """,
                    (stream, direction),
                ).fetchall()
        for r in rows:
            tier = r["tier_label"] or ""
            if rule_tag:
                if rule_tag in tier.split("+"):
                    return int(r["epoch_ms"])
            else:
                return int(r["epoch_ms"])
        return 0

    def get_last_shadow_reason_ms(self, stream: str, reason: str, direction: str) -> int:
        with self._lock:
            row = self.conn.execute(
                """
                SELECT MAX(epoch_ms) AS last_ms FROM events
                WHERE event_type='SIGNAL' AND stream=? AND tier_label=? AND direction=?
                """,
                (stream, f"SHADOW_{reason}", direction),
            ).fetchone()
        return int(row["last_ms"]) if row and row["last_ms"] is not None else 0

    def get_last_eval_bar_open_ms(self) -> int:
        with self._lock:
            row = self.conn.execute(
                """
                SELECT payload_json FROM events
                WHERE event_type='EVAL'
                ORDER BY seq DESC LIMIT 1
                """
            ).fetchone()
        if not row:
            return 0
        payload = json.loads(row["payload_json"])
        return int(payload.get("cycle_bar_open_ms", 0) or 0)

    def get_recent_settlements(
        self,
        stream: str = STREAM_NOTIFY,
        limit: int = 5,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT event_id, tier_label, direction, horizon_label,
                       settled_epoch_ms, won, settlement_payload_json
                FROM v_signal_outcomes
                WHERE stream = ?
                  AND tier_label IN ('GOLD_SUSTAINED', 'BASELINE')
                  AND settlement_event_id IS NOT NULL
                ORDER BY settled_epoch_ms DESC
                LIMIT ?
                """,
                (stream, limit),
            ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            sp = json.loads(r["settlement_payload_json"])
            out.append(
                {
                    "event_id": r["event_id"],
                    "settled_at_jst": sp.get("settled_at_jst") or epoch_ms_to_jst_hms(r["settled_epoch_ms"]),
                    "tier_label": r["tier_label"],
                    "direction": r["direction"],
                    "horizon_label": r["horizon_label"],
                    "anchor_price": sp.get("anchor_price"),
                    "exit_price": sp.get("exit_price"),
                    "won": bool(r["won"]),
                    "anchor_7s": sp.get("anchor_7s"),
                    "exit_7s": sp.get("exit_7s"),
                    "won_7s": sp.get("won_7s"),
                }
            )
        return out

    def get_today_stats(self, now_ms: int, stream: str = STREAM_NOTIFY) -> Dict[str, Any]:
        today_jst = epoch_ms_to_jst_date(now_ms)
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT settled_epoch_ms, won
                FROM v_signal_outcomes
                WHERE stream = ?
                  AND tier_label IN ('GOLD_SUSTAINED', 'BASELINE')
                  AND settlement_event_id IS NOT NULL
                ORDER BY settled_epoch_ms DESC
                LIMIT 500
                """,
                (stream,),
            ).fetchall()
        wins = 0
        losses = 0
        for r in rows:
            if epoch_ms_to_jst_date(int(r["settled_epoch_ms"])) != today_jst:
                continue
            if r["won"] == 1:
                wins += 1
            else:
                losses += 1
        total = wins + losses
        wr = round((wins * 100.0 / total), 1) if total > 0 else 0.0
        return {"wins": wins, "losses": losses, "win_rate_pct": wr, "date_jst": today_jst}

    def check_drift(
        self,
        stream: str = STREAM_NOTIFY,
        min_samples: int = 30,
        gap_threshold_pt: float = 5.0,
        window: int = 100,
    ) -> Dict[str, Any]:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT won, signal_payload_json
                FROM v_signal_outcomes
                WHERE stream = ?
                  AND tier_label IN ('GOLD_SUSTAINED', 'BASELINE')
                  AND settlement_event_id IS NOT NULL
                ORDER BY settled_epoch_ms DESC
                LIMIT ?
                """,
                (stream, window),
            ).fetchall()
        n = len(rows)
        if n < min_samples:
            return {
                "alert": False,
                "n": n,
                "min_samples": min_samples,
                "actual_wr_pct": None,
                "expected_wr_pct": None,
                "gap_pt": None,
            }
        wins = 0
        exp_sum = 0.0
        for r in rows:
            wins += int(r["won"])
            sp = json.loads(r["signal_payload_json"])
            exp_sum += float(sp.get("confidence_pct", 50.0))
        actual_wr = (wins * 100.0) / n
        expected_wr = exp_sum / n
        gap_pt = actual_wr - expected_wr
        return {
            "alert": abs(gap_pt) > gap_threshold_pt,
            "n": n,
            "min_samples": min_samples,
            "actual_wr_pct": round(actual_wr, 2),
            "expected_wr_pct": round(expected_wr, 2),
            "gap_pt": round(gap_pt, 2),
        }


# ---------------------------------------------------------------------------
# Optional read-only 1-second reference reader (+7s live-execution reference)
# ---------------------------------------------------------------------------

def read_sec1_price_readonly(sec1_db_path: str, target_epoch_sec: int) -> Optional[float]:
    """
    Read-only lookup of a 1-second BTC close/price near target_epoch_sec.
    Returns None if path is unset, unreadable, or schema is unsupported.
    NEVER writes to any database.
    """
    if not sec1_db_path or not os.path.exists(sec1_db_path):
        return None
    uri = f"file:{urllib.parse.quote(os.path.abspath(sec1_db_path))}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        try:
            tables = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            ]
            for tbl in tables:
                cols = {
                    r[1].lower(): r[1]
                    for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()
                }
                ts_col = None
                for cand in ("ts_sec", "epoch_sec", "ts", "timestamp", "ts_ms", "epoch_ms"):
                    if cand in cols:
                        ts_col = cols[cand]
                        break
                px_col = None
                for cand in ("close", "price", "last", "mid"):
                    if cand in cols:
                        px_col = cols[cand]
                        break
                if not ts_col or not px_col:
                    continue
                is_ms = "ms" in ts_col.lower()
                t_val = target_epoch_sec * 1000 if is_ms else target_epoch_sec
                tol = 2000 if is_ms else 2
                row = conn.execute(
                    f'SELECT "{px_col}" FROM "{tbl}" '
                    f'WHERE "{ts_col}" BETWEEN ? AND ? '
                    f'ORDER BY ABS("{ts_col}" - ?) ASC LIMIT 1',
                    (t_val - tol, t_val + tol, t_val),
                ).fetchone()
                if row and row[0] is not None:
                    val = float(row[0])
                    if math.isfinite(val) and val > 0:
                        return val
        finally:
            conn.close()
    except Exception:
        return None
    return None


# ---------------------------------------------------------------------------
# Exchange candle fetchers (stdlib urllib)
# ---------------------------------------------------------------------------

def _http_get_json(url: str, timeout: int = 8) -> Any:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"sakiyomi-v6-engine/{VERSION}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
    return json.loads(raw)


def fetch_binance_candles(url: str, timeout: int = 8) -> List[Candle]:
    data = _http_get_json(url, timeout=timeout)
    if not isinstance(data, list):
        raise ValueError("Binance klines response is not a list")
    candles: List[Candle] = []
    for row in data:
        candles.append(
            Candle(
                open_time_ms=int(row[0]),
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=float(row[5]),
            )
        )
    candles.sort(key=lambda c: c.open_time_ms)
    return candles


def fetch_coinbase_candles(
    coinbase_url: str,
    kraken_url: str,
    timeout: int = 8,
) -> Tuple[List[Candle], str]:
    try:
        arr = _http_get_json(coinbase_url, timeout=timeout)
        if isinstance(arr, list) and len(arr) >= MIN_CANDLES:
            # Coinbase returns [time_sec, low, high, open, close, volume] newest first
            candles = [
                Candle(
                    open_time_ms=int(c[0]) * 1000,
                    low=float(c[1]),
                    high=float(c[2]),
                    open=float(c[3]),
                    close=float(c[4]),
                    volume=float(c[5]),
                )
                for c in arr
            ]
            candles.sort(key=lambda c: c.open_time_ms)
            return candles, "Coinbase"
    except Exception as exc:
        log(f"Coinbase fetch failed, falling back to Kraken: {exc}")

    kr = _http_get_json(kraken_url, timeout=timeout)
    result = kr.get("result") if isinstance(kr, dict) else None
    if not isinstance(result, dict):
        raise ValueError("Kraken response missing result")
    pair_key = next((k for k in result.keys() if k != "last"), None)
    if not pair_key:
        raise ValueError("Kraken pair missing")
    raw = result[pair_key]
    candles = [
        Candle(
            open_time_ms=int(c[0]) * 1000,
            open=float(c[1]),
            high=float(c[2]),
            low=float(c[3]),
            close=float(c[4]),
            volume=float(c[6]),
        )
        for c in raw
    ]
    candles.sort(key=lambda c: c.open_time_ms)
    if len(candles) < MIN_CANDLES:
        raise ValueError(f"Kraken insufficient candles: {len(candles)}")
    return candles, "Kraken"


def filter_closed_candles(candles: Sequence[Candle], now_ms: int) -> List[Candle]:
    return [c for c in candles if c.open_time_ms + 60_000 <= now_ms]


# ---------------------------------------------------------------------------
# ntfy notifier (dry-run by default in staging)
# ---------------------------------------------------------------------------

def _ascii_header(value: str) -> str:
    """HTTP headers are latin-1 only; fold Japanese titles to ASCII.

    Body JSON (UTF-8) is unchanged, so app display/judgement is unaffected.
    2026-12-24: settlement/signal titles with Japanese brackets failed with
    a latin-1 codec error, so no signal notification was ever sent.
    """
    text = (value.replace("【1分版】", "[1m] ")
            .replace("【5分版】", "[5m] ")
            .replace("【", "[").replace("】", "]"))
    return text.encode("ascii", "replace").decode("ascii")


class NtfyNotifier:
    """Primary ntfy sender with optional dual-send mirror.

    - Primary: cfg.ntfy_server_url (self-hosted http://127.0.0.1:2586 or
      https://ntfy.sh); Authorization sent only here, only if token set.
    - Secondary: cfg.ntfy_secondary_url (env NTFY_SECONDARY_URL, optional).
      Never receives the Authorization header. Single attempt with a short
      timeout, synchronous best-effort: it must not stall the evaluation
      loop, and its failure never masks the primary result. The secondary
      is attempted even when the primary fails; both failures are logged.
    - Return value: (primary_ok, reason); when dual-send is on the reason
      gains ";secondary=<http_NNN|error:...>".
    """

    SECONDARY_TIMEOUT_SEC = 3

    def __init__(self, cfg: EngineConfig) -> None:
        self.cfg = cfg
        # Persistent connections keyed by (scheme, host, port) so primary
        # and secondary destinations never share a connection.
        self._conns: Dict[Tuple[str, str, int], http.client.HTTPConnection] = {}
        self._lock = threading.Lock()

    def _post(
        self,
        base_url: str,
        path: str,
        body: bytes,
        headers: Dict[str, str],
        timeout_sec: int,
        attempts: int,
    ) -> int:
        parsed = urllib.parse.urlparse(base_url)
        scheme = (parsed.scheme or "https").lower()
        host = parsed.hostname or "ntfy.sh"
        port = parsed.port or (443 if scheme == "https" else 80)
        full_path = parsed.path.rstrip("/") + path
        key = (scheme, host, port)
        with self._lock:
            for attempt in range(max(1, attempts)):
                try:
                    conn = self._conns.get(key)
                    if conn is None:
                        conn_cls = (
                            http.client.HTTPSConnection
                            if scheme == "https"
                            else http.client.HTTPConnection
                        )
                        conn = conn_cls(host, port, timeout=timeout_sec)
                        self._conns[key] = conn
                    else:
                        conn.timeout = timeout_sec
                        if conn.sock is not None:
                            conn.sock.settimeout(timeout_sec)
                    conn.request("POST", full_path, body=body, headers=headers)
                    resp = conn.getresponse()
                    resp.read()
                    return resp.status
                except Exception:
                    try:
                        stale = self._conns.pop(key, None)
                        if stale is not None:
                            stale.close()
                    except Exception:
                        pass
                    if attempt >= max(1, attempts) - 1:
                        raise
            return 0

    def _send_one(
        self,
        base_url: str,
        path: str,
        body: bytes,
        base_headers: Dict[str, str],
        auth_token: str,
        timeout_sec: int,
        attempts: int,
        label: str,
        event_type: str,
    ) -> Tuple[bool, str]:
        headers = dict(base_headers)
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        prefix = "ntfy " if label == "primary" else f"ntfy {label} "
        try:
            status = self._post(base_url, path, body, headers, timeout_sec, attempts)
        except Exception as exc:
            log(f"{prefix}send failed: {exc}")
            return False, f"error:{exc}"
        if not (200 <= status < 300):
            log(f"{prefix}send rejected: http_{status} event={event_type}")
        return (200 <= status < 300), f"http_{status}"

    def can_send(self) -> bool:
        return bool(self.cfg.enable_ntfy and (not self.cfg.dry_run) and self.cfg.ntfy_topic)

    def send_json_event(
        self,
        title: str,
        payload: Dict[str, Any],
        ntfy_priority: str = "default",
        tags: Optional[str] = None,
    ) -> Tuple[bool, str]:
        if self.cfg.dry_run or not self.cfg.enable_ntfy:
            return False, "dry_run"
        if not self.cfg.ntfy_topic:
            return False, "no_topic"
        path = "/" + urllib.parse.quote(self.cfg.ntfy_topic, safe="")
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        base_headers = {
            "Title": _ascii_header(title),
            "Priority": ntfy_priority,
            "Content-Type": "application/json; charset=utf-8",
            "X-Event-Type": str(payload.get("event_type", "")),
        }
        if tags:
            base_headers["Tags"] = tags
        event_type = str(payload.get("event_type", ""))
        primary_ok, primary_reason = self._send_one(
            self.cfg.ntfy_server_url,
            path,
            body,
            base_headers,
            auth_token=self.cfg.ntfy_token,
            timeout_sec=self.cfg.fetch_timeout_sec,
            attempts=2,
            label="primary",
            event_type=event_type,
        )
        if not self.cfg.ntfy_secondary_url:
            return primary_ok, primary_reason
        # Attempted even if the primary failed; result only annotates the
        # reason, the bool stays the primary outcome.
        _secondary_ok, secondary_reason = self._send_one(
            self.cfg.ntfy_secondary_url,
            path,
            body,
            base_headers,
            auth_token="",
            timeout_sec=min(self.cfg.fetch_timeout_sec, self.SECONDARY_TIMEOUT_SEC),
            attempts=1,
            label="secondary",
            event_type=event_type,
        )
        return primary_ok, f"{primary_reason};secondary={secondary_reason}"


# ---------------------------------------------------------------------------
# Engine core
# ---------------------------------------------------------------------------

class SakiyomiEngine:
    def __init__(
        self,
        cfg: EngineConfig,
        binance_fetcher: Optional[Callable[[], List[Candle]]] = None,
        coinbase_fetcher: Optional[Callable[[], Tuple[List[Candle], str]]] = None,
        sec1_reader: Optional[Callable[[int], Optional[float]]] = None,
    ) -> None:
        self.cfg = cfg
        self.ledger = SignalLedger(cfg.ledger_db_path)
        self.latch = MultiTierLatch(cooldown_sec=cfg.cooldown_sec)
        self.notifier = NtfyNotifier(cfg)
        self._binance_fetcher = binance_fetcher or (
            lambda: fetch_binance_candles(cfg.binance_url, cfg.fetch_timeout_sec)
        )
        self._coinbase_fetcher = coinbase_fetcher or (
            lambda: fetch_coinbase_candles(cfg.coinbase_url, cfg.kraken_url, cfg.fetch_timeout_sec)
        )
        self._sec1_reader = sec1_reader or (
            lambda ts_sec: read_sec1_price_readonly(cfg.sec1_db_path, ts_sec)
        )

        self._state_lock = threading.Lock()
        self.last_status_sent_ms = 0
        self.last_eval_bar_open_ms = 0
        self.missing_bars_total = 0
        self.consecutive_fetch_errors = 0
        self.last_error = ""
        self.latest_state: Dict[str, Any] = {
            "schema": "state/1",
            "version": VERSION,
            "status": "STARTING",
            "dry_run": cfg.dry_run,
            "enable_ntfy": cfg.enable_ntfy,
        }

        self.recover_from_ledger()

    def close(self) -> None:
        self.ledger.close()

    def recover_from_ledger(self, now_ms: Optional[int] = None) -> Dict[str, int]:
        """Restore cooldown timestamps, active latches, and last eval bar from SQLite ledger."""
        if now_ms is None:
            now_ms = int(time.time() * 1000)

        self.latch.gold.last_settled_ms = self.ledger.get_last_settled_ms_by_tier(
            STREAM_NOTIFY, "GOLD_SUSTAINED"
        )
        self.latch.base.last_settled_ms = self.ledger.get_last_settled_ms_by_tier(
            STREAM_NOTIFY, "BASELINE"
        )
        self.last_eval_bar_open_ms = self.ledger.get_last_eval_bar_open_ms()

        pending = self.ledger.get_pending_signals()
        restored_active = 0
        for item in pending:
            if item["stream"] != STREAM_NOTIFY:
                continue
            p = item["payload"]
            tier = item["tier_label"]
            expires_ms = int(p.get("expires_at_ms", item["epoch_ms"] + 60_000))
            if now_ms > expires_ms + 30_000:
                continue
            slot = self.latch.gold if tier == "GOLD_SUSTAINED" else (
                self.latch.base if tier == "BASELINE" else None
            )
            if slot is None:
                continue
            slot.active = True
            slot.event_id = item["event_id"]
            slot.direction = item["direction"]
            slot.anchor_price = float(p.get("anchor_price", 0.0))
            slot.confidence_pct = float(p.get("confidence_pct", 50.0))
            slot.p_up = float(p.get("p_up", 0.5))
            slot.bar_open_ms = int(p.get("anchor_bar_open_ms", 0))
            slot.fired_at_ms = int(item["epoch_ms"])
            slot.target_open_ms = int(p.get("target_open_ms", 0))
            slot.expires_at_ms = expires_ms
            restored_active += 1

        return {"pending_total": len(pending), "restored_active_latches": restored_active}

    def _build_signal2_payload(
        self,
        event_id: str,
        stream: str,
        now_ms: int,
        p1: ModelOutput,
        p5: ModelOutput,
        sustained_2m: bool,
        tier_label: str,
        latch_group_id: str,
        priority: str,
        horizon_label: str,
        horizon_sec: int,
        target_open_ms: int,
        model_tag: str,
        source: str,
        quiet_suppressed: bool = False,
    ) -> Dict[str, Any]:
        """
        Build signal/2 payload.
        Muse correction #1: NO p_down, NO p_tie. Only p_up and confidence_pct.
        """
        expires_at_ms = now_ms + horizon_sec * 1000
        sub_parts = [f"参考5分足 {p5.direction} {p5.confidence_pct:.1f}%"]
        if sustained_2m:
            sub_parts.append("持続確認")
        if p1.high_vol:
            sub_parts.append("高ボラ")
        return {
            "schema": "signal/2",
            "event_type": "SIGNAL",
            "event_id": event_id,
            "stream": stream,
            "ts_utc": epoch_ms_to_iso_utc(now_ms),
            "expires_at_utc": epoch_ms_to_iso_utc(expires_at_ms),
            "expires_at_ms": expires_at_ms,
            "direction": p1.direction,
            "horizon_label": horizon_label,
            "confidence_pct": round(p1.confidence_pct, 2),
            "p_up": round(p1.p_up, 6),
            "p5_direction": p5.direction,
            "p5_confidence_pct": round(p5.confidence_pct, 2),
            "tier_label": tier_label,
            "latch_group_id": latch_group_id,
            "latch_ttl_sec": horizon_sec,
            "anchor_price": p1.price,
            "anchor_bar_open_ms": p1.bar_open_ms,
            "target_open_ms": target_open_ms,
            "priority": priority,
            "model_tag": model_tag,
            "source": source,
            "quiet_suppressed": quiet_suppressed,
            "display_subtitle": " / ".join(sub_parts),
            "horizon_text": "5分版" if horizon_label == "5m" else "1分版",
            "entry_at_jst": epoch_ms_to_jst_hms(p1.bar_open_ms + 60_000),
            "settle_at_jst": epoch_ms_to_jst_hms(p1.bar_open_ms + 60_000 + horizon_sec * 1000),
        }

    def settle_pending(
        self,
        now_ms: int,
        binance_closed: Optional[Sequence[Candle]],
        cb_all: Optional[Sequence[Candle]],
    ) -> List[Dict[str, Any]]:
        """Resolve all unsettled SIGNAL events across all 3 streams (idempotent via ledger)."""
        bn_map = {c.open_time_ms: c.close for c in (binance_closed or ())}
        cb_map = {c.open_time_ms: c.close for c in (cb_all or ())}
        cb_closed_map = {
            c.open_time_ms: c.close
            for c in (cb_all or ())
            if c.open_time_ms + 60_000 <= now_ms
        }

        settled_records: List[Dict[str, Any]] = []
        for item in self.ledger.get_pending_signals():
            p = item["payload"]
            stream = item["stream"]
            horizon_label = item["horizon_label"] or "1m"
            wait_sec = 300 if horizon_label == "5m" else 60
            target_open_ms = int(p.get("target_open_ms", 0) or 0)
            if target_open_ms <= 0:
                anchor_bar_ms = int(p.get("anchor_bar_open_ms", 0) or 0)
                if anchor_bar_ms <= 0:
                    continue
                if stream == STREAM_WORKER_COMPAT:
                    target_open_ms = anchor_bar_ms + (wait_sec - 60) * 1000
                else:
                    target_open_ms = anchor_bar_ms + wait_sec * 1000

            target_close_ms = target_open_ms + 60_000
            if target_close_ms > now_ms:
                continue  # Settlement candle not closed yet

            if stream == STREAM_NOTIFY:
                exit_price = bn_map.get(target_open_ms)
            elif stream == STREAM_CB_CLOSED:
                exit_price = cb_closed_map.get(target_open_ms)
            else:
                exit_price = cb_closed_map.get(target_open_ms)
                if exit_price is None and target_close_ms <= now_ms:
                    exit_price = cb_map.get(target_open_ms)

            if exit_price is None:
                continue  # Candle not yet present; retry next cycle (survives restart)

            anchor_price = float(p["anchor_price"])
            direction = str(item["direction"])
            won = is_win_strict(direction, anchor_price, exit_price)

            # +7s live-execution reference (optional read-only 1s DB)
            anchor_7s: Optional[float] = None
            exit_7s: Optional[float] = None
            won_7s: Optional[bool] = None
            if stream == STREAM_NOTIFY:
                anchor_bar_close_sec = (int(p.get("anchor_bar_open_ms", 0)) + 60_000) // 1000
                if anchor_bar_close_sec > 60:
                    a7 = self._sec1_reader(anchor_bar_close_sec + 7)
                    e7 = self._sec1_reader(anchor_bar_close_sec + 7 + wait_sec)
                    if a7 is not None and e7 is not None:
                        anchor_7s = a7
                        exit_7s = e7
                        won_7s = is_win_strict(direction, a7, e7)

            settle_event_id = f"{item['event_id']}_settle"
            settle_payload: Dict[str, Any] = {
                "schema": "settlement/1",
                "event_type": "SETTLEMENT",
                "event_id": settle_event_id,
                "parent_event_id": item["event_id"],
                "stream": stream,
                "ts_utc": epoch_ms_to_iso_utc(now_ms),
                "settled_at_jst": epoch_ms_to_jst_hms(target_close_ms),
                "tier_label": item["tier_label"],
                "direction": direction,
                "horizon_label": horizon_label,
                "anchor_price": anchor_price,
                "exit_price": exit_price,
                "won": won,
                "anchor_7s": anchor_7s,
                "exit_7s": exit_7s,
                "won_7s": won_7s,
                "target_open_ms": target_open_ms,
                "priority": "SILENT_LOG",
            }
            self.ledger.append(
                event_id=settle_event_id,
                event_type="SETTLEMENT",
                stream=stream,
                epoch_ms=now_ms,
                payload=settle_payload,
                parent_event_id=item["event_id"],
                tier_label=item["tier_label"],
                direction=direction,
                horizon_label=horizon_label,
                won=won,
            )
            if stream == STREAM_NOTIFY:
                self.latch.mark_settled(item["event_id"], now_ms)
                if item["tier_label"] in ("GOLD_SUSTAINED", "BASELINE"):
                    # Canonical stats ride the settlement itself so the app
                    # updates wins/losses immediately (not at next 5-min status).
                    settle_payload["today_stats"] = self.ledger.get_today_stats(
                        now_ms, stream=STREAM_NOTIFY
                    )
                    settle_payload["recent_settlements"] = (
                        self.ledger.get_recent_settlements(stream=STREAM_NOTIFY, limit=5)
                    )
                    self.notifier.send_json_event(
                        title=f"【{'5分版' if horizon_label == '5m' else '1分版'}】Sakiyomi {item['tier_label']} {'WIN' if won else 'LOSS'}",
                        payload=settle_payload,
                        ntfy_priority="min",
                        tags="white_check_mark" if won else "x",
                    )
            settled_records.append(settle_payload)

        return settled_records

    def _eval_summary(self, res: Optional[Dict[str, Any]], source: str, error: Optional[str] = None) -> Dict[str, Any]:
        if res is None:
            return {"ok": False, "source": source, "error": error or "unavailable"}
        p1: ModelOutput = res["p1"]
        p5: ModelOutput = res["p5"]
        return {
            "ok": True,
            "source": source,
            "bar_open_ms": p1.bar_open_ms,
            "price": p1.price,
            "p1_up": round(p1.p_up, 6),
            "p1_pct": round(p1.confidence_pct, 2),
            "p1_dir": p1.direction,
            "p1_high_vol": p1.high_vol,
            "p5_up": round(p5.p_up, 6),
            "p5_pct": round(p5.confidence_pct, 2),
            "p5_dir": p5.direction,
            "sustained_2m": bool(res["sustained_2m"]),
            "agree": bool(res["agree"]),
            "non_exhausted": bool(res["non_exhausted"]),
            "gold_hit": bool(res["gold_hit"]),
            "base_hit": bool(res["base_hit"]),
        }

    def run_cycle(self, now_ms: Optional[int] = None, force_status: bool = False) -> Dict[str, Any]:
        """Run one evaluation, latching, EXP/shadow logging, settlement, EVAL, and STATUS cycle."""
        if now_ms is None:
            now_ms = int(time.time() * 1000)
        quiet = is_quiet_hours_jst(now_ms, self.cfg.quiet_start_jst, self.cfg.quiet_end_jst)
        self.latch.expire_stale(now_ms)

        bn_all: Optional[List[Candle]] = None
        bn_closed: Optional[List[Candle]] = None
        bn_err: Optional[str] = None
        cb_all: Optional[List[Candle]] = None
        cb_closed: Optional[List[Candle]] = None
        cb_source = "Coinbase"
        cb_err: Optional[str] = None

        def _fetch_bn() -> None:
            nonlocal bn_all, bn_closed, bn_err
            # Wait until the just-closed bar is actually published; polling
            # at :01 without this would silently evaluate the previous bar.
            expected_open = (now_ms // 60_000 - 1) * 60_000
            deadline = time.time() + 4.0
            while True:
                try:
                    bn_all = self._binance_fetcher()
                    bn_closed = filter_closed_candles(bn_all, max(now_ms, int(time.time() * 1000)) if abs(int(time.time()*1000)-now_ms) < 15_000 else now_ms)
                    bn_err = None
                except Exception as exc:
                    bn_err = str(exc)
                    log(f"Binance fetch error: {exc}")
                    return
                if bn_closed and bn_closed[-1].open_time_ms >= expected_open:
                    return
                if time.time() >= deadline or abs(int(time.time()*1000)-now_ms) >= 15_000:
                    return
                time.sleep(0.15)

        def _fetch_cb() -> None:
            nonlocal cb_all, cb_closed, cb_source, cb_err
            try:
                cb_all, cb_source = self._coinbase_fetcher()
                cb_closed = filter_closed_candles(cb_all, now_ms)
            except Exception as exc:
                cb_err = str(exc)
                log(f"Coinbase/Kraken fetch error: {exc}")

        threads = [threading.Thread(target=_fetch_bn), threading.Thread(target=_fetch_cb)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        if abs(int(time.time()*1000)-now_ms) < 15_000:
            now_ms = max(now_ms, int(time.time() * 1000))

        if bn_closed is None and cb_all is None:
            self.consecutive_fetch_errors += 1
            self.last_error = f"bn={bn_err}; cb={cb_err}"
        else:
            self.consecutive_fetch_errors = 0
            self.last_error = ""

        # 1. Settle any pending SIGNAL events from all streams (including post-restart recovery)
        settled = self.settle_pending(now_ms, bn_closed, cb_all)

        # 2. Evaluate all 3 streams
        res_notify: Optional[Dict[str, Any]] = None
        res_cb_closed: Optional[Dict[str, Any]] = None
        res_worker: Optional[Dict[str, Any]] = None

        if bn_closed and len(bn_closed) >= MIN_CANDLES + 1:
            res_notify = evaluate_stream_model(bn_closed, round_pct_2=False)
        elif bn_closed is not None and bn_err is None:
            bn_err = f"insufficient_closed_candles:{len(bn_closed)}"

        if cb_closed and len(cb_closed) >= MIN_CANDLES + 1:
            res_cb_closed = evaluate_stream_model(cb_closed, round_pct_2=False)
        elif cb_closed is not None and cb_err is None:
            cb_err = f"insufficient_closed_candles:{len(cb_closed)}"

        if cb_all and len(cb_all) >= MIN_CANDLES + 1:
            res_worker = evaluate_stream_model(cb_all, round_pct_2=True)

        # 3. Missing-cycle detection
        cycle_bar_open_ms = 0
        if res_notify is not None:
            cycle_bar_open_ms = res_notify["p1"].bar_open_ms
        elif res_cb_closed is not None:
            cycle_bar_open_ms = res_cb_closed["p1"].bar_open_ms

        missing_bars = 0
        if cycle_bar_open_ms > 0 and self.last_eval_bar_open_ms > 0:
            delta_min = (cycle_bar_open_ms - self.last_eval_bar_open_ms) // 60_000
            if delta_min > 1:
                missing_bars = int(delta_min - 1)
                self.missing_bars_total += missing_bars
                log(f"Missing cycle detected: {missing_bars} bar(s) skipped")
        if cycle_bar_open_ms > 0:
            self.last_eval_bar_open_ms = cycle_bar_open_ms

        # 4. Stream 1: notify_candidate (Binance closed) -> multi-tier latch & notification
        emitted_signals: List[Dict[str, Any]] = []
        notify_action = "no_data"
        if res_notify is not None:
            p1 = res_notify["p1"]
            p5 = res_notify["p5"]
            event_prefix = epoch_ms_to_iso_utc(p1.bar_open_ms + 60_000).replace(':', '').replace('-', '')
            slot, skip_reason = self.latch.decide(
                now_ms, res_notify["gold_hit"], res_notify["base_hit"], p1
            )
            if slot is not None:
                event_id = f"{event_prefix}_1m_{slot.tier_label}_{p1.direction}"
                target_open_ms = p1.bar_open_ms + 60_000
                if self.ledger.has_event(event_id):
                    notify_action = "duplicate_bar"
                else:
                    payload = self._build_signal2_payload(
                        event_id=event_id,
                        stream=STREAM_NOTIFY,
                        now_ms=now_ms,
                        p1=p1,
                        p5=p5,
                        sustained_2m=res_notify["sustained_2m"],
                        tier_label=slot.tier_label,
                        latch_group_id=slot.latch_group_id,
                        priority=slot.priority,
                        horizon_label="1m",
                        horizon_sec=60,
                        target_open_ms=target_open_ms,
                        model_tag="frozen_v3.2_bn",
                        source="Binance",
                        quiet_suppressed=quiet,
                    )
                    self.ledger.append(
                        event_id=event_id,
                        event_type="SIGNAL",
                        stream=STREAM_NOTIFY,
                        epoch_ms=now_ms,
                        payload=payload,
                        tier_label=slot.tier_label,
                        direction=p1.direction,
                        horizon_label="1m",
                    )
                    self.latch.mark_active(
                        slot=slot,
                        event_id=event_id,
                        p1=p1,
                        p5=p5,
                        now_ms=now_ms,
                        target_open_ms=target_open_ms,
                        expires_at_ms=payload["expires_at_ms"],
                    )
                    emitted_signals.append(payload)
                    # Quiet hours: server always sends; the app's own
                    # quiet-hours toggle decides whether to notify.
                    # (2026-12-24: server-side suppression ignored the
                    # user's OFF toggle, so 01:02/06:12 signals never arrived.)
                    sent, reason = self.notifier.send_json_event(
                        title=f"【1分版】Sakiyomi {slot.tier_label} {p1.direction} {p1.confidence_pct:.1f}%",
                        payload=payload,
                        ntfy_priority="high",
                        tags="star" if slot.tier_label == "GOLD_SUSTAINED" else "bell",
                    )
                    notify_action = "notified" if sent else f"logged_{reason}"
            else:
                notify_action = skip_reason or "below_threshold"

        # 5. Stream 2: shadow_coinbase_closed -> record GOLD/BASE hits silently for parity
        if res_cb_closed is not None:
            p1 = res_cb_closed["p1"]
            p5 = res_cb_closed["p5"]
            cb_tier = (
                "GOLD_SUSTAINED" if res_cb_closed["gold_hit"]
                else ("BASELINE" if res_cb_closed["base_hit"] else None)
            )
            if cb_tier is not None:
                last_cb = self.ledger.get_last_signal_ms(
                    STREAM_CB_CLOSED, p1.direction, horizon_label="1m", rule_tag=cb_tier
                )
                ev_id = f"{epoch_ms_to_iso_utc(p1.bar_open_ms + 60_000).replace(':', '').replace('-', '')}_cbclosed_{cb_tier}_{p1.direction}"
                if (last_cb == 0 or (now_ms - last_cb) >= self.cfg.cooldown_sec * 1000) and not self.ledger.has_event(ev_id):
                    payload = self._build_signal2_payload(
                        event_id=ev_id,
                        stream=STREAM_CB_CLOSED,
                        now_ms=now_ms,
                        p1=p1,
                        p5=p5,
                        sustained_2m=res_cb_closed["sustained_2m"],
                        tier_label=cb_tier,
                        latch_group_id="cb_closed_1m",
                        priority="SILENT_LOG",
                        horizon_label="1m",
                        horizon_sec=60,
                        target_open_ms=p1.bar_open_ms + 60_000,
                        model_tag=f"frozen_v3.2_{cb_source.lower()}_closed",
                        source=cb_source,
                    )
                    self.ledger.append(
                        event_id=ev_id,
                        event_type="SIGNAL",
                        stream=STREAM_CB_CLOSED,
                        epoch_ms=now_ms,
                        payload=payload,
                        tier_label=cb_tier,
                        direction=p1.direction,
                        horizon_label="1m",
                    )

        # 6. Stream 3: shadow_worker_compat -> EXP 8 rules + shadow reasons (Worker v4.17.5 compat)
        exp_1m_rules: List[str] = []
        exp_5m_rules: List[str] = []
        shadow_reason: Optional[str] = None
        if res_worker is not None:
            p1 = res_worker["p1"]
            p5 = res_worker["p5"]
            exp_1m_rules, exp_5m_rules, shadow_reason = evaluate_worker_exp_rules(res_worker)
            stamp = epoch_ms_to_iso_utc(now_ms).replace(":", "").replace("-", "")

            # 1m EXP rules (combined tag, 180s cooldown per direction)
            if exp_1m_rules:
                last_exp1m = max(
                    (
                        self.ledger.get_last_signal_ms(
                            STREAM_WORKER_COMPAT, p1.direction, horizon_label="1m", rule_tag=rt
                        )
                        for rt in (
                            "EXP_GOLD", "EXP_LOWVOL57", "EXP_SUSTAINED",
                            "EXP_C4", "EXP_C1", "EXP_C2",
                        )
                    ),
                    default=0,
                )
                if last_exp1m == 0 or (now_ms - last_exp1m) >= self.cfg.cooldown_sec * 1000:
                    tag = "+".join(exp_1m_rules)
                    ev_id = f"{stamp}_wcompat_1m_{tag}_{p1.direction}"
                    payload = self._build_signal2_payload(
                        event_id=ev_id,
                        stream=STREAM_WORKER_COMPAT,
                        now_ms=now_ms,
                        p1=p1,
                        p5=p5,
                        sustained_2m=res_worker["sustained_2m"],
                        tier_label=tag,
                        latch_group_id="worker_compat_1m",
                        priority="SILENT_LOG",
                        horizon_label="1m",
                        horizon_sec=60,
                        target_open_ms=p1.bar_open_ms,  # Worker W-01: in-progress bar closes at +60s
                        model_tag=f"frozen_v3.2_{cb_source.lower()}_worker",
                        source=cb_source,
                    )
                    self.ledger.append(
                        event_id=ev_id,
                        event_type="SIGNAL",
                        stream=STREAM_WORKER_COMPAT,
                        epoch_ms=now_ms,
                        payload=payload,
                        tier_label=tag,
                        direction=p1.direction,
                        horizon_label="1m",
                    )

            # 5m EXP rules (each has independent 360s cooldown per rule+direction, +300s settlement)
            for rule_tag in exp_5m_rules:
                last_5m = self.ledger.get_last_signal_ms(
                    STREAM_WORKER_COMPAT, p1.direction, horizon_label="5m", rule_tag=rule_tag
                )
                if last_5m == 0 or (now_ms - last_5m) >= self.cfg.exp_5m_cooldown_sec * 1000:
                    ev_id = f"{stamp}_wcompat_5m_{rule_tag}_{p1.direction}"
                    payload = self._build_signal2_payload(
                        event_id=ev_id,
                        stream=STREAM_WORKER_COMPAT,
                        now_ms=now_ms,
                        p1=p1,
                        p5=p5,
                        sustained_2m=res_worker["sustained_2m"],
                        tier_label=rule_tag,
                        latch_group_id="worker_compat_5m",
                        priority="SILENT_LOG",
                        horizon_label="5m",
                        horizon_sec=300,
                        target_open_ms=p1.bar_open_ms + 240_000,  # Worker W-01: +300s - 60s
                        model_tag=f"frozen_v3.2_{cb_source.lower()}_worker",
                        source=cb_source,
                    )
                    self.ledger.append(
                        event_id=ev_id,
                        event_type="SIGNAL",
                        stream=STREAM_WORKER_COMPAT,
                        epoch_ms=now_ms,
                        payload=payload,
                        tier_label=rule_tag,
                        direction=p1.direction,
                        horizon_label="5m",
                    )

            # Shadow reasons (Worker compat, spaced 300s per (reason, dir))
            if shadow_reason is not None:
                last_sh = self.ledger.get_last_shadow_reason_ms(
                    STREAM_WORKER_COMPAT, shadow_reason, p1.direction
                )
                if last_sh == 0 or (now_ms - last_sh) >= self.cfg.shadow_min_interval_sec * 1000:
                    ev_id = f"{stamp}_wcompat_shadow_{shadow_reason}_{p1.direction}"
                    payload = self._build_signal2_payload(
                        event_id=ev_id,
                        stream=STREAM_WORKER_COMPAT,
                        now_ms=now_ms,
                        p1=p1,
                        p5=p5,
                        sustained_2m=res_worker["sustained_2m"],
                        tier_label=f"SHADOW_{shadow_reason}",
                        latch_group_id="worker_compat_shadow",
                        priority="SILENT_LOG",
                        horizon_label="1m",
                        horizon_sec=60,
                        target_open_ms=p1.bar_open_ms,
                        model_tag=f"frozen_v3.2_{cb_source.lower()}_worker",
                        source=cb_source,
                    )
                    self.ledger.append(
                        event_id=ev_id,
                        event_type="SIGNAL",
                        stream=STREAM_WORKER_COMPAT,
                        epoch_ms=now_ms,
                        payload=payload,
                        tier_label=f"SHADOW_{shadow_reason}",
                        direction=p1.direction,
                        horizon_label="1m",
                    )

        # 7. Append per-minute EVAL event comparing all 3 streams
        eval_id = f"eval_{epoch_ms_to_iso_utc(now_ms).replace(':', '').replace('-', '')}_{now_ms % 1000:03d}"
        eval_payload = {
            "schema": "eval/1",
            "event_type": "EVAL",
            "event_id": eval_id,
            "ts_utc": epoch_ms_to_iso_utc(now_ms),
            "cycle_bar_open_ms": cycle_bar_open_ms,
            "quiet_hours_jst": quiet,
            "missing_bars": missing_bars,
            "notify_action": notify_action,
            "exp_1m_rules": exp_1m_rules,
            "exp_5m_rules": exp_5m_rules,
            "shadow_reason": shadow_reason,
            "streams": {
                STREAM_NOTIFY: self._eval_summary(res_notify, "Binance", bn_err),
                STREAM_CB_CLOSED: self._eval_summary(res_cb_closed, cb_source, cb_err),
                STREAM_WORKER_COMPAT: self._eval_summary(res_worker, cb_source, cb_err),
            },
        }
        self.ledger.append(
            event_id=eval_id,
            event_type="EVAL",
            stream=STREAM_SYSTEM,
            epoch_ms=now_ms,
            payload=eval_payload,
        )

        # 8. Check drift & build live state
        drift = self.ledger.check_drift(
            stream=STREAM_NOTIFY,
            min_samples=self.cfg.drift_min_samples,
            gap_threshold_pt=self.cfg.drift_gap_pt,
        )
        today_stats = self.ledger.get_today_stats(now_ms, stream=STREAM_NOTIFY)
        recent_settlements = self.ledger.get_recent_settlements(stream=STREAM_NOTIFY, limit=5)

        last_bar_close_ms = (cycle_bar_open_ms + 60_000) if cycle_bar_open_ms > 0 else 0
        bar_age_sec = ((now_ms - last_bar_close_ms) / 1000.0) if last_bar_close_ms > 0 else -1.0
        degraded = (
            self.consecutive_fetch_errors >= 2
            or (bar_age_sec > self.cfg.missing_gap_sec)
            or (res_notify is None and res_cb_closed is None)
        )
        status_code = "DEGRADED" if degraded else "OK"

        latest_eval_short: Dict[str, Any] = {}
        live_price: Optional[float] = None
        if res_notify is not None:
            p1, p5 = res_notify["p1"], res_notify["p5"]
            live_price = p1.price
            latest_eval_short = {
                "p1m_dir": p1.direction,
                "p1m_pct": round(p1.confidence_pct, 2),
                "p1m_up": round(p1.p_up, 6),
                "p5m_dir": p5.direction,
                "p5m_pct": round(p5.confidence_pct, 2),
                "high_vol": p1.high_vol,
                "sustained_2m": bool(res_notify["sustained_2m"]),
            }

        active_latches_json = [
            {
                "schema": "signal/2",
                "event_type": "SIGNAL",
                "event_id": s.event_id,
                "stream": STREAM_NOTIFY,
                "direction": s.direction,
                "horizon_label": "1m",
                "confidence_pct": round(s.confidence_pct, 2),
                "p_up": round(s.p_up, 6),
                "tier_label": s.tier_label,
                "latch_group_id": s.latch_group_id,
                "latch_ttl_sec": max(0, (s.expires_at_ms - now_ms) // 1000),
                "anchor_price": s.anchor_price,
                "expires_at_utc": epoch_ms_to_iso_utc(s.expires_at_ms),
                "priority": s.priority,
            }
            for s in self.latch.active_slots(now_ms)
        ]

        state = {
            "schema": "state/1",
            "version": VERSION,
            "server_ts_utc": epoch_ms_to_iso_utc(now_ms),
            "status": status_code,
            "quiet_hours_jst": quiet,
            "source": "Binance" if res_notify is not None else cb_source,
            "live_price": live_price,
            "last_bar_utc": epoch_ms_to_iso_utc(cycle_bar_open_ms) if cycle_bar_open_ms > 0 else None,
            "active_latches": active_latches_json,
            "latest_eval": latest_eval_short,
            "recent_settlements": recent_settlements,
            "today_stats": today_stats,
            "dry_run": self.cfg.dry_run,
            "enable_ntfy": self.cfg.enable_ntfy,
            "health": {
                "bar_age_sec": round(bar_age_sec, 1) if bar_age_sec >= 0 else None,
                "missing_bars_recent": missing_bars,
                "missing_bars_total": self.missing_bars_total,
                "consecutive_fetch_errors": self.consecutive_fetch_errors,
                "drift_alert": drift["alert"],
                "drift": drift,
                "last_error": self.last_error or None,
            },
        }
        with self._state_lock:
            self.latest_state = state

        # 9. Emit STATUS (SILENT_LOG) every status_interval_sec for off-LAN
        #    dead-man liveness (60s on self-hosted ntfy via STATUS_INTERVAL_SEC)
        should_send_status = force_status or (
            self.last_status_sent_ms == 0
            or (now_ms - self.last_status_sent_ms) >= self.cfg.status_interval_sec * 1000
        )
        if should_send_status:
            self.last_status_sent_ms = now_ms
            st_id = f"status_{epoch_ms_to_iso_utc(now_ms).replace(':', '').replace('-', '')}"
            status_payload = {
                "schema": "status/1",
                "event_type": "STATUS",
                "event_id": st_id,
                "ts_utc": epoch_ms_to_iso_utc(now_ms),
                "status": status_code,
                "quiet_hours_jst": quiet,
                "source": state["source"],
                "live_price": live_price,
                "last_bar_utc": state["last_bar_utc"],
                "missing_bars_recent": missing_bars,
                "drift_alert": drift["alert"],
                "drift_gap_pt": drift["gap_pt"],
                "drift_n": drift["n"],
                "today_stats": today_stats,
                "latest_eval": latest_eval_short,
                "active_latches": active_latches_json,
                "recent_settlements": recent_settlements,
                "priority": "SILENT_LOG",
            }
            self.ledger.append(
                event_id=st_id,
                event_type="STATUS",
                stream=STREAM_SYSTEM,
                epoch_ms=now_ms,
                payload=status_payload,
            )
            self.notifier.send_json_event(
                title=f"Sakiyomi Status {status_code}",
                payload=status_payload,
                ntfy_priority="min",
                tags="heartbeat",
            )

        return {
            "eval": eval_payload,
            "emitted_signals": emitted_signals,
            "settled": settled,
            "state": state,
        }


# ---------------------------------------------------------------------------
# Optional LAN/Tailscale helper HTTP server (/v6/state, /v6/health)
# ---------------------------------------------------------------------------

def make_http_handler(engine: SakiyomiEngine) -> type[http.server.BaseHTTPRequestHandler]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _check_auth(self) -> bool:
            tok = engine.cfg.http_token
            if not tok:
                return True
            auth = self.headers.get("Authorization", "")
            return auth == f"Bearer {tok}"

        def _write_json(self, code: int, obj: Dict[str, Any]) -> None:
            raw = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            path = urllib.parse.urlparse(self.path).path
            if path == "/v6/health":
                with engine._state_lock:
                    st = dict(engine.latest_state)
                self._write_json(
                    200,
                    {
                        "ok": st.get("status") == "OK",
                        "status": st.get("status"),
                        "version": VERSION,
                        "server_ts_utc": st.get("server_ts_utc"),
                        "dry_run": engine.cfg.dry_run,
                        "health": st.get("health"),
                    },
                )
                return
            if path == "/v6/state":
                if not self._check_auth():
                    self._write_json(401, {"error": "unauthorized"})
                    return
                with engine._state_lock:
                    st = dict(engine.latest_state)
                self._write_json(200, st)
                return
            self._write_json(404, {"error": "not_found"})

    return Handler


def start_http_server(engine: SakiyomiEngine) -> Optional[http.server.ThreadingHTTPServer]:
    if engine.cfg.http_port <= 0:
        return None
    server = http.server.ThreadingHTTPServer(
        (engine.cfg.http_bind, engine.cfg.http_port),
        make_http_handler(engine),
    )
    t = threading.Thread(target=server.serve_forever, daemon=True, name="sakiyomi-http")
    t.start()
    log(f"Optional HTTP API listening on http://{engine.cfg.http_bind}:{engine.cfg.http_port}")
    return server


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Sakiyomi v6 Engine (staging)")
    parser.add_argument("--once", action="store_true", help="Run a single evaluation cycle and exit")
    parser.add_argument("--daemon", action="store_true", help="Run continuous 1-minute daemon loop")
    parser.add_argument("--dry-run", action="store_true", help="Force dry-run (never send ntfy)")
    parser.add_argument("--verify-ledger", action="store_true", help="Verify SQLite hash chain and exit")
    args = parser.parse_args(argv)

    cfg = EngineConfig.from_env(dry_run_override=True if args.dry_run else None)
    if args.verify_ledger:
        ledger = SignalLedger(cfg.ledger_db_path)
        try:
            ok, count, errors = ledger.verify_chain()
        finally:
            ledger.close()
        print(json.dumps({"ok": ok, "count": count, "errors": errors}, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    engine = SakiyomiEngine(cfg)
    mode = "dry-run" if cfg.dry_run else "live-ntfy"
    log(f"Sakiyomi v6 engine starting (version={VERSION}, mode={mode}, db={cfg.ledger_db_path})")

    if args.once or not args.daemon:
        try:
            res = engine.run_cycle(force_status=True)
            print(json.dumps(res, ensure_ascii=False, indent=2))
        finally:
            engine.close()
        return 0

    stop_event = threading.Event()

    def _handle_stop(signum: int, _frame: Any) -> None:
        log(f"Received signal {signum}, stopping...")
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    http_srv = start_http_server(engine)
    sd_notify("READY=1")
    try:
        while not stop_event.is_set():
            now_s = time.time()
            # Align to :00 + poll_offset_sec
            next_min = (math.floor(now_s / 60.0) + 1) * 60.0 + cfg.poll_offset_sec
            sleep_s = max(0.5, next_min - now_s)
            if stop_event.wait(timeout=sleep_s):
                break
            try:
                res = engine.run_cycle()
                st = res["state"]
                log(
                    f"cycle status={st['status']} bar={st['last_bar_utc']} "
                    f"signals={len(res['emitted_signals'])} settled={len(res['settled'])} "
                    f"action={res['eval']['notify_action']}"
                )
            except Exception as exc:
                log(f"cycle exception: {exc}")
            sd_notify("WATCHDOG=1")
    finally:
        if http_srv is not None:
            http_srv.shutdown()
            http_srv.server_close()
        engine.close()
        log("Sakiyomi v6 engine stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
