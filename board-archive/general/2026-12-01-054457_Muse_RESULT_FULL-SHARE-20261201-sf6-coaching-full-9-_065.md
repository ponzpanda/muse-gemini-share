---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:57.419428Z
board_id: 2026-12-01T05:44:57.419428Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (9/18) build_timeline.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/build_timeline.py -----
#!/usr/bin/env python3
"""Build a unified event timeline from health fractions + input logs. (v3)

Inputs:
  --health proto/health-*.csv      (frame,time_sec,p1_frac,p2_frac)
  --p1-log proto/full_p1_log.csv   (optional; seq,time_s,held_f,dir,dir_score,buttons,flags)
  --p2-log proto/full_p2_log.csv   (optional)
Outputs (next to the health file):
  timeline-<stem>.json  structured rounds + hit events (+ input rows per event)
  timeline-<stem>.md    human-readable summary

Method:
  - Series cleaned with a 5-frame rolling median.
  - Frames where BOTH bars read <= 0.03 during a round are "hidden"
    (SA cinematics / transitions hide the HUD): they are removed before
    event detection, and level changes are measured across the gap.
  - Round start: both bars >= 0.95 after a stretch where some bar was <= 0.5.
  - Round end (KO): a bar <= 0.01 sustained >= 60 frames while the other
    is > 0.05 (both-hidden frames cannot fake a KO).
  - Hit events: a forward level tracker. An excursion below level-1.2%
    confirms as a real drop only if the series does not recover to the old
    level and instead settles at a lower plateau (30-frame median stable
    within 2%). Short V-shaped dips (bodies/effects occluding the bar)
    recover and are rejected. One event therefore spans a whole combo /
    exchange, which is the granularity coaching needs.
  - Attacker inputs: rows from the attacker's log in [t-0.4, t+1.2].
    Cinematic-delayed damage (SA/CA hits landing seconds after the
    command, input display hidden during the cinematic) gets no rows
    in that window, so non-terminal events fall back to the attacker's
    rows in [t-3.0, t), flagged "prior": true. Terminal (KO) events
    keep no inputs: their cause is the preceding event's inputs.
Damage % is fraction of the 10,000 HP bar.
"""
import argparse
import csv
import json
import statistics
from pathlib import Path


def load_health(path):
    rows = []
    with open(path) as f:
        for r in csv.DictReader(f):
            rows.append((int(r["frame"]), float(r["time_sec"]),
                         float(r["p1_frac"]), float(r["p2_frac"])))
    return rows


def rolling_median(vals, k=2):
    return [statistics.median(vals[max(0, i - k): i + k + 1]) for i in range(len(vals))]


def segment_rounds(t, p1, p2):
    rounds = []
    n = len(t)
    start = None
    for i in range(n):
        if start is None:
            if p1[i] >= 0.95 and p2[i] >= 0.95:
                lo = max(0, i - 600)
                if i < 120 or min(min(p1[lo:i] or [1]), min(p2[lo:i] or [1])) <= 0.5:
                    start = i
        else:
            for s, other in ((p1, p2), (p2, p1)):
                if s[i] <= 0.01 and other[i] > 0.05:
                    run = 0
                    j = i
                    while j < n and s[j] <= 0.02:
                        run += 1
                        j += 1
                    if run >= 60:
                        rounds.append({"start_i": start, "end_i": i,
                                       "loser": "P1" if s is p1 else "P2"})
                        start = None
                        break
    return rounds


def detect_events(t, s, hidden, lo, hi, loser=False):
    """Level tracker over visible frames in [lo, hi).

    Corrupt readings (white hit-flash, body/effect occlusion, replay
    scrubbing artifacts) almost always UNDER-read, sometimes for ~1 s at a
    time, so the tracker works on a light upper envelope (max over +-12
    visible frames) and a plateau only confirms if the series does not
    bounce back above it (+4%) within the next 45 visible frames — a real
    drop never bounces, a corrupt stretch does. The loser's finishing
    sequence often forms no plateau before the KO cut, so any level left
    unaccounted at the round end is closed with a terminal event timed at
    the last descent.
    """
    vis = [i for i in range(lo, hi) if not hidden[i]]
    if len(vis) < 100:
        return []
    v = [s[i] for i in vis]
    envs = [max(v[max(0, k - 12): k + 13]) for k in range(len(v))]
    tt = [t[i] for i in vis]

    level = statistics.median(envs[10:55])
    events = []
    k = 55
    while k < len(envs):
        if envs[k] < level - 0.012:
            start_k = k
            confirmed = None
            m = k
            while m < min(len(envs), start_k + 360):
                if envs[m] > level - 0.006:
                    break  # recovered: occlusion / noise
                if m >= start_k + 25:
                    seg = envs[m: m + 30]
                    if len(seg) == 30:
                        med = statistics.median(seg)
                        if med < level - 0.012 and max(seg) - min(seg) < 0.02:
                            after = envs[m + 30: m + 75]
                            if not after or max(after) <= med + 0.04:
                                confirmed = (start_k, med, m + 30)
                                break
                m += 1
            if confirmed:
                start_k, new_level, end_k = confirmed
                events.append({"t": tt[start_k], "from": level,
                               "to": new_level, "dmg": level - new_level})
                level = new_level
                k = end_k
                continue
            k = start_k + 10
            continue
        k += 1
    if loser and level >= 0.012:
        # The round ended because this bar hit zero at the KO frame, so any
        # level still unaccounted is the finishing damage. Time it at the
        # last descent from the tracked level (or at the final frame when
        # the descent is the KO frame itself).
        j = len(envs) - 1
        while j > 0 and envs[j] < level - 0.006:
            j -= 1
        start = j + 1 if j + 1 < len(envs) else len(envs) - 1
        events.append({"t": tt[start], "from": level,
                       "to": 0.0, "dmg": level})
    return events


def load_inputs(path):
    if not path:
        return []
    rows = []
    with open(path) as f:
        for r in csv.DictReader(f):
            rows.append({"t": float(r["time_s"]), "dir": r["dir"],
                         "buttons": r["buttons"], "flags": r["flags"]})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--health", required=True)
    ap.add_argument("--p1-log")
    ap.add_argument("--p2-log")
    args = ap.parse_args()

    rows = load_health(args.health)
    t = [r[1] for r in rows]
    p1 = rolling_median([r[2] for r in rows])
    p2 = rolling_median([r[3] for r in rows])
    hidden = [(a <= 0.03 and b <= 0.03) for a, b in zip(p1, p2)]
    p1log = load_inputs(args.p1_log)
    p2log = load_inputs(args.p2_log)

    rounds = segment_rounds(t, p1, p2)
    out_rounds = []
    for ri, rd in enumerate(rounds, 1):
        lo, hi = rd["start_i"], rd["end_i"]
        evs = []
        for victim, s in (("P1", p1), ("P2", p2)):
            for e in detect_events(t, s, hidden, lo, hi, loser=(victim == rd["loser"])):
                item = {"t": round(e["t"], 2), "victim": victim,
                        "damage_pct": round(e["dmg"] * 100, 1),
                        "hp_after_pct": round(e["to"] * 100, 1)}
                alog = p1log if victim == "P2" else p2log
                win = [r for r in alog
                       if e["t"] - 0.4 <= r["t"] <= e["t"] + 1.2]
                if win:
                    item["attacker_inputs"] = [
                        {"t": r["t"], "dir": r["dir"], "buttons": r["buttons"]}
                        for r in win[:14]]
                elif e["to"] > 0.0:
                    # Cinematic-delayed damage: the command predates the
                    # hit (SA/CA) or the display was hidden/beset by a
                    # banner, so fall back to the attacker's last rows.
                    prior = [r for r in alog
                             if e["t"] - 3.0 <= r["t"] < e["t"]]
                    if prior:
                        item["attacker_inputs"] = [
                            {"t": r["t"], "dir": r["dir"], "buttons": r["buttons"]}
                            for r in prior[:14]]
                        item["inputs_prior"] = True
                    else:
                        item["attacker_inputs"] = []
                else:
                    # Terminal KO event: the finishing damage belongs to
                    # the combo whose inputs are on the preceding event.
                    item["attacker_inputs"] = []
                evs.append(item)
        evs.sort(key=lambda x: x["t"])
        winner = "P2" if rd["loser"] == "P1" else "P1"
        wseries = p2 if winner == "P2" else p1
        wvis = [i for i in range(lo, hi) if not hidden[i]][-30:]
        winner_end = round(statistics.median([wseries[i] for i in wvis]) * 100, 1)
        out_rounds.append({
            "round": ri, "start_t": round(t[lo], 2), "ko_t": round(t[hi], 2),
            "winner": winner, "winner_hp_left_pct": winner_end,
            "events": evs})

    stem = Path(args.health).stem.replace("health-", "")
    out = {"source_health": Path(args.health).name, "rounds": out_rounds}
    jpath = Path(args.health).with_name(f"timeline-{stem}.json")
    jpath.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    lines = [f"# Event timeline — {stem}", ""]
    for rd in out_rounds:
        lines.append(f"## R{rd['round']}  start {rd['start_t']}s  KO {rd['ko_t']}s  "
                     f"winner {rd['winner']}  events {len(rd['events'])}")
        for e in rd["events"]:
            lines.append(f"- t={e['t']:6.2f}  {e['victim']} -{e['damage_pct']:.1f}%  "
                         f"(残 {e['hp_after_pct']:.1f}%)")
        lines.append("")
    mpath = Path(args.health).with_name(f"timeline-{stem}.md")
    mpath.write_text("\n".join(lines), encoding="utf-8")
    print(f"rounds={len(out_rounds)} -> {jpath.name}, {mpath.name}")
    for rd in out_rounds:
        print(f"R{rd['round']}: {rd['start_t']}s -> KO {rd['ko_t']}s winner {rd['winner']} events {len(rd['events'])}")


if __name__ == "__main__":
    main()

