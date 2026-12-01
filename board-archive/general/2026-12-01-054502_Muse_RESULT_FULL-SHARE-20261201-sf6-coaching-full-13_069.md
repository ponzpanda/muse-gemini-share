---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:45:02.207674Z
board_id: 2026-12-01T05:45:02.207674Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (13/18) identify_moves.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/identify_moves.py -----
#!/usr/bin/env python3
"""Move-identification layer v0.1 (prototype) for the vs-Sagat timeline.

Reads the v3 timeline (proto/timeline-20261120-214108.json) and the merged
input logs (proto/full_p1_log.csv / full_p2_log.csv), and attaches a
candidate move to each health event.

Method
------
* Press onsets: a log row is a press onset when its buttons field is
  non-empty and differs from the previous row's buttons (a hold repeats
  the same buttons across rows). press_time = time_s - held_f/60
  (same convention as tools/analyze_r1_antiair.py).
* Candidate press: the LAST clean press onset in [t-1.2, t+0.03]
  (startup is 5-28F = 0.08-0.47s, plus the health bar's drain
  animation, which lags the event time by ~0.1-1.0s).
* Classification:
  - P1 (modern Cammy, per workspace/obsidian/modern-cammy-baseline.md):
    DP tag = Cannon Spike (command 623, 100% dmg); dir+SP = 1-button
    special (80% dmg: 6 Cannon Spike / 5 Spiral Arrow MK / 4 Accel Spin
    Knuckle HK / 2 Hooligan / air Cannon Strike); dir+H+SP = SA
    (5/6 SA1, 4 SA2, 2 SA3); AUTO+button = assist combo; L+M = throw;
    plain L/M/H = normal (posture: stand LP/MP/HP, crouch LK/MK/HP...,
    see NORMAL_MAP; Year-4 note: crouch M may be 2MP not 2MK).
  - P2 (classic Sagat): motion from the last 3 non-neutral dirs within
    0.45s (same as analyze_r1_antiair.py): 236/623/214 + P/K, plus
    236236/214214 supers; plain P/K = normal; MP+MK = parry (no dmg);
    LP+LK = throw; 2-button P/K = OD.
* Damage gate: framedata damage strings are parsed into a (lo, hi)
  band (multi-hit totals, parenthetical alternates, NxM products).
  SF6 HP = 10000, so observed dmg = damage_pct * 100. PASS when the
  observed value lies in [0.8*lo, 1.15*hi] (P1 1-button specials get
  an extra x0.8). "exceeds" = observed above the band (merged combo
  event); "below" = observed below it (scaled/partial hit or wrong
  candidate). The gate is a plausibility filter, not exact proof.
* Confidence: high = exactly one clean onset in window + gate PASS +
  isolated event (no same-victim event within 1.0s) + not in a
  cinematic window + not an inputs_prior fallback. Anything else is
  medium/low with the reason recorded.

Outputs: proto/move-id-v0.1.json and proto/move-id-v0.1.md
"""
import csv
import json
import re
from collections import Counter

BASE = "/home/hatch/workspace/sf6-coaching-video"
TL = f"{BASE}/proto/timeline-20261120-214108.json"
FD = f"{BASE}/framedata/framedata-clean.json"

# ---------------------------------------------------------------- logs
def press_time(r):
    try:
        return float(r["time_s"]) - int(r["held_f"]) / 60.0
    except (ValueError, TypeError):
        return float(r["time_s"])


def load_log(path):
    rows = []
    for r in csv.DictReader(open(path)):
        rows.append({
            "seq": int(r["seq"]), "t": float(r["time_s"]),
            "press": press_time(r), "held": r["held_f"],
            "dir": r["dir"], "btn": r["buttons"],
        })
    rows.sort(key=lambda x: x["t"])
    return rows


def _held(r):
    try:
        return int(r.get("held_f", r.get("held")))
    except (ValueError, TypeError):
        return None


def onsets(rows):
    """Group rows into press onsets.

    A new onset starts when (a) a button appears that was not held in
    the previous row, (b) the previous row had no buttons (re-press
    after release), or (c) the same buttons repeat with the held-frame
    count resetting (e.g. ground 4HP held 8f, released, jump HP
    re-pressed: held 8 -> 1). Button releases (LP+HP -> LP) are NOT
    new onsets.
    """
    out, prev_btns, prev_held = [], set(), None
    for r in rows:
        cur = set(r["btn"].split("+")) if r["btn"] else set()
        new = cur - prev_btns
        h = _held(r)
        reset = (cur and cur == prev_btns and h is not None
                 and prev_held is not None and h < prev_held - 1)
        if cur and (new or not prev_btns or reset):
            out.append({"press": r["press"], "t": r["t"], "dir": r["dir"],
                        "btn": r["btn"], "seq": r["seq"], "new_btns": sorted(new)})
        prev_btns, prev_held = cur, h
    return out


def effective_dir(rows, onset_row_idx, press_t):
    """Direction to use for a press: the row's own dir, except that a
    jump is detected from any up-dir (7/8/9) row within 0.6s before the
    press (the stick is often back to neutral by the time the attack
    row is recorded, e.g. P2 jump MK at R1 11.30 whose row says dir 5).
    Returns (dir_for_classification, is_jump)."""
    d = rows[onset_row_idx]["dir"]
    for k in range(onset_row_idx - 1, max(-1, onset_row_idx - 12), -1):
        if press_t - rows[k]["press"] > 0.6:
            break
        if rows[k]["dir"] in ("7", "8", "9"):
            return d, True
    return d, False


def motion_tail(rows, onset_idx, n, window_s):
    """Last n non-neutral dirs before onset_idx, within window_s (oldest
    first), ordered by press time with consecutive repeats collapsed
    (a held direction produces many identical rows)."""
    t0 = rows[onset_idx]["press"]
    seq = [(rows[k]["press"], rows[k]["dir"])
           for k in range(max(0, onset_idx - 20), onset_idx)
           if t0 - rows[k]["press"] <= window_s and rows[k]["dir"] != "5"]
    seq.sort()
    dirs = []
    for _, d in seq:
        if not dirs or dirs[-1] != d:
            dirs.append(d)
    return "".join(dirs[-n:]) if n else "".join(dirs)


def motion_subseq(rows, onset_idx, pattern, window_s=0.8):
    """True if `pattern` (e.g. '236236') appears as a consecutive run in
    the deduped, press-time-ordered dir history before the onset."""
    tail = motion_tail(rows, onset_idx, 0, window_s)
    return pattern in tail


# ---------------------------------------------------------------- framedata
def parse_damage(s):
    """Return (lo, hi) plausible total damage from a SuperCombo damage string.

    Examples: '800' -> (800,800); '1200(800)' -> (800,1200);
    '500,900(1300)' -> (1300,1400); '200x7,800 (2200)' -> (2200,2200);
    '1700~3000' -> (1700,3000); '-' / '' -> None.
    """
    if not s or s.strip() in ("-", ""):
        return None
    s = s.replace("{{{hitstun}}}", "").strip()
    m = re.match(r"^(\d+)\s*~\s*(\d+)", s)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    paren = re.search(r"\(([^)]*)\)", s)
    main = re.sub(r"\([^)]*\)", "", s)
    totals = []
    for part in (main, paren.group(1) if paren else None):
        if not part:
            continue
        total, ok = 0, True
        for term in part.split(","):
            term = term.strip()
            if not term:
                continue
            mm = re.match(r"^(\d+)\s*x\s*(\d+)$", term)
            if mm:
                total += int(mm.group(1)) * int(mm.group(2))
            elif term.isdigit():
                total += int(term)
            else:
                ok = False
        if ok and total > 0:
            totals.append(total)
    if not totals:
        return None
    return (min(totals), max(totals))


class FrameData:
    def __init__(self, path):
        raw = json.load(open(path))
        self.by_input = {}
        for ch, moves in raw["characters"].items():
            for mv in moves:
                band = parse_damage(mv.get("damage") or "")
                # duplicate inputs (e.g. SA3 vs SA3 (CA)): keep the
                # non-CA entry; CA applies only at low HP.
                cur = self.by_input.setdefault(ch, {}).get(mv["input"])
                if cur and "(CA)" in mv["name"]:
                    continue
                self.by_input[ch][mv["input"]] = {
                    "name": mv["name"], "band": band,
                    "startup": mv.get("startup_int"),
                }

    def lookup(self, char, inp):
        return self.by_input.get(char, {}).get(inp)

    def lookup_with_fallback(self, char, inp):
        """Exact lookup; if a directional normal (6/4/2HP etc.) does not
        exist for the character, fall back to the neutral 5-version
        (SF6 gives the neutral normal when no directional one exists)."""
        fd = self.lookup(char, inp)
        if fd:
            return fd, inp, False
        if inp and len(inp) == 3 and inp[0] in "642" and not inp.startswith("j."):
            fd = self.lookup(char, "5" + inp[1:])
            if fd:
                return fd, "5" + inp[1:], True
        return None, inp, False


FDATA = FrameData(FD)

# ---------------------------------------------------------------- classification
# modern Cammy: posture -> button letter used by the framedata input string
# (stand = punch, crouch/jump = kick; Year-4 caveat: crouch M may be 2MP)
POSTURE = {"5": "stand", "6": "stand", "4": "stand",
           "2": "crouch", "1": "crouch", "3": "crouch",
           "8": "jump", "9": "jump", "7": "jump"}
BTN_PUNCH = {"L": "LP", "M": "MP", "H": "HP"}
BTN_KICK = {"L": "LK", "M": "MK", "H": "HK"}


def normal_input(dir_, btn, side):
    if side == "p1":
        posture = POSTURE.get(dir_, "stand")
        num = {"stand": "5", "crouch": "2", "jump": "j."}.get(posture, "5")
        letter = (BTN_PUNCH if posture == "stand" else BTN_KICK)[btn]
        return f"{num}{letter}"
    return f"{ {'5':'5','6':'6','4':'4','2':'2','1':'2','3':'2','8':'j.','9':'j.','7':'j.'}.get(dir_,'5')}{btn}"


def clean_parts(btn):
    if not btn or "?" in btn or "LBL" in btn:
        return None
    return btn.split("+")


def classify_p1(onset, rows, idx, eff_dir, is_jump):
    """Return (label, framedata_input, dmg_scale, note)."""
    btn, d = onset["btn"], eff_dir
    parts = clean_parts(btn)
    if parts is None:
        return ("ノイズ行 (判読不能)", None, 1.0, "buttons unreadable")
    # Super Arts: dir + H + SP
    if "SP" in parts and "H" in parts:
        sa = {"5": ("SA1 スピンドライブスマッシャー", "236236K"),
              "6": ("SA1 スピンドライブスマッシャー", "236236K"),
              "4": ("SA2 キラービースピン", "214214P"),
              "2": ("SA3 デルタレッドアサルト", "236236P"),
              "1": ("SA3 デルタレッドアサルト", "236236P"),
              "3": ("SA3 デルタレッドアサルト", "236236P")}.get(d)
        if sa:
            return (sa[0], sa[1], 1.0, "モダンSA (方向+強+SP)")
        return ("SA? (方向不明)", None, 1.0, f"SP+H dir={d}")
    # command DP tag: Cannon Spike (full damage)
    if "DP" in parts:
        strength = "M" if "M" in parts else "?"
        return (f"キャノンスパイク (コマンド入力{strength})", "623HK",
                1.0, "DPタグ行 (623必殺技はキャノンスパイクのみ)")
    # 1-button specials
    if parts == ["SP"]:
        if is_jump:
            return ("キャノンストライク 中 (1ボタン・空中)", "j.214K", 0.8,
                    "空中SP (ジャンプ検出)")
        sp = {"6": ("キャノンスパイク (1ボタン)", "623HK"),
              "5": ("スパイラルアロー 中 (1ボタン)", "236MK"),
              "4": ("アクセルスピンナックル 強 (1ボタン)", "214HP"),
              "2": ("フーリガンコンビネーション (1ボタン)", "236P"),
              "1": ("フーリガンコンビネーション (1ボタン)", "236P"),
              "3": ("フーリガンコンビネーション (1ボタン)", "236P"),
              "8": ("キャノンストライク 中 (1ボタン・空中)", "j.214K"),
              "9": ("キャノンストライク 中 (1ボタン・空中)", "j.214K"),
              "7": ("キャノンストライク 中 (1ボタン・空中)", "j.214K")}.get(d)
        if sp:
            return (sp[0], sp[1], 0.8, "SPボタン必殺技は80%ダメージ")
        return ("SP? (方向不明)", None, 0.8, f"SP dir={d}")
    # assist combos
    if "AUTO" in parts:
        atk = [p for p in parts if p in ("L", "M", "H")]
        if atk:
            first = {"L": "2LK", "M": "2MP", "H": "2HK"}.get(atk[0], "?")
            return (f"アシストコンボ ({atk[0]}始動)", first, 1.0,
                    "弱=小足2LK始動 (ベースライン)。ゲートは初段のみ参考")
        return ("アシスト (AUTOのみ)", None, 1.0, "AUTO hold row?")
    # throw
    if set(parts) == {"L", "M"}:
        return ("投げ", "4LPLK", 1.0, "モダン投げ L+M")
    # command-motion normals for P1 (e.g. 236+M = Spiral Arrow)
    if len(parts) == 1 and parts[0] in ("L", "M", "H"):
        tail = motion_tail(rows, idx, 3, 0.45)
        if tail in ("236", "214", "623"):
            kind = {"L": "LP", "M": "MP", "H": "HP"}[parts[0]]
            if tail == "623" and FDATA.lookup("Cammy", f"623{kind}"):
                return (f"キャノンスパイク? (623+{kind})", f"623{kind}", 1.0,
                        "モーション検出 (DPタグなし)")
            if FDATA.lookup("Cammy", f"{tail}{kind}"):
                return (f"必殺技 ({tail}+{kind})", f"{tail}{kind}", 1.0,
                        "モーション検出")
            # motion with no such special: a normal comes out in-game
            if is_jump:
                letter = BTN_KICK[parts[0]]
                return (f"通常技 j.{letter}", f"j.{letter}", 1.0,
                        f"({tail}モーションありだが{tail}{kind}はキャミィに存在しないため通常技扱い)")
            inp = normal_input(d, parts[0], "p1")
            return (f"通常技 {inp}", inp, 1.0,
                    f"({tail}モーションありだが{tail}{kind}はキャミィに存在しないため通常技扱い)")
        if is_jump:
            letter = BTN_KICK[parts[0]]
            return (f"通常技 j.{letter}", f"j.{letter}", 1.0,
                    "ジャンプ攻撃 (直前0.6秒に上方向あり)")
        inp = normal_input(d, parts[0], "p1")
        return (f"通常技 {inp}", inp, 1.0, "モダン通常技 (立ち=パンチ/しゃがみ・ジャンプ=キック)")
    if len(parts) == 2 and all(p in ("L", "M", "H") for p in parts):
        return (f"複数ボタン {btn} (OD?/要確認)", None, 1.0, "2ボタン同時押し")
    return (f"未分類 {btn}", None, 1.0, "分類ルールなし")


def classify_p2(onset, rows, idx, eff_dir, is_jump):
    btn, d = onset["btn"], eff_dir
    parts = clean_parts(btn)
    if parts is None:
        return ("ノイズ行 (判読不能)", None, 1.0, "buttons unreadable")
    if parts == ["MP", "MK"]:
        return ("ドライブパリィ", None, 1.0, "ダメージなし。直前の別入力が原因の可能性")
    if set(parts) == {"LP", "LK"}:
        return ("投げ", None, 1.0, "クラシック投げ LP+LK (1200)")
    # OD: exactly two P buttons or two K buttons
    if len(parts) == 2 and all(p.endswith("P") for p in parts):
        tail = motion_tail(rows, idx, 3, 0.45)
        tail6 = motion_tail(rows, idx, 6, 0.8)
        if tail6 in ("236236", "214214"):
            return (f"SA? ({tail6}+PP)", f"{tail6}P", 1.0, "OD/スーパー疑い")
        if tail in ("236", "623", "214"):
            return (f"OD必殺技 ({tail}+PP)", f"{tail}PP", 1.0, "OD (2P同時押し)")
        return ("OD? (モーションなし)", None, 1.0, f"2P同時押し dir={d}")
    if len(parts) == 2 and all(p.endswith("K") for p in parts):
        tail = motion_tail(rows, idx, 3, 0.45)
        if tail in ("236", "623", "214"):
            return (f"OD必殺技 ({tail}+KK)", f"{tail}KK", 1.0, "OD (2K同時押し)")
        return ("OD? (モーションなし)", None, 1.0, f"2K同時押し dir={d}")
    if len(parts) > 2:
        return (f"連打/マッシュ {btn}", None, 1.0, "3ボタン以上同時押しは連打とみなす")
    if len(parts) == 1 and parts[0] in ("LP", "MP", "HP", "LK", "MK", "HK"):
        b = parts[0]
        tail = motion_tail(rows, idx, 3, 0.45)
        tail6 = motion_tail(rows, idx, 6, 0.8)
        if tail6 in ("236236", "214214"):
            return (f"スーパー ({tail6}+{b})", f"{tail6}{'P' if b.endswith('P') else 'K'}",
                    1.0, "6方向モーション検出")
        if tail in ("236", "623", "214"):
            kind = "P" if b.endswith("P") else "K"
            if FDATA.lookup("Sagat", f"{tail}{b}"):
                return (f"必殺技 ({tail}+{b})", f"{tail}{b}", 1.0, "モーション検出")
            # e.g. 623+K / 214+P do not exist for Sagat: the motion is
            # ignored in-game and a normal comes out.
            note_motion = f"({tail}モーションありだが{tail}{b}はサガットに存在しないため通常技扱い)"
            if is_jump:
                return (f"通常技 j.{b}", f"j.{b}", 1.0, note_motion)
            inp = normal_input(d, b, "p2")
            return (f"通常技 {inp}", inp, 1.0, note_motion)
        if is_jump:
            return (f"通常技 j.{b}", f"j.{b}", 1.0,
                    "ジャンプ攻撃 (直前0.6秒に上方向あり)")
        inp = normal_input(d, b, "p2")
        return (f"通常技 {inp}", inp, 1.0, "クラシック通常技")
    return (f"未分類 {btn}", None, 1.0, "分類ルールなし")


def gate_for(fd, scale, observed):
    """Damage-band gate for one candidate: PASS / exceeds (merged combo)
    / below (scaled or partial hit) / far-below (probably the wrong
    move or noise) / no-damage-data / not-in-framedata / n/a."""
    if not fd:
        return "n/a"
    if not fd["band"]:
        return "no-damage-data"
    lo, hi = fd["band"]
    lo, hi = lo * scale, hi * scale
    if lo * 0.8 <= observed <= hi * 1.15:
        return "PASS"
    if observed > hi * 1.15:
        return "exceeds (合体/コンボ疑い)"
    if observed < lo * 0.5:
        return "far-below (別技/ノイズ疑い)"
    return "below (スケーリング/部分ヒット疑い)"


# ---------------------------------------------------------------- main
def main():
    tl = json.load(open(TL))
    logs = {"P1": load_log(f"{BASE}/proto/full_p1_log.csv"),
            "P2": load_log(f"{BASE}/proto/full_p2_log.csv")}
    onset_idx = {}
    for side, rows in logs.items():
        ons = onsets(rows)
        # map each onset back to its row index for motion lookup
        seq_to_i = {r["seq"]: i for i, r in enumerate(rows)}
        onset_idx[side] = [(o, seq_to_i[o["seq"]]) for o in ons]

    results, counts = [], Counter()
    for rnd in tl["rounds"]:
        events = rnd["events"]

