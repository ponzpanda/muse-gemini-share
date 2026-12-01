---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:45:07.401124Z
board_id: 2026-12-01T05:45:07.401124Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (17/18) analyze_r1_antiair.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/analyze_r1_antiair.py -----
#!/usr/bin/env python3
"""R1 anti-air recount v2: separate P2 jump-ins from Tiger Knees, and match
P1's Cannon Spikes against them.

Timing: log time_s is when a row was FINALIZED (scrolled off slot 0), so the
press time is time_s - held_f/60 when held_f is numeric. Pairing uses press
times. Rows with unreadable held_f ('?' etc.) fall back to time_s.
R1 in-round window: t=5.0-55.0 (KO ~54s; rows after ~55s are the KO banner /
round-2 intro, incl. P2 jumps at 66.13/68.37 which are NOT in-round).
P1 Cannon Spike sources (modern Cammy, per vault modern-cammy-baseline.md):
  - 1-button: 6+SP rows (forward+SP = Cannon Spike; neutral SP = Spiral
    Arrow, back+SP = Spin Knuckle, down+SP = Hooligan - NOT spikes)
  - command input: rows carrying the blue DP tag (623-motion special;
    Cammy's only 623 special is Cannon Spike)
P2 move identification (classic Sagat):
  - jump-in: up-family dir (7/8/9) followed by an attack button
  - Tiger Knee: 236 motion ending at dir 6 + K button
  - Tiger Shot: 236 motion ending at dir 6 + P button
  - Tiger Uppercut: 623 motion ending at dir 3 + P button
Manual P2 corrections (visually verified on row PNGs):
  seq 268 (t=40.60): '?P' is background art, no button -> ''
  seq 347 (t=54.42): '?P+MP' is MP+MK
"""
import csv
from collections import Counter

CORRECT = {268: "", 347: "MP+MK"}
T_END = 55.0


def press_time(r):
    h = r["held_f"]
    try:
        return float(r["time_s"]) - int(h) / 60.0
    except (ValueError, TypeError):
        return float(r["time_s"])


def load(path, side):
    rows = []
    for r in csv.DictReader(open(path)):
        t = float(r["time_s"])
        if t < 5.0 or t > T_END:
            continue
        btn = CORRECT.get(int(r["seq"]), r["buttons"]) if side == "p2" else r["buttons"]
        rows.append({"seq": int(r["seq"]), "t": t, "press": press_time(r),
                     "held": r["held_f"], "dir": r["dir"], "btn": btn})
    return rows


p1 = load("proto/r1_p1_log.csv", "p1")
p2 = load("proto/r1_p2_log.csv", "p2")
print(f"in-round rows (5-55s): P1={len(p1)} P2={len(p2)}")

# --- P2 jumps ---
UP = {"7", "8", "9"}
jumps, cur = [], None
for r in p2:
    if r["dir"] in UP:
        if cur and r["t"] - cur["last_t"] < 0.3:
            cur["last_t"] = r["t"]
            cur["dirs"].append(r["dir"])
        else:
            cur = {"start": r["press"], "last_t": r["t"], "dirs": [r["dir"]]}
            jumps.append(cur)
for j in jumps:
    atk = [r for r in p2 if j["start"] <= r["press"] <= j["start"] + 0.8 and r["btn"]]
    j["attack"] = atk[0] if atk else None
print(f"\nP2 jump-ins: {len(jumps)}")
for j in jumps:
    a = j["attack"]
    print(f"  jump press~{j['start']:.2f} dirs={''.join(j['dirs'])} "
          f"attack={'%s @%.2f' % (a['btn'], a['press']) if a else 'none'}")

# --- P2 specials: button rows whose preceding dirs form the motion ---
def motion_events(btn_kind):
    out = []
    for i, r in enumerate(p2):
        if not r["btn"]:
            continue
        parts = r["btn"].split("+")
        kinds = {"P" if p.endswith("P") else "K" for p in parts if len(p) == 2}
        if btn_kind not in kinds:
            continue
        # last 3 non-neutral dirs before the button press (within 0.45s)
        dirs, last_t = [], None
        for k in range(i - 1, max(-1, i - 10), -1):
            if r["press"] - p2[k]["press"] > 0.45:
                break
            if p2[k]["dir"] == "5":
                continue
            dirs.append(p2[k]["dir"])
            if last_t is None:
                last_t = p2[k]["press"]
            if len(dirs) == 3:
                break
        if last_t is None or r["press"] - last_t > 0.25:
            continue
        tail = "".join(reversed(dirs))
        if tail == "236":
            out.append(("236+" + btn_kind, r))
        elif tail == "623":
            out.append(("623+" + btn_kind, r))
    # dedupe same button row
    seen, res = set(), []
    for kind, r in out:
        if r["seq"] in seen:
            continue
        seen.add(r["seq"])
        res.append((kind, r))
    return res


for kind in ("K", "P"):
    evs = motion_events(kind)
    print(f"\nP2 236/623 + {kind}:")
    for k, r in evs:
        print(f"  {k} press~{r['press']:.2f} btn={r['btn']} dir={r['dir']}")

# --- P1 Cannon Spikes ---
spikes = []
for r in p1:
    parts = r["btn"].split("+")
    if r["btn"] == "SP" and r["dir"] == "6":
        spikes.append(("1-button 6+SP", r))
    elif "DP" in parts:
        spikes.append(("command 623 (DP tag)", r))
# group events within 0.5s (hold/dir-change rows of one press)
events = []
for kind, r in sorted(spikes, key=lambda x: x[1]["press"]):
    if events and r["press"] - events[-1][-1][1]["press"] < 0.5:
        events[-1].append((kind, r))
    else:
        events.append([(kind, r)])
print(f"\nP1 Cannon Spike events: {len(events)}")
for ev in events:
    kind, r = ev[0]
    print(f"  spike press~{r['press']:.2f} ({kind}, {len(ev)} log rows)")

# --- pairing: spike press within 1.0s after a P2 jump start or knee press ---
knees = [r for k, r in motion_events("K") if k == "236+K"]
print("\nPairing (spike press minus P2 event press):")
for ev in events:
    kind, r = ev[0]
    t = r["press"]
    cands = []
    for j in jumps:
        if -0.2 <= t - j["start"] <= 1.0:
            cands.append((f"jump@{j['start']:.2f}", t - j["start"]))
    for k in knees:
        if -0.2 <= t - k["press"] <= 1.0:
            cands.append((f"knee@{k['press']:.2f}", t - k["press"]))
    cands.sort(key=lambda c: c[1])
    print(f"  spike~{t:.2f} ({kind}): "
          + (" vs ".join(f"{c[0]} ({c[1]:+.2f}s)" for c in cands) if cands else "no jump/knee within 1.0s"))

