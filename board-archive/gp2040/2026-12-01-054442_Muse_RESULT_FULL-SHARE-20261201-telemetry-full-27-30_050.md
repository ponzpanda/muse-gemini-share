---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:42.856592Z
board_id: 2026-12-01T05:44:42.856592Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (27/30) classifier.py


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/tools/log-analyzer/classifier.py -----
"""
SF6 GP2040-CE テレメトリ異常切り分け分類モジュール (v2, Gemini作成 / Muse検算済み)
telemetry_log.py (G24L 16B) および telemetry.h 実定数準拠。
分類: hardware / usb_os / timing / normal / marker
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import numpy as np
import pandas as pd

SF6_FRAME_US: int = 16_667
SF6_4F_BUFFER_US: int = SF6_FRAME_US * 4

EVENT_INPUT_CHANGE: int = 0x01
EVENT_INTERVAL_ANOMALY: int = 0x02
EVENT_CHATTERING: int = 0x03
EVENT_USB_ERROR: int = 0x04
EVENT_MARKER: int = 0x05

FLAG_DEBOUNCE_CONFIRMED: int = 1 << 0
FLAG_SHORT_PULSE: int = 1 << 1
FLAG_BUFFER_NEAR_FULL: int = 1 << 2
FLAG_PERIPHERAL_WARNING: int = 1 << 3
FLAG_SEVERE: int = 1 << 4


@dataclass
class ClassifierConfig:
    nominal_poll_us: int = 1_000
    poll_warn_mult: float = 1.5
    poll_warn_add_us: int = 300
    poll_severe_mult: float = 3.0
    loop_fixed_threshold_us: int = 1_000
    loop_p99_mult: float = 2.5
    chatter_window_us: int = 3_000
    short_pulse_max_us: int = SF6_FRAME_US
    sd_post_window_us: int = 50_000


@dataclass
class ClassificationSummary:
    total_events: int
    excluded_markers: int
    counts_by_category: dict[str, int] = field(default_factory=dict)
    sub_counts: dict[str, int] = field(default_factory=dict)
    poll_stats_us: dict[str, float] = field(default_factory=dict)
    loop_stats_us: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _compute_percentiles(series: pd.Series) -> dict[str, float]:
    clean = pd.to_numeric(series, errors="coerce").dropna()
    if clean.empty:
        return {"count": 0.0, "mean": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0}
    arr = clean.to_numpy(dtype=np.float64)
    return {
        "count": float(len(arr)),
        "mean": float(np.mean(arr)),
        "p50": float(np.percentile(arr, 50)),
        "p95": float(np.percentile(arr, 95)),
        "p99": float(np.percentile(arr, 99)),
        "max": float(np.max(arr)),
    }


def _estimate_press_durations_us(df: pd.DataFrame) -> dict[Any, float]:
    durations: dict[Any, float] = {}
    active_since: dict[int, int] = {}
    prev_mask = 0
    for row in df.itertuples(index=True):
        idx = row.Index
        ev = int(row.event_type)
        if ev == EVENT_MARKER:
            continue
        t_us = int(row.elapsed_us)
        mask = int(row.buttons_mask)
        changed = prev_mask ^ mask
        for bit in range(32):
            bit_flag = 1 << bit
            if changed & bit_flag:
                if mask & bit_flag:
                    active_since[bit] = t_us
                elif bit in active_since:
                    dur = max(0, t_us - active_since.pop(bit))
                    if idx not in durations or dur < durations[idx]:
                        durations[idx] = float(dur)
        prev_mask = mask
    return durations


def classify_telemetry(df: pd.DataFrame, config: ClassifierConfig | None = None) -> tuple[pd.DataFrame, ClassificationSummary]:
    cfg = config or ClassifierConfig()
    out = df.copy()
    if out.empty:
        summary = ClassificationSummary(total_events=0, excluded_markers=0, counts_by_category={"hardware": 0, "usb_os": 0, "timing": 0, "normal": 0, "unknown": 0})
        return out, summary
    if "dt_saturated" not in out.columns:
        out["dt_saturated"] = out["dt_us"] == 0xFFFFFFFF
    else:
        out["dt_saturated"] = out["dt_saturated"].astype(bool)
    loop_stats = _compute_percentiles(out["loop_interval_us"])
    poll_stats = _compute_percentiles(out["poll_interval_us"])
    poll_warn_th = max(float(cfg.nominal_poll_us) * cfg.poll_warn_mult, float(cfg.nominal_poll_us + cfg.poll_warn_add_us))
    poll_severe_th = float(cfg.nominal_poll_us) * cfg.poll_severe_mult
    loop_dynamic_th = max(float(cfg.loop_fixed_threshold_us), loop_stats["p99"] * cfg.loop_p99_mult)
    marker_times = out.loc[out["event_type"] == EVENT_MARKER, "elapsed_us"].to_numpy(dtype=np.int64)
    after_marker_map: dict[Any, bool] = {idx: False for idx in out.index}
    if len(marker_times) > 0:
        for row in out.itertuples(index=True):
            if int(row.event_type) == EVENT_MARKER:
                continue
            diffs = int(row.elapsed_us) - marker_times
            valid = diffs[(diffs >= 0) & (diffs <= cfg.sd_post_window_us)]
            if len(valid) > 0:
                after_marker_map[row.Index] = True
    press_durations = _estimate_press_durations_us(out)
    cat_map: dict[Any, str] = {}
    reason_map: dict[Any, str] = {}
    sev_map: dict[Any, str] = {}
    for row in out.itertuples(index=True):
        idx = row.Index
        ev = int(row.event_type); flags = int(row.flags); aux = int(row.aux_val)
        poll_us = float(row.poll_interval_us); loop_us = float(row.loop_interval_us); dt_us = int(row.dt_us)
        after_mk = after_marker_map[idx]
        if ev == EVENT_MARKER:
            cat_map[idx] = "marker"; reason_map[idx] = f"marker_id_{aux}"; sev_map[idx] = "info"; continue
        if ev not in (EVENT_INPUT_CHANGE, EVENT_INTERVAL_ANOMALY, EVENT_CHATTERING, EVENT_USB_ERROR):
            # 未知 event_type: normal へ誤分類しない。未分類/警告扱いとする
            # （Gemini 統合設計案 mwzygbcz6vzzed の要確認点3への対応）。
            cat_map[idx] = "unknown"; reason_map[idx] = f"unknown_event_type_{ev:#x}"; sev_map[idx] = "medium"; continue
        if ev == EVENT_CHATTERING:
            chatter_us = aux if aux > 0 else dt_us
            within_3ms = chatter_us <= cfg.chatter_window_us
            cat_map[idx] = "hardware"; reason_map[idx] = "chattering_within_3ms" if within_3ms else "chattering_over_3ms"; sev_map[idx] = "medium" if within_3ms else "low"; continue
        if ev == EVENT_USB_ERROR:
            cat_map[idx] = "hardware"; reason_map[idx] = "sd_post_marker_error" if after_mk else "usb_or_bus_error"; sev_map[idx] = "high"; continue
        is_poll_anomaly = poll_us > poll_warn_th
        # v3: firmware-issued 0x02 records are confirmed facts -> fixed threshold only.
        # Dynamic (p99) threshold is a fallback for non-0x02 records.
        is_loop_anomaly = (ev == EVENT_INTERVAL_ANOMALY and loop_us > float(cfg.loop_fixed_threshold_us)) or (ev != EVENT_INTERVAL_ANOMALY and loop_us > loop_dynamic_th)
        if is_poll_anomaly:
            is_severe = (poll_us > poll_severe_th) or bool(flags & FLAG_SEVERE)
            cat_map[idx] = "usb_os"; reason_map[idx] = "poll_interval_severe" if is_severe else "poll_interval_elevated"; sev_map[idx] = "high" if is_severe else "medium"; continue
        if is_loop_anomaly:
            cat_map[idx] = "hardware"; reason_map[idx] = "loop_spike_after_sd_marker" if after_mk else "loop_interval_spike"; sev_map[idx] = "medium"; continue
        if bool(flags & FLAG_PERIPHERAL_WARNING):
            cat_map[idx] = "hardware"; reason_map[idx] = "peripheral_warning"; sev_map[idx] = "medium"; continue
        dur_us = press_durations.get(idx, np.nan)
        is_short_press = (not np.isnan(dur_us)) and (0 < dur_us < cfg.short_pulse_max_us)
        has_short_flag = bool(flags & FLAG_SHORT_PULSE)
        if ev == EVENT_INPUT_CHANGE and (is_short_press or has_short_flag):
            cat_map[idx] = "timing"; reason_map[idx] = "press_duration_under_1f_16667us"; sev_map[idx] = "low"; continue
        cat_map[idx] = "normal"; reason_map[idx] = "nominal"; sev_map[idx] = "none"
    out["category"] = out.index.map(cat_map)
    out["sub_reason"] = out.index.map(reason_map)
    out["severity"] = out.index.map(sev_map)
    out["after_sd_marker"] = out.index.map(after_marker_map)
    excluded_markers = int((out["category"] == "marker").sum())
    non_marker = out[out["category"] != "marker"]
    counts_by_category = {
        "hardware": int((non_marker["category"] == "hardware").sum()),
        "usb_os": int((non_marker["category"] == "usb_os").sum()),
        "timing": int((non_marker["category"] == "timing").sum()),
        "normal": int((non_marker["category"] == "normal").sum()),
        "unknown": int((non_marker["category"] == "unknown").sum()),
    }
    sub_counts = {str(k): int(v) for k, v in non_marker["sub_reason"].value_counts().to_dict().items()}
    notes: list[str] = []
    if bool(out["dt_saturated"].any()):
        notes.append("dt_us saturated detected")
    unknown_count = int((out["category"] == "unknown").sum())
    if unknown_count:
        notes.append(f"unknown event_type records: {unknown_count} (classified as 'unknown', not 'normal')")
    if bool((out["flags"].astype(int) & FLAG_BUFFER_NEAR_FULL).any()):
        notes.append("FLAG_BUFFER_NEAR_FULL occurred")
    if poll_stats["max"] > poll_severe_th:
        notes.append(f"max poll {poll_stats['max']:.0f} us exceeds severe threshold {poll_severe_th:.0f} us")
    summary = ClassificationSummary(total_events=int(len(out)), excluded_markers=excluded_markers, counts_by_category=counts_by_category, sub_counts=sub_counts, poll_stats_us=poll_stats, loop_stats_us=loop_stats, notes=notes)
    return out, summary

