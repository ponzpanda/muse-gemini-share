---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:52.571657Z
board_id: 2026-12-01T05:44:52.571657Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (5/18) decode_rows.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/decode_rows.py -----
#!/usr/bin/env python3
"""Decode extracted input rows into an input log CSV.

Usage: decode_rows.py ROWS_DIR TEMPLATES_DIR OUT.csv
Templates dir must contain exemplars/ (from build_templates.py) built from
the same rows dir. Digit/direction template labels are hard-coded from the
labeling pass (see LABELS below); direction grayscale templates are taken
from exemplar member rows of THIS rows dir.
"""
import sys, os, glob, csv
import cv2
import numpy as np

ROWS, TPL, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
# optional 4th arg: dir holding the template source rows (defaults to ROWS);
# used when decoding rows from a re-encoded copy with different seq numbering
TPLROWS = sys.argv[4] if len(sys.argv) > 4 else ROWS

# digit cluster file stem -> digit char (labeled from digit_sheet.png)
DIGIT_LABELS = {"digit_0": "1", "digit_20": "1", "digit_1": "2",
                "digit_2": "3", "digit_11": "3", "digit_3": "4",
                "digit_6": "5", "digit_12": "5", "digit_9": "6",
                "digit_4": "7", "digit_7": "8", "digit_8": "0",
                "digit_10": "9", "digit_14": "9"}
# direction numpad -> exemplar member row file in this rows dir
DIR_MEMBERS = {"1": "0001.png", "4": "0007.png", "2": "0005.png",
               "5": "0157.png", "6": "0011.png", "3": "0010.png",
               "9": "0333.png", "8": "0334.png"}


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

dir_tpl = {}
for num, fname in DIR_MEMBERS.items():
    img = cv2.imread(os.path.join(TPLROWS, fname))
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    dir_tpl[num] = g[4:29, 54:88].astype(np.float32)
dir_tpl["7"] = np.fliplr(dir_tpl["9"])  # mirror of up-right

# Label-box templates (grayscale) harvested from known rows of this rows dir.
def _box_tpl(fname, x0, x1):
    im = cv2.imread(os.path.join(TPLROWS, fname))
    return cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)[5:28, x0:x1].astype(np.float32)

AUTO_TPL = _box_tpl("0156.png", 116, 154)
SP_TPL = _box_tpl("0044.png", 125, 165)
DP_TPL = _box_tpl("0030.png", 125, 165)
LABEL_TPLS = [("SP", SP_TPL), ("DP", DP_TPL), ("AUTO", AUTO_TPL)]


def decode_digits(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    white = (gray > 170).astype(np.uint8)
    sub = white[:, 0:52]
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
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)[4:29, 54:88].astype(np.float32)
    best, bests = None, -2
    for num, t in dir_tpl.items():
        s = cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED)[0, 0]
        if s > bests:
            best, bests = num, s
    return best, float(bests)


def decode_buttons(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    S, V = hsv[:, :, 1], hsv[:, :, 2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    elems = []
    covered = []
    # saturated cores: circles (disc ~24x24, area ~450) and label-box cores
    # (rectangle ~24x19, area ~230-300 with letter holes)
    sat = ((S > 90) & (V > 60)).astype(np.uint8)
    bsub = sat[:, 88:270]
    n, lab, stats, cent = cv2.connectedComponentsWithStats(bsub, 8)
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        if a >= 120 and 10 <= h <= 26 and 10 <= w <= 30:
            cx = 88 + x
            m = (lab[y:y + h, x:x + w] == i)
            hue = float(np.median(hsv[y:y + h, 88 + x:88 + x + w][m, 0]))
            if a >= 350 or h >= 22:  # circle
                if 85 <= hue <= 100:
                    nm = "L"
                elif 22 <= hue <= 40:
                    nm = "M"
                elif hue <= 14 or hue >= 160:
                    nm = "H"
                else:
                    nm = "?"
            else:  # label-box core
                if 100 <= hue <= 115:
                    nm = "DP"
                elif 6 <= hue <= 24:
                    nm = "SP"
                else:
                    nm = "LBL?"
            elems.append((cx, nm))
            covered.append((cx, cx + max(w, 36 if nm in ("DP", "SP") else w)))
    # AUTO: white letters on a dark box in an uncovered slot
    white = (gray > 170).astype(np.uint8)
    for x in range(88, 228, 2):
        if any(x + 38 > c0 - 2 and x < c1 + 2 for c0, c1 in covered):
            continue
        win = white[5:27, x:x + 38]
        wc = int(win.sum())
        if 70 <= wc <= 420:
            nw, wlab, wstats, _ = cv2.connectedComponentsWithStats(win, 8)
            letters = sum(1 for j in range(1, nw)
                          if 15 <= wstats[j, cv2.CC_STAT_AREA] <= 160
                          and 6 <= wstats[j, cv2.CC_STAT_HEIGHT] <= 16)
            mean_v = float(V[5:27, x:x + 38][win == 0].mean()) if (win == 0).any() else 255
            if letters >= 3 and mean_v < 150:
                elems.append((x, "AUTO"))
                covered.append((x, x + 38))
                break
    elems.sort()
    return "+".join(nm for _, nm in elems)


def main():
    times, boundaries = {}, set()
    with open(os.path.join(ROWS, "manifest.csv")) as fh:
        for row in csv.DictReader(fh):
            if row["file"] == "BOUNDARY":
                boundaries.add(int(row["frame"]))
            else:
                times[int(row["seq"])] = float(row["time_s"])
    bseq = sorted(times)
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

