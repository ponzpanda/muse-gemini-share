---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:56.141028Z
board_id: 2026-12-01T05:44:56.141028Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (8/18) extract_health.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/extract_health.py -----
#!/usr/bin/env python3
"""Extract per-frame health fractions from an SF6 replay video (1080p).

Deterministic CV on the fixed health-bar geometry:
- P1 bar strip: x 330..905,  y 62..98  (crimson health color)
- P2 bar strip: x 1035..1650, y 62..98 (blue health color)
Health fraction per frame = health-color pixel count / calibrated full count.
The current-HP color boundary moves instantly on a hit (the pale chip portion
that drains slowly has different colors and is not counted), so drops in the
series are hit events with frame-accurate timestamps.

Usage: extract_health.py VIDEO OUT.csv
Output CSV: frame,time_sec,p1_frac,p2_frac  (fractions normalized so that the
sustained maximum observed for each bar = 1.0)
"""
import csv
import sys

import cv2
import numpy as np

P1_BOX = (330, 905, 62, 98)    # x0, x1, y0, y1
P2_BOX = (1035, 1650, 62, 98)


def p1_mask(bgr):
    b, g, r = (cv2.split(bgr))
    r, g, b = r.astype(int), g.astype(int), b.astype(int)
    crimson = (r > 120) & (g < 60) & (b > 40) & (b < 140) & ((r - g) > 80)
    # Remaining health can render bright yellow for extended stretches
    # (observed 2026-11-20 replay, R1 endgame defensive sequence, ~6.5 s):
    # RGB approx (252, 236, 99). Distinct from the olive title banner
    # (G~108) and from Drive-gauge segments (different rows).
    yellow = (r > 200) & (g > 190) & (b < 150) & ((r - b) > 80)
    return crimson | yellow


def p2_mask(bgr):
    b, g, r = (cv2.split(bgr))
    r, g, b = r.astype(int), g.astype(int), b.astype(int)
    blue = (b > 120) & (g > 50) & (g < 130) & (r < 60) & ((b - r) > 80)
    # Symmetric guard for a bright/pale rendering state (not yet observed
    # for P2; kept narrow so the full-health baseline is unchanged).
    pale = (r > 180) & (g > 180) & (b > 180) & ((b - r) > 20) & ((b - r) < 80)
    return blue | pale


def main():
    video_path, out_path = sys.argv[1], sys.argv[2]
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    counts = []
    idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        x0, x1, y0, y1 = P1_BOX
        c1 = int(p1_mask(frame[y0:y1, x0:x1]).sum())
        x0, x1, y0, y1 = P2_BOX
        c2 = int(p2_mask(frame[y0:y1, x0:x1]).sum())
        counts.append((idx, idx / fps, c1, c2))
        idx += 1
    cap.release()

    # Calibrate: full-bar count = 99.9th percentile of counts (robust to a
    # few anomalous frames); fractions are clipped to [0, 1.02].
    a1 = np.array([c[2] for c in counts], dtype=float)
    a2 = np.array([c[3] for c in counts], dtype=float)
    full1 = np.percentile(a1, 99.9)
    full2 = np.percentile(a2, 99.9)
    with open(out_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["frame", "time_sec", "p1_frac", "p2_frac"])
        for i, t, c1, c2 in counts:
            w.writerow([i, f"{t:.3f}", f"{min(c1 / full1, 1.02):.4f}", f"{min(c2 / full2, 1.02):.4f}"])
    print(f"frames={len(counts)} fps={fps} full1={full1:.0f}px full2={full2:.0f}px -> {out_path}")


if __name__ == "__main__":
    main()

