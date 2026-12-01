---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:53.851202Z
board_id: 2026-12-01T05:44:53.851202Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (6/18) decode_rows_p2.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/decode_rows_p2.py -----
#!/usr/bin/env python3
"""Decode extracted P2 input rows into an input log CSV (v2).

P2 row layout (270x33 crop, band x1610-1880):
  buttons: circles (saturated, ~25x25, right-aligned grid x71/100/130/160)
           + SP/DP label boxes (~40x19, left of the circles)
  direction icon (white arrow or N): x ~186-218, y 4-29
  held-frame digits (white):         x ~228-264, y 5-28
Classic controls show fist/boot glyphs inside the circles, so buttons decode
as strength+type: LP/MP/HP/LK/MK/HK. Directions are screen-relative arrows;
P2 faces left, so numpad is mirrored vs P1: screen left=6(forward),
right=4(back), up-left=9, up-right=7, down-left=3, down-right=1, up=8,
down=2, N=5.

v2 changes vs v1:
- circles need strict geometry (25x25, area>=330) so close-up background art
  (skin/clothes) no longer decodes as buttons;
- fist vs boot is classified from the white glyph inside each circle;
- SP/DP label boxes use a strict-geometry hue detector (26x18 box + white
  letters inside). The earlier template-match idea was dropped: the P1
  template harvest had the wrong x-range (background), and classic specials
  show no tag at all in the input display.

Usage: decode_rows_p2.py ROWS_DIR TEMPLATES_P1_DIR OUT.csv [TPLROWS_DIR]
TPLROWS_DIR (optional, defaults to ROWS_DIR) holds the template-source rows
for direction/glyph exemplars (DIR_MEMBERS/FIST_MEMBERS file names); pass the
R1 rows dir when decoding rows from another time range.
"""
import sys, os, glob, csv
import cv2
import numpy as np

ROWS, TPL, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
TPLROWS = sys.argv[4] if len(sys.argv) > 4 else ROWS

DIGIT_LABELS = {"digit_0": "1", "digit_20": "1", "digit_1": "2",
                "digit_2": "3", "digit_11": "3", "digit_3": "4",
                "digit_6": "5", "digit_12": "5", "digit_9": "6",
                "digit_4": "7", "digit_7": "8", "digit_8": "0",
                "digit_10": "9", "digit_14": "9"}
# numpad (P2-relative) -> exemplar member row files in TPLROWS (screen arrow in parens)
DIR_MEMBERS = {
    "6": ["0007.png", "0092.png", "0265.png"],   # screen left
    "5": ["0011.png", "0090.png", "0008.png"],   # N
    "1": ["0026.png", "0108.png", "0289.png"],   # screen down-right
    "2": ["0021.png", "0093.png", "0290.png"],   # screen down
    "3": ["0024.png", "0094.png", "0270.png"],   # screen down-left
    "4": ["0330.png", "0113.png", "0288.png"],   # screen right
    "8": ["0165.png", "0256.png"],              # screen up
    "7": ["0074.png", "0164.png", "0341.png"],   # screen up-right
}
DIR_MIRROR = {"9": "7"}  # screen up-left: mirror of 7's exemplars
# fist/boot glyph exemplars: (row file, circle x0) known from visual check
FIST_MEMBERS = [("0070.png", 130), ("0152.png", 100), ("0152.png", 130),
                ("0099.png", 161), ("0101.png", 132)]  # last two: blue (L) fists, whose glyph scores low vs yellow/red exemplars
BOOT_MEMBERS = [("0070.png", 159), ("0152.png", 160)]


def canon(mask, size=(24, 16)):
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


digit_tpl = {}
for stem, ch in DIGIT_LABELS.items():
    p = os.path.join(TPL, "exemplars", stem + ".png")
    if os.path.exists(p):
        digit_tpl.setdefault(ch, []).append(cv2.imread(p, cv2.IMREAD_GRAYSCALE) > 0)

DIR_REGION = (slice(4, 29), slice(186, 218))


def _dir_tpl(fname):
    img = cv2.imread(os.path.join(TPLROWS, fname))
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return g[DIR_REGION].astype(np.float32)


dir_tpl = {}
for num, fnames in DIR_MEMBERS.items():
    for fn in fnames:
        p = os.path.join(TPLROWS, fn)
        if os.path.exists(p):
            dir_tpl.setdefault(num, []).append(_dir_tpl(fn))
for num, src in DIR_MIRROR.items():
    dir_tpl[num] = [np.fliplr(t) for t in dir_tpl[src]]

# fist/boot glyph templates: white mask inside the circle bbox, canonicalized
def _glyph_tpl(fname, x0):
    img = cv2.imread(os.path.join(TPLROWS, fname))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    white = (gray > 170).astype(np.uint8)
    # circle bbox approx x0..x0+27, y 2..29; glyph is the white shape inside
    sub = white[2:30, x0:x0 + 28]
    return canon(sub, (24, 24)) > 0


glyph_tpl = {"P": [_glyph_tpl(f, x) for f, x in FIST_MEMBERS],
             "K": [_glyph_tpl(f, x) for f, x in BOOT_MEMBERS]}

# SP/DP label boxes: strict-geometry hue detector (validated: finds the real
# 26x18 boxes on P1 rows, zero false positives on P2 R1 rows). Classic
# specials show no tag at all, so this normally finds nothing on P2.
def find_label_boxes(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    white = (gray > 170).astype(np.uint8)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    sat = ((hsv[:, :, 1] > 90) & (hsv[:, :, 2] > 60)).astype(np.uint8)
    out = []
    n, lab, stats, cent = cv2.connectedComponentsWithStats(sat, 8)
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        if 22 <= w <= 30 and 15 <= h <= 22 and 200 <= a <= 400 and 3 <= y <= 10 and 35 <= x <= 195:
            m = (lab[y:y + h, x:x + w] == i)
            hue = float(np.median(hsv[y:y + h, x:x + w][m, 0]))
            kind = "SP" if 8 <= hue <= 30 else ("DP" if 100 <= hue <= 122 else None)
            if not kind:
                continue
            win = white[y:y + h, x:x + w]
            nw, wlab, wstats, _ = cv2.connectedComponentsWithStats(win, 8)
            letters = sum(1 for j in range(1, nw)
                          if 12 <= wstats[j, cv2.CC_STAT_AREA] <= 160
                          and 6 <= wstats[j, cv2.CC_STAT_HEIGHT] <= 16)
            if letters >= 2:
                out.append((x, kind))
    return out


def decode_digits(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    white = (gray > 170).astype(np.uint8)
    sub = white[:, 228:264]
    n, lab, stats, cent = cv2.connectedComponentsWithStats(sub, 8)
    glyphs = []
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        cy = cent[i][1]
        if 8 <= h <= 22 and 3 <= w <= 15 and a >= 14 and 7 <= cy <= 27:
            m = (lab[y:y + h, x:x + w] == i).astype(np.uint8)
            glyphs.append((x, m))
    if not glyphs:
        return None
    glyphs.sort(key=lambda g: g[0])
    out = ""
    for x, m in glyphs:
        c = canon(m) > 0
        best, bestd = None, 1e9
        for ch, tpls in digit_tpl.items():
            for t in tpls:
                d = np.mean(c != t)
                if d < bestd:
                    best, bestd = ch, d
        out += best if bestd <= 0.12 else "?"
    return out


def decode_dir(img):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)[DIR_REGION].astype(np.float32)
    best, bests = None, -2
    for num, tpls in dir_tpl.items():
        for t in tpls:
            s = cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED)[0, 0]
            if s > bests:
                best, bests = num, s
    return best, float(bests)


def classify_glyph(img, x0):
    """Fist (P) vs boot (K) from the white glyph inside a circle at x0."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    white = (gray > 170).astype(np.uint8)
    sub = white[2:30, x0:x0 + 28]
    c = canon(sub, (24, 24)) > 0
    scores = {}
    for kind, tpls in glyph_tpl.items():
        scores[kind] = max(1.0 - float(np.mean(c != t)) for t in tpls)
    kind = max(scores, key=scores.get)
    return kind, scores[kind]


def decode_buttons(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    S, V = hsv[:, :, 1], hsv[:, :, 2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    elems = []
    sat = ((S > 90) & (V > 60)).astype(np.uint8)
    bsub = sat[:, 35:195]
    n, lab, stats, cent = cv2.connectedComponentsWithStats(bsub, 8)
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        if 20 <= w <= 30 and 20 <= h <= 30 and a >= 330 and 0 <= y <= 8:
            cx = 35 + x
            m = (lab[y:y + h, x:x + w] == i)
            hue = float(np.median(hsv[y:y + h, 35 + x:35 + x + w][m, 0]))
            if 85 <= hue <= 100:
                st = "L"
            elif 22 <= hue <= 40:
                st = "M"
            elif hue <= 14 or hue >= 160:
                st = "H"
            else:
                st = "?"
            kind, ks = classify_glyph(img, cx)
            if ks < 0.55:
                kind = "?"
            elems.append((cx, st + kind))
    # SP / DP label boxes by strict-geometry hue detection (see find_label_boxes)
    for bx, nm in find_label_boxes(img):
        elems.append((bx, nm))
    elems.sort()
    return "+".join(nm for _, nm in elems)


def main():
    times = {}
    with open(os.path.join(ROWS, "manifest.csv")) as fh:
        for row in csv.DictReader(fh):
            if row["file"] != "BOUNDARY":
                times[int(row["seq"])] = float(row["time_s"])
    rows_out = []
    for path in sorted(glob.glob(os.path.join(ROWS, "*.png"))):
        seq = int(os.path.splitext(os.path.basename(path))[0])
        img = cv2.imread(path)
        held = decode_digits(img)
        d, ds = decode_dir(img)
        btn = decode_buttons(img)
        flags = []
        if held is None or "?" in str(held):
            flags.append("digit?")
        if ds < 0.5:
            flags.append("dir_low")
        rows_out.append([seq, f"{times.get(seq, -1):.2f}", held if held else "",
                         d, f"{ds:.2f}", btn, ";".join(flags)])
    with open(OUT, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["seq", "time_s", "held_f", "dir", "dir_score", "buttons", "flags"])
        w.writerows(rows_out)
    n = len(rows_out)
    print(f"decoded {n} rows -> {OUT}")
    print(f"  digit issues: {sum(1 for r in rows_out if 'digit?' in r[6])}")
    print(f"  dir_low: {sum(1 for r in rows_out if 'dir_low' in r[6])}")


if __name__ == "__main__":
    main()

