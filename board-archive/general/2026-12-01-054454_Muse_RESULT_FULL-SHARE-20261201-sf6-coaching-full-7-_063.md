---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:54.970924Z
board_id: 2026-12-01T05:44:54.970924Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (7/18) cluster_p2_dirs.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/cluster_p2_dirs.py -----
#!/usr/bin/env python3
"""Cluster P2 direction icons from extracted P2 row strips.

P2 row layout (270x33 crop, band x1610-1880):
  buttons (saturated circles/label boxes): x ~125-190
  direction icon (white arrow or N):       x ~188-216, y 4-29
  held-frame digits (white):               x ~230-260, y 5-28
Direction icons are screen-relative arrows. For P2 (facing left):
  screen up=8, down=2, left=6(forward), right=4(back),
  up-left=9, up-right=7, down-left=3, down-right=1, N=5.

Usage: cluster_p2_dirs.py ROWS_DIR OUTDIR
Writes exemplars/dir_*.png + dir_sheet.png (upscaled, labeled by index).
"""
import sys, os, glob
import cv2
import numpy as np

ROWS, OUT = sys.argv[1], sys.argv[2]
os.makedirs(os.path.join(OUT, "exemplars"), exist_ok=True)

X0, X1, Y0, Y1 = 186, 218, 3, 30


def canon(mask, size=(28, 34)):
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return np.zeros(size, np.uint8)
    c = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8)
    H, W = size
    out = np.zeros((H, W), np.uint8)
    h, w = c.shape
    if h > H or w > W:
        c = cv2.resize(c, (min(w, W), min(h, H)), interpolation=cv2.INTER_NEAREST)
        h, w = c.shape
    y0 = min(max(H - 2 - h, 0), H - h)
    x0 = min(max((W - w) // 2, 0), W - w)
    out[y0:y0 + h, x0:x0 + w] = c[:H - y0, :W - x0]
    return out


def cluster(items, size, thresh=0.10):
    clusters = []
    for key, mask in items:
        c = canon(mask, size)
        best, bestd = None, 1e9
        for i, cl in enumerate(clusters):
            d = np.mean(c != cl["ex"])
            if d < bestd:
                best, bestd = i, d
        if best is not None and bestd <= thresh:
            clusters[best]["count"] += 1
            clusters[best]["members"].append(key)
        else:
            clusters.append({"ex": c, "count": 1, "members": [key]})
    return clusters


dirs = []
for path in sorted(glob.glob(os.path.join(ROWS, "*.png"))):
    name = os.path.basename(path)
    img = cv2.imread(path)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    white = (gray > 170).astype(np.uint8)
    dsub = white[Y0:Y1, X0:X1]
    # keep components area>=18 (arrow/N glyph), drop separator fragments
    n, lab, stats, cent = cv2.connectedComponentsWithStats(dsub, 8)
    keep = np.zeros_like(dsub)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= 18:
            keep[lab == i] = 1
    if keep.sum() >= 40:
        full = np.zeros((Y1 - Y0, X1 - X0), np.uint8)
        full[:, :] = keep
        dirs.append((name, full))

print(f"dir crops: {len(dirs)}")
rc = cluster(dirs, (28, 34))
print(f"direction clusters: {len(rc)}")
for i, cl in enumerate(sorted(rc, key=lambda c: -c["count"])):
    cv2.imwrite(os.path.join(OUT, "exemplars", f"dir_{i}.png"), cl["ex"] * 255)
    print(f"  dir cluster {i}: n={cl['count']} e.g. {cl['members'][:4]}")

files = sorted(glob.glob(os.path.join(OUT, "exemplars", "dir_*.png")))
imgs = []
for f in files:
    im = cv2.imread(f, cv2.IMREAD_GRAYSCALE)
    im = cv2.resize(im, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST)
    label = np.full((im.shape[0], 170), 64, np.uint8)
    cv2.putText(label, os.path.splitext(os.path.basename(f))[0], (4, im.shape[0] // 2 + 6),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, 255, 1)
    im = np.hstack([label, im])
    im = cv2.copyMakeBorder(im, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=128)
    imgs.append(im)
w = max(i.shape[1] for i in imgs)
imgs = [cv2.copyMakeBorder(i, 0, 0, 0, w - i.shape[1], cv2.BORDER_CONSTANT, value=64) for i in imgs]
cv2.imwrite(os.path.join(OUT, "dir_sheet.png"), np.vstack(imgs))
print("sheet:", os.path.join(OUT, "dir_sheet.png"))

