---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:59.690784Z
board_id: 2026-12-01T05:44:59.690784Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (11/18) read_damage_panel.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/read_damage_panel.py -----
#!/usr/bin/env python3
"""Read the SF6 replay detail panel (damage / combo damage) from ROI frames.

The replay detail display (frame-data overlay) shows, per player:
  damage row:  <last-hit damage> (<scaling>%)
  combo row:   <current combo total> (<best/last combo total>)
Digits are read by template matching against the game's own font
(proto/digit_templates.npz, clustered from this panel's glyphs).

Input frames: 800x140 crops of the panel area (native x 560..1360,
y 135..275) at 10 fps, named r%05d.png. Extract with:
  ffmpeg -i input.mp4 -vf "crop=800:140:560:135,fps=10" roi/r%05d.png

Usage:
  read_damage_panel.py FRAMES_DIR OUT_CSV [--summary OUT_MD]
"""
import cv2, numpy as np, glob, sys, os, json
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
TPL = np.load(os.path.join(HERE, '..', 'proto', 'digit_templates.npz'))
TEMPLATES = TPL['templates']          # (N, 22, 16) float32 binary canvases
LABELS = [str(x) for x in TPL['labels']]
CW, CH = 16, 22
FIELDS = [(0, 300), (560, 800)]       # P1, P2 x ranges (ROI coords)
ROWS = [(38, 64), (68, 94)]           # damage row, combo row
MIN_NCC = 0.72

def ncc(a, b):
    a = a - a.mean(); b = b - b.mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d else 0.0

def classify(canvas):
    best, lab = -1.0, '?'
    for t, l in zip(TEMPLATES, LABELS):
        v = ncc(canvas, t)
        if v > best:
            best, lab = v, l
    return (lab if best >= MIN_NCC else '?'), best

def components(img):
    _, bw = cv2.threshold(img, 200, 255, cv2.THRESH_BINARY)
    n, lab, stats, cent = cv2.connectedComponentsWithStats(bw, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        kind = None
        if 15 <= h <= 19 and 5 <= w <= 12 and a >= 40:
            kind = 'digit'
        elif 3 <= w <= 5 and 18 <= h <= 21 and 28 <= a <= 48:
            kind = 'paren'
        if not kind:
            continue
        row = next((r for r, (y0, y1) in enumerate(ROWS) if y0 <= y and y + h <= y1), None)
        fld = next((f for f, (x0, x1) in enumerate(FIELDS) if x0 <= x and x + w <= x1), None)
        if row is None or fld is None:
            continue
        g = (bw[y:y + h, x:x + w] > 0).astype(np.float32)
        canvas = np.zeros((CH, CW), np.float32)
        oy, ox = (CH - h) // 2, (CW - w) // 2
        canvas[oy:oy + h, ox:ox + w] = g
        out.append({'x': x, 'row': row, 'fld': fld, 'kind': kind, 'canvas': canvas})
    return out

def read_field(comps, fld, row):
    """Return (current_str, paren_str) for one side+row, or (None, None)."""
    cs = sorted([c for c in comps if c['fld'] == fld and c['row'] == row],
                key=lambda c: c['x'])
    if not cs:
        return None, None
    paren_at = next((i for i, c in enumerate(cs) if c['kind'] == 'paren'), None)
    def digits(part):
        s = ''
        for c in part:
            if c['kind'] != 'digit':
                continue
            lab, _ = classify(c['canvas'])
            s += lab
        return s
    if paren_at is None:
        return digits(cs) or None, None
    cur = digits(cs[:paren_at])
    par = digits(cs[paren_at + 1:])
    return cur or None, par or None

def to_int(s):
    if s is None or '?' in s or s == '':
        return None
    return int(s)

def main():
    frames_dir, out_csv = sys.argv[1], sys.argv[2]
    summary_path = None
    if '--summary' in sys.argv:
        summary_path = sys.argv[sys.argv.index('--summary') + 1]
    files = sorted(glob.glob(os.path.join(frames_dir, 'r*.png')))
    rows = []
    for i, f in enumerate(files):
        img = cv2.imread(f, cv2.IMREAD_GRAYSCALE)
        comps = components(img)
        rec = {'t': round(i / 10.0, 1)}
        for fld, side in enumerate(('p1', 'p2')):
            d_cur, d_par = read_field(comps, fld, 0)
            c_cur, c_par = read_field(comps, fld, 1)
            rec[f'{side}_dmg'] = to_int(d_cur)
            rec[f'{side}_scale'] = to_int(d_par)
            rec[f'{side}_combo'] = to_int(c_cur)
            rec[f'{side}_combo_paren'] = to_int(c_par)
        rows.append(rec)
    import csv
    with open(out_csv, 'w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)

    # combo segmentation: runs of combo>0; final = max read in run
    summary = []
    for side in ('p1', 'p2'):
        run = None
        for rec in rows + [{'t': None, f'{side}_combo': 0}]:
            v = rec[f'{side}_combo']
            if v:
                if run is None:
                    run = {'side': side, 'start': rec['t'], 'end': rec['t'], 'final': v}
                else:
                    run['end'] = rec['t']; run['final'] = max(run['final'], v)
            else:
                if run is not None:
                    summary.append(run); run = None
    summary.sort(key=lambda r: r['start'])
    if summary_path:
        with open(summary_path, 'w') as fh:
            fh.write('# Panel combo totals (read_damage_panel.py)\n\n')
            for s in summary:
                fh.write(f"- t={s['start']:.1f}–{s['end']:.1f}  {s['side'].upper()}  combo total **{s['final']}**\n")
    print(f'frames={len(rows)} combos={len(summary)}')
    for s in summary:
        print(f"  t={s['start']:6.1f}-{s['end']:6.1f} {s['side']} final={s['final']}")

if __name__ == '__main__':
    main()

