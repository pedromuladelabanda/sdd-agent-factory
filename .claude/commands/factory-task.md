---
description: Create a task request for a registered repo from free text (the Slack /task form, or its stand-in until the Slack app exists) and optionally start it
---

Request from the owner: $ARGUMENTS

You create a task request in the shape of `factory/templates/spec.md` section A. This is the owner's own request, so admission is automatic; you still never invent missing facts. Talk to the owner in Spanish.

1. **Parse** the text into: `repo` (must exist in `registry/repos.yaml`), `type` (feature, bug, chore, docs, refactor, spike), `title`, `problem_or_goal`, `desired_outcome`, and optionally `acceptance_hints` (keep in free text, do not convert to Given/When/Then; the `spec-writer` does that), `bug_evidence` (structure only, no real data), `context_links`, `priority`, `flow` (auto by default), `constraints`.
2. **Ask** for any required field that is missing: `repo`, `type`, `title`, `problem_or_goal`, `desired_outcome`, and `bug_evidence` for bugs. One short question per missing field; do not guess. If the repo is `observe`, say that no changes are allowed there and stop.
3. **Write the text to a file** with Write (never inline in Bash): the task request fields in the owner's own wording, one per line. Then run `python scripts/inbox.py ingest --source slack --repo <repo> --source-ref <Slack reference, empty until the app exists> --text-file <that file>`. It sanitises, fingerprints, folds a duplicate into the open item, applies admission, writes `state/inbox/<id>.md` and logs the `inbox` event. If it answers `folded`, tell the owner which open item already covers it.
4. **Confirm** to the owner in two lines: the inbox id and the repo. Ask whether to start now. If yes, run the `/factory` loop with that inbox id; if no, stop.
