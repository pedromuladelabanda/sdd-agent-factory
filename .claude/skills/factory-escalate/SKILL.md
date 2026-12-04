---
name: factory-escalate
description: Record a question only the owner can answer and notify him (through whatever channel you configure). Use for legal doubts, ask_first items, repeated failures, conflicting verdicts, blocked specs.
---

# Escalate

1. Append to `state/escalations.md`: `## <date> <repo> <slug>`, the exact question, options with a **recommendation**, what is blocked, and references (file:line, PR, log). Name the type: escalation, blocked spec, stalled run, CI red or limit reached.
2. Log: `python3 scripts/log_event.py --repo <r> --item <slug> --phase escalate --agent <you> --status blocked --msg "<question in one line>"`.
3. Notify: your notify command (a script of your own; none is bundled) with `"<repo>: needs your decision - <one line>"` (message text from a file if it has special characters). When the Slack app exists, the notify dispatcher posts the card in the item's thread and a line in `#factory-needs-you` instead, with Telegram as fallback.
4. Set the item status to `waiting-owner` (or `blocked-spec`) in the dossier, stop work on it, and continue other items only if independent. When the owner answers, record his decision in `state/decisions.md` and resume at the phase that raised it.
5. Never include secrets, real data or private diffs in the notification.
