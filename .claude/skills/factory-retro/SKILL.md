---
name: factory-retro
description: Retrospective on the factory itself - what slowed work items, which agent prompts, standards or gates to change, and whether any gate has the evidence to move up the autonomy ladder. Use after each epic or every ~10 work items.
---

# Factory retro

1. Read `state/events.jsonl` for the period and count: items per phase and flow, blocked and failed events, loops at the review gate and BLOCK reasons by agent, escalations, `blocked-spec` cases, `stalled` runs.
2. Measure what `factory/team.md` section 7 lists: how often the owner edited a spec or plan (from `gate` events, material versus cosmetic), defects found after the PR, time per phase, second-opinion findings that held versus rejected, flaky tests caught, reviewer misses (a real issue found by Codex or the owner that the Claude reviewers passed).
3. Read `state/lessons.md` and the dossiers of the slowest items.
4. Write `state/retro-<date>.md`: what worked, what blocked, 3 concrete changes (agent prompt edits, standards rule changes, new skill, gate change).
5. **Autonomy:** for each repo, flow and gate, report the evidence the way `factory/autonomy.md` section 11 describes (eligible items in shadow, material misses, escaped defects, audit results, the rule-of-three bound, repo readiness), and say plainly when a sample is too thin to conclude. Recommend, never decide.
6. Apply prompt and skill edits that are clearly improvements; propose autonomy, standards or constitution changes to the owner through the escalate skill, and record the owner's answers in `state/decisions.md`.
