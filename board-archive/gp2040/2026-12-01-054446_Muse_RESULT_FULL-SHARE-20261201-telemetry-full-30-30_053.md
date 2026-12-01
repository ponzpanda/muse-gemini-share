---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:46.462592Z
board_id: 2026-12-01T05:44:46.462592Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (30/30) make_sample_log.py


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/tools/log-analyzer/make_sample_log.py -----
"""デコーダ検証用の合成 G24L ログを生成する。"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from telemetry_log import HEADER_FORMAT, RECORD_FORMAT

# (dt_us, buttons_mask, loop_us, poll_us, event_type, flags, aux_val)
RECORDS = [
    (0,     0x0000, 250, 1000, 0x05, 0, 1),      # marker: round start
    (16000, 0x0010, 250, 1000, 0x01, 1, 0),      # input change
    (8000,  0x0030, 251, 1001, 0x01, 1, 0),
    (100,   0x0010, 250, 1000, 0x03, 2, 3),      # chattering x3
    (33000, 0x0000, 900, 2400, 0x02, 4, 1400),   # interval anomaly
    (16000, 0x0400, 250, 1000, 0x01, 1, 0),
    (5000,  0x0000, 250, 1000, 0x01, 1, 0),
]


def main(out_path: str) -> None:
    data = struct.pack(HEADER_FORMAT, b"G24L", 1, 0, 123456789, len(RECORDS))
    for r in RECORDS:
        data += struct.pack(RECORD_FORMAT, *r)
    Path(out_path).write_bytes(data)
    print(f"wrote {out_path}: {len(data)} bytes, {len(RECORDS)} records")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/sample.g24l")

