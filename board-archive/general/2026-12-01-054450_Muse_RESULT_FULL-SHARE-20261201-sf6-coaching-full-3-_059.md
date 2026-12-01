---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:50.112754Z
board_id: 2026-12-01T05:44:50.112754Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (3/18) extract_rows.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/extract_rows.py -----
#!/usr/bin/env python3
"""Extract finalized input-display rows from an SF6 replay video.

The replay input list scrolls down by one row pitch (34 px) each time a new
input is registered; the newest entry is the TOP slot and its held-frame
counter keeps counting until the next input arrives. So a row is captured
(final counter) at the moment it leaves slot 0, i.e. in the frame where a
scroll is detected, at slot k.

Usage: extract_rows.py VIDEO T_START T_END OUTDIR [--side p1|p2]
Writes row PNGs (0001.png ...) and manifest.csv (seq,frame,time_s,slot).
"""
import sys, os, csv
import cv2
import numpy as np

PITCH = 34
# P1 geometry (measured on 1920x1080): slots' icon centers y = 245 + 34*k
P1 = dict(strip=(88, 132), band=(40, 310), top_center=245)
# P2 geometry is measured separately; placeholder filled by --calibrate later.
P2 = dict(strip=(1788, 1832), band=(1610, 1880), top_center=245)


def slot_crop(frame, geom, k):
    y = geom["top_center"] + PITCH * k
    x0, x1 = geom["band"]
    return frame[y - 16:y + 17, x0:x1]


def main():
    video, t0, t1, outdir = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4]
    side = "p1"
    if "--side" in sys.argv:
        side = sys.argv[sys.argv.index("--side") + 1]
    geom = P1 if side == "p1" else P2
    os.makedirs(outdir, exist_ok=True)
    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS)
    f0, f1 = int(t0 * fps), int(t1 * fps)
    cap.set(cv2.CAP_PROP_POS_FRAMES, f0)
    sx0, sx1 = geom["strip"]
    win = cv2.createHanningWindow((sx1 - sx0, 648), cv2.CV_32F)

    def mask_of(fr):
        gray = cv2.cvtColor(fr[228:876, sx0:sx1], cv2.COLOR_BGR2GRAY)
        return (gray > 170).astype(np.float32)

    seq = 0
    rows = []
    prev_mask = None
    prev_frame = None
    live_pending = True  # slot0 of the first frame is a live row not yet finalized
    for fno in range(f0, f1):
        ok, fr = cap.read()
        if not ok:
            break
        m = mask_of(fr)
        if prev_mask is not None:
            (dx, dy), resp = cv2.phaseCorrelate(prev_mask, m, win)
            k = int(round(dy / PITCH))
            if k >= 1 and abs(dy - k * PITCH) <= 3 and k <= 3:
                # rows at slots 1..k in THIS frame are newly finalized;
                # slot k is the oldest of them. Order: slot k first (oldest
                # finalized) ... actually chronological order among the k new
                # scrolls: the row now at slot k was live first.
                for slot in range(k, 0, -1):
                    seq += 1
                    img = slot_crop(fr, geom, slot)
                    name = f"{seq:04d}.png"
                    cv2.imwrite(os.path.join(outdir, name), img)
                    rows.append((seq, fno, fno / fps, slot, name))
            elif abs(dy) > 3:
                # scene break (round transition etc.): mark boundary
                rows.append((0, fno, fno / fps, -1, "BOUNDARY"))
                live_pending = True
        prev_mask = m
        prev_frame = fr
    # finalize the last live row (slot 0 of the last frame)
    if prev_frame is not None:
        seq += 1
        img = slot_crop(prev_frame, geom, 0)
        name = f"{seq:04d}.png"
        cv2.imwrite(os.path.join(outdir, name), img)
        rows.append((seq, f1 - 1, (f1 - 1) / fps, 0, name))
    with open(os.path.join(outdir, "manifest.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["seq", "frame", "time_s", "slot", "file"])
        w.writerows(rows)
    print(f"side={side} frames={f1-f0} finalized_rows={seq} boundaries={sum(1 for r in rows if r[4]=='BOUNDARY')}")


if __name__ == "__main__":
    main()

