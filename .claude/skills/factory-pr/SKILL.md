---
name: factory-pr
description: Compose a PR body from the work item dossier, with the AC to test traceability table, mirroring the target repo's PR template. Use at the release phase.
---

# PR body

Follow `factory/gitflow.md` section 7.

1. Look for `pull_request_template.md` or `.github/PULL_REQUEST_TEMPLATE*` in the target repo and mirror its headings; skip any section that asks for credentials, internal hostnames or things unrelated to the diff.
2. Fill from the dossier:
   - **What and why**: the summary and a link to the spec, the flow (simple or complex), and the Issue as `Refs #<n>` (`Closes #<n>` only if the owner asked).
   - **Traceability table**: FR, AC, TC, test file, status `green`. Built from the test names that carry the AC ids; every AC must appear.
   - **How verified**: the real command and its result for the current HEAD; confirmation that the tests were committed first and unchanged since.
   - **Reviews**: the verdicts of `code-reviewer`, `security-reviewer`, `ux-reviewer` (or why it was skipped), the plan review for the complex flow, and triaged second-opinion findings.
   - **Risks, rollback, follow-ups**, `ask_first` notes, migration notes, manual-AC evidence (screenshots or logs), and the standards applied.
3. For repos with `slack.visibility: summary_only`, keep spec text out of anything that is also sent to Slack; the PR body itself lives on GitHub.
4. Write it to `state/runs/<repo>/<slug>-pr.md` with Write or Edit (shell hazard: never inline in Bash). The title follows Conventional Commits.
5. End with the attribution line required by the session.
