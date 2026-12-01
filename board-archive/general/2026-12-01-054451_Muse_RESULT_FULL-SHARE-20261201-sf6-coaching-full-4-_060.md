---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:51.429219Z
board_id: 2026-12-01T05:44:51.429219Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (4/18) build_templates.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/build_templates.py -----
#!/usr/bin/env python3
"""Cluster digit glyphs / direction icons / button elements from extracted
row strips, and emit contact sheets + exemplar templates for labeling.

Usage: build_templates.py ROWS_DIR OUTDIR
Row strip layout (270x33, P1): digits x 0..52, direction x 54..88,
buttons x 88..270.
"""
import sys, os, glob, json
import cv2
import numpy as np

ROWS, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
os.makedirs(os.path.join(OUT, "exemplars"), exist_ok=True)


def canon(mask, size):
    """Place the glyph on a fixed canvas anchored at bbox bottom-center,
    WITHOUT resizing (glyphs are fixed-size renderings; resizing only adds
    bbox-jitter noise)."""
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
    y0 = min(max(H - 2 - h, 0), H - h) if h <= H else 0
    x0 = min(max((W - w) // 2, 0), W - w) if w <= W else 0
    out[y0:y0 + h, x0:x0 + w] = c[:H - y0, :W - x0]
    return out


def cluster(items, size, thresh=0.10):
    """items: list of (key, mask). Returns clusters: list of dicts with
    exemplar canon array, count, members."""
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


digits, dirs, buttons = [], [], []
for path in sorted(glob.glob(os.path.join(ROWS, "*.png"))):
    name = os.path.basename(path)
    img = cv2.imread(path)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    white = (gray > 170).astype(np.uint8)
    # digits: components in x 0..52
    sub = white[:, 0:52]
    n, lab, stats, cent = cv2.connectedComponentsWithStats(sub, 8)
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        cy = cent[i][1]
        if 8 <= h <= 22 and 3 <= w <= 15 and a >= 14 and 7 <= cy <= 27:
            m = (lab[y:y + h, x:x + w] == i).astype(np.uint8)
            digits.append((f"{name}@{x}", m))
    # direction: components in region x 54..88, central band y 5..28
    # (excludes the horizontal separator lines at the strip edges)
    dsub = white[5:28, 54:88]
    n2, lab2, stats2, cent2 = cv2.connectedComponentsWithStats(dsub, 8)
    keep = np.zeros_like(dsub)
    for i in range(1, n2):
        if stats2[i, cv2.CC_STAT_AREA] >= 18:
            keep[lab2 == i] = 1
    if keep.sum() >= 40:
        full = np.zeros((33, 34), np.uint8)
        full[5:28, :] = keep
        dirs.append((name, full))
    # buttons: saturated components in x 88..270
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    sat = ((hsv[:, :, 1] > 90) & (hsv[:, :, 2] > 60)).astype(np.uint8)
    bsub = sat[:, 88:270]
    n, lab, stats, cent = cv2.connectedComponentsWithStats(bsub, 8)
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        if a >= 70 and h >= 10 and w >= 10:
            m = (lab[y:y + h, x:x + w] == i).astype(np.uint8)
            hue = float(np.median(hsv[y:y + h, 88 + x:88 + x + w][m > 0, 0])) if m.sum() else -1
            buttons.append((f"{name}@{88+x}", (m, w, h, hue)))

print(f"glyphs: digits={len(digits)} dirs={len(dirs)} buttons={len(buttons)}")
dc = cluster(digits, (24, 16))
print(f"digit clusters: {len(dc)}")
for i, cl in enumerate(sorted(dc, key=lambda c: -c["count"])):
    cv2.imwrite(os.path.join(OUT, "exemplars", f"digit_{i}.png"), cl["ex"] * 255)
    print(f"  digit cluster {i}: n={cl['count']} e.g. {cl['members'][:3]}")
rc = cluster(dirs, (28, 28))
print(f"direction clusters: {len(rc)}")
for i, cl in enumerate(sorted(rc, key=lambda c: -c["count"])):
    cv2.imwrite(os.path.join(OUT, "exemplars", f"dir_{i}.png"), cl["ex"] * 255)
    print(f"  dir cluster {i}: n={cl['count']} e.g. {cl['members'][:3]}")

# button inventory: group by (shape, hue bucket)
inv = {}
for key, (m, w, h, hue) in buttons:
    shape = "circle" if 0.75 <= w / h <= 1.35 and w <= 30 else "rect"
    hb = int(hue // 15 * 15) if hue >= 0 else -1
    inv.setdefault((shape, hb), []).append((key, m))
print("button inventory (shape, hue_bucket): count")
for k in sorted(inv, key=lambda k: -len(inv[k])):
    print(f"  {k}: {len(inv[k])} e.g. {inv[k][0][0]}")
    cv2.imwrite(os.path.join(OUT, "exemplars", f"btn_{k[0]}_{k[1]}.png"), inv[k][0][1] * 255)

# contact sheets (exemplars upscaled, labeled by index via filename order)
def sheet(pattern, out, scale=4):
    files = sorted(glob.glob(os.path.join(OUT, "exemplars", pattern)))
    if not files:
        return
    imgs = []
    for f in files:
        im = cv2.imread(f, cv2.IMREAD_GRAYSCALE)
        im = cv2.resize(im, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
        label = np.full((im.shape[0], 150), 64, np.uint8)
        cv2.putText(label, os.path.splitext(os.path.basename(f))[0], (4, im.shape[0] // 2 + 6),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, 255, 1)
        im = np.hstack([label, im])
        im = cv2.copyMakeBorder(im, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=128)
        imgs.append(im)
    w = max(i.shape[1] for i in imgs)
    imgs = [cv2.copyMakeBorder(i, 0, 0, 0, w - i.shape[1], cv2.BORDER_CONSTANT, value=64) for i in imgs]
    cv2.imwrite(os.path.join(OUT, out), np.vstack(imgs))
    print("sheet:", out, [os.path.basename(f) for f in files])

sheet("digit_*.png", "digit_sheet.png")
sheet("dir_*.png", "dir_sheet.png")
sheet("btn_*.png", "btn_sheet.png")

