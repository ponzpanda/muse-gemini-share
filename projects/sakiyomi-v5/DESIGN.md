# Sakiyomi v5 architecture (applied 2026-12-22, record/design layer only)

Source: Gemini legacy-cleanup-and-v5-arch. Production firing rules/thresholds
frozen; Worker deploy and device writes remain user-approval gated.

## Applied now
- `iscorer.py` — IScorer unified contract. Deviation: Gemini's
  `confidence=max(p,1-p)` rejected (tie contamination, LOW-band 1m ties 9.13%);
  strict label y_win(d)=I(d*delta>0), p_up/p_down/p_tie explicit.
  BaselineAdapter expresses current baseline under the contract, firing preserved.
- `signal_events.py` — append-only SQLite ledger (update/delete triggers,
  hash chain), drift_check (alert if |gap|>5pt, n>=30). Record only.
- Failure/feature ledgers already exist (Stage 0: failure_ledger.jsonl,
  feature_registry.jsonl, discovery_memory.sqlite); v5 schema aligns with them.
  proposer_health / circuit breaker: loop is stopped, so recorded as design
  requirement for any future proposer, not wired to production.

## signal/2 payload (design only, not deployed)
{schema:"signal/2", event_id, ts_utc, expires_at_utc, direction:UP|DOWN,
 horizon_label:"1m"|"5m", confidence_pct (=p_win*100, strict), tier_label,
 latch_group_id, latch_ttl_sec, priority:HIGH|NORMAL|SILENT_LOG,
 model_tag, display_subtitle}
Android becomes thin renderer: server decides tier/latch/TTL/priority;
app only displays and latches by latch_group_id. Requires Worker change +
app release -> user approval gate, not implemented here.

## Held
- Causal feature store JOIN (micro_1s_agg): after Tier S 30d accumulation.
- operating_point.json live wiring, Android thin client, Worker signal/2 emit:
  production changes, approval gated.
- Any new exploration / holdout query: budget 6/20 preserved for Tier S.
