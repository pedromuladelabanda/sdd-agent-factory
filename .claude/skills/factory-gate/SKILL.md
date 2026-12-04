---
name: factory-gate
description: Record a gate decision (classification, spec, plan, PR go-ahead, merge) as an event, in the same format Slack uses, so autonomy evidence is complete even when the owner approves from the terminal. Use right after the owner approves, edits or rejects at a gate, and for the would-be decision of a gate in shadow mode.
---

# Record a gate decision

Gates and their ids are in `factory/autonomy.md` section 2: `classification` (G1), `spec_simple` (G2), `spec_complex` (G3), `plan` (G4), `pr_go_ahead` (G5), `merge_integration` (G6).

1. Read the repo's gate mode from `registry/repos.yaml` (defaults merged): `manual`, `shadow` or `auto`.
2. Collect:
   - `factory_verdict`: what the factory proposes or would decide (`approve` or `reject`), `n/a` for a plain manual gate;
   - `owner_verdict`: `approve`, `edit` or `reject`, `n/a` for an automatic decision not yet audited;
   - `edit_class`, only when the owner edited: ask him whether the edit was `cosmetic` (wording, order, formatting) or `material` (changes meaning, scope or AC; a rejection counts as material). Propose a guess and let him correct it;
   - `artifact_version` (for example `spec v2`), `eligible` and `reasons` (the checks of `autonomy.md` section 5).
3. Log with the script (the JSON goes in a file written with Write if it has special characters, then pass its content; never build it with backticks):

   `python3 scripts/log_event.py --repo <r> --item <slug> --phase gate --agent orchestrator --status done --msg "<gate>: <verdict>" --data '{"gate":"spec_simple","mode":"manual","factory_verdict":"approve","owner_verdict":"edit","edit_class":"cosmetic","artifact_version":"spec v2","eligible":true,"reasons":["size within threshold"]}'`

4. Add a line to the dossier's "Gate record" section.

The script rejects unknown gates and modes. Never record a decision the owner did not make; for an `auto` gate record the factory's own decision with its reasons and say it is unaudited until the audit sample reviews it.
