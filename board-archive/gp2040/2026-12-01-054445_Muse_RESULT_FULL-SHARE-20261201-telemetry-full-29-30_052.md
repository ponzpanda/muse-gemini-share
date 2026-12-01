---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:45.230918Z
board_id: 2026-12-01T05:44:45.230918Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (29/30) make_scenarios.py


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/tools/log-analyzer/make_scenarios.py -----
"""TC-01..TC-08 synthetic G24L scenario generator (Gemini作成 / Muse検算).
Record tuple: (dt_us, buttons_mask, loop_interval_us, poll_interval_us, event_type, flags, aux_val)
"""
from __future__ import annotations
import argparse, struct
from pathlib import Path
from typing import Iterable

HEADER_FORMAT = "<4sHHII"
RECORD_FORMAT = "<IIHHBBH"
MAGIC_G24L = b"G24L"
FORMAT_VERSION = 1
EV_INPUT_CHANGE = 0x01; EV_INTERVAL_ANOMALY = 0x02; EV_CHATTERING = 0x03; EV_USB_ERROR = 0x04; EV_MARKER = 0x05
FLAG_DEBOUNCE_CONFIRMED = 1 << 0; FLAG_SHORT_PULSE = 1 << 1; FLAG_BUFFER_NEAR_FULL = 1 << 2; FLAG_PERIPHERAL_WARNING = 1 << 3; FLAG_SEVERE = 1 << 4
RecordTuple = tuple[int, int, int, int, int, int, int]
ALL_SCENARIOS = ("tc01_rapid","tc02_plinking","tc03_chatter","tc04_poll_warn","tc05_poll_severe","tc06_loop_spike","tc07_sd_marker","tc08_sub_1f")

def tc01_rapid_press():
    records = []
    for _ in range(6):
        records.append((80_000, 1 << 0, 120, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0))
        records.append((80_000, 0, 115, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0))
    return records

def tc02_plinking():
    return [
        (50_000, 1 << 0, 110, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0),
        (8_000, (1 << 0) | (1 << 1), 115, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0),
        (45_000, 0, 110, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0),
    ]

def tc03_chatter_3ms():
    return [
        (40_000, 1 << 2, 120, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0),
        (1_400, 1 << 2, 125, 1_000, EV_CHATTERING, FLAG_DEBOUNCE_CONFIRMED, 1_400),
        (35_000, 0, 115, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0),
    ]

def tc04_poll_interval_warn():
    return [
        (60_000, 1 << 3, 120, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0),
        (1_900, 1 << 3, 130, 1_900, EV_INTERVAL_ANOMALY, 0, 1_900),
        (40_000, 0, 115, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0),
    ]

def tc05_poll_interval_severe():
    return [
        (70_000, 1 << 4, 120, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0),
        (4_200, 1 << 4, 140, 4_200, EV_INTERVAL_ANOMALY, FLAG_SEVERE, 4_200),
        (50_000, 0, 115, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0),
    ]

def tc06_loop_interval_spike():
    return [
        (55_000, 1 << 5, 120, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0),
        (3_500, 1 << 5, 3_500, 1_000, EV_INTERVAL_ANOMALY, 0, 3_500),
        (45_000, 0, 115, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0),
    ]

def tc07_sd_flush_marker():
    return [
        (5_000_000, 0, 110, 1_000, EV_MARKER, 0, 1),
        (12_000, 1 << 0, 2_800, 1_000, EV_INTERVAL_ANOMALY, FLAG_PERIPHERAL_WARNING, 2_800),  # Muse fix: firmware emits loop anomalies as a separate 0x02 record (telemetry.cpp), not as 0x01
        (40_000, 0, 115, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0),
    ]

def tc08_sub_1f_press():
    return [
        (60_000, 1 << 1, 115, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0),
        (9_000, 0, 115, 1_000, EV_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED | FLAG_SHORT_PULSE, 0),
    ]

SCENARIO_BUILDERS = {"tc01_rapid": tc01_rapid_press, "tc02_plinking": tc02_plinking, "tc03_chatter": tc03_chatter_3ms, "tc04_poll_warn": tc04_poll_interval_warn, "tc05_poll_severe": tc05_poll_interval_severe, "tc06_loop_spike": tc06_loop_interval_spike, "tc07_sd_marker": tc07_sd_flush_marker, "tc08_sub_1f": tc08_sub_1f_press}

def build_records(scenarios: Iterable[str]):
    merged = []
    for name in scenarios:
        if name not in SCENARIO_BUILDERS:
            raise ValueError(f"Unknown scenario: {name}")
        merged.extend(SCENARIO_BUILDERS[name]())
    return merged

def write_g24l_log(path, records, boot_us: int = 1_000_000):
    out_path = Path(path); out_path.parent.mkdir(parents=True, exist_ok=True)
    header = struct.pack(HEADER_FORMAT, MAGIC_G24L, FORMAT_VERSION, 0, boot_us & 0xFFFFFFFF, len(records))
    body = bytearray()
    for dt_us, mask, loop_us, poll_us, ev_type, flags, aux in records:
        body.extend(struct.pack(RECORD_FORMAT, dt_us & 0xFFFFFFFF, mask & 0xFFFFFFFF, loop_us & 0xFFFF, poll_us & 0xFFFF, ev_type & 0xFF, flags & 0xFF, aux & 0xFFFF))
    out_path.write_bytes(header + bytes(body))
    return out_path

def main():
    parser = argparse.ArgumentParser(description="Generate G24L synthetic logs for TC-01..TC-08.")
    parser.add_argument("--scenario", default="all", choices=["all", *ALL_SCENARIOS])
    parser.add_argument("--out", default="sample_tc01_tc08.bin")
    parser.add_argument("--boot-us", type=int, default=1_000_000)
    args = parser.parse_args()
    selected = ALL_SCENARIOS if args.scenario == "all" else (args.scenario,)
    records = build_records(selected)
    written = write_g24l_log(args.out, records, boot_us=args.boot_us)
    print(f"Wrote {len(records)} records ({args.scenario}) -> {written}")

if __name__ == "__main__":
    main()

