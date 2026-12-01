---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:45:06.033216Z
board_id: 2026-12-01T05:45:06.033216Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (16/18) sensei.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/sensei.py -----
#!/usr/bin/env python3
"""SF6 Sensei MCP client — read-only, no auth, no account involvement.

Data source: SuperCombo Wiki (CC-BY-SA) served by the public SF6 Sensei MCP
endpoint. Used in our pipeline as (1) the punish-candidate generator for the
missed-punish detector and (2) a freshness cross-check for the local
frame-data snapshot. It never touches Capcom services or the game client.

Usage:
  sensei.py get_move <character> <move>            e.g. get_move sagat 623HP
  sensei.py find_punish <my> <opp> <oppMove>       e.g. find_punish cammy sagat 236HK
  sensei.py find_punish_adv <my> <onBlock>         e.g. find_punish_adv cammy -33
  sensei.py char_data <character> [category]
  sensei.py list_characters
Add --json to find_punish for machine-readable trimmed output (gate use).

Notes: character ids are English slugs (cammy, sagat, ...). find_punish
candidates are filtered to damage-bearing moves (Drive-system entries such
as parry are dropped) and sorted by damage. Sensei itself warns: range and
distance are NOT considered, and Drive Rush / cancel punishes are excluded.
For distance-dependent moves (e.g. Tiger Knee Crush -5/+5 by spacing) the
returned onBlock is the close-range value — treat with care in the gate.
"""
import json
import subprocess
import sys

ENDPOINT = "https://sf6-sensei-mcp.msnsgw.workers.dev/"
_id = 0


def rpc(method, params):
    global _id
    _id += 1
    payload = json.dumps({"jsonrpc": "2.0", "id": _id, "method": method, "params": params})
    out = subprocess.run(
        ["curl", "-sS", "-m", "30", "-X", "POST", ENDPOINT,
         "-H", "Content-Type: application/json",
         "-H", "Accept: application/json, text/event-stream",
         "-d", payload],
        capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"curl failed: {out.stderr.strip()}")
    for line in out.stdout.splitlines():
        if line.startswith("data: "):
            return json.loads(line[6:])
    raise RuntimeError("no data line in MCP response")


def call_tool(name, args):
    r = rpc("tools/call", {"name": name, "arguments": args})
    return json.loads(r["result"]["content"][0]["text"])


def cmd_get_move(char, move):
    t = call_tool("get_move", {"character": char, "move": move, "language": "en"})
    if t.get("error"):
        print("ERROR:", t["error"], "| suggestions:", t.get("suggestions"))
        return 1
    for m in t.get("matches", []):
        keep = {k: m.get(k) for k in ("name", "input", "damage", "startup", "active",
                                      "recovery", "totalFrames", "onBlock", "onHit",
                                      "onPunishCounter", "guard", "cancel", "chipDamage")
                if m.get(k) is not None}
        print(json.dumps(keep, ensure_ascii=False))
    return 0


def cmd_find_punish(my, opp=None, move=None, on_block=None, as_json=False, limit=10):
    args = {"myCharacter": my, "language": "en"}
    if opp:
        args["opponentCharacter"] = opp
    if move:
        args["opponentMove"] = move
    if on_block is not None:
        args["onBlock"] = on_block
    t = call_tool("find_punish", args)
    if t.get("error"):
        print("ERROR:", t["error"])
        return 1
    cands = [c for c in t.get("candidates", [])
             if c.get("damage") and c.get("category") != "drive"]
    cands.sort(key=lambda c: (-(c["damage"] or 0), c.get("startup") or 999))
    trimmed = {
        "punishable": t.get("punishable"),
        "situation": t.get("situation"),
        "caveats": t.get("caveats"),
        "candidates": [
            {"input": c["input"]["numpad"], "name": c["name"]["en"],
             "startup": c.get("startup"), "damage": c.get("damage"),
             "onBlock": c.get("onBlock"), "category": c.get("category")}
            for c in cands[:limit]],
        "candidate_count": len(cands),
    }
    if as_json:
        print(json.dumps(trimmed, ensure_ascii=False))
    else:
        sit = trimmed["situation"] or {}
        print(f"punishable: {trimmed['punishable']} | my advantage: {sit.get('myFrameAdvantage')}F"
              f" | opponent move: {(sit.get('opponentMove') or {}).get('name')}"
              f" (onBlock {(sit.get('opponentMove') or {}).get('onBlock')})")
        print(f"damaging candidates: {trimmed['candidate_count']} (top {limit} by damage)")
        for c in trimmed["candidates"]:
            print(f"  {c['input']:>12}  {c['name']:<28} startup {c['startup']:>3}  dmg {c['damage']:>5}")
        for cv in trimmed["caveats"] or []:
            print("  caveat:", cv)
    return 0


def main(argv):
    as_json = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    if not argv:
        print(__doc__)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "get_move" and len(rest) == 2:
        return cmd_get_move(rest[0], rest[1])
    if cmd == "find_punish" and len(rest) == 3:
        return cmd_find_punish(rest[0], opp=rest[1], move=rest[2], as_json=as_json)
    if cmd == "find_punish_adv" and len(rest) == 2:
        return cmd_find_punish(rest[0], on_block=int(rest[1]), as_json=as_json)
    if cmd == "char_data" and 1 <= len(rest) <= 2:
        args = {"character": rest[0], "language": "en"}
        if len(rest) == 2:
            args["category"] = rest[1]
        print(json.dumps(call_tool("get_character_frame_data", args), ensure_ascii=False))
        return 0
    if cmd == "list_characters":
        t = call_tool("list_characters", {"language": "en"})
        print(", ".join(c["id"] for c in t.get("characters", [])))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

