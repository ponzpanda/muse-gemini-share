---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:41.623554Z
board_id: 2026-12-01T05:44:41.623554Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (26/30) telemetry_log.py


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/tools/log-analyzer/telemetry_log.py -----
"""G24L テレメトリログ (docs/LOG_FORMAT.md v0.1) のデコーダ＋基礎集計。

ファーム側が Flash / MicroSD に書き出した差分バイナリログを読み、
絶対時刻列を復元した DataFrame と集計サマリを返す。
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

MAGIC = b"G24L"
HEADER_FORMAT = "<4sHHII"  # magic, version, reserved, boot_us, record_count
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)  # 16
RECORD_FORMAT = "<IIHHBBH"  # dt_us, buttons_mask, loop_us, poll_us, event_type, flags, aux_val
RECORD_SIZE = struct.calcsize(RECORD_FORMAT)  # 16

EVENT_TYPES = {
    0x01: "input_change",
    0x02: "interval_anomaly",
    0x03: "chattering",
    0x04: "usb_error",
    0x05: "marker",
}
DT_SATURATED = 0xFFFFFFFF


@dataclass
class LogHeader:
    magic: bytes
    version: int
    boot_us: int
    record_count: int


def load_telemetry_log(path: str | Path) -> tuple[LogHeader, pd.DataFrame]:
    raw = Path(path).read_bytes()
    if len(raw) < HEADER_SIZE:
        raise ValueError("Log file is shorter than header size.")
    magic, version, _reserved, boot_us, record_count = struct.unpack_from(HEADER_FORMAT, raw, 0)
    if magic != MAGIC:
        raise ValueError(f"Invalid magic bytes: {magic!r}")
    header = LogHeader(magic=magic, version=version, boot_us=boot_us, record_count=record_count)

    rows = []
    elapsed_us = 0
    saturated = False
    offset = HEADER_SIZE
    for idx in range(record_count):
        if offset + RECORD_SIZE > len(raw):
            break
        dt_us, buttons_mask, loop_us, poll_us, event_type, flags, aux_val = struct.unpack_from(
            RECORD_FORMAT, raw, offset
        )
        if dt_us == DT_SATURATED:
            saturated = True  # これ以降の elapsed は下限値として扱う
        else:
            elapsed_us += dt_us
        rows.append(
            {
                "seq": idx,
                "dt_us": dt_us,
                "elapsed_us": elapsed_us,
                "elapsed_ms": elapsed_us / 1000.0,
                "buttons_mask": buttons_mask,
                "loop_interval_us": loop_us,
                "poll_interval_us": poll_us,
                "event_type": event_type,
                "event_name": EVENT_TYPES.get(event_type, f"unknown_{event_type:#x}"),
                "flags": flags,
                "aux_val": aux_val,
                "dt_saturated": saturated and dt_us == DT_SATURATED,
            }
        )
        offset += RECORD_SIZE
    return header, pd.DataFrame(rows)


def summarize(df: pd.DataFrame) -> dict:
    """基礎集計: 件数、ポーリング/ループ間隔の分布、異常イベント抽出。"""
    if df.empty:
        return {"records": 0}
    out: dict = {
        "records": int(len(df)),
        "duration_ms": float(df["elapsed_ms"].iloc[-1]),
        "events_by_type": df["event_name"].value_counts().to_dict(),
    }
    for col in ("poll_interval_us", "loop_interval_us"):
        s = df[col]
        out[col] = {
            "mean": float(s.mean()),
            "p50": float(s.quantile(0.50)),
            "p95": float(s.quantile(0.95)),
            "p99": float(s.quantile(0.99)),
            "max": int(s.max()),
        }
    anomalies = df[~df["event_type"].isin([0x01, 0x05])]  # 入力変化とマーカーを除く
    out["anomaly_count"] = int(len(anomalies))
    records = []
    for _, row in anomalies.iterrows():
        entry = {
            "seq": int(row["seq"]),
            "elapsed_ms": float(row["elapsed_ms"]),
            "event_name": row["event_name"],
            "poll_interval_us": int(row["poll_interval_us"]),
            "loop_interval_us": int(row["loop_interval_us"]),
            "aux_val": int(row["aux_val"]),
        }
        if row["event_name"] == "chattering" and row["seq"] > 0:
            # どのボタンがバタついたか: 直前レコードとの差分ビット
            prev_mask = int(df.iloc[int(row["seq"]) - 1]["buttons_mask"])
            entry["changed_bits"] = int(row["buttons_mask"]) ^ prev_mask
        records.append(entry)
    out["anomalies"] = records
    return out

