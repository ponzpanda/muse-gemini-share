---
name: swarm-budget
description: >-
  Quota-aware orchestration for Antigravity/T3 swarm and subagent work. Use before
  spawning any swarm, parallel workers, or multi-agent fan-out, and when deciding
  model tiers, worker counts, or whether a task should stay single-agent. Don't use
  for ordinary single-agent edits or reviews that need no delegation.
---

# Swarm budget (quota-aware orchestration)

Multi-agent work burns roughly an order of magnitude more tokens than a single
agent. Parallelism buys speed and coverage, not efficiency. Default to one
agent; escalate only when the task is genuinely parallel, context-heavy, or
needs independent verification.

## 1. Effort routing (decide before spawning)

| Task shape | Route |
|---|---|
| Simple fact / small fix / single file | 1 agent, no swarm |
| Comparison / 2-4 independent slices | 2-4 workers, capped |
| Large parallel research or implementation | Swarm, max 4 concurrent |
| Screening, formatting, mechanical checks | Cheapest tier (free/local/Muse subagent), never frontier |

If slices depend on each other's intermediate results, do not parallelize.
Sequential single-agent work is cheaper and usually better for coupled code.

## 2. Planner / worker split

- Planner (strongest model, e.g. Neon): decompose, decide, write explicit
  briefs. Planner does not implement; its context stays free of detail.
- Workers (efficient tier): one narrow, fully-specified leaf task each.
  Workers do not re-plan the whole job.
- Workers generate most tokens. Putting frontier models on every worker is the
  fastest way to burn quota. Use top-tier workers only when the leaf task
  itself needs frontier reasoning, or deliberately to spend a separate quota
  pool that would otherwise expire unused.
- Judge a planner by total downstream worker burn, not by its own usage.
  Vague decomposition = expensive workers.

## 3. Briefs (every worker, no exceptions)

Each worker brief contains exactly: objective, output format, tool/source
guidance, boundaries (what not to touch), and a stop condition.
Give only the slice the worker needs: file paths, the board/task summary,
acceptance criteria. Never paste whole histories or whole repos.
Workers return condensed findings (metrics as raw values), not transcripts.

## 4. Hard caps

- Max 4 concurrent workers unless the user explicitly approves more.
- One swarm round, then re-evaluate. No automatic second round.
- Per-task budget: state worker count x expected turns before starting.
  If usage is unknown or quota is tight, halve the plan.
- Stop early when enough evidence is in. Continuing after saturation is waste.
- Checkpoint state to a file (board.json / result.json) at each round so a
  quota cutoff loses nothing.

## 5. Quota awareness

- All Antigravity surfaces (App, CLI, T3 provider) share one account quota.
  T3 does not add quota.
- Before a swarm, check or ask for remaining quota and reset time. If unknown,
  assume tight.
- Reserve frontier quota for planning, hard debugging, and final verification.
  Push screening and bulk reading to cheaper tiers first.
- Report burn after the run: workers used, model tiers, outcome. If a swarm
  did not beat a single agent, say so and tighten the routing next time.

## 6. Coordination hygiene

- Non-overlapping scopes per worker (files, questions, or hypotheses).
- Shared decisions go in one shared doc/board, not in worker chat.
- Verify with evidence (tests, hashes, exit codes), not worker self-reports.
- Handoff is files, not memory: results land in .result.json / board.json so
  Muse, agy, T3, and Gemini can all resume from the same state.
