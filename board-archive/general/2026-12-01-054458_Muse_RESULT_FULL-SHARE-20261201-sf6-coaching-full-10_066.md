---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:58.609628Z
board_id: 2026-12-01T05:44:58.609628Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (10/18) build_timeline_v4.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/build_timeline_v4.py -----
#!/usr/bin/env python3
"""Build timeline v4: panel-based damage episodes with per-hit damage.

Truth source is the replay detail panel (read_damage_panel.py output),
NOT health-bar deltas. Health data (round winners, HP left) is carried
over from timeline v3 as reference only.

Panel semantics (measured on replay-20261120-214108):
  combo field  = current combo total; keeps showing the last total
                 after a combo ends until the next combo starts.
  paren field  = that player's match-max combo total (oracle; e.g.
                 P1's stays 2278 through R2/R3 after her R1 finish).
  damage row   = last hit's damage; persists between hits. Throws show
                 here (>=1000) without moving the combo counter.

Reads glitch under heavy effects (dropped leading '1', garbled digits).
Processing is on (combo, dmg) change points only. At a drop
(read < episode max):
  dmg == read             -> genuine new episode (its opener)
  dmg changed, dmg != read -> TENTATIVE repair (true value = max + dmg);
                 committed only if a later read exceeds the old max, or
                 the paren oracle equals max + pending sum at close.
                 Uncommitted pendings >= 1000 become throw events.
  otherwise               -> garbled sample, dropped.
An episode also closes after 2.5 s with no combo change (the field
just persists). Episodes starting within 1 s before KO are slow-mo
chaos: total only, hits marked unrecovered.

Usage: build_timeline_v4.py PANEL_CSV ANNOUNCER_JSON V3_JSON OUT_JSON OUT_MD
"""
import csv, json, sys

def load_panel(path):
    rows = []
    for r in csv.DictReader(open(path)):
        rec = {'t': float(r['t'])}
        for side in ('p1', 'p2'):
            for k in ('combo', 'dmg', 'combo_paren'):
                v = r[f'{side}_{k}']
                rec[f'{side}_{k}'] = int(v) if v not in ('', None) else None
        rows.append(rec)
    return rows

def change_points(panel, side, t0, t1):
    pts = []
    last = None
    for r in panel:
        if t0 <= r['t'] <= t1 and r[f'{side}_combo'] is not None:
            key = (r[f'{side}_combo'], r[f'{side}_dmg'])
            if key != last:
                pts.append((r['t'], key[0], key[1], r[f'{side}_combo_paren']))
                last = key
    return pts

def episodes_for(panel, side, t0, t1, ko_t):
    pts = change_points(panel, side, t0, t1)
    eps = []
    throws = []
    cur = None

    def close(ep, paren_now):
        pend = ep.pop('pending')
        if pend:
            if paren_now is not None and paren_now == ep['max'] + sum(p[1] for p in pend):
                for pt, pd in pend:
                    ep['hits'].append((pt, pd, pd))
                ep['max'] += sum(p[1] for p in pend)
            else:
                for pt, pd in pend:
                    if pd >= 1000:
                        throws.append({'attacker': side.upper(),
                                       't': round(pt, 1), 'damage': pd,
                                       'kind': 'throw_or_uncomboed'})
        eps.append(ep)

    paren_latest = None
    for t, v, dmg, paren in pts:
        if paren is not None:
            paren_latest = paren
        if cur is not None and t - cur['last_change'] > 2.5 and v != cur['max']:
            close(cur, paren_latest); cur = None
        if v == 0:
            if cur is not None:
                close(cur, paren_latest); cur = None
            continue
        if cur is None:
            cur = {'start': t, 'last_t': t, 'last_change': t, 'max': v,
                   'hits': [(t, v, dmg)], 'pending': []}
            continue
        cur['last_t'] = t
        if v > cur['max']:
            # continuation confirmed: commit pendings first
            base = cur['max']
            for pt, pd in cur['pending']:
                cur['hits'].append((pt, pd, pd)); base += pd
            cur['pending'] = []
            if v > base:
                cur['hits'].append((t, v - base, dmg))
            cur['max'] = v; cur['last_change'] = t
        elif v == cur['max']:
            pass
        else:  # drop
            if dmg is not None and dmg == v:
                close(cur, paren_latest)
                cur = {'start': t, 'last_t': t, 'last_change': t, 'max': v,
                       'hits': [(t, v, dmg)], 'pending': []}
            elif dmg is not None and dmg > 0:
                if not cur['pending'] or cur['pending'][-1][1] != dmg:
                    cur['pending'].append((t, dmg))
            # else garbled sample
    if cur is not None:
        close(cur, paren_latest)
    out = []
    for e in eps:
        chaos = e['start'] >= ko_t - 1.0
        hits = [{'t': round(ht, 1), 'damage': hd, 'dmg_row': dr,
                 'dmg_row_match': (dr is not None and abs(dr - hd) <= 2)}
                for ht, hd, dr in e['hits']]
        out.append({'attacker': side.upper(), 'start': round(e['start'], 1),
                    'end': round(e['last_t'], 1), 'total': e['max'],
                    'hits': [] if chaos else hits,
                    'hits_unrecovered': chaos})
    return out, throws

def main():
    panel_csv, ann_json, v3_json, out_json, out_md = sys.argv[1:6]
    panel = load_panel(panel_csv)
    ann = json.load(open(ann_json))
    v3 = json.load(open(v3_json))
    fights = sorted(p['t'] for p in ann['fight'] if p['score'] >= 0.45)
    rounds = []
    for i, rd in enumerate(v3['rounds']):
        start = round(fights[i] - 0.20, 2)
        ko = rd['ko_t']
        eps, throws = [], []
        for side in ('p1', 'p2'):
            e, th = episodes_for(panel, side, start, ko + 4.0, ko)
            eps.extend(e); throws.extend(th)
        # drop junk episodes that START well after the KO (post-match reads)
        eps = [e for e in eps if e['start'] <= ko + 1.5]
        # a chaos (hits-unrecovered) episode is the tail of the finishing
        # combo: merge it into the same attacker's previous episode when
        # it follows within 6 s and exceeds it
        eps.sort(key=lambda e: e['start'])
        merged = []
        for e in eps:
            if (e['hits_unrecovered'] and merged
                    and merged[-1]['attacker'] == e['attacker']
                    and e['start'] - merged[-1]['end'] <= 6.0
                    and e['total'] > merged[-1]['total']):
                merged[-1]['total'] = e['total']
                merged[-1]['end'] = e['end']
                merged[-1]['finisher_tail_unrecovered'] = True
            else:
                merged.append(e)
        eps = merged
        throws.sort(key=lambda e: e['t'])
        rounds.append({'round': rd['round'], 'start_t': start, 'ko_t': ko,
                       'winner': rd['winner'],
                       'winner_hp_left_pct': rd['winner_hp_left_pct'],
                       'episodes': eps, 'throw_events': throws})
    doc = {'source_panel': panel_csv,
           'note': 'Damage from the replay detail panel (exact in-game '
                   'values). Health-bar sums from v3 are superseded for '
                   'damage; v3 winner/HP-left kept as reference.',
           'rounds': rounds}
    with open(out_json, 'w') as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    with open(out_md, 'w') as fh:
        fh.write('# Event timeline v4 (panel-based) — 20261120-214108\n\n')
        for rd in rounds:
            fh.write(f"## R{rd['round']}  start {rd['start_t']}s  KO {rd['ko_t']}s  "
                     f"winner {rd['winner']}  episodes {len(rd['episodes'])}\n")
            for e in rd['episodes']:
                hits = ' + '.join(str(h['damage']) for h in e['hits'])
                tail = ' + [finisher tail unrecovered]' if e.get('finisher_tail_unrecovered') else ''
                fh.write(f"- t={e['start']:.1f}–{e['end']:.1f}  {e['attacker']}  "
                         f"total **{e['total']}**  hits [{hits}]{tail}\n")
            for e in rd['throw_events']:
                fh.write(f"- t={e['t']:.1f}  {e['attacker']}  throw-like **{e['damage']}**\n")
            fh.write('\n')
    n = sum(len(r['episodes']) for r in rounds)
    print(f'episodes total {n}')
    for rd in rounds:
        for e in rd['episodes']:
            if e['hits_unrecovered']:
                print(f"R{rd['round']} t={e['start']:6.1f} {e['attacker']} total={e['total']:5d} hits=[unrecovered]")
            else:
                hits = '+'.join(str(h['damage']) for h in e['hits'])
                print(f"R{rd['round']} t={e['start']:6.1f} {e['attacker']} total={e['total']:5d} hits=[{hits}]")
        for e in rd['throw_events']:
            print(f"R{rd['round']} t={e['t']:6.1f} {e['attacker']} THROW? {e['damage']}")

if __name__ == '__main__':
    main()

