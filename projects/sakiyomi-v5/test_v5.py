import tempfile, os, sqlite3
from iscorer import ScoreOutput, BaselineAdapter
from signal_events import SignalEvents

# tie mass explicit; confidence=max flaw avoided
s = ScoreOutput("2026-12-22T00:00:00Z","m","v1",60,p_up=0.50,p_down=0.41)
assert abs(s.p_tie-0.09)<1e-9 and s.direction=="UP" and s.p_win==0.50
assert s.decide()=="HOLD"  # 0.50 < 0.56 despite max(p,1-p)=0.50 tie-inflation avoided
try:
    ScoreOutput("t","m","v",60,p_up=0.7,p_down=0.5).validate(); assert False
except AssertionError: pass

# baseline adapter preserves firing rule
a = BaselineAdapter()
fire = a.score("t", {"p1m_up":0.60,"p5m_up":0.55,"exhausted":False})
hold = a.score("t", {"p1m_up":0.60,"p5m_up":0.45,"exhausted":False})
exh  = a.score("t", {"p1m_up":0.60,"p5m_up":0.55,"exhausted":True})
assert "baseline_fire" in fire.reason_codes
assert "baseline_hold" in hold.reason_codes and "baseline_hold" in exh.reason_codes

# ledger append-only + hash chain + drift
p = os.path.join(tempfile.mkdtemp(), "se.sqlite")
led = SignalEvents(p)
for i in range(40):
    led.append(fire.to_dict(), mode="shadow", entry_price=100.0,
               outcome_win=1 if i < 20 else 0, jst_hour=20)
d = led.drift_check(expected_wr=0.65)
assert d["n"]==40 and abs(d["actual_wr"]-0.5)<1e-9 and d["alert"] is True
for sql in ["UPDATE signal_events SET p_up=0", "DELETE FROM signal_events"]:
    try:
        led.db.execute(sql); led.db.commit(); assert False, sql
    except sqlite3.IntegrityError: led.db.rollback()
print("ALL PASS")
