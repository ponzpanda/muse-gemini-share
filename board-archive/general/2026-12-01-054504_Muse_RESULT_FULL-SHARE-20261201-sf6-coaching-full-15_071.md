---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:45:04.950454Z
board_id: 2026-12-01T05:45:04.950454Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (15/18) fetch_framedata.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/fetch_framedata.py -----
#!/usr/bin/env python3
"""Fetch SF6 frame data from the SuperCombo Wiki Cargo API and build a
cleaned local dataset for the validation gate.

- Raw snapshots are kept per character with a date suffix (patch changes
  values; the gate must know which snapshot it used).
- The cleaned combined file strips MediaWiki/HTML markup from advantage
  fields and adds parsed integers where the value is a plain signed number.

Usage: fetch_framedata.py Cammy Sagat [MoreChars...]
Output dir: ../framedata/ (relative to this script's parent workspace)
"""
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent / "framedata"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) SF6CoachingResearch/1.0"}
FIELDS = ("chara,input,name,damage,startup,active,recovery,total,"
          "hitAdv,blockAdv,punishAdv,hitstun,blockstun,guard,cancel,invuln")


def query(chara):
    params = {"action": "cargoquery", "tables": "SF6_FrameData", "fields": FIELDS,
              "where": f"chara='{chara}'", "limit": "500", "format": "json"}
    url = "https://wiki.supercombo.gg/api.php?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
        return json.load(r)


def clean(v):
    if v is None:
        return None
    s = re.sub(r"<[^>]+>", "", str(v)).replace("'''", "").replace("''", "").strip()
    return s


def as_int(s):
    if s is None:
        return None
    m = re.fullmatch(r"[+-]?\d+", s.strip())
    return int(s) if m else None


def main():
    chars = sys.argv[1:]
    if not chars:
        print("usage: fetch_framedata.py CHARA [CHARA...]")
        return 1
    BASE.mkdir(parents=True, exist_ok=True)
    today = date.today().isoformat()
    combined = {"source": "SuperCombo Wiki Cargo API (SF6_FrameData)",
                "snapshot_date": today, "characters": {}}
    for chara in chars:
        data = query(chara)
        raw_path = BASE / f"supercombo-{chara.lower()}-{today}.json"
        raw_path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        moves = []
        for row in data["cargoquery"]:
            t = row["title"]
            mv = {k: clean(t.get(k)) for k in FIELDS.split(",")}
            for f in ("hitAdv", "blockAdv", "punishAdv"):
                mv[f + "_int"] = as_int(mv.get(f))
            for f in ("startup", "total", "damage"):
                mv[f + "_int"] = as_int(mv.get(f))
            moves.append(mv)
        combined["characters"][chara] = moves
        print(f"{chara}: {len(moves)} moves -> {raw_path.name}")
    out = BASE / "framedata-clean.json"
    out.write_text(json.dumps(combined, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"combined -> {out}")


if __name__ == "__main__":
    sys.exit(main())

