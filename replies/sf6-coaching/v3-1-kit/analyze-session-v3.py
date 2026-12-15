#!/usr/bin/env python3
"""SF6 session kit v3.1 analyzer + spike correlator (stdlib-only Python 3).

Reads a session directory (supports both v3.1 SF6SystemProbe.exe outputs and
legacy v2 / .gz raw session archives), fixes Task-03 DPC/ISR and hardfault
aggregation bugs, separates true mid-round combat spikes (Class M) from
scene/match transitions (Class T) and idle intervals (Class I), correlates
top >50ms spikes with system/net/router telemetry, and emits an ultra-light
exchange/1 compliant .task.json (target 5-15 KB, hard cap <20 KB).
"""

from __future__ import annotations

import argparse
import bisect
import csv
import gzip
import hashlib
import json
import math
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, TextIO

JST = timezone(timedelta(hours=9))
PROC_PID_RE = re.compile(r"^(.*?)\s*\(\s*(\d+)\)\s*$")
CPU_PAIR_RE = re.compile(r"(\d+)\s+\d+\.\d+")
MOD_END_RE = re.compile(r",\s*([A-Za-z0-9_.\-]+)\s*$")
BUCKET_MID_RE = re.compile(r"Elapsed Time, >\s*(\d+) usecs AND <=\s*(\d+) usecs,\s*(\d+),")
BUCKET_OPEN_RE = re.compile(r"Elapsed Time, >\s*(\d+) usecs,\s*(\d+),")
BUCKET_LOW_RE = re.compile(r"Elapsed Time, <=\s*(\d+) usecs,\s*(\d+),")
PING_LINE_RE = re.compile(r"icmp_seq=(\d+)|seq=(\d+).*?time=([0-9.]+)\s*ms")
PING_SEQ_TIME_RE = re.compile(r"(?:icmp_)?seq=(\d+).*?time=([0-9.]+)\s*ms")
PING_SUMMARY_RE = re.compile(r"(\d+)\s+packets transmitted,\s*(\d+)\s+(?:packets\s+)?received")
SQM_TS_RE = re.compile(r"===\s*TS:(\d+)")
SQM_SENT_RE = re.compile(r"Sent\s+\d+\s+bytes\s+\d+\s+pkt\s+\(dropped\s+(\d+),\s+overlimits\s+(\d+)")
PM_DT_RE = re.compile(
    r"^(\d{4})-(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{2}):(\d{2})(?:\.(\d+))?$"
)


def open_maybe_gz(path: Path) -> TextIO:
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return path.open("rt", encoding="utf-8", errors="replace")


def find_file(session_dir: Path, candidates: list[str]) -> Path | None:
    for name in candidates:
        p = session_dir / name
        if p.is_file():
            return p
    return None


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_float(val: str | None) -> float | None:
    if val is None:
        return None
    s = val.strip()
    if not s or s.upper() == "NA":
        return None
    try:
        v = float(s)
        return None if (math.isnan(v) or math.isinf(v)) else v
    except ValueError:
        return None


def parse_iso_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    txt = s.strip()
    if not txt:
        return None
    if txt.endswith("Z"):
        txt = txt[:-1] + "+00:00"
    # Truncate >6 fractional digits (Windows .NET 7-digit ticks) to 6.
    txt = re.sub(r"(\.\d{6})\d+", r"\1", txt)
    try:
        dt = datetime.fromisoformat(txt)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=JST)
    except ValueError:
        return None


def parse_pm_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    m = PM_DT_RE.match(s.strip())
    if not m:
        return parse_iso_dt(s)
    y, mo, d, hh, mm, ss, frac = m.groups()
    us = int((frac or "0")[:6].ljust(6, "0"))
    return datetime(int(y), int(mo), int(d), int(hh), int(mm), int(ss), us, tzinfo=JST)


def parse_hms_with_ref(s: str, ref_dt: datetime) -> datetime | None:
    s = s.strip()
    if "T" in s or "-" in s:
        return parse_iso_dt(s)
    parts = s.split(":")
    if len(parts) != 3:
        return None
    try:
        hh = int(parts[0])
        mm = int(parts[1])
        sec_f = float(parts[2])
        ss = int(sec_f)
        us = int(round((sec_f - ss) * 1_000_000))
        if us >= 1_000_000:
            ss += 1
            us -= 1_000_000
        dt = ref_dt.replace(hour=hh, minute=mm, second=ss, microsecond=us)
        # Handle midnight rollover cleanly.
        diff = (dt - ref_dt).total_seconds()
        if diff < -43200:
            dt += timedelta(days=1)
        elif diff > 43200:
            dt -= timedelta(days=1)
        return dt
    except ValueError:
        return None


def percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    idx = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)


def low_fps(sorted_vals: list[float], tail_frac: float) -> float:
    if not sorted_vals:
        return 0.0
    k = max(1, int(math.ceil(len(sorted_vals) * tail_frac)))
    worst = sorted_vals[-k:]
    mean_ms = sum(worst) / len(worst)
    return 1000.0 / mean_ms if mean_ms > 0 else 0.0


def parse_dpcisr(path: Path) -> dict[str, Any]:
    section = ""
    context = "OVERALL"
    in_table = False
    skipped_rows = 0
    dpc_mod_us: dict[str, int] = defaultdict(int)
    isr_mod_us: dict[str, int] = defaultdict(int)
    overall_stats: dict[str, dict[str, Any]] = {
        "DPC": {"total": 0, "max_bucket_us": 0, "open_max": False},
        "ISR": {"total": 0, "max_bucket_us": 0, "open_max": False},
    }

    with open_maybe_gz(path) as f:
        for raw in f:
            ln = raw.rstrip("\r\n")
            if ln.startswith("DPC Info"):
                section = "DPC"
                context = "OVERALL"
                in_table = False
                continue
            if ln.startswith("Interrupt Info"):
                section = "ISR"
                context = "OVERALL"
                in_table = False
                continue
            if "CPU Usage Summing By Module" in ln:
                in_table = True
                continue
            if ln.startswith("Total =") or "Elapsed Time" in ln:
                in_table = False

            if in_table:
                if not ln.strip() or ln.rstrip().endswith("Module"):
                    continue
                m_mod = MOD_END_RE.search(ln)
                if m_mod:
                    mod = m_mod.group(1)
                    nums = [int(x) for x in CPU_PAIR_RE.findall(ln)]
                    if len(nums) >= 6:
                        s = sum(nums)
                        if section == "DPC":
                            dpc_mod_us[mod] += s
                        elif section == "ISR":
                            isr_mod_us[mod] += s
                    else:
                        skipped_rows += 1
                    continue

            if section in ("DPC", "ISR"):
                m_tot = re.match(r"^Total =\s*(\d+)\s*$", ln)
                if m_tot:
                    context = "OVERALL"
                    overall_stats[section]["total"] = int(m_tot.group(1))
                    continue
                m_mtot = re.match(r"^Total =\s*(\d+) for module (.+)$", ln)
                if m_mtot:
                    context = m_mtot.group(2).strip()
                    continue

                if context == "OVERALL":
                    ceil_us = None
                    cnt = 0
                    is_open = False
                    m1 = BUCKET_MID_RE.search(ln)
                    if m1:
                        ceil_us, cnt = int(m1.group(2)), int(m1.group(3))
                    else:
                        m2 = BUCKET_OPEN_RE.search(ln)
                        if m2:
                            ceil_us, cnt, is_open = int(m2.group(1)), int(m2.group(2)), True
                        else:
                            m3 = BUCKET_LOW_RE.search(ln)
                            if m3:
                                ceil_us, cnt = int(m3.group(1)), int(m3.group(2))
                    if ceil_us is not None and cnt > 0:
                        st = overall_stats[section]
                        if is_open:
                            st["open_max"] = True
                            st["max_bucket_us"] = ceil_us
                        elif not st["open_max"] and ceil_us > st["max_bucket_us"]:
                            st["max_bucket_us"] = ceil_us

    top_dpc = [
        [mod, round(us / 1000.0, 2)]
        for mod, us in sorted(dpc_mod_us.items(), key=lambda kv: -kv[1])[:8]
    ]
    top_isr = [
        [mod, round(us / 1000.0, 2)]
        for mod, us in sorted(isr_mod_us.items(), key=lambda kv: -kv[1])[:5]
    ]
    return {
        "dpc_total_calls": overall_stats["DPC"]["total"],
        "dpc_max_bucket_us": overall_stats["DPC"]["max_bucket_us"],
        "dpc_open_max": overall_stats["DPC"]["open_max"],
        "isr_total_calls": overall_stats["ISR"]["total"],
        "isr_max_bucket_us": overall_stats["ISR"]["max_bucket_us"],
        "isr_open_max": overall_stats["ISR"]["open_max"],
        "dpc_top_ms": top_dpc,
        "isr_top_ms": top_isr,
        "skipped_rows": skipped_rows,
    }


def parse_hardfaults(path: Path) -> dict[str, Any]:
    total_faults = 0
    total_bytes = 0
    skipped_rows = 0
    by_proc: dict[str, int] = defaultdict(int)
    by_file: dict[str, int] = defaultdict(int)
    unknown_faults = 0

    with open_maybe_gz(path) as f:
        reader = csv.reader(f)
        for idx, row in enumerate(reader):
            if not row or all(not c.strip() for c in row):
                continue
            if idx == 0 and "NumFaults" in row[0]:
                continue
            if len(row) < 3:
                skipped_rows += 1
                continue
            try:
                nf = int(row[0].strip())
                tb = int(row[1].strip())
            except ValueError:
                skipped_rows += 1
                continue
            proc_raw = row[2].strip()
            m = PROC_PID_RE.match(proc_raw)
            if not m:
                skipped_rows += 1
                continue
            proc_name = m.group(1).strip()
            fname = row[3].strip().strip('"') if len(row) >= 4 else ""
            total_faults += nf
            total_bytes += tb
            by_proc[proc_name] += nf
            if fname.startswith("Unknown"):
                unknown_faults += nf
            elif fname:
                # Strip any user-specific path prefix before storing.
                clean_f = re.sub(r"[A-Za-z]:\\Users\\[^\\]+\\", lambda _m: "<USER>\\", fname)
                by_file[clean_f] += nf

    top_procs = [[k, v] for k, v in sorted(by_proc.items(), key=lambda kv: -kv[1])[:8]]
    top_files = [[k, v] for k, v in sorted(by_file.items(), key=lambda kv: -kv[1])[:5]]
    return {
        "total": total_faults,
        "total_mb": round(total_bytes / 1_048_576.0, 2),
        "skipped_rows": skipped_rows,
        "unknown_file_faults": unknown_faults,
        "top_procs": top_procs,
        "top_files": top_files,
    }


def parse_inputs(inputs_path: Path | None, meta_path: Path | None) -> dict[str, Any]:
    res: dict[str, Any] = {
        "start_wall": None,
        "events": [],  # list of (wall_ts, dir_int, buttons_str)
        "start_press_ts": [],
    }
    if not inputs_path:
        return res

    start_wall = None
    if meta_path and meta_path.is_file():
        for ln in meta_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if ln.startswith("start_wall="):
                start_wall = parse_iso_dt(ln.split("=", 1)[1].strip())
                break
    res["start_wall"] = start_wall
    if start_wall is None:
        return res

    start_epoch = start_wall.timestamp()
    events: list[tuple[float, int, str]] = []
    start_presses: list[float] = []
    with open_maybe_gz(inputs_path) as f:
        reader = csv.DictReader(f)
        for row in reader:
            ts_rel = parse_float(row.get("time_s"))
            if ts_rel is None:
                continue
            w = start_epoch + ts_rel
            try:
                d = int((row.get("dir") or "5").strip())
            except ValueError:
                d = 5
            btns = (row.get("buttons") or "").strip()
            events.append((w, d, btns))
            if "START" in btns:
                start_presses.append(w)

    res["events"] = events
    res["start_press_ts"] = start_presses
    return res


def parse_system_csv(path: Path | None, ref_dt: datetime) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path:
        return rows
    with open_maybe_gz(path) as f:
        reader = csv.DictReader(f)
        for row in reader:
            ts_raw = row.get("Timestamp") or row.get("Time")
            if not ts_raw:
                continue
            dt = parse_hms_with_ref(ts_raw, ref_dt)
            if not dt:
                continue
            disk_avg_sec = parse_float(row.get("DiskAvgSec"))
            rows.append(
                {
                    "ts": dt.timestamp(),
                    "cpu_pct": parse_float(row.get("CPUPct")),
                    "avail_mb": parse_float(row.get("AvailMB")),
                    "pf_s": parse_float(row.get("PageFaultsPerSec")),
                    "disk_avg_ms": disk_avg_sec * 1000.0 if disk_avg_sec is not None else None,
                    "disk_mbs": parse_float(row.get("DiskMBs")),
                    "pages_in_s": parse_float(row.get("PagesInputPerSec")),
                    "free_mem_mb": parse_float(row.get("FreeMemMB")),
                    "gpu_util": parse_float(row.get("GpuUtilPct")),
                    "gpu_power": parse_float(row.get("GpuPowerW")),
                    "gpu_temp": parse_float(row.get("GpuTempC")),
                    "vram_mb": parse_float(row.get("GpuMemUsedMB")),
                    "top_cpu_proc": (row.get("TopCpuProc") or "").strip(),
                    "top_cpu_ms": parse_float(row.get("TopCpuMs")),
                    "top_mem_proc": (row.get("TopMemProc") or "").strip(),
                    "top_mem_mb": parse_float(row.get("TopMemMB")),
                }
            )
    rows.sort(key=lambda r: r["ts"])
    return rows


def parse_net_csv(path: Path | None, ref_dt: datetime) -> dict[str, Any]:
    lan_rows: list[tuple[float, float | None, str]] = []
    all_timeouts = 0
    fast_timeouts_lt100ms = 0
    prev_ts: float | None = None

    if path:
        with open_maybe_gz(path) as f:
            reader = csv.DictReader(f)
            for row in reader:
                ts_raw = row.get("Timestamp") or row.get("Time")
                if not ts_raw:
                    continue
                dt = parse_hms_with_ref(ts_raw, ref_dt)
                if not dt:
                    continue
                t = dt.timestamp()
                target = (row.get("Target") or "").strip().lower()
                rtt = parse_float(row.get("RttMs"))
                status = (row.get("Status") or "").strip()
                is_ok = status in ("Success", "OK")
                if not is_ok and "timedout" in status.lower():
                    all_timeouts += 1
                    if prev_ts is not None and 0 <= (t - prev_ts) < 0.100:
                        fast_timeouts_lt100ms += 1
                prev_ts = t
                if target == "lan":
                    lan_rows.append((t, rtt if (is_ok and rtt is not None and rtt >= 0) else None, status))

    lan_rtts = sorted([r for _, r, _ in lan_rows if r is not None])
    lan_loss = sum(1 for _, r, _ in lan_rows if r is None)
    return {
        "rows": lan_rows,
        "lan_n": len(lan_rows),
        "lan_p95": round(percentile(lan_rtts, 95), 2) if lan_rtts else None,
        "lan_max": round(max(lan_rtts), 2) if lan_rtts else None,
        "lan_loss": lan_loss,
        "icmp_fast_timeout_count": fast_timeouts_lt100ms,
        "all_timeout_count": all_timeouts,
    }


def parse_router_logs(
    ping_path: Path | None, sqm_path: Path | None, meta_path: Path | None
) -> dict[str, Any]:
    start_epoch: float | None = None
    ping_interval = 1.0
    softnet_drop: int | None = None

    if meta_path and meta_path.is_file():
        softnet_vals: list[int] = []
        in_softnet = False
        for ln in meta_path.read_text(encoding="utf-8", errors="replace").splitlines():
            m_ep = re.match(r"^start_epoch=(\d+)", ln.strip())
            if m_ep:
                start_epoch = float(m_ep.group(1))
            m_pi = re.match(r"^ping_interval=([0-9.]+)", ln.strip())
            if m_pi:
                ping_interval = float(m_pi.group(1))
            if "softnet_init" in ln or "softnet_end" in ln or "softnet_stat" in ln:
                in_softnet = True
                continue
            if in_softnet:
                toks = ln.strip().split()
                if len(toks) >= 2 and all(re.match(r"^[0-9a-fA-F]+$", t) for t in toks[:2]):
                    softnet_vals.append(int(toks[1], 16))
                elif ln.startswith("===") or ln.startswith("---") or ln.startswith("end_"):
                    in_softnet = False
        if len(softnet_vals) >= 2 and len(softnet_vals) % 2 == 0:
            half = len(softnet_vals) // 2
            softnet_drop = sum(softnet_vals[half:]) - sum(softnet_vals[:half])

    sqm_wan_first: tuple[int, int] | None = None
    sqm_wan_last: tuple[int, int] | None = None
    sqm_ifb_first: tuple[int, int] | None = None
    sqm_ifb_last: tuple[int, int] | None = None
    sqm_first_ts: float | None = None

    if sqm_path:
        cur_dev = ""
        with open_maybe_gz(sqm_path) as f:
            for raw in f:
                ln = raw.strip()
                m_ts = SQM_TS_RE.match(ln)
                if m_ts:
                    if sqm_first_ts is None:
                        sqm_first_ts = float(m_ts.group(1))
                    cur_dev = ""
                    continue
                if "dev wan" in ln or ln.startswith("--- wan"):
                    cur_dev = "wan"
                    continue
                if "dev ifb4wan" in ln or ln.startswith("--- ifb4wan"):
                    cur_dev = "ifb4wan"
                    continue
                if ln.startswith("qdisc ") and ("root" in ln or "cake" in ln):
                    if not cur_dev:
                        # Legacy router_sqm.log alternates wan (first root qdisc) then ifb4wan (second root qdisc) per TS block.
                        cur_dev = "wan"
                    elif cur_dev == "wan_done":
                        cur_dev = "ifb4wan"
                    continue
                m_sent = SQM_SENT_RE.search(ln)
                if m_sent and cur_dev in ("wan", "ifb4wan"):
                    pair = (int(m_sent.group(1)), int(m_sent.group(2)))
                    if cur_dev == "wan":
                        if sqm_wan_first is None:
                            sqm_wan_first = pair
                        sqm_wan_last = pair
                        cur_dev = "wan_done"
                    else:
                        if sqm_ifb_first is None:
                            sqm_ifb_first = pair
                        sqm_ifb_last = pair
                        cur_dev = "ifb_done"

    if start_epoch is None:
        start_epoch = sqm_first_ts

    r_points: list[tuple[float, float]] = []
    r_rtts: list[float] = []
    max_seq = -1
    tx_count: int | None = None
    rx_count: int | None = None
    if ping_path:
        with open_maybe_gz(ping_path) as f:
            for raw in f:
                m = PING_SEQ_TIME_RE.search(raw)
                if m:
                    seq = int(m.group(1))
                    rtt = float(m.group(2))
                    if seq > max_seq:
                        max_seq = seq
                    r_rtts.append(rtt)
                    if start_epoch is not None:
                        r_points.append((start_epoch + seq * ping_interval, rtt))
                    continue
                ms = PING_SUMMARY_RE.search(raw)
                if ms:
                    tx_count = int(ms.group(1))
                    rx_count = int(ms.group(2))

    r_rtts_sorted = sorted(r_rtts)
    if tx_count is not None and rx_count is not None:
        r_loss = max(0, tx_count - rx_count)
    elif max_seq >= 0:
        r_loss = max(0, (max_seq + 1) - len(r_rtts))
    else:
        r_loss = 0

    return {
        "points": r_points,
        "r_ping_n": len(r_rtts),
        "r_ping_p50": round(percentile(r_rtts_sorted, 50), 2) if r_rtts_sorted else None,
        "r_ping_p95": round(percentile(r_rtts_sorted, 95), 2) if r_rtts_sorted else None,
        "r_ping_max": round(max(r_rtts_sorted), 2) if r_rtts_sorted else None,
        "r_ping_loss": r_loss,
        "sqm_wan_drop": (sqm_wan_last[0] - sqm_wan_first[0]) if (sqm_wan_first and sqm_wan_last) else None,
        "sqm_wan_over": (sqm_wan_last[1] - sqm_wan_first[1]) if (sqm_wan_first and sqm_wan_last) else None,
        "sqm_ifb_drop": (sqm_ifb_last[0] - sqm_ifb_first[0]) if (sqm_ifb_first and sqm_ifb_last) else None,
        "sqm_ifb_over": (sqm_ifb_last[1] - sqm_ifb_first[1]) if (sqm_ifb_first and sqm_ifb_last) else None,
        "softnet_drop": softnet_drop,
    }


def nearest_item(ts_list: list[float], items: list[Any], target_ts: float, max_delta: float) -> Any | None:
    if not ts_list:
        return None
    idx = bisect.bisect_left(ts_list, target_ts)
    best = None
    best_d = max_delta + 1.0
    for j in (idx - 1, idx):
        if 0 <= j < len(ts_list):
            d = abs(ts_list[j] - target_ts)
            if d <= max_delta and d < best_d:
                best_d = d
                best = items[j]
    return best


def window_items(ts_list: list[float], items: list[Any], lo_ts: float, hi_ts: float) -> list[Any]:
    if not ts_list:
        return []
    i0 = bisect.bisect_left(ts_list, lo_ts)
    i1 = bisect.bisect_right(ts_list, hi_ts)
    return items[i0:i1]


def analyze_session(
    session_dir: Path,
    bg_apps: list[str],
    kit_ver_override: str | None = None,
) -> dict[str, Any]:
    meta_path = find_file(session_dir, ["meta.json"])
    session_meta: dict[str, Any] = {}
    if meta_path:
        session_meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))

    ft_path = find_file(session_dir, ["frametime.csv", "frametime.csv.gz", "frametime-extract.csv", "frametime-extract.csv.gz"])
    sys_path = find_file(session_dir, ["system.csv", "system.csv.gz"])
    net_path = find_file(session_dir, ["net.csv", "net.csv.gz"])
    in_path = find_file(session_dir, ["inputs.csv", "inputs.csv.gz"])
    in_meta_path = find_file(session_dir, ["inputs.meta.txt"])
    dpc_path = find_file(session_dir, ["dpcisr.txt", "dpcisr.txt.gz"])
    hf_path = find_file(session_dir, ["hardfaults.txt", "hardfaults.txt.gz"])
    rp_path = find_file(session_dir, ["router_ping.log", "router_ping.log.gz"])
    rsqm_path = find_file(session_dir, ["router_sqm.log", "router_sqm.log.gz"])
    rmeta_path = find_file(session_dir, ["router_meta.txt"])

    # Determine reference wall clock start.
    inputs_data = parse_inputs(in_path, in_meta_path)
    ref_dt = parse_iso_dt(session_meta.get("start_local_iso")) or inputs_data.get("start_wall")
    if ref_dt is None and sys_path:
        with open_maybe_gz(sys_path) as f:
            r = csv.DictReader(f)
            first = next(r, None)
            if first:
                ref_dt = parse_iso_dt(first.get("Timestamp"))
    if ref_dt is None:
        # Derive from directory name like 20261202-211051 or raw-20261202-211051.
        m_dir = re.search(r"(\d{8})-(\d{6})", session_dir.name)
        if m_dir:
            ref_dt = datetime.strptime(m_dir.group(1) + m_dir.group(2), "%Y%m%d%H%M%S").replace(tzinfo=JST)
        else:
            ref_dt = datetime.now(JST)

    session_id = session_meta.get("session_id")
    if not session_id:
        m_dir = re.search(r"(\d{8}-\d{6})", session_dir.name)
        session_id = m_dir.group(1) if m_dir else ref_dt.strftime("%Y%m%d-%H%M%S")

    # Parse frametime.csv
    frames: list[dict[str, Any]] = []
    pm_cols_present: list[str] = []
    pm_cols_used: list[str] = []
    pm_shift_hours = 0.0
    if ft_path:
        with open_maybe_gz(ft_path) as f:
            reader = csv.DictReader(f)
            pm_cols_present = list(reader.fieldnames or [])
            gpu_col = "MsGPUBusy" if "MsGPUBusy" in pm_cols_present else ("MsGPUActive" if "MsGPUActive" in pm_cols_present else None)
            for c in ("MsBetweenPresents", "MsCPUBusy", gpu_col, "MsGPULatency", "PresentMode"):
                if c and c in pm_cols_present:
                    pm_cols_used.append(c)

            first_checked = False
            for row in reader:
                ft = parse_float(row.get("MsBetweenPresents"))
                if ft is None:
                    continue
                t_dt = parse_pm_dt(row.get("TimeInDateTime"))
                c_dt = parse_pm_dt(row.get("CPUStartDateTime"))
                if t_dt is not None and not first_checked:
                    delta_h = (t_dt - ref_dt).total_seconds() / 3600.0
                    if 6.0 <= delta_h <= 12.0:
                        pm_shift_hours = 9.0
                    first_checked = True
                if pm_shift_hours:
                    if t_dt is not None:
                        t_dt -= timedelta(hours=pm_shift_hours)
                    if c_dt is not None:
                        c_dt -= timedelta(hours=pm_shift_hours)

                cpu_busy = parse_float(row.get("MsCPUBusy"))
                if cpu_busy is None and t_dt is not None and c_dt is not None:
                    cpu_busy = (t_dt - c_dt).total_seconds() * 1000.0
                gpu_busy = parse_float(row.get(gpu_col)) if gpu_col else None
                gpu_lat = parse_float(row.get("MsGPULatency"))
                pm_mode = (row.get("PresentMode") or "").strip()
                wall_ts = t_dt.timestamp() if t_dt is not None else None
                frames.append(
                    {
                        "wall_ts": wall_ts,
                        "ft": ft,
                        "cpu_ms": cpu_busy,
                        "gpu_ms": gpu_busy,
                        "gpu_lat": gpu_lat,
                        "pm_mode": pm_mode,
                    }
                )

    sys_rows = parse_system_csv(sys_path, ref_dt)
    sys_ts = [r["ts"] for r in sys_rows]
    net_data = parse_net_csv(net_path, ref_dt)
    lan_ts = [r[0] for r in net_data["rows"]]
    router_data = parse_router_logs(rp_path, rsqm_path, rmeta_path)
    r_ts = [p[0] for p in router_data["points"]]

    # Inputs lookup
    in_events = inputs_data["events"]
    in_ts = [e[0] for e in in_events]
    start_press_ts = inputs_data["start_press_ts"]

    # Determine session play span
    ft_vals = [fr["ft"] for fr in frames]
    ft_sorted = sorted(ft_vals)
    if frames and frames[0]["wall_ts"] is not None and frames[-1]["wall_ts"] is not None:
        play_start = frames[0]["wall_ts"]
        play_end = frames[-1]["wall_ts"]
        dur_s = max(0.001, play_end - play_start)
    elif sys_ts:
        play_start = sys_ts[0]
        play_end = sys_ts[-1]
        dur_s = max(0.001, play_end - play_start)
    else:
        play_start = ref_dt.timestamp()
        play_end = play_start
        dur_s = 0.0

    # 10-second input activity bins (backward-compatible with v2/v3.1 "active" definition)
    bin_counts: dict[int, int] = defaultdict(int)
    for w, _, _ in in_events:
        if play_start <= w <= play_end:
            b = int((w - play_start) // 10.0)
            bin_counts[b] += 1
    total_bins = max(1, int(math.ceil(dur_s / 10.0))) if dur_s > 0 else 1
    active_bins = sum(1 for b in range(total_bins) if bin_counts.get(b, 0) >= 2)
    active_ratio = active_bins / total_bins if in_events else 0.0

    # Pre-scan >50ms spikes to detect the +4.89s (4.70..5.10s) deterministic transition pair.
    spike_frames = [fr for fr in frames if fr["ft"] > 50.0]
    spike_wall_times = [fr["wall_ts"] for fr in spike_frames if fr["wall_ts"] is not None]

    def is_489_pair(wt: float | None) -> bool:
        if wt is None:
            return False
        for other in spike_wall_times:
            d = wt - other
            if 4.70 <= abs(d) <= 5.10:
                return True
        return False

    def classify_spike(fr: dict[str, Any]) -> tuple[int, str, float | None]:
        """Return (active_10s_flag, class_code ['M','T','I'], vram_delta_mb)."""
        wt = fr["wall_ts"]
        if wt is None:
            return (0, "I", None)
        b = int((wt - play_start) // 10.0)
        active_10s = 1 if bin_counts.get(b, 0) >= 2 else 0

        # VRAM transition amplitude in +-8s
        vram_win = [r["vram_mb"] for r in window_items(sys_ts, sys_rows, wt - 8.0, wt + 8.0) if r["vram_mb"] is not None]
        vram_delta = (max(vram_win) - min(vram_win)) if len(vram_win) >= 2 else None

        if not in_events:
            return (0, "I", vram_delta)
        if active_10s == 0:
            return (0, "I", vram_delta)

        # Check transition indicators proved on 20261202 raw data:
        # 1) VRAM shift >= 100 MB in +-8s
        if vram_delta is not None and vram_delta >= 100.0:
            return (1, "T", vram_delta)
        # 2) Within [0, +15s] after a START press
        near_starts = window_items(start_press_ts, start_press_ts, wt - 15.0, wt)
        if near_starts:
            return (1, "T", vram_delta)
        # 3) Deterministic +4.89s match-intro transition pair
        if is_489_pair(wt):
            return (1, "T", vram_delta)
        # 4) Must have active directional lever input (dir != 5) in +-2s for true mid-round combat
        near_in = window_items(in_ts, in_events, wt - 2.0, wt + 2.0)
        has_dir = any(d != 5 for _, d, _ in near_in)
        if not has_dir:
            return (1, "T", vram_delta)
        return (1, "M", vram_delta)

    gt25 = sum(1 for v in ft_vals if v > 25.0)
    gt50 = len(spike_frames)
    gt50_active = 0
    gt50_after60s_active = 0
    gt50_after60s_true_combat = 0
    gt50_after60s_transition = 0
    gt50_cpu_bound = 0
    gt50_gpu_bound = 0
    gt50_pm_fallback = 0
    gt50_gpu_lat_bound = 0

    enriched_spikes: list[dict[str, Any]] = []
    for fr in spike_frames:
        wt = fr["wall_ts"]
        t_rel = (wt - play_start) if wt is not None else 0.0
        active_10s, cls_code, vram_delta = classify_spike(fr)
        if active_10s:
            gt50_active += 1
            if t_rel >= 60.0:
                gt50_after60s_active += 1
                if cls_code == "M":
                    gt50_after60s_true_combat += 1
                elif cls_code == "T":
                    gt50_after60s_transition += 1

        c_ms = fr["cpu_ms"]
        g_ms = fr["gpu_ms"]
        if c_ms is not None and (g_ms is None or c_ms >= g_ms) and c_ms >= 25.0:
            gt50_cpu_bound += 1
        elif g_ms is not None and g_ms >= 25.0:
            gt50_gpu_bound += 1
        if fr["pm_mode"] and fr["pm_mode"] != "Hardware Composed: Independent Flip":
            gt50_pm_fallback += 1
        if fr["gpu_lat"] is not None and fr["gpu_lat"] >= 20.0:
            gt50_gpu_lat_bound += 1

        # Correlate with system.csv (+-5s nearest), net.csv (+-2s), router_ping (+-2s)
        s_near = nearest_item(sys_ts, sys_rows, wt, 5.0) if wt is not None else None
        s_win = window_items(sys_ts, sys_rows, wt - 4.0, wt + 4.0) if wt is not None else []
        disk_peak = max((r["disk_mbs"] for r in s_win if r["disk_mbs"] is not None), default=None)
        lan_win = window_items(lan_ts, net_data["rows"], wt - 2.0, wt + 2.0) if wt is not None else []
        lan_loss_win = any(r is None for _, r, _ in lan_win)
        lan_max_win = max((r for _, r, _ in lan_win if r is not None), default=None)
        rp_win = window_items(r_ts, router_data["points"], wt - 2.0, wt + 2.0) if wt is not None else []
        rp_max_win = max((r for _, r in rp_win), default=None)

        pm_short = ""
        if fr["pm_mode"]:
            if "Independent Flip" in fr["pm_mode"]:
                pm_short = "IFlip"
            elif "Composed: Flip" in fr["pm_mode"]:
                pm_short = "CFlip"
            else:
                pm_short = fr["pm_mode"][:12]

        enriched_spikes.append(
            {
                "t_s": round(t_rel, 1),
                "ft_ms": round(fr["ft"], 1),
                "cpu_ms": round(c_ms, 1) if c_ms is not None else None,
                "gpu_ms": round(g_ms, 1) if g_ms is not None else None,
                "active": active_10s,
                "mem_mb": int(round(s_near["avail_mb"])) if (s_near and s_near["avail_mb"] is not None) else None,
                "cpu_pct": round(s_near["cpu_pct"], 1) if (s_near and s_near["cpu_pct"] is not None) else None,
                "pf_s": int(round(s_near["pf_s"])) if (s_near and s_near["pf_s"] is not None) else None,
                "top_cpu": s_near["top_cpu_proc"] if s_near else "",
                "lan_ms": -1.0 if lan_loss_win else (round(lan_max_win, 1) if lan_max_win is not None else None),
                "r_ping_ms": round(rp_max_win, 1) if rp_max_win is not None else None,
                "cls": cls_code,
                "disk_mbs": round(disk_peak, 1) if disk_peak is not None else None,
                "vram_d_mb": int(round(vram_delta)) if vram_delta is not None else None,
                "gpu_lat_ms": round(fr["gpu_lat"], 1) if fr["gpu_lat"] is not None else None,
                "pm_mode": pm_short,
            }
        )

    # Prioritize t>=60s true combat (M), then t>=60s active (T), then others, capped at 50 rows.
    def spike_priority(sp: dict[str, Any]) -> tuple[int, float]:
        if sp["t_s"] >= 60.0 and sp["cls"] == "M":
            return (0, -sp["ft_ms"])
        if sp["t_s"] >= 60.0 and sp["active"] == 1:
            return (1, -sp["ft_ms"])
        if sp["t_s"] >= 60.0:
            return (2, -sp["ft_ms"])
        return (3, -sp["ft_ms"])

    selected = sorted(enriched_spikes, key=spike_priority)[:50]
    selected.sort(key=lambda sp: sp["t_s"])

    # System aggregates
    def avg_of(vals: list[float]) -> float | None:
        return round(sum(vals) / len(vals), 1) if vals else None

    cpu_vals = [r["cpu_pct"] for r in sys_rows if r["cpu_pct"] is not None]
    gpu_vals = [r["gpu_util"] for r in sys_rows if r["gpu_util"] is not None]
    gtemp_vals = [r["gpu_temp"] for r in sys_rows if r["gpu_temp"] is not None]
    mem_vals = [r["avail_mb"] for r in sys_rows if r["avail_mb"] is not None]
    pf_vals = sorted([r["pf_s"] for r in sys_rows if r["pf_s"] is not None])
    davg_vals = [r["disk_avg_ms"] for r in sys_rows if r["disk_avg_ms"] is not None]
    dmbs_vals = [r["disk_mbs"] for r in sys_rows if r["disk_mbs"] is not None]
    pin_vals = sorted([r["pages_in_s"] for r in sys_rows if r["pages_in_s"] is not None])
    fmem_vals = [r["free_mem_mb"] for r in sys_rows if r["free_mem_mb"] is not None]
    vram_vals = [r["vram_mb"] for r in sys_rows if r["vram_mb"] is not None]

    top_mem_map: dict[str, int] = {}
    for r in sys_rows:
        if r["top_mem_proc"] and r["top_mem_mb"] is not None:
            mb = int(round(r["top_mem_mb"]))
            if mb > top_mem_map.get(r["top_mem_proc"], 0):
                top_mem_map[r["top_mem_proc"]] = mb
    top_mem_procs = [[k, v] for k, v in sorted(top_mem_map.items(), key=lambda kv: -kv[1])[:5]]

    # Correlation summary across t>=60s active spikes (or all spikes if none)
    corr_pool = [sp for sp in enriched_spikes if sp["t_s"] >= 60.0 and sp["active"] == 1]
    if not corr_pool:
        corr_pool = enriched_spikes
    mem_p25 = percentile(sorted(mem_vals), 25) if mem_vals else None
    pf_p90 = percentile(pf_vals, 90) if pf_vals else None

    with_lan_anom = sum(1 for sp in corr_pool if sp["lan_ms"] is not None and (sp["lan_ms"] < 0 or sp["lan_ms"] >= 10.0))
    with_r_anom = sum(1 for sp in corr_pool if sp["r_ping_ms"] is not None and sp["r_ping_ms"] >= 20.0)
    with_mem_or_pf = sum(
        1
        for sp in corr_pool
        if (mem_p25 is not None and sp["mem_mb"] is not None and sp["mem_mb"] <= mem_p25)
        or (pf_p90 is not None and sp["pf_s"] is not None and sp["pf_s"] >= pf_p90)
    )
    with_disk_burst = sum(1 for sp in corr_pool if sp["disk_mbs"] is not None and sp["disk_mbs"] >= 10.0)
    with_bg_cpu = sum(
        1
        for sp in corr_pool
        if sp["top_cpu"] and sp["top_cpu"].lower() not in ("streetfighter6.exe", "dwm.exe", "")
    )

    # DeepTrace (DPC/ISR + hardfaults)
    deep_obj: dict[str, Any] | None = None
    if dpc_path or hf_path:
        deep_obj = {}
        if dpc_path:
            deep_obj["dpcisr"] = parse_dpcisr(dpc_path)
        if hf_path:
            deep_obj["hardfaults"] = parse_hardfaults(hf_path)

    # Frame summary
    dur_min = dur_s / 60.0 if dur_s > 0 else 0.0
    active_min = dur_min * active_ratio
    fps_avg = (1000.0 / (sum(ft_vals) / len(ft_vals))) if ft_vals else 0.0
    ft_agg = {
        "n": len(ft_vals),
        "fps": round(fps_avg, 2),
        "p50": round(percentile(ft_sorted, 50), 2),
        "p95": round(percentile(ft_sorted, 95), 2),
        "p99": round(percentile(ft_sorted, 99), 2),
        "low1_fps": round(low_fps(ft_sorted, 0.01), 2),
        "low01_fps": round(low_fps(ft_sorted, 0.001), 2),
        "max": round(ft_sorted[-1], 2) if ft_sorted else 0.0,
        "gt25": gt25,
        "gt50": gt50,
        "gt50_active": gt50_active,
        "gt50_after60s_active": gt50_after60s_active,
        "gt50_after60s_true_combat": gt50_after60s_true_combat,
        "gt50_after60s_transition": gt50_after60s_transition,
        "gt50_per_min": round(gt50 / dur_min, 2) if dur_min > 0 else 0.0,
        "gt50_active_per_min": round(gt50_active / active_min, 2) if active_min > 0 else 0.0,
        "active_ratio": round(active_ratio, 3),
        "gt50_cpu_bound": gt50_cpu_bound,
        "gt50_gpu_bound": gt50_gpu_bound,
        "gt50_present_mode_fallback": gt50_pm_fallback,
        "gt50_gpu_latency_bound": gt50_gpu_lat_bound,
    }

    sys_agg = {
        "n": len(sys_rows),
        "cpu_avg": avg_of(cpu_vals),
        "cpu_max": round(max(cpu_vals), 1) if cpu_vals else None,
        "gpu_avg": avg_of(gpu_vals),
        "gpu_max": round(max(gpu_vals), 1) if gpu_vals else None,
        "gpu_temp_max": round(max(gtemp_vals), 1) if gtemp_vals else None,
        "mem_avg_mb": int(round(sum(mem_vals) / len(mem_vals))) if mem_vals else None,
        "mem_min_mb": int(round(min(mem_vals))) if mem_vals else None,
        "free_mem_min_mb": int(round(min(fmem_vals))) if fmem_vals else None,
        "vram_max_mb": int(round(max(vram_vals))) if vram_vals else None,
        "pf_s_p95": int(round(percentile(pf_vals, 95))) if pf_vals else None,
        "pf_s_max": int(round(max(pf_vals))) if pf_vals else None,
        "pages_in_p95": round(percentile(pin_vals, 95), 1) if pin_vals else None,
        "pages_in_max": round(max(pin_vals), 1) if pin_vals else None,
        "disk_avg_ms_max": round(max(davg_vals), 2) if davg_vals else None,
        "disk_mbs_max": round(max(dmbs_vals), 1) if dmbs_vals else None,
        "top_mem_procs": top_mem_procs,
    }

    net_agg = {
        "lan_n": net_data["lan_n"],
        "lan_p95": net_data["lan_p95"],
        "lan_max": net_data["lan_max"],
        "lan_loss": net_data["lan_loss"],
        "icmp_fast_timeout_bug": net_data["icmp_fast_timeout_count"],
        "r_ping_n": router_data["r_ping_n"],
        "r_ping_p50": router_data["r_ping_p50"],
        "r_ping_p95": router_data["r_ping_p95"],
        "r_ping_max": router_data["r_ping_max"],
        "r_ping_loss": router_data["r_ping_loss"],
        "sqm_wan_drop": router_data["sqm_wan_drop"],
        "sqm_wan_over": router_data["sqm_wan_over"],
        "sqm_ifb_drop": router_data["sqm_ifb_drop"],
        "sqm_ifb_over": router_data["sqm_ifb_over"],
        "softnet_drop": router_data["softnet_drop"],
    }

    raw_sha256: dict[str, str] = {}
    for label, p in [
        ("frametime.csv", ft_path),
        ("system.csv", sys_path),
        ("net.csv", net_path),
        ("inputs.csv", in_path),
        ("router_ping.log", rp_path),
        ("router_sqm.log", rsqm_path),
        ("dpcisr.txt", dpc_path),
        ("hardfaults.txt", hf_path),
    ]:
        if p and p.is_file():
            raw_sha256[label] = sha256_file(p)

    spike_cols = [
        "t_s", "ft_ms", "cpu_ms", "gpu_ms", "active",
        "mem_mb", "cpu_pct", "pf_s", "top_cpu", "lan_ms", "r_ping_ms",
        "cls", "disk_mbs", "vram_d_mb", "gpu_lat_ms", "pm_mode",
    ]
    spike_rows = [[sp[c] for c in spike_cols] for sp in selected]

    deep_flag = bool(session_meta.get("deep_trace", deep_obj is not None))
    mode_str = session_meta.get("mode", "deep" if deep_flag else "light")
    now_iso = datetime.now(JST).isoformat(timespec="seconds")
    summary_ja = (
        f"SF6セッション {session_id}（{round(dur_min, 1)}分, {mode_str}）のv3.1自動集計完了。"
        f"50ms超 {gt50}件（t>=60s戦闘推定 {gt50_after60s_active}件中、真の戦闘中M={gt50_after60s_true_combat}件 / 遷移T={gt50_after60s_transition}件）。\n"
        f"LANロス {net_data['lan_loss']}/{net_data['lan_n']}、ルーターpingロス {router_data['r_ping_loss']}/{router_data['r_ping_n']}、空きメモリ最小 {sys_agg['mem_min_mb']}MB。"
    )

    # Infer measurement-time kit_ver / probe_type separately from parser_ver (AGY-REV-02).
    is_v3_sys = False
    if sys_path:
        with open_maybe_gz(sys_path) as f:
            hdr = f.readline()
            is_v3_sys = hdr.startswith("Timestamp,")
    inferred_kit_ver = kit_ver_override or session_meta.get("kit_ver") or ("v3.1" if is_v3_sys else "v2")
    inferred_probe_type = session_meta.get("probe_type") or ("native_exe" if is_v3_sys else "powershell_v2")

    # Inherit bg_apps from meta.json when CLI --bg-apps was omitted (AGY-REV-01).
    effective_bg_apps = list(bg_apps)
    if not effective_bg_apps and isinstance(session_meta.get("bg_apps"), list):
        effective_bg_apps = [str(x) for x in session_meta["bg_apps"] if str(x).strip()]

    return {
        "schema": "exchange/1",
        "kind": "task",
        "task_id": f"sf6-coaching-{session_id}",
        "from": "Muse",
        "to": "gemini",
        "project": "sf6-coaching",
        "created_at": now_iso,
        "summary_ja": summary_ja,
        "objective": "AI自動共有セッションデータの独立評価（遅延・真の戦闘中スパイク原因切り分けと前回比）",
        "inputs": [],
        "constraints": ["レビューのみ。実装・本番変更は行わない"],
        "acceptance": [
            "真の戦闘中スパイク（Class M）と遷移スパイク（Class T）を分離して評価している",
            "前回セッション比較と次回提案が数値根拠付きで示されている",
        ],
        "reply_to": "replies/sf6-coaching/",
        "meta": {
            "session_id": session_id,
            "start": ref_dt.isoformat(timespec="seconds"),
            "dur_s": round(dur_s, 1),
            "mode": mode_str,
            "deep_trace": deep_flag,
            "kit_ver": inferred_kit_ver,
            "parser_ver": "v3.1",
            "probe_type": inferred_probe_type,
            "cpu_count": session_meta.get("cpu_count", 12),
            "bg_apps": effective_bg_apps,
            "pm_cols_used": pm_cols_used,
            "pm_shift_corrected_h": pm_shift_hours,
        },
        "agg": {
            "ft": ft_agg,
            "sys": sys_agg,
            "net": net_agg,
            "deep": deep_obj,
        },
        "spike_cols": spike_cols,
        "spikes": spike_rows,
        "correlation": {
            "spikes_checked": len(corr_pool),
            "class_m_true_combat": sum(1 for sp in corr_pool if sp["cls"] == "M"),
            "class_t_transition": sum(1 for sp in corr_pool if sp["cls"] == "T"),
            "with_lan_anomaly": with_lan_anom,
            "with_router_anomaly": with_r_anom,
            "with_mem_dip_or_pf_spike": with_mem_or_pf,
            "with_disk_burst_ge10mbs": with_disk_burst,
            "with_bg_cpu_proc": with_bg_cpu,
        },
        "raw_sha256": raw_sha256,
    }


def default_out_path(session_dir: Path, session_id: str) -> Path:
    m = re.match(r"^(\d{4})(\d{2})(\d{2})-(\d{6})$", session_id)
    if m:
        fname = f"{m.group(1)}-{m.group(2)}-{m.group(3)}-session-{m.group(4)}.task.json"
    else:
        today = datetime.now(JST).strftime("%Y-%m-%d")
        slug = re.sub(r"[^a-zA-Z0-9_-]", "-", session_id)
        fname = f"{today}-session-{slug}.task.json"
    return session_dir / fname


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Analyze SF6 session directory and emit v3.1 AI task JSON.")
    p.add_argument("--session-dir", required=True, help="Path to session directory")
    p.add_argument("--out", default="", help="Output .task.json path (default: <session-dir>/YYYY-MM-DD-session-HHMMSS.task.json)")
    p.add_argument("--bg-apps", default="", help="Comma-separated background apps (e.g. chrome,discord)")
    p.add_argument("--kit-ver", default="", help="Override kit_ver in meta")
    p.add_argument("--pretty", action="store_true", help="Pretty-print JSON (default: compact to keep <15KB)")
    args = p.parse_args(argv)

    session_dir = Path(args.session_dir)
    if not session_dir.is_dir():
        print(f"ERROR: session directory not found: {session_dir}", file=sys.stderr)
        return 2

    bg_apps = [a.strip() for a in args.bg_apps.split(",") if a.strip()]
    result = analyze_session(session_dir, bg_apps=bg_apps, kit_ver_override=args.kit_ver or None)
    out_path = Path(args.out) if args.out else default_out_path(session_dir, result["meta"]["session_id"])
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if args.pretty:
        text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    else:
        text = json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n"
    out_path.write_text(text, encoding="utf-8")
    size_kb = out_path.stat().st_size / 1024.0
    print(f"Wrote {out_path} ({size_kb:.2f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
