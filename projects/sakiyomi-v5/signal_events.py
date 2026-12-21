"""signal_events append-only ledger (record only; no firing change)."""
import sqlite3, uuid, json, hashlib

SCHEMA = """
CREATE TABLE IF NOT EXISTS signal_events(
 event_id TEXT PRIMARY KEY, ts_utc TEXT NOT NULL, mode TEXT NOT NULL,
 model_id TEXT NOT NULL, model_version TEXT, horizon_sec INTEGER,
 direction TEXT, p_up REAL, p_down REAL, p_tie REAL, p_win REAL,
 decision TEXT, tier TEXT, entry_price REAL, outcome_price REAL,
 outcome_win INTEGER, eval_latency_ms REAL, jst_hour INTEGER, vol_z REAL,
 reason_codes TEXT, prev_hash TEXT, row_hash TEXT);
CREATE INDEX IF NOT EXISTS idx_se_ts ON signal_events(ts_utc);
CREATE INDEX IF NOT EXISTS idx_se_model ON signal_events(model_id, mode);
"""
# append-only enforced by triggers
TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS se_no_update BEFORE UPDATE ON signal_events
BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER IF NOT EXISTS se_no_delete BEFORE DELETE ON signal_events
BEGIN SELECT RAISE(ABORT,'append-only'); END;
"""
class SignalEvents:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA + TRIGGERS)
    def append(self, score: dict, mode="shadow", entry_price=None, **kw):
        prev = self.db.execute(
            "SELECT row_hash FROM signal_events ORDER BY rowid DESC LIMIT 1").fetchone()
        prev_hash = prev[0] if prev else "GENESIS"
        event_id = kw.pop("event_id", str(uuid.uuid4()))
        row = dict(event_id=event_id, ts_utc=score["ts_utc"], mode=mode,
                   model_id=score["model_id"], model_version=score.get("model_version"),
                   horizon_sec=score.get("horizon_sec"), direction=score.get("direction"),
                   p_up=score.get("p_up"), p_down=score.get("p_down"),
                   p_tie=score.get("p_tie"), p_win=score.get("p_win"),
                   decision=score.get("decision"), tier=score.get("tier"),
                   entry_price=entry_price, outcome_price=kw.get("outcome_price"),
                   outcome_win=kw.get("outcome_win"),
                   eval_latency_ms=kw.get("eval_latency_ms"),
                   jst_hour=kw.get("jst_hour"), vol_z=kw.get("vol_z"),
                   reason_codes=json.dumps(score.get("reason_codes", [])),
                   prev_hash=prev_hash)
        row["row_hash"] = hashlib.sha256(
            (prev_hash + json.dumps(row, sort_keys=True)).encode()).hexdigest()
        cols = ",".join(row); ph = ",".join("?" * len(row))
        self.db.execute(f"INSERT INTO signal_events({cols}) VALUES({ph})", list(row.values()))
        self.db.commit(); return event_id
    def drift_check(self, expected_wr, model_id=None, min_n=30, threshold_pt=5.0):
        q = "SELECT COUNT(*), AVG(outcome_win) FROM signal_events WHERE outcome_win IS NOT NULL"
        args = []
        if model_id: q += " AND model_id=?"; args.append(model_id)
        n, wr = self.db.execute(q, args).fetchone()
        if not n or n < min_n: return {"n": n or 0, "status": "insufficient"}
        gap = (wr - expected_wr) * 100
        return {"n": n, "actual_wr": wr, "expected_wr": expected_wr,
                "gap_pt": gap, "alert": abs(gap) > threshold_pt}
